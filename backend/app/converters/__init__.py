# Each converter module registers its routes on import.
from app.converters import data, documents, images, media  # noqa: F401

from app import registry  # noqa: E402

_STILL_IMAGES = ["png", "jpg", "webp", "tiff", "heic", "svg"]
_AUDIO = ["mp3", "wav", "flac"]
_VIDEO = ["mp4", "mkv", "mov"]

# Chains of real routes that can never give a useful result:
registry.block(["gif"], _AUDIO)                              # GIF -> MP4 -> audio: a GIF has no sound
registry.block(_STILL_IMAGES + ["gif"], ["txt"])             # image -> PDF -> text: pdftotext finds no text
registry.block(_VIDEO, _STILL_IMAGES)  # video -> GIF -> still image
