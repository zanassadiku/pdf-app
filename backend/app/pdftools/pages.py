import re

from app.errors import ConversionError

MAX_PARTS = 2000
_PART = re.compile(r"^(?:([0-9]+)|([0-9]+)-([0-9]*)|-([0-9]+))$")
_HELP = "Use page numbers like 1-3,5,8-."


class PageSpecError(ValueError):
    pass


def parse(text: str) -> list[tuple[int, int | None]]:
    parts = [re.sub(r"\s+", "", p) for p in str(text).split(",")]
    if len(parts) > MAX_PARTS:
        raise PageSpecError("Too many page ranges.")
    out: list[tuple[int, int | None]] = []
    for p in parts:
        m = _PART.fullmatch(p)
        if not p or not m:
            raise PageSpecError(_HELP)
        if m.group(1):
            a = int(m.group(1))
            out.append((a, a))
        elif m.group(2):
            a = int(m.group(2))
            b = int(m.group(3)) if m.group(3) else None
            if b is not None and b < a:
                raise PageSpecError(_HELP)
            out.append((a, b))
        else:
            out.append((1, int(m.group(4))))
        if out[-1][0] < 1 or (out[-1][1] is not None and out[-1][1] < 1):
            raise PageSpecError("Page numbers start at 1.")
    return out


def _expand(a: int, b: int | None, total: int) -> list[int]:
    b = total if b is None else b
    if max(a, b) > total:
        raise ConversionError(f"Page {max(a, b)} doesn't exist: this PDF has {total} page{'' if total == 1 else 's'}.")
    return list(range(a - 1, b))


def resolve(text: str, total: int, dedupe: bool = True) -> list[int]:
    out: list[int] = []
    for a, b in parse(text):
        out.extend(_expand(a, b, total))
    if dedupe:
        seen: set[int] = set()
        out = [i for i in out if not (i in seen or seen.add(i))]
    return out


def resolve_groups(text: str, total: int) -> list[list[int]]:
    return [_expand(a, b, total) for a, b in parse(text)]
