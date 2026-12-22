import json
import logging
from pathlib import Path

from app.errors import ConversionError
from app.registry import ConvertFn, route
from app.tools import ToolTimeoutError, run

log = logging.getLogger(__name__)

MAX_MEDIA_BYTES = 500 * 1024 * 1024
MAX_GIF_SECONDS = 60
MAX_GIF_FPS = 15
MAX_GIF_WIDTH = 800
GIF_MEMORY_BUDGET = 512 * 1024 * 1024  # the palette split filter buffers every frame (4 bytes/pixel)
MAX_SIDE = 8192
MAX_PIXELS = 33_000_000
MAX_ALLOC = str(1024 * 1024 * 1024)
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
                   "at very high quality (CRF 20).")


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


def _ffmpeg(src: Path, src_fmt: str, dst: Path, *args: str, input_args: tuple[str, ...] = ()) -> None:
    """`args` are the output options, `input_args` apply to the input (e.g. -t stops reading early); the input is pinned to a local file of a known format."""
    run([
        "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-threads", FFMPEG_THREADS, "-max_alloc", MAX_ALLOC,
        "-protocol_whitelist", "file",
        *input_args, "-f", _DEMUXER[src_fmt], "-i", f"file:{src.resolve()}",
        *args,
        "-threads", FFMPEG_THREADS, "-filter_threads", FFMPEG_THREADS,
        "-filter_complex_threads", FFMPEG_THREADS,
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
        if "bitrate" not in options:  # LAME's top VBR setting (V0): sounds the same as 320k CBR, smaller
            return ["-c:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3"]
        bitrate = options["bitrate"]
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
        return []  # the lossy-format warning comes from fidelity.static_warnings

    return convert


for _s in _AUDIO + _VIDEO:
    for _d in _AUDIO:
        if _s != _d:
            route(_s, _d)(_to_audio(_s, _d))


def _faststart(dst_fmt: str) -> list[str]:
    """MP4/MOV: put the index first so the file starts playing before it has fully downloaded."""
    return ["-movflags", "+faststart"] if dst_fmt in ("mp4", "mov") else []


def _video_to_video(src_fmt: str, dst_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _probe(src, src_fmt)
        base = ["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
        try:
            _ffmpeg(src, src_fmt, dst, *base, "-c", "copy")  # no quality loss when streams fit the container
            return []
        except ToolTimeoutError:
            raise  # a retry would double the wall time
        except ConversionError:
            dst.unlink(missing_ok=True)
        _ffmpeg(src, src_fmt, dst, *base, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-c:v", "libx264", "-crf", "20", "-preset", "slow", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", *_faststart(dst_fmt))
        return [_RECODE_WARNING]

    return convert


for _s in _VIDEO:
    for _d in _VIDEO:
        if _s != _d:
            route(_s, _d)(_video_to_video(_s, _d))


def _probe(src: Path, src_fmt: str) -> tuple[int, int, float | None]:
    """Width, height and (if known) duration of the first video stream; rejects hostile dimensions."""
    out = run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", _DEMUXER[src_fmt],
        "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
        "-of", "json", f"file:{src.resolve()}",
    ]).stdout
    try:
        info = json.loads(out)
        stream = info["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
    except (KeyError, IndexError, ValueError, TypeError):
        log.warning("ffprobe found no usable video stream")
        raise ConversionError("This file has no video to convert.") from None
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        log.warning("video dimensions rejected: %sx%s", width, height)
        raise ConversionError("This video has dimensions that are too large to convert.")
    try:
        length = float(info["format"]["duration"])
        if length != length or length < 0:
            length = None
    except (KeyError, ValueError, TypeError):
        length = None
    return width, height, length


def gif_seconds(fps: int, width: int) -> int:
    """Clip length that keeps the buffered frames (width x width box, 4 bytes/pixel) inside the budget."""
    return max(1, min(MAX_GIF_SECONDS, GIF_MEMORY_BUDGET // (fps * width * width * 4)))


def _video_to_gif(src_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        fps = _int_option(options, "fps", 12, 1, MAX_GIF_FPS)
        width = _int_option(options, "width", 480, 16, MAX_GIF_WIDTH)
        src_w, _src_h, length = _probe(src, src_fmt)
        width = min(width, src_w)  # never upscale
        seconds = gif_seconds(fps, width)
        graph = (
            f"fps={fps},scale={width}:{width}:force_original_aspect_ratio=decrease:flags=lanczos,"
            "scale=trunc(iw/2)*2:trunc(ih/2)*2,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
        )
        _ffmpeg(src, src_fmt, dst, "-map", "0:v:0", "-vf", graph, "-an", "-loop", "0",
                input_args=("-t", str(seconds)))  # input option: stop reading at the limit
        warnings: list[str] = []  # the 256-colour / no-sound note comes from fidelity.static_warnings
        if length is None:
            warnings.append(f"The video length is unknown, so only the first {seconds} seconds were kept if it is longer.")
        elif length > seconds:
            warnings.append(f"Only the first {seconds} seconds were converted to GIF.")
        return warnings

    return convert


for _s in _VIDEO:
    route(_s, "gif")(_video_to_gif(_s))


@route("gif", "mp4")
@_guard
# NOTE: "-fps_mode" below requires ffmpeg >= 5.1 (Debian bookworm ships 5.1+).
def gif_to_mp4(src: Path, dst: Path, options: dict) -> list[str]:
    _probe(src, "gif")
    _ffmpeg(src, "gif", dst, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
            "-crf", "20", "-preset", "slow", "-pix_fmt", "yuv420p", "-fps_mode", "vfr", "-movflags", "+faststart")
    return []
