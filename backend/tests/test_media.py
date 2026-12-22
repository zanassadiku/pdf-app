import subprocess

import pytest

import app.converters  # noqa: F401
import app.converters.media as media
from app import pipeline, registry
from app.errors import ConversionError
from app.tools import ToolTimeoutError
from tests.helpers import needs, probe


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def test_media_routes_registered():
    for pair in [("mp3", "flac"), ("wav", "mp3"), ("mp4", "mkv"), ("mov", "mp3"), ("mp4", "gif"), ("gif", "mp4")]:
        assert registry.direct(*pair) is not None, pair


@needs("ffmpeg")
@needs("ffprobe")
def test_wav_flac_wav_roundtrip(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "44100", str(wav))
    flac = pipeline.convert_file(wav, "wav", "flac", tmp_path / "flac")
    assert probe(flac.path)["streams"][0]["codec_name"] == "flac"
    back = pipeline.convert_file(flac.path, "flac", "wav", tmp_path / "back")
    assert abs(float(probe(back.path)["format"]["duration"]) - 1.0) < 0.05
    assert flac.warnings == [] and back.warnings == []


@needs("ffmpeg")
@needs("ffprobe")
def test_wav_to_mp3_keeps_metadata_and_warns_lossy(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-metadata", "title=My Song", str(wav))
    r = pipeline.convert_file(wav, "wav", "mp3", tmp_path / "mp3", {"bitrate": "192k"})
    assert probe(r.path)["format"]["tags"].get("title") == "My Song"
    assert any("lossy" in w for w in r.warnings)


@needs("ffmpeg")
def test_bad_bitrate_is_rejected(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(wav))
    with pytest.raises(ConversionError, match="bitrate"):
        pipeline.convert_file(wav, "wav", "mp3", tmp_path / "o", {"bitrate": "-f"})


@needs("ffmpeg")
@needs("ffprobe")
def test_mp4_to_mkv_remuxes_without_reencoding(tmp_path):
    mp4 = tmp_path / "in.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", str(mp4))
    r = pipeline.convert_file(mp4, "mp4", "mkv", tmp_path / "mkv")
    assert probe(r.path)["streams"][0]["codec_name"] == "h264"
    from app.converters.media import _RECODE_WARNING
    assert _RECODE_WARNING not in r.warnings


@needs("ffmpeg")
@needs("ffprobe")
def test_video_to_audio_and_gif_and_back(tmp_path):
    mp4 = tmp_path / "in.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4))
    audio = pipeline.convert_file(mp4, "mp4", "flac", tmp_path / "a")
    assert probe(audio.path)["streams"][0]["codec_name"] == "flac"
    gif = pipeline.convert_file(mp4, "mp4", "gif", tmp_path / "g", {"fps": 5, "width": 32})
    assert gif.path.read_bytes()[:3] == b"GIF"
    mp4_again = pipeline.convert_file(gif.path, "gif", "mp4", tmp_path / "m")
    assert probe(mp4_again.path)["streams"][0]["codec_name"] == "h264"


# ---- hardening and error branches (no ffmpeg needed) ----


def _fake_src(tmp_path, name="in.wav"):
    f = tmp_path / name
    f.write_bytes(b"x" * 10)
    return f


PROBE = '{"streams":[{"width":640,"height":480}],"format":{"duration":"2.0"}}'


def _capture(monkeypatch, write=True):
    calls = []

    def fake(cmd, timeout=None):
        calls.append(cmd)
        if cmd[0] == "ffmpeg" and write:
            from pathlib import Path
            Path(cmd[-1][len("file:"):]).write_bytes(b"out")

        class R:
            stdout = PROBE if cmd[0] == "ffprobe" else ""

        return R()

    monkeypatch.setattr(media, "run", fake)
    return calls


def test_command_is_locked_down(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    pipeline.convert_file(_fake_src(tmp_path), "wav", "mp3", tmp_path / "o", {"bitrate": "192k"})
    cmd = calls[0]
    assert cmd[:2] == ["ffmpeg", "-y"] and "-nostdin" in cmd
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert "-threads" in cmd
    assert cmd.index("-f") < cmd.index("-i")  # demuxer forced before the input
    assert cmd[cmd.index("-i") + 1].startswith("file:")
    assert cmd[cmd.index("-b:a") + 1] == "192k"


@pytest.mark.parametrize("bad", ["-f", "999k", "320", "320k; rm", 320, None, "1k"])
def test_bad_bitrate_values_rejected_without_running(tmp_path, monkeypatch, bad):
    calls = _capture(monkeypatch)
    with pytest.raises(ConversionError, match="bitrate"):
        pipeline.convert_file(_fake_src(tmp_path), "wav", "mp3", tmp_path / "o", {"bitrate": bad})
    assert calls == []


@pytest.mark.parametrize("opts", [{"fps": 0}, {"fps": 31}, {"fps": "x"}, {"fps": True}, {"fps": 5.5},
                                  {"width": 15}, {"width": 1921}, {"width": "-1"}, {"width": None}])
def test_bad_gif_options_rejected(tmp_path, monkeypatch, opts):
    calls = _capture(monkeypatch)
    with pytest.raises(ConversionError, match="fps|width"):
        pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "gif", tmp_path / "o", opts)
    assert calls == []


def test_gif_options_accept_strings_and_warn_on_long_input(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    monkeypatch.setattr(media, "_probe", lambda *a: (640, 480, 999.0))
    r = pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "gif", tmp_path / "o",
                              {"fps": "5", "width": "32"})
    assert "fps=5,scale=32:32" in calls[0][calls[0].index("-vf") + 1]
    assert any("first 60 seconds" in w for w in r.warnings)


def test_lossy_warning(tmp_path, monkeypatch):
    _capture(monkeypatch)
    r = pipeline.convert_file(_fake_src(tmp_path), "wav", "mp3", tmp_path / "o")
    assert any("lossy" in w for w in r.warnings)


def test_oversized_input_rejected_before_running(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    monkeypatch.setattr(media, "MAX_MEDIA_BYTES", 3)
    with pytest.raises(ConversionError, match="too large"):
        pipeline.convert_file(_fake_src(tmp_path), "wav", "flac", tmp_path / "o")
    assert calls == []


def test_missing_input_is_friendly_and_logged(tmp_path, caplog):
    fn = registry.direct("wav", "flac")
    with caplog.at_level("WARNING", logger=media.log.name):
        with pytest.raises(ConversionError) as ei:
            fn(tmp_path / "absent.wav", tmp_path / "o.flac", {})
    assert "could not stat" in caplog.text and str(tmp_path) not in str(ei.value)


def test_missing_output_is_friendly_and_logged(tmp_path, monkeypatch, caplog):
    _capture(monkeypatch, write=False)
    with caplog.at_level("WARNING", logger=media.log.name):
        with pytest.raises(ConversionError, match="could not be converted") as ei:
            registry.direct("wav", "flac")(_fake_src(tmp_path), tmp_path / "o.flac", {})
    assert "no output" in caplog.text and str(tmp_path) not in str(ei.value)


def test_unexpected_exception_is_wrapped_and_logged(tmp_path, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError(f"secret {tmp_path}")

    monkeypatch.setattr(media, "run", boom)
    with caplog.at_level("WARNING", logger=media.log.name):
        with pytest.raises(ConversionError) as ei:
            registry.direct("wav", "flac")(_fake_src(tmp_path), tmp_path / "o.flac", {})
    assert "secret" not in str(ei.value) and "RuntimeError" in caplog.text


def test_video_copy_failure_falls_back_to_reencode(tmp_path, monkeypatch):
    calls = []

    def fake(cmd, timeout=None):
        calls.append(cmd)
        if cmd[0] == "ffprobe":
            class R:
                stdout = PROBE
            return R()
        if "copy" in cmd:
            raise ConversionError("ffmpeg failed to convert this file.")
        from pathlib import Path
        Path(cmd[-1][len("file:"):]).write_bytes(b"out")

    monkeypatch.setattr(media, "run", fake)
    r = pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "mkv", tmp_path / "o")
    assert len(calls) == 3 and "libx264" in calls[2]
    assert any("re-encoded" in w for w in r.warnings)


def test_video_reencode_failure_propagates(tmp_path, monkeypatch):
    def fake(cmd, timeout=None):
        raise ConversionError("ffmpeg failed to convert this file.")

    monkeypatch.setattr(media, "run", fake)
    with pytest.raises(ConversionError):
        pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "mkv", tmp_path / "o")


def _probe_fake(monkeypatch, payload, tmp_path):
    calls = []

    def fake(cmd, timeout=None):
        calls.append(cmd)
        from pathlib import Path
        if cmd[0] == "ffmpeg":
            Path(cmd[-1][len("file:"):]).write_bytes(b"out")

        class R:
            stdout = payload if cmd[0] == "ffprobe" else ""

        return R()

    monkeypatch.setattr(media, "run", fake)
    return calls


@pytest.mark.parametrize("dst", ["gif", "mkv"])
@pytest.mark.parametrize("payload", [
    '{"streams":[{"width":9000,"height":10}],"format":{}}',
    '{"streams":[{"width":8000,"height":8000}],"format":{}}',
    '{"streams":[{"width":0,"height":10}],"format":{}}',
])
def test_hostile_dimensions_rejected_before_ffmpeg(tmp_path, monkeypatch, payload, dst):
    calls = _probe_fake(monkeypatch, payload, tmp_path)
    with pytest.raises(ConversionError, match="too large"):
        pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", dst, tmp_path / "o")
    assert all(c[0] == "ffprobe" for c in calls)


def test_gif_to_mp4_probes_and_command_line(tmp_path, monkeypatch):
    calls = _probe_fake(monkeypatch, PROBE, tmp_path)
    pipeline.convert_file(_fake_src(tmp_path, "in.gif"), "gif", "mp4", tmp_path / "o")
    assert calls[0][0] == "ffprobe" and calls[1][0] == "ffmpeg"
    cmd = calls[1]
    assert cmd[cmd.index("-fps_mode") + 1] == "vfr"
    assert cmd[cmd.index("-f") + 1] == "gif"
    assert cmd[cmd.index("-max_alloc") + 1] == media.MAX_ALLOC
    assert "-pix_fmt" in cmd and "yuv420p" in cmd


def test_hostile_dimensions_rejected_for_gif_to_mp4(tmp_path, monkeypatch):
    _probe_fake(monkeypatch, '{"streams":[{"width":20000,"height":20000}],"format":{}}', tmp_path)
    with pytest.raises(ConversionError, match="too large"):
        pipeline.convert_file(_fake_src(tmp_path, "in.gif"), "gif", "mp4", tmp_path / "o")


@pytest.mark.parametrize("payload", ['{"streams":[],"format":{}}', "not json", "{}"])
def test_no_video_stream_is_friendly_and_logged(tmp_path, monkeypatch, caplog, payload):
    _probe_fake(monkeypatch, payload, tmp_path)
    with caplog.at_level("WARNING", logger=media.log.name):
        with pytest.raises(ConversionError, match="no video") as ei:
            pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "gif", tmp_path / "o")
    assert "no usable video" in caplog.text and str(tmp_path) not in str(ei.value)


def test_no_audio_stream_is_friendly(tmp_path, monkeypatch):
    def fake(cmd, timeout=None):
        raise ConversionError("ffmpeg failed to convert this file.")

    monkeypatch.setattr(media, "run", fake)
    with pytest.raises(ConversionError, match="failed to convert"):
        pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "mp3", tmp_path / "o")


def test_worst_legal_gif_combination_stays_in_memory_budget():
    for fps in range(1, media.MAX_GIF_FPS + 1):
        for width in (16, 100, 480, media.MAX_GIF_WIDTH):
            seconds = media.gif_seconds(fps, width)
            assert 1 <= seconds <= media.MAX_GIF_SECONDS
            assert fps * width * width * 4 * seconds <= max(media.GIF_MEMORY_BUDGET,
                                                            fps * width * width * 4)
    worst = media.gif_seconds(media.MAX_GIF_FPS, media.MAX_GIF_WIDTH)
    assert media.MAX_GIF_FPS * media.MAX_GIF_WIDTH ** 2 * 4 * worst <= 1024 ** 3


def test_gif_never_upscales_and_cuts_by_budget(tmp_path, monkeypatch):
    calls = _probe_fake(monkeypatch, '{"streams":[{"width":100,"height":50}],"format":{"duration":"N/A"}}', tmp_path)
    r = pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "gif", tmp_path / "o", {"width": 800})
    cmd = calls[1]
    assert "scale=100:100" in cmd[cmd.index("-vf") + 1]
    assert any("length is unknown" in w for w in r.warnings)
    assert cmd[cmd.index("-t") + 1] == str(media.gif_seconds(12, 100))
    assert cmd.count("-t") == 1 and cmd.index("-t") < cmd.index("-i")  # input option


def test_threads_are_bounded_on_output_too(tmp_path, monkeypatch):
    calls = _probe_fake(monkeypatch, PROBE, tmp_path)
    pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "gif", tmp_path / "o")
    cmd = calls[1]
    assert cmd.count("-threads") == 2 and cmd.index("-threads", cmd.index("-i")) > cmd.index("-i")
    assert "-filter_threads" in cmd and "-filter_complex_threads" in cmd


def test_copy_timeout_does_not_trigger_reencode(tmp_path, monkeypatch):
    calls = []

    def fake(cmd, timeout=None):
        calls.append(cmd)
        if cmd[0] == "ffprobe":
            class R:
                stdout = PROBE
            return R()
        raise ToolTimeoutError("ffmpeg timed out after 1s")

    monkeypatch.setattr(media, "run", fake)
    with pytest.raises(ConversionError, match="timed out"):
        pipeline.convert_file(_fake_src(tmp_path, "in.mp4"), "mp4", "mkv", tmp_path / "o")
    assert sum(c[0] == "ffmpeg" for c in calls) == 1


def test_bitrate_is_normalised(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    pipeline.convert_file(_fake_src(tmp_path), "wav", "mp3", tmp_path / "o", {"bitrate": " 192K "})
    assert calls[0][calls[0].index("-b:a") + 1] == "192k"


def test_mp3_default_is_top_quality_vbr(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    pipeline.convert_file(_fake_src(tmp_path), "wav", "mp3", tmp_path / "o")
    cmd = calls[0]
    assert cmd[cmd.index("-q:a") + 1] == "0" and "-b:a" not in cmd


def test_gif_to_mp4_uses_crf_20_slow(tmp_path, monkeypatch):
    calls = _capture(monkeypatch)
    pipeline.convert_file(_fake_src(tmp_path, "in.gif"), "gif", "mp4", tmp_path / "o")
    cmd = calls[-1]
    assert cmd[cmd.index("-crf") + 1] == "20" and cmd[cmd.index("-preset") + 1] == "slow"
