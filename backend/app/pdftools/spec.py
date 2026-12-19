from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

GROUPS = (
    ("organize", "Organize"),
    ("optimize", "Optimize"),
    ("edit", "Edit & secure"),
    ("convert", "More conversions"),
)
IMAGE_FORMATS = frozenset({"png", "jpg", "webp", "tiff", "heic", "gif"})

ProgressFn = Callable[[int], None]


@dataclass(frozen=True)
class Opt:
    name: str
    label: str
    kind: str  # int float bool text select password pages
    default: object = None
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()
    required: bool = False
    help: str = ""
    max_len: int = 200

    def public(self) -> dict:
        return {
            "name": self.name, "label": self.label, "kind": self.kind, "default": self.default,
            "min": self.min, "max": self.max, "choices": list(self.choices),
            "required": self.required, "help": self.help, "max_len": self.max_len,
        }


@dataclass
class ToolResult:
    path: Path
    warnings: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


RunFn = Callable[[list[Path], Path, dict, ProgressFn], ToolResult]


@dataclass(frozen=True)
class ToolSpec:
    id: str
    group: str
    title: str
    blurb: str
    accepts: tuple[str, ...]
    min_files: int
    max_files: int
    output: str
    run: RunFn
    options: tuple[Opt, ...] = ()
    ordered: bool = False
    hidden: bool = False
    note: str = ""
    suffix: str = ""  # appended to the download file name stem, e.g. "_compressed"
    stem: str = ""  # fixed download stem (e.g. "merged"); empty = first upload's name

    def public(self) -> dict:
        return {
            "id": self.id, "group": self.group, "title": self.title, "blurb": self.blurb,
            "accepts": list(self.accepts), "min_files": self.min_files, "max_files": self.max_files,
            "ordered": self.ordered, "note": self.note, "options": [o.public() for o in self.options],
        }


TOOLS: dict[str, ToolSpec] = {}


def register(tool: ToolSpec) -> ToolSpec:
    if tool.id in TOOLS:
        raise ValueError(f"duplicate tool id {tool.id}")
    TOOLS[tool.id] = tool
    return tool


def get(tool_id: str) -> ToolSpec | None:
    return TOOLS.get(tool_id)


def accepts_format(accepts: tuple[str, ...], fmt: str) -> bool:
    for a in accepts:
        if (a == "pdf" and fmt == "pdf") or (a == "html" and fmt == "html") or (a == "image" and fmt in IMAGE_FORMATS):
            return True
    return False
