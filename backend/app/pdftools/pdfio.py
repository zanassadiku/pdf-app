import zipfile
from pathlib import Path

import pikepdf

from app.errors import ConversionError

MAX_PAGES = 2000
NOT_PDF = "This file is not a valid PDF, or it is damaged. Try the Repair tool."


def open_pdf(path: Path, password: str = "") -> pikepdf.Pdf:
    try:
        pdf = pikepdf.open(path, password=password)
    except pikepdf.PasswordError:
        raise ConversionError(
            "That password is not correct." if password else "This PDF is password protected. Use the Unlock tool first."
        ) from None
    except (pikepdf.PdfError, OSError, ValueError):
        raise ConversionError(NOT_PDF) from None
    if len(pdf.pages) > MAX_PAGES:
        pdf.close()
        raise ConversionError(f"This PDF has more than {MAX_PAGES} pages, which is too many for this tool.")
    return pdf


def make_zip(entries: list[tuple[Path, str]], out: Path) -> Path:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, name in entries:
            z.write(path, name)
    return out
