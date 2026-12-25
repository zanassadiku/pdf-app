"""The site offers only popular output formats; every known format is still accepted as an input."""

from app.config import Settings

POPULAR = {"pdf", "docx", "txt", "jpg", "png", "webp", "mp3", "wav", "mp4", "xlsx", "csv"}


def test_the_default_shortlist_is_the_popular_formats():
    assert Settings().offered_outputs == POPULAR
    assert Settings(output_formats="").offered_outputs is None
    assert Settings(output_formats=" PDF , jpg,,").offered_outputs == {"pdf", "jpg"}


def test_formats_offers_only_the_shortlist_but_keeps_every_input(make_client, settings):
    settings.output_formats = ",".join(sorted(POPULAR))
    client = make_client(run_inline=False)
    body = client.get("/api/formats").json()
    offered = {t for ts in body["targets"].values() for t in ts}
    assert offered <= POPULAR
    assert {"docx", "txt", "jpg", "png"} <= set(body["targets"]["pdf"])
    assert not {"epub", "html", "md", "odt", "gif", "heic", "svg", "tiff"} & set(body["targets"]["pdf"])
    assert "jpg" in body["targets"]["heic"]  # rare formats still work as inputs
    assert "heic" in body["formats"]


def test_a_hidden_output_is_refused(make_client, settings):
    settings.output_formats = ",".join(sorted(POPULAR))
    client = make_client(run_inline=False)
    r = client.post("/api/jobs", files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")}, data={"target": "json"})
    assert r.status_code == 400
    assert client.get("/api/preview", params={"source": "csv", "target": "json"}).status_code == 400
    assert client.get("/api/preview", params={"source": "csv", "target": "xlsx"}).status_code == 200


def test_each_file_gets_a_short_sensible_list(make_client, settings):
    settings.output_formats = ",".join(sorted(POPULAR))
    t = make_client(run_inline=False).get("/api/formats").json()["targets"]
    assert t["pdf"] == ["docx", "jpg", "png", "txt"]
    assert t["docx"] == ["pdf", "txt"]
    assert t["heic"] == ["jpg", "pdf", "png", "webp"]
    assert t["mov"] == ["mp3", "mp4", "wav"]
    assert t["csv"] == ["xlsx"]
