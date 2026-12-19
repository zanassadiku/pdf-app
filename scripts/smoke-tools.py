"""Live smoke test for the PDF tools, through the nginx front door.

Needs pikepdf and Pillow, which the backend image has, so run it inside the stack:

    docker compose exec -T api env SMOKE_BASE=http://172.30.0.10:8080 python - < scripts/smoke-tools.py

(SMOKE_BASE defaults to http://127.0.0.1:8080.) Exits non-zero if any check fails.
"""
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile

import pikepdf
from PIL import Image, ImageDraw, ImageFont

BASE = os.environ.get("SMOKE_BASE", "http://127.0.0.1:8080")
FAILS = []


def multipart(files, fields):
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for k, v in fields.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, data in files:
        body.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n"
        )
    body.write(f"--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def http(method, path, data=None, ctype=None):
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def post_tool(tool, files, options=None):
    data, ctype = multipart(files, {"options": json.dumps(options or {})})
    return http("POST", f"/api/tools/{tool}", data, ctype)


def run(tool, files, options=None, timeout=600):
    status, body = post_tool(tool, files, options)
    if status != 202:
        raise RuntimeError(f"{tool}: POST {status} {body[:200]!r}")
    job_id = json.loads(body)["job_id"]
    end = time.time() + timeout
    while time.time() < end:
        _, b = http("GET", f"/api/jobs/{job_id}")
        job = json.loads(b)
        if job["status"] in ("done", "failed"):
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"{tool}: timed out")
    if job["status"] != "done":
        raise RuntimeError(f"{tool}: failed: {job.get('error')}")
    s, content = http("GET", job["download_url"])
    assert s == 200, f"download {s}"
    return job_id, job, content


def check(name, fn):
    t = time.time()
    try:
        detail = fn()
        print(f"PASS {name} ({time.time() - t:.1f}s) {detail or ''}")
    except Exception as e:  # noqa: BLE001
        FAILS.append(name)
        print(f"FAIL {name}: {type(e).__name__}: {e}")


def make_pdf(pages, text="page"):
    pdf = pikepdf.new()
    for i in range(pages):
        pdf.add_blank_page(page_size=(595, 842))
        pdf.pages[-1].Contents = pdf.make_stream(
            f"BT /F1 24 Tf 72 700 Td ({text} {i + 1}) Tj ET".encode()
        )
        pdf.pages[-1].Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(F1=pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
        )
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def scan_page(n):
    im = Image.new("L", (1654, 2339), 255)
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(size=60)
    for line in range(12):
        d.text((120, 200 + line * 120), f"Scanned invoice number {n} line {line} hello world", font=f, fill=0)
    return im


def pages(b):
    return len(pikepdf.open(io.BytesIO(b)).pages)


def main():
    a, b, c = make_pdf(3, "alpha"), make_pdf(2, "beta"), make_pdf(5, "gamma")

    def t_list():
        s, body = http("GET", "/api/tools")
        n = len(json.loads(body)["tools"])
        assert n == 18, n
        return f"{n} tools"
    check("GET /api/tools", t_list)

    def t_merge():
        _, _, out = run("merge", [("a.pdf", a), ("b.pdf", b)])
        assert pages(out) == 5
        return "5 pages"
    check("merge", t_merge)

    def t_merge21():
        s, body = post_tool("merge", [(f"{i}.pdf", a) for i in range(21)])
        assert s == 400, (s, body[:100])
        return "400"
    check("merge 21 files -> 400", t_merge21)

    def t_split():
        _, _, out = run("split", [("c.pdf", c)], {"mode": "ranges", "ranges": "1-2,3-5"})
        z = zipfile.ZipFile(io.BytesIO(out))
        counts = sorted(pages(z.read(n)) for n in z.namelist())
        assert counts == [2, 3], counts
        return f"zip {z.namelist()}"
    check("split", t_split)

    def t_compress():
        _, _, out = run("compress", [("c.pdf", c)], {"level": "recommended"})
        assert pages(out) == 5
        return f"{len(c)} -> {len(out)} bytes"
    check("compress (ghostscript)", t_compress)

    scan1 = io.BytesIO()
    scan_page(1).save(scan1, "PNG")

    def t_ocr_img():
        _, _, out = run("ocr", [("scan.png", scan1.getvalue())], {"language": "eng"})
        assert pages(out) == 1
        assert "Scanned" in _pdf_text(out), "no searchable text in OCR output"
        return "1 page, text layer found"
    check("ocr (image)", t_ocr_img)

    big = io.BytesIO()
    imgs = [scan_page(i + 1) for i in range(20)]
    imgs[0].save(big, "PDF", save_all=True, append_images=imgs[1:], resolution=200)

    def t_ocr_20():
        _, job, out = run("ocr", [("scan20.pdf", big.getvalue())], {"language": "eng"})
        assert pages(out) == 20
        assert "invoice number 20" in _pdf_text(out), "no searchable text on page 20"
        return f"20 pages in {len(big.getvalue()) // 1024} KB -> {len(out) // 1024} KB; warnings={job.get('warnings')}"
    check("ocr 20-page scanned PDF", t_ocr_20)

    def t_protect_unlock():
        pw = "s3cretPW-" + uuid.uuid4().hex[:6]
        job_id, _, prot = run("protect", [("a.pdf", a)], {"password": pw})
        try:
            pikepdf.open(io.BytesIO(prot))
            raise AssertionError("protected PDF opened without password")
        except pikepdf.PasswordError:
            pass
        _, _, un = run("unlock", [("p.pdf", prot)], {"password": pw})
        assert pages(un) == 3
        globals()["_PROTECT_JOB"] = (job_id, pw)
        return "round trip ok"
    check("protect -> unlock", t_protect_unlock)

    def t_i2p():
        out_imgs = []
        for i in range(3):
            bio = io.BytesIO()
            Image.new("RGB", (400 + i * 50, 300), (i * 80, 100, 200)).save(bio, "PNG" if i % 2 else "JPEG")
            out_imgs.append((f"i{i}.{'png' if i % 2 else 'jpg'}", bio.getvalue()))
        _, _, out = run("images-to-pdf", out_imgs)
        assert pages(out) == 3
        return "3 pages"
    check("images-to-pdf", t_i2p)

    def t_p2i():
        _, _, out = run("pdf-to-images", [("c.pdf", c)], {"format": "png", "dpi": 72})
        z = zipfile.ZipFile(io.BytesIO(out))
        assert len(z.namelist()) == 5
        Image.open(io.BytesIO(z.read(z.namelist()[0]))).verify()
        return f"zip of {len(z.namelist())} images"
    check("pdf-to-images", t_p2i)

    def t_pdfa():
        _, _, out = run("pdf-to-pdfa", [("a.pdf", a)])
        assert pages(out) == 3
        assert b"pdfaid" in out, "no PDF/A identification in output"
        return f"{len(out)} bytes, pdfaid present"
    check("pdf-to-pdfa (ghostscript)", t_pdfa)

    def t_html():
        html = b"<html><body><h1>Hello</h1><p>World paragraph</p></body></html>"
        _, _, out = run("html-to-pdf", [("p.html", html)])
        assert pages(out) >= 1
        return f"{pages(out)} page(s)"
    check("html-to-pdf", t_html)

    def t_thumbs():
        status, body = post_tool("thumbnails", [("c.pdf", c)])
        assert status == 202, (status, body[:200])
        jid = json.loads(body)["job_id"]
        for _ in range(120):
            job = json.loads(http("GET", f"/api/jobs/{jid}")[1])
            if job["status"] in ("done", "failed"):
                break
            time.sleep(1)
        assert job["status"] == "done", job
        s, png = http("GET", f"/api/jobs/{jid}/pages/1")
        assert s == 200 and Image.open(io.BytesIO(png)).size[0] > 0
        return f"page 1 = {len(png)} bytes"
    check("thumbnails", t_thumbs)

    def t_rate():
        codes = []
        for _ in range(60):
            s, _ = post_tool("merge", [("a.pdf", a)])  # 400 until limiter trips
            codes.append(s)
            if s == 429:
                return "429 seen"
        raise AssertionError(f"no 429: {set(codes)}")
    check("rate limit -> 429", t_rate)

    pj = globals().get("_PROTECT_JOB")
    if pj:
        print(f"PROTECT_JOB {pj[0]} {pj[1]}")  # the caller greps Redis for this
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL PASSED")
    sys.exit(1 if FAILS else 0)


def _pdf_text(b):
    p = subprocess.run(["pdftotext", "-", "-"], input=b, capture_output=True, check=True)
    return p.stdout.decode("utf-8", "replace")


if __name__ == "__main__":
    main()
