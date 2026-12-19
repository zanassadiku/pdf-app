import re
import subprocess
from pathlib import Path

import pikepdf
from reportlab.pdfgen import canvas


def make_pdf(path: Path, pages: int = 3, size=(200, 300)) -> Path:
    c = canvas.Canvas(str(path), pagesize=size)
    for i in range(1, pages + 1):
        c.setFont("Helvetica", 18)
        c.drawString(20, size[1] / 2, f"Page {i} marker")
        c.showPage()
    c.save()
    return path


def page_count(path: Path, password: str = "") -> int:
    with pikepdf.open(path, password=password) as pdf:
        return len(pdf.pages)


def text_of(path: Path) -> str:
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def page_markers(path: Path) -> list[int]:
    return [int(n) for n in re.findall(r"Page (\d+) marker", text_of(path))]
