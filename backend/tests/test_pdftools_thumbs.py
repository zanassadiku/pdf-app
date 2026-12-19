import io
import json

from PIL import Image

from tests.helpers import needs
from tests.pdf_helpers import make_pdf


def _make(client, tmp_path, pages=12):
    pdf = make_pdf(tmp_path / "t.pdf", pages).read_bytes()
    r = client.post("/api/tools/thumbnails", files=[("files", ("t.pdf", pdf))])
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


@needs("pdftoppm")
def test_thumbnails_job_and_pages(make_client, tmp_path):
    client = make_client()
    job_id = _make(client, tmp_path)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done" and job["meta"] == {"page_count": 12, "rendered": 12}
    r = client.get(f"/api/jobs/{job_id}/pages/12")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["cache-control"] == "private, max-age=600"
    assert Image.open(io.BytesIO(r.content)).width == 260
    assert client.get(f"/api/jobs/{job_id}/pages/13").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/pages/0").status_code in (404, 422)
    assert client.get(f"/api/jobs/{job_id}/pages/abc").status_code == 422
    assert client.get(f"/api/jobs/{job_id}/pages/99999999999").status_code in (404, 422)


@needs("pdftoppm")
def test_pages_json_result(make_client, tmp_path):
    client = make_client()
    job_id = _make(client, tmp_path, pages=2)
    r = client.get(f"/api/jobs/{job_id}/download")
    assert r.status_code == 200 and json.loads(r.content) == {"page_count": 2, "rendered": 2}


@needs("pdftoppm")
def test_pages_endpoint_only_for_thumbnail_jobs(make_client, tmp_path):
    client = make_client()
    r = client.post("/api/jobs", files={"file": ("a.csv", b"a,b\n1,2\n")}, data={"target": "json"})
    assert client.get(f"/api/jobs/{r.json()['job_id']}/pages/1").status_code == 404


def test_thumbnails_not_listed(make_client):
    assert "thumbnails" not in [t["id"] for t in make_client().get("/api/tools").json()["tools"]]
