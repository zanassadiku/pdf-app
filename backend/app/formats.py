import codecs
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Format:
    id: str
    category: str
    mime: str
    lossy: bool = False


_FORMAT_LIST = [
    Format("pdf", "document", "application/pdf"),
    Format("docx", "document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    Format("odt", "document", "application/vnd.oasis.opendocument.text"),
    Format("txt", "document", "text/plain"),
    Format("html", "document", "text/html"),
    Format("md", "document", "text/markdown"),
    Format("epub", "document", "application/epub+zip"),
    Format("png", "image", "image/png"),
    Format("jpg", "image", "image/jpeg", lossy=True),
    Format("webp", "image", "image/webp", lossy=True),  # lossy by default; the "lossless" option keeps every pixel
    Format("heic", "image", "image/heic", lossy=True),  # even "lossless" mode is not bit-exact (pillow-heif 1.9)
    Format("svg", "image", "image/svg+xml"),
    Format("tiff", "image", "image/tiff"),
    Format("gif", "image", "image/gif", lossy=True),
    Format("mp3", "audio", "audio/mpeg", lossy=True),
    Format("wav", "audio", "audio/wav"),
    Format("flac", "audio", "audio/flac"),
    Format("mp4", "video", "video/mp4", lossy=True),
    Format("mkv", "video", "video/x-matroska", lossy=True),
    Format("mov", "video", "video/quicktime", lossy=True),
    Format("xlsx", "data", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    Format("csv", "data", "text/csv"),
    Format("ods", "data", "application/vnd.oasis.opendocument.spreadsheet"),
    Format("json", "data", "application/json"),
    Format("xml", "data", "application/xml"),
]

FORMATS: dict[str, Format] = {f.id: f for f in _FORMAT_LIST}

ALIASES = {"jpeg": "jpg", "tif": "tiff", "htm": "html", "markdown": "md", "heif": "heic"}

TEXT_FORMATS = {"txt", "html", "md", "csv", "json", "xml", "svg"}
_HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1", b"hevc"}


def _sniff_binary(head: bytes) -> str | None:
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and head[1] & 0x06 == 0x02):
        return "mp3"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "mkv"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _HEIC_BRANDS:
            return "heic"
        if brand == b"qt  ":
            return "mov"
        return "mp4"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    return None


class ArchiveRejected(Exception):
    """A zip-based document that would expand to an unreasonable size (zip bomb)."""


MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000
MAX_RATIO = 200  # only applied once the archive expands past RATIO_FLOOR
RATIO_FLOOR = 50 * 1024 * 1024


def _check_archive(z: zipfile.ZipFile) -> None:
    """Reject bombs from the central directory alone (nothing is decompressed)."""
    infos = z.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise ArchiveRejected
    total = sum(i.file_size for i in infos)
    packed = sum(i.compress_size for i in infos) or 1
    if total > MAX_UNCOMPRESSED_BYTES or (total > RATIO_FLOOR and total / packed > MAX_RATIO):
        raise ArchiveRejected


def _zip_format(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as z:
            _check_archive(z)
            names = set(z.namelist())
            mimetype = ""
            if "mimetype" in names and z.getinfo("mimetype").file_size <= 256:
                with z.open("mimetype") as m:
                    mimetype = m.read(256).decode("ascii", "ignore").strip()
    except ArchiveRejected:
        raise
    except Exception:  # hostile archives can raise many error types
        return None
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return {
        "application/vnd.oasis.opendocument.text": "odt",
        "application/vnd.oasis.opendocument.spreadsheet": "ods",
        "application/epub+zip": "epub",
    }.get(mimetype)


def _is_utf8_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8-sig")().decode(head, final=False)
    except UnicodeDecodeError:
        return False
    return True


def detect_format(path: Path, filename: str) -> str | None:
    """Return the format id of the file at `path`, judged by its content."""
    with path.open("rb") as f:
        head = f.read(65536)
    ext = Path(filename).suffix.lower().lstrip(".")
    ext = ALIASES.get(ext, ext)

    sniffed = _sniff_binary(head)
    if sniffed == "zip":
        return _zip_format(path)
    if sniffed == "mp4" and ext == "mov":
        return "mov"
    if sniffed:
        return sniffed
    if ext in TEXT_FORMATS and _is_utf8_text(head):
        return ext
    return None
