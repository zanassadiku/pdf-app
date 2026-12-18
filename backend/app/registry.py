from collections import deque
from collections.abc import Callable, Iterable
from pathlib import Path

ConvertFn = Callable[[Path, Path, dict], list[str]]

MAX_HOPS = 2
_ROUTES: dict[tuple[str, str], ConvertFn] = {}
# (source, target) pairs that must never be offered or run, even though a chain of direct routes
# exists: the chain would always fail or produce nothing useful (e.g. GIF -> MP4 -> MP3: a GIF has no audio).
_BLOCKED: set[tuple[str, str]] = set()


def block(sources: "Iterable[str]", targets: "Iterable[str]") -> None:
    """Forbid every (source, target) pair in the cross product as an end-to-end conversion."""
    for s in sources:
        for t in targets:
            _BLOCKED.add((s, t))


def is_blocked(src: str, dst: str) -> bool:
    return (src, dst) in _BLOCKED


def route(src: str, dst: str) -> Callable[[ConvertFn], ConvertFn]:
    def decorator(fn: ConvertFn) -> ConvertFn:
        _ROUTES[(src, dst)] = fn
        return fn

    return decorator


def direct(src: str, dst: str) -> ConvertFn | None:
    return _ROUTES.get((src, dst))


def _adjacency() -> dict[str, list[str]]:
    adj: dict[str, list[str]] = {}
    for a, b in _ROUTES:
        adj.setdefault(a, []).append(b)
    return adj


def find_path(src: str, dst: str, max_hops: int = MAX_HOPS) -> list[str] | None:
    if src == dst or (src, dst) in _BLOCKED:
        return None
    adj = _adjacency()
    queue = deque([[src]])
    while queue:
        path = queue.popleft()
        if len(path) - 1 >= max_hops:
            continue
        for nxt in adj.get(path[-1], []):
            if nxt in path:
                continue
            if nxt == dst:
                return path + [nxt]
            queue.append(path + [nxt])
    return None


def targets_for(src: str, max_hops: int = MAX_HOPS) -> list[str]:
    adj = _adjacency()
    seen = {src}
    frontier = [src]
    for _ in range(max_hops):
        nxt_frontier = []
        for node in frontier:
            for nxt in adj.get(node, []):
                if nxt not in seen:
                    seen.add(nxt)
                    nxt_frontier.append(nxt)
        frontier = nxt_frontier
    return sorted(t for t in seen - {src} if (src, t) not in _BLOCKED)
