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


# ---- fix round 1 ----
from app import tasks  # noqa: E402
from app.deps import get_enqueue  # noqa: E402
from app.main import app  # noqa: E402


def _reg(tool):
    spec.register(tool)
    return tool


def _one(client, tool_id, tmp_path, opts=None):
    r = post(client, tool_id, [pdf(tmp_path)], opts)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


@pytest.fixture
def extra_tools():
    made = []

    def add(fn, **kw):
        t = ToolSpec(kw.pop("id"), "organize", "X", "b", ("pdf",), 1, kw.pop("max_files", 1), "pdf", fn,
                     options=(Opt("pw", "P", "password"),), **kw)
        spec.register(t)
        made.append(t)

    yield add
    for t in made:
        spec.TOOLS.pop(t.id)


def test_oversized_meta_is_dropped_job_still_done(make_client, extra_tools, tmp_path):
    def run(files, out_dir, opts, progress):
        out = out_dir / "o.pdf"
        out.write_bytes(files[0].read_bytes())
        return ToolResult(out, [], {"big": "x" * 5000})

    extra_tools(run, id="t-bigmeta")
    client = make_client()
    job = client.get(f"/api/jobs/{_one(client, 't-bigmeta', tmp_path)}").json()
    assert job["status"] == "done" and "meta" not in job  # meta dropped to {}


def test_extensionless_output_fails_friendly(make_client, redis_client, extra_tools, tmp_path):
    def run(files, out_dir, opts, progress):
        out = out_dir / "noext"
        out.write_bytes(b"x")
        return ToolResult(out)

    extra_tools(run, id="t-noext")
    client = make_client()
    job_id = _one(client, "t-noext", tmp_path, {"pw": "pw-secret"})
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["error"] == tasks.GENERIC_ERROR
    assert "pw-secret" not in json.dumps(redis_client.hgetall(f"job:{job_id}"))


def test_runtime_error_gives_generic_error_and_scrubs(make_client, redis_client, extra_tools, tmp_path):
    def run(files, out_dir, opts, progress):
        raise RuntimeError("boom /srv/data/x")

    extra_tools(run, id="t-boom")
    client = make_client()
    job_id = _one(client, "t-boom", tmp_path, {"pw": "pw-secret"})
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["error"] == tasks.GENERIC_ERROR
    raw = redis_client.hgetall(f"job:{job_id}")
    assert "pw-secret" not in json.dumps(raw) and json.loads(raw["options"]) == {}


def test_base_exception_propagates_and_scrubs(make_client, redis_client, settings, extra_tools, tmp_path):
    def run(files, out_dir, opts, progress):
        raise KeyboardInterrupt

    extra_tools(run, id="t-kbd")
    client = make_client(run_inline=False)
    job_id = _one(client, "t-kbd", tmp_path, {"pw": "pw-secret"})
    with pytest.raises(KeyboardInterrupt):
        tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    raw = redis_client.hgetall(f"job:{job_id}")
    assert raw["status"] == "failed" and raw["error"] == tasks.TIMEOUT_ERROR
    assert "pw-secret" not in json.dumps(raw) and json.loads(raw["options"]) == {}
    assert not list((settings.data_dir / job_id).glob("in-*"))


def test_enqueue_failure_is_503_and_cleans_everything(make_client, redis_client, settings, tmp_path):
    client = make_client()

    def bad_enqueue(job_id):
        raise ConnectionError("queue down")

    app.dependency_overrides[get_enqueue] = lambda: bad_enqueue
    r = post(client, "t-cat", [pdf(tmp_path)], {"pw": "pw-secret"})
    assert r.status_code == 503
    assert redis_client.keys("job:*") == []
    assert list(settings.data_dir.iterdir()) == []


def _no_job_dirs(settings):
    return not settings.data_dir.exists() or list(settings.data_dir.iterdir()) == []


def test_total_size_across_files_is_413_and_cleans_up(make_client, settings, tmp_path):
    half = b"%PDF-1.4\n" + b"0" * (700 * 1024)  # each under 1 MB, sum over
    r = post(make_client(), "t-cat", [("a.pdf", half), ("b.pdf", half)])
    assert r.status_code == 413
    assert _no_job_dirs(settings)


def test_staged_names_follow_upload_order(make_client, extra_tools, tmp_path):
    seen = []

    def run(files, out_dir, opts, progress):
        seen.extend(f.name for f in files)
        out = out_dir / "o.pdf"
        out.write_bytes(b"x")
        return ToolResult(out)

    extra_tools(run, id="t-order", max_files=12)
    files = [pdf(tmp_path, f"f{i}.pdf") for i in range(12)]
    assert post(make_client(), "t-order", files).status_code == 202
    assert seen == [f"in-{i}.pdf" for i in range(12)]  # in-2 before in-10


def test_sorted_inputs_is_numeric(tmp_path):
    for n in (10, 2, 0, 1):
        (tmp_path / f"in-{n}.pdf").write_bytes(b"x")
    assert [p.name for p in tasks.sorted_inputs(tmp_path)] == ["in-0.pdf", "in-1.pdf", "in-2.pdf", "in-10.pdf"]


@pytest.mark.parametrize("payload,code", [(("x.pdf", b"nope"), 415),
                                          (("big.pdf", b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)), 413)])
def test_rejection_leaves_no_job_dir(make_client, settings, payload, code):
    assert post(make_client(), "t-cat", [payload]).status_code == code
    assert _no_job_dirs(settings)
