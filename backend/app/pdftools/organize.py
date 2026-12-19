"""Lossless page-level tools. pikepdf only: page content streams are never re-encoded."""
import contextlib
import re
from pathlib import Path

import pikepdf

from app.errors import ConversionError
from app.pdftools import pages, pdfio
from app.pdftools.spec import Opt, ToolResult, ToolSpec, register

_ROT = re.compile(r"(\d+):(-?(?:90|180|270))")
MAX_GROUPS = 500


def _resolve(text: str, total: int, dedupe: bool = True) -> list[int]:
    try:
        return pages.resolve(text, total, dedupe=dedupe)
    except pages.PageSpecError as e:
        raise ConversionError(str(e)) from None


def _save(pdf: pikepdf.Pdf, out_dir: Path, name: str) -> Path:
    path = out_dir / name
    pdf.save(path)
    return path


def _subset(src: pikepdf.Pdf, indexes: list[int]) -> pikepdf.Pdf:
    """A new PDF of just these pages (split and merge: document-level data is not carried over)."""
    out = pikepdf.new()
    out.pages.extend([src.pages[i] for i in indexes])
    return out


def _has_doc_data(pdf: pikepdf.Pdf) -> bool:
    return "/Outlines" in pdf.Root or "/AcroForm" in pdf.Root


def _prune_fields(pdf: pikepdf.Pdf, dropped: list[pikepdf.Object]) -> None:
    """Drop form fields whose widgets sit only on dropped pages, so their values leave with the page."""
    form = pdf.Root.get("/AcroForm")
    if not isinstance(form, pikepdf.Dictionary) or not isinstance(form.get("/Fields"), pikepdf.Array):
        return
    gone_pages = {p.objgen for p in dropped}
    gone_annots = {a.objgen for p in dropped for a in (p.get("/Annots") or []) if a.is_indirect}
    seen: set[tuple[int, int]] = set()

    def alive(field: pikepdf.Object) -> bool:
        if not isinstance(field, pikepdf.Dictionary):
            return False
        if field.is_indirect:
            if field.objgen in seen:  # a loop in a damaged field tree
                return False
            seen.add(field.objgen)
        kids = field.get("/Kids")
        if isinstance(kids, pikepdf.Array):
            kept = [k for k in kids if alive(k)]
            if not kept:
                return False
            field.Kids = pikepdf.Array(kept)
            return True
        page = field.get("/P")
        on_gone_page = isinstance(page, pikepdf.Dictionary) and page.is_indirect and page.objgen in gone_pages
        return not ((field.is_indirect and field.objgen in gone_annots) or on_gone_page)

    form.Fields = pikepdf.Array([f for f in form.Fields if alive(f)])


def _keep_pages(src: pikepdf.Pdf, order: list[int]) -> None:
    """Make `src` hold exactly src.pages[order] (no repeats), editing its page tree in place.

    Unlike copying pages into a new PDF, this keeps bookmarks, forms, metadata, page labels, attachments and named
    destinations. Dropped pages are emptied, so nothing still pointing at one (a bookmark, a link, the structure
    tree) carries its content into the output.
    """
    src.add_blank_page()  # any page-tree edit makes qpdf flatten the tree and push inherited attributes onto pages
    del src.pages[-1]
    objs = [p.obj for p in src.pages]
    kept = [objs[i] for i in order]
    keep_ids = {o.objgen for o in kept}
    dropped = [o for o in objs if o.objgen not in keep_ids]
    _prune_fields(src, dropped)
    tree = src.Root.Pages
    tree.Kids = pikepdf.Array(kept)
    tree.Count = len(kept)
    for page in dropped:
        for key in list(page.keys()):
            del page[key]


def _merge(files, out_dir, opts, progress):
    out = pikepdf.new()
    warnings: list[str] = []
    with contextlib.ExitStack() as stack:  # sources must stay open until the output is saved
        for i, f in enumerate(files):
            src = stack.enter_context(pdfio.open_pdf(f))
            if _has_doc_data(src) and not warnings:
                warnings.append("Bookmarks and form fields are not carried over to the merged PDF.")
            out.pages.extend(src.pages)
            if len(out.pages) > pdfio.MAX_PAGES:
                raise ConversionError(f"The merged PDF would have more than {pdfio.MAX_PAGES} pages.")
            progress(10 + 80 * (i + 1) // len(files))
        return ToolResult(_save(out, out_dir, "merged.pdf"), warnings)


def _split(files, out_dir, opts, progress):
    with pdfio.open_pdf(files[0]) as src:
        n = len(src.pages)
        if opts["mode"] == "every":
            step = int(opts["every"])
            groups = [list(range(s, min(s + step, n))) for s in range(0, n, step)]
        else:
            if not opts["ranges"]:
                raise ConversionError("Enter the pages to split at.")
            try:
                groups = pages.resolve_groups(opts["ranges"], n)
            except pages.PageSpecError as e:
                raise ConversionError(str(e)) from None
        if len(groups) > MAX_GROUPS:
            raise ConversionError("That would create too many files.")
        warnings = ["Bookmarks and form fields are not kept in the split files."] if _has_doc_data(src) else []
        parts: list[tuple[Path, str]] = []
        for k, group in enumerate(groups, 1):
            with _subset(src, group) as part:
                name = f"part-{k:02d}.pdf"
                parts.append((_save(part, out_dir, name), name))
            progress(10 + 80 * k // len(groups))
    if len(parts) == 1:
        final = out_dir / "split.pdf"
        parts[0][0].replace(final)
        return ToolResult(final, warnings)
    zip_path = pdfio.make_zip(parts, out_dir / "parts.zip")
    for p, _ in parts:
        p.unlink(missing_ok=True)
    return ToolResult(zip_path, warnings)


def _remove(files, out_dir, opts, progress):
    with pdfio.open_pdf(files[0]) as src:
        n = len(src.pages)
        drop = set(_resolve(opts["pages"], n))
        keep = [i for i in range(n) if i not in drop]
        if not keep:
            raise ConversionError("You can't remove every page.")
        _keep_pages(src, keep)
        return ToolResult(_save(src, out_dir, "removed.pdf"))


def _extract(files, out_dir, opts, progress):
    with pdfio.open_pdf(files[0]) as src:
        order = _resolve(opts["pages"], len(src.pages), dedupe=True)
        _keep_pages(src, order)
        return ToolResult(_save(src, out_dir, "extracted.pdf"))


def _parse_rotations(text: str, total: int) -> dict[int, int]:
    result: dict[int, int] = {}
    if not text.strip():
        return result
    for part in text.split(","):
        m = _ROT.fullmatch(part.strip())
        if not m or not 1 <= int(m.group(1)) <= total:
            raise ConversionError("Those page rotations are not valid.")
        result[int(m.group(1)) - 1] = int(m.group(2))
    return result


def _organize(files, out_dir, opts, progress):
    with pdfio.open_pdf(files[0]) as src:
        n = len(src.pages)
        order = _resolve(opts["order"], n) if opts["order"] else list(range(n))
        rots = _parse_rotations(opts["rotations"], n)
        for i in order:  # rotate first: indexes are the original page numbers
            if i in rots:
                page = src.pages[i]
                page.rotate(rots[i], relative=True)
                page.obj["/Rotate"] = int(page.obj.get("/Rotate", 0)) % 360
        _keep_pages(src, order)
        return ToolResult(_save(src, out_dir, "organized.pdf"))


def _rotate(files, out_dir, opts, progress):
    angle = int(opts["angle"])
    with pdfio.open_pdf(files[0]) as src:
        n = len(src.pages)
        targets = _resolve(opts["pages"], n) if opts["pages"] else range(n)
        for i in targets:
            src.pages[i].rotate(angle, relative=True)
        return ToolResult(_save(src, out_dir, "rotated.pdf"))


register(ToolSpec(
    id="merge", group="organize", title="Merge PDF", blurb="Combine PDFs in the order you want.",
    accepts=("pdf",), min_files=2, max_files=20, output="pdf", run=_merge, ordered=True, stem="merged",
))
register(ToolSpec(
    id="split", group="organize", title="Split PDF", blurb="Separate one PDF into several files.",
    accepts=("pdf",), min_files=1, max_files=1, output="zip", run=_split, suffix="_split",
    options=(
        Opt("mode", "Split by", "select", default="ranges", choices=("ranges", "every")),
        Opt("ranges", "Pages", "pages", default="", help="Each comma-separated range becomes its own file, e.g. 1-3,5,8-."),
        Opt("every", "Pages per file", "int", default=1, min=1, max=2000),
    ),
))
register(ToolSpec(
    id="remove-pages", group="organize", title="Remove pages", blurb="Delete the pages you don't need.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_remove, suffix="_removed",
    options=(Opt("pages", "Pages to remove", "pages", required=True, max_len=4000, help="For example 2,4-6."),),
))
register(ToolSpec(
    id="extract-pages", group="organize", title="Extract pages", blurb="Keep only the pages you pick.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_extract, suffix="_extracted",
    options=(Opt("pages", "Pages to keep", "pages", required=True, max_len=4000, help="For example 1-3,7."),),
))
register(ToolSpec(
    id="organize", group="organize", title="Organize PDF", blurb="Reorder, rotate and drop pages.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_organize, suffix="_organized",
    options=(
        Opt("order", "Page order", "pages", default="", max_len=4000, help="Leave empty to keep all pages. Omitted pages are dropped."),
        Opt("rotations", "Rotations", "text", default="", max_len=4000, help="Like 3:90,5:-90 (original page numbers)."),
    ),
))
register(ToolSpec(
    id="rotate", group="organize", title="Rotate PDF", blurb="Turn pages the right way up.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_rotate, suffix="_rotated",
    options=(
        Opt("angle", "Rotate by", "select", default="90", choices=("90", "180", "270")),
        Opt("pages", "Pages", "pages", default="", max_len=4000, help="Leave empty to rotate every page."),
    ),
))
