import logging
from pathlib import Path

from app.errors import ConversionError
from app.registry import ConvertFn, route
from app.tools import run

log = logging.getLogger(__name__)

MAX_MEDIA_BYTES = 500 * 1024 * 1024
MAX_GIF_SECONDS = 120  # the palette filters buffer the whole clip in memory
FFMPEG_THREADS = "2"

_TOO_BIG = "This file is too large to convert."
_FAILED = "The media file could not be converted."

_AUDIO = ["mp3", "wav", "flac"]
_VIDEO = ["mp4", "mkv", "mov"]
_BITRATES = {"64k", "96k", "128k", "160k", "192k", "224k", "256k", "320k"}

# The input format is forced so a hostile file can never be sniffed as a playlist or
# script (m3u8, concat, SDP ...) that points ffmpeg at other files or at the network.
_DEMUXER = {"mp3": "mp3", "wav": "wav", "flac": "flac", "mp4": "mov", "mov": "mov", "mkv": "matroska", "gif": "gif"}

_RECODE_WARNING = ("The streams could not be copied as they are, so the video was re-encoded "
                   "at very high quality (CRF 18).")


def _guard(fn: ConvertFn) -> ConvertFn:
    def wrapper(src: Path, dst: Path, options: dict) -> list[str]:
        try:
            size = src.stat().st_size
        except OSError as exc:
            log.warning("could not stat input: %s", exc)
            raise ConversionError(_FAILED) from exc
        if size > MAX_MEDIA_BYTES:
            raise ConversionError(_TOO_BIG)
        try:
            warnings = fn(src, dst, options)
            if not dst.exists() or dst.stat().st_size == 0:
                log.warning("ffmpeg produced no output file")
                raise ConversionError(_FAILED)
            return warnings
        except ConversionError:
            raise
        except Exception as exc:  # noqa: BLE001 - never leak raw exceptions or paths
            log.warning("media conversion failed: %s: %s", type(exc).__name__, exc)
            raise ConversionError(_FAILED) from exc

    wrapper.__name__ = getattr(fn, "__name__", "convert")
    return wrapper


def _ffmpeg(src: Path, src_fmt: str, dst: Path, *args: str) -> None:
    """`args` are the output options; the input is pinned to a local file of a known format."""
    run([
        "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-threads", FFMPEG_THREADS,
        "-protocol_whitelist", "file,pipe",
        "-f", _DEMUXER[src_fmt], "-i", f"file:{src.resolve()}",
        *args,
        "-f", _MUXER[dst.suffix.lstrip(".")], f"file:{dst.resolve()}",
    ])


_MUXER = {"mp3": "mp3", "wav": "wav", "flac": "flac", "mp4": "mp4", "mov": "mov", "mkv": "matroska", "gif": "gif"}


def _int_option(options: dict, name: str, default: int, low: int, high: int) -> int:
    value = options.get(name, default)
    if isinstance(value, bool):
        raise ConversionError(f"{name} must be a whole number")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if not isinstance(value, int):
        raise ConversionError(f"{name} must be a whole number")
    if not low <= value <= high:
        raise ConversionError(f"{name} must be between {low} and {high}")
    return value


def _audio_codec_args(dst_fmt: str, options: dict) -> list[str]:
    if dst_fmt == "mp3":
        bitrate = options.get("bitrate", "320k")
        if not isinstance(bitrate, str) or bitrate.strip().lower() not in _BITRATES:
            raise ConversionError("bitrate must be one of " + ", ".join(sorted(_BITRATES, key=lambda b: int(b[:-1]))))
        return ["-c:a", "libmp3lame", "-b:a", bitrate.strip().lower(), "-id3v2_version", "3"]
    if dst_fmt == "wav":
        return ["-c:a", "pcm_s24le"]
    return ["-c:a", "flac"]


def _to_audio(src_fmt: str, dst_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        codec = _audio_codec_args(dst_fmt, options)
        _ffmpeg(src, src_fmt, dst, "-vn", "-map", "0:a:0", "-map_metadata", "0", *codec)
        return ["MP3 is a lossy format, so some audio detail was discarded."] if dst_fmt == "mp3" else []

    return convert


for _s in _AUDIO + _VIDEO:
    for _d in _AUDIO:
        if _s != _d:
            route(_s, _d)(_to_audio(_s, _d))


def _video_to_video(src_fmt: str, dst_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        base = ["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
        try:
            _ffmpeg(src, src_fmt, dst, *base, "-c", "copy")  # no quality loss when streams fit the container
            return []
        except ConversionError:
            dst.unlink(missing_ok=True)
        _ffmpeg(src, src_fmt, dst, *base, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "256k")
        return [_RECODE_WARNING]

    return convert


for _s in _VIDEO:
    for _d in _VIDEO:
        if _s != _d:
            route(_s, _d)(_video_to_video(_s, _d))


def _duration(src: Path, src_fmt: str) -> float | None:
    try:
        out = run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-f", _DEMUXER[src_fmt],
            "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
            f"file:{src.resolve()}",
        ]).stdout
        return float(out.strip())
    except (ConversionError, ValueError, AttributeError):
        return None


def _video_to_gif(src_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        fps = _int_option(options, "fps", 12, 1, 30)
        width = _int_option(options, "width", 480, 16, 1920)
        graph = (
            f"fps={fps},scale={width}:-2:flags=lanczos,split[s0][s1];"
            "[s0]palettegen[p];[s1][p]paletteuse"
        )
        _ffmpeg(src, src_fmt, dst, "-t", str(MAX_GIF_SECONDS), "-map", "0:v:0", "-vf", graph, "-an",
                "-loop", "0")
        warnings = ["GIF is limited to 256 colours and has no sound."]
        length = _duration(src, src_fmt)
        if length is not None and length > MAX_GIF_SECONDS:
            warnings.append(f"Only the first {MAX_GIF_SECONDS} seconds were converted to GIF.")
        return warnings

    return convert


for _s in _VIDEO:
    route(_s, "gif")(_video_to_gif(_s))


@route("gif", "mp4")
@_guard
def gif_to_mp4(src: Path, dst: Path, options: dict) -> list[str]:
    _ffmpeg(src, "gif", dst, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
            "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart")
    return []
