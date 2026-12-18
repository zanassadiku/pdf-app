from app.formats import FORMATS

_RASTER = {"png", "jpg", "webp", "tiff", "gif", "heic"}
_VIDEO = {"mp4", "mkv", "mov"}
_AUDIO = {"mp3", "wav", "flac"}
# Routes through the two-stage (sanitised) pandoc pipeline; keep in sync with converters/documents.py.
_PANDOC_SOURCES = {"md", "html", "docx", "odt", "epub"}
_PANDOC_BINARY_TARGETS = {"docx", "odt", "epub"}
_LIBREOFFICE_PAIRS = {("docx", "odt"), ("odt", "docx")}


def static_warnings(src: str, dst: str) -> list[str]:
    s, d = FORMATS[src], FORMATS[dst]
    out: list[str] = []
    if s.category == "video" and d.category == "video":
        out.append("The video and audio are copied unchanged when the new container allows it; otherwise the "
                   "video is re-encoded at very high quality (you will be told if that happened).")
    elif s.lossy and d.lossy:
        out.append(
            f"{src.upper()} is already compressed; saving as {dst.upper()} re-encodes it and may reduce quality further."
        )
    elif d.lossy:
        out.append(f"{dst.upper()} is a lossy format, so some quality is traded for a smaller file.")
    if dst == "jpg" and src in _RASTER - {"jpg"}:
        out.append("JPG has no transparency; transparent areas become white.")
    if src == "svg" and dst in _RASTER:
        out.append("The vector drawing becomes pixels and will blur if enlarged.")
    if dst == "svg" and src in _RASTER:
        out.append("The picture is embedded inside the SVG as pixels; it is not traced into vector shapes.")
    if dst == "txt" and src != "txt":
        out.append("Plain text keeps only the words; formatting, images and layout are dropped.")
    if src == "pdf" and dst in {"docx", "odt"}:
        out.append("Turning a PDF into an editable document is approximate; layout may shift.")
    if src in {"docx", "odt", "epub", "html"} and dst == "md":
        out.append("Markdown cannot represent every layout feature; complex tables and styles are simplified.")
    if src in {"docx", "odt", "epub"} and dst in {"md", "txt", "html"}:
        out.append("Images inside the original document are not carried over.")
    if src in {"xlsx", "ods"} and dst == "csv":
        out.append("CSV holds one sheet of plain values: only the first sheet is kept, formulas become values and formatting is dropped.")
    if dst in _PANDOC_BINARY_TARGETS and src in _PANDOC_SOURCES and (src, dst) not in _LIBREOFFICE_PAIRS:
        out.append("Pictures in the original file are left out of the result (only pictures embedded as data: "
                   "URLs are kept), and raw HTML/LaTeX markup is dropped.")
    if dst == "gif" and src in _VIDEO:
        out.append("GIF has no audio and at most 256 colours per frame.")
    if src in _VIDEO and dst in _AUDIO:
        out.append("Only the audio track is kept.")
    return out


def path_warnings(path: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for a, b in zip(path, path[1:]):
        for w in static_warnings(a, b):
            seen.setdefault(w)
    return list(seen)
