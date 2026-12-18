from app import registry


def noop(src, dst, options):
    return []


def test_prefers_direct_route(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "c"): noop, ("a", "b"): noop, ("b", "c"): noop})
    assert registry.find_path("a", "c") == ["a", "c"]


def test_chains_through_intermediate(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop})
    assert registry.find_path("a", "c") == ["a", "b", "c"]


def test_limits_hops(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop, ("c", "d"): noop})
    assert registry.find_path("a", "d") is None
    assert registry.find_path("a", "d", max_hops=3) == ["a", "b", "c", "d"]


def test_targets_for_includes_chained_and_excludes_self(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop, ("b", "a"): noop})
    assert registry.targets_for("a") == ["b", "c"]


def test_route_decorator_registers(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {})

    @registry.route("x", "y")
    def fn(src, dst, options):
        return []

    assert registry.direct("x", "y") is fn
    assert registry.direct("y", "x") is None
