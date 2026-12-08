"""Collector registry: declaration checks, unknown dependencies, cycles, order."""
from __future__ import annotations

import pytest

from worker.collectors.registry import Registry, RegistryError


async def _noop(ctx):  # pragma: no cover - never run
    return None


def _add(reg: Registry, id: str, *, depends_on=(), phase=1, **kw):
    reg.collector(id=id, title=kw.pop("title", id), source=kw.pop("source", "graph"),
                  depends_on=depends_on, phase=phase, **kw)(_noop)


def test_declaration_is_recorded():
    reg = Registry()
    reg.collector(
        id="test.things", title="Things", source="graph", depends_on=[],
        permissions=["Thing.Read.All"], default_schedule="daily", phase=1,
    )(_noop)
    spec = reg.get("test.things")
    assert spec.title == "Things" and spec.permissions == ("Thing.Read.All",)
    assert spec.default_schedule == "daily" and spec.phase == 1 and spec.func is _noop
    assert "test.things" in reg and len(reg) == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"id": "NoDots"},
        {"id": "test.x", "source": "ldap"},
        {"id": "test.x", "default_schedule": "hourly"},
        {"id": "test.x", "depends_on": ["test.x"]},
        {"id": "test.x", "title": " "},
    ],
)
def test_bad_declarations_are_refused(kwargs):
    with pytest.raises(RegistryError):
        _add(Registry(), **kwargs)


def test_duplicate_id_is_refused():
    reg = Registry()
    _add(reg, "test.a")
    with pytest.raises(RegistryError):
        _add(reg, "test.a")


def test_unknown_dependency_fails_validation():
    reg = Registry()
    _add(reg, "test.a", depends_on=["test.missing"])
    with pytest.raises(RegistryError, match="unknown collector 'test.missing'"):
        reg.validate()


def test_cycle_fails_validation():
    reg = Registry()
    _add(reg, "test.a", depends_on=["test.c"])
    _add(reg, "test.b", depends_on=["test.a"])
    _add(reg, "test.c", depends_on=["test.b"])
    _add(reg, "test.free")
    with pytest.raises(RegistryError, match="cycle: test.a, test.b, test.c"):
        reg.validate()


def test_topological_order_puts_dependencies_first_deterministically():
    reg = Registry()
    _add(reg, "entra.groups", depends_on=["entra.users"], phase=1)
    _add(reg, "teams.teams", depends_on=["entra.groups"], phase=3)
    _add(reg, "entra.users", depends_on=["tenant.organisation"], phase=1)
    _add(reg, "tenant.organisation", phase=0)
    _add(reg, "reference.products", phase=1, source="reference")
    reg.validate()
    order = [s.id for s in reg.topo_order(reg.ids())]
    assert order == [
        "tenant.organisation", "entra.users", "entra.groups",
        "reference.products", "teams.teams",
    ]
    # Dependencies outside the subset don't constrain (or join) it.
    assert [s.id for s in reg.topo_order(["teams.teams", "entra.users"])] == [
        "entra.users", "teams.teams",
    ]

