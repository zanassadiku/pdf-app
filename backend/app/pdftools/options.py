import re

from app.pdftools import pages
from app.pdftools.spec import Opt

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_INT = re.compile(r"-?[0-9]{1,9}")
_FLOAT = re.compile(r"-?[0-9]{1,9}(\.[0-9]{1,9})?")


class OptionError(ValueError):
    pass


def _number(o: Opt, v, cast, pattern):
    if isinstance(v, bool):
        raise OptionError(f"{o.label} must be a number.")
    if isinstance(v, (int, float)):
        n = cast(v)
    elif isinstance(v, str) and pattern.fullmatch(v.strip()):
        n = cast(v.strip())
    else:
        raise OptionError(f"{o.label} must be a number.")
    if (o.min is not None and n < o.min) or (o.max is not None and n > o.max):
        raise OptionError(f"{o.label} must be between {o.min:g} and {o.max:g}.")
    return n


def _coerce(o: Opt, v):
    if o.kind == "int":
        return _number(o, v, int, _INT)
    if o.kind == "float":
        return _number(o, v, float, _FLOAT)
    if o.kind == "bool":
        if isinstance(v, bool):
            return v
        if isinstance(v, str) and v.lower() in ("true", "false"):
            return v.lower() == "true"
        raise OptionError(f"{o.label} must be yes or no.")
    if not isinstance(v, str):
        raise OptionError(f"{o.label} must be text.")
    if o.kind == "select":
        if v not in o.choices:
            raise OptionError(f"{o.label} has an invalid choice.")
        return v
    limit = 128 if o.kind == "password" else o.max_len
    if len(v) > limit or _CTRL.search(v):
        raise OptionError(f"{o.label} is too long or contains invalid characters.")
    if o.kind == "pages":
        v = v.strip()
        try:
            pages.parse(v)
        except pages.PageSpecError as exc:
            raise OptionError(str(exc)) from None
    return v


def validate(options: tuple[Opt, ...], raw: object) -> dict:
    if not isinstance(raw, dict):
        raise OptionError("Options must be a JSON object.")
    known = {o.name for o in options}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise OptionError(f"Unknown option: {unknown[0]}")
    out: dict = {}
    for o in options:
        v = raw.get(o.name)
        if v is None or v == "":
            if o.required:
                raise OptionError(f"{o.label} is required.")
            out[o.name] = o.default
        else:
            out[o.name] = _coerce(o, v)
    return out
