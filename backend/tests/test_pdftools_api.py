import json
import zipfile

import pytest

from app.errors import ConversionError
from app.pdftools import spec
from app.pdftools.spec import Opt, ToolResult, ToolSpec
from tests.pdf_helpers import make_pdf


def _run_cat(files, out_dir, opts, progress):
    progress(50)
    out = out_dir / "cat.pdf"
    out.write_bytes(b"".join(f.read_bytes() for f in files))
    return ToolResult(out, ["w1"], {"n": len(files), "secret_seen": opts.get("pw")})


def _run_zip(files, out_dir, opts, progress):
    out = out_dir / "o.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("a.txt", "a")
    return ToolResult(out)


def _run_fail(files, out_dir, opts, progress):
    raise ConversionError("Friendly failure.")


@pytest.fixture(autouse=True)
def tools():
    t = [
        ToolSpec("t-cat", "organize", "Cat", "b", ("pdf",), 1, 3, "pdf", _run_cat, ordered=True, suffix="_cat",
                 options=(Opt("pw", "Password", "password"), Opt("n", "N", "int", default=1, min=1, max=5))),
        ToolSpec("t-zip", "organize", "Zip", "b", ("pdf",), 1, 1, "pdf", _run_zip),
        ToolSpec("t-fail", "organize", "Fail", "b", ("pdf",), 1, 1, "pdf", _run_fail, options=(Opt("pw", "P", "password"),)),
        ToolSpec("t-hidden", "organize", "H", "b", ("pdf",), 1, 1, "pdf", _run_cat, hidden=True),
    ]
    for x in t:
        spec.register(x)
    yield
    for x in t:
        spec.TOOLS.pop(x.id)


def post(client, tool, files, options=None):
    data = {} if options is None else {"options": json.dumps(options)}
    return client.post(f"/api/tools/{tool}", files=[("files", f) for f in files], data=data)


def pdf(tmp_path, name="a.pdf", pages=1):
    return (name, make_pdf(tmp_path / name, pages).read_bytes())


def test_list_tools_hides_hidden(make_client):
    body = make_client().get("/api/tools").json()
    ids = [t["id"] for t in body["tools"]]
    assert "t-cat" in ids and "t-hidden" not in ids
    assert body["groups"][0] == {"id": "organize", "title": "Organize"}
    assert body["max_mb"] == 1
    cat = next(t for t in body["tools"] if t["id"] == "t-cat")
    assert cat["ordered"] is True and cat["options"][0]["kind"] == "password" and "run" not in cat


def test_flow_with_multiple_files_order_and_scrub(make_client, redis_client, settings, tmp_path):
    client = make_client()
    f1, f2 = pdf(tmp_path, "one.pdf"), pdf(tmp_path, "two.pdf", 2)
    r = post(client, "t-cat", [f1, f2], {"pw": "topsecret", "n": 2})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done" and job["tool"] == "t-cat" and job["meta"]["n"] == 2
    assert job["meta"]["secret_seen"] == "topsecret"  # the tool saw it...
    assert job["warnings"] == ["w1"]
    raw = redis_client.hgetall(f"job:{job_id}")
    # ...but it is not stored afterwards (the throw-away tool echoes it into meta on purpose, so skip that field)
    assert "topsecret" not in json.dumps({k: v for k, v in raw.items() if k != "meta"})
    assert json.loads(raw["options"]) == {}
    dl = client.get(job["download_url"])
    assert dl.status_code == 200 and dl.content == f1[1] + f2[1]
    assert 'filename="one_cat.pdf"' in dl.headers["content-disposition"]
    assert not list((settings.data_dir / job_id).glob("in-*"))  # inputs deleted


def test_zip_output_sets_dst_fmt_and_mime(make_client):
    client = make_client()
    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as d:
        r = post(client, "t-zip", [pdf(pathlib.Path(d))])
    job = client.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["target_format"] == "zip"
    dl = client.get(job["download_url"])
    assert dl.headers["content-type"].startswith("application/zip")
    assert 'filename="a.zip"' in dl.headers["content-disposition"]


def test_failure_scrubs_options_and_reports(make_client, redis_client, tmp_path):
    client = make_client()
    r = post(client, "t-fail", [pdf(tmp_path)], {"pw": "hunter2"})
    job = client.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "failed" and job["error"] == "Friendly failure."
    assert "hunter2" not in json.dumps(redis_client.hgetall(f"job:{r.json()['job_id']}"))


@pytest.mark.parametrize(
    "tool,nfiles,opts,code",
    [("nope", 1, None, 404), ("t-cat", 0, None, 400), ("t-cat", 4, None, 400), ("t-cat", 1, {"zzz": 1}, 400),
     ("t-cat", 1, {"n": 99}, 400)],
)
def test_validation_errors(make_client, tmp_path, tool, nfiles, opts, code):
    files = [pdf(tmp_path, f"f{i}.pdf") for i in range(nfiles)]
    r = post(make_client(), tool, files, opts)
    assert r.status_code == code
    assert isinstance(r.json()["detail"], str)


def test_rejects_wrong_type_and_oversize(make_client, tmp_path):
    client = make_client()
    r = post(client, "t-cat", [("x.pdf", b"hello, not a pdf")])
    assert r.status_code == 415
    big = ("big.pdf", b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10))  # max_upload_mb is 1 in tests
    assert post(client, "t-cat", [big]).status_code == 413


def test_bad_options_json_is_400(make_client, tmp_path):
    r = make_client().post("/api/tools/t-cat", files=[("files", pdf(tmp_path))], data={"options": "{not json"})
    assert r.status_code == 400


def test_job_dir_removed_on_rejection(make_client, settings, tmp_path):
    post(make_client(), "t-cat", [("x.pdf", b"nope")])
    assert not [p for p in settings.data_dir.iterdir()] if settings.data_dir.exists() else True
