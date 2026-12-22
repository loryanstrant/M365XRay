"""The collector registry: ``@collector(...)`` and the dependency graph.

A collector collects one kind of object (or one relationship) from one source
(``docs/plan/architecture.md`` → Collector framework)::

    @collector(
        id="entra.groups",
        title="Groups",
        source="graph",
        depends_on=["tenant.organisation"],
        permissions=["Group.Read.All"],
        default_schedule="weekly",
        phase=1,
    )
    async def collect_groups(ctx: CollectorContext) -> CollectorResult: ...

Registration checks each declaration on its own (id shape, source, schedule,
duplicates). Checks that need every collector — unknown dependencies and
cycles — run in :meth:`Registry.validate`, which the runner calls before every
collection, because collectors register in import order.
"""
from __future__ import annotations

import heapq
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from worker.collectors.base import CollectorContext, CollectorResult

#: Where data comes from. ``reference`` is public reference data (no sign-in).
SOURCES = frozenset({"graph", "powerbi", "powerplatform", "reference"})
#: Sources with their own setup (always collected): skipped with a reason when not set up.
OPTIONAL_SOURCES = frozenset({"powerbi", "powerplatform"})
#: Schedules a collector may default to. The scheduler (#6) interprets them.
SCHEDULES = frozenset({"daily", "weekly", "fortnightly", "monthly", "off"})
_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")

CollectorFunc = Callable[["CollectorContext"], Awaitable["CollectorResult | None"]]


class RegistryError(ValueError):
    """A collector declaration (or the set of them) is invalid."""


@dataclass(frozen=True)
class CollectorSpec:
    id: str
    title: str
    source: str
    func: CollectorFunc
    depends_on: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    default_schedule: str = "weekly"
    phase: int = 0
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    #: Longest this collector may run before the runner stops it (partial, checkpoint
    #: kept). ``None`` uses the runner's default; ``0`` or less means no limit.
    time_limit_seconds: float | None = None
    #: The longest a collector may go between successful runs, whatever its schedule
    #: (``None`` = no limit). Delta collectors set it below the delta token's
    #: lifetime so a schedule can't let the token expire (the scheduler clamps).
    max_interval_days: int | None = None

    @property
    def optional(self) -> bool:
        return self.source in OPTIONAL_SOURCES


class Registry:
    def __init__(self) -> None:
        self._specs: dict[str, CollectorSpec] = {}

    # -- registration -----------------------------------------------------
    def add(self, spec: CollectorSpec) -> CollectorSpec:
        if not _ID_RE.match(spec.id):
            raise RegistryError(
                f"collector id {spec.id!r} must be dotted lower-case, e.g. 'entra.groups'"
            )
        if spec.id in self._specs:
            raise RegistryError(f"collector {spec.id!r} is registered twice")
        if spec.source not in SOURCES:
            raise RegistryError(
                f"collector {spec.id!r}: unknown source {spec.source!r} "
                f"(expected one of {sorted(SOURCES)})"
            )
        if spec.default_schedule not in SCHEDULES:
            raise RegistryError(
                f"collector {spec.id!r}: unknown schedule {spec.default_schedule!r} "
                f"(expected one of {sorted(SCHEDULES)})"
            )
        if spec.max_interval_days is not None and (
            not isinstance(spec.max_interval_days, int) or spec.max_interval_days < 1
        ):
            raise RegistryError(
                f"collector {spec.id!r}: max_interval_days must be a whole number of days, 1 or more"
            )
        if spec.id in spec.depends_on:
            raise RegistryError(f"collector {spec.id!r} depends on itself")
        if not spec.title.strip():
            raise RegistryError(f"collector {spec.id!r} needs a title")
        self._specs[spec.id] = spec
        return spec

    def collector(
        self,
        *,
        id: str,
        title: str,
        source: str,
        depends_on: Iterable[str] = (),
        permissions: Iterable[str] = (),
        default_schedule: str = "weekly",
        phase: int = 0,
        description: str = "",
        time_limit_seconds: float | None = None,
        max_interval_days: int | None = None,
    ) -> Callable[[CollectorFunc], CollectorFunc]:
        def decorate(func: CollectorFunc) -> CollectorFunc:
            self.add(
                CollectorSpec(
                    id=id,
                    title=title,
                    source=source,
                    func=func,
                    depends_on=tuple(depends_on),
                    permissions=tuple(permissions),
                    default_schedule=default_schedule,
                    phase=int(phase),
                    description=description or (func.__doc__ or "").strip(),
                    time_limit_seconds=time_limit_seconds,
                    max_interval_days=max_interval_days,
                )
            )
            return func

        return decorate

    # -- lookup -----------------------------------------------------------
    def get(self, collector_id: str) -> CollectorSpec:
        try:
            return self._specs[collector_id]
        except KeyError:
            raise KeyError(f"no collector called {collector_id!r}") from None

    def __contains__(self, collector_id: object) -> bool:
        return collector_id in self._specs

    def __len__(self) -> int:
        return len(self._specs)

    def all(self) -> list[CollectorSpec]:
        return sorted(self._specs.values(), key=lambda s: (s.phase, s.id))

    def ids(self) -> list[str]:
        return [s.id for s in self.all()]

    def clear(self) -> None:
        self._specs.clear()

    # -- graph ------------------------------------------------------------
    def validate(self) -> None:
        """Every dependency exists and there are no cycles."""
        for spec in self._specs.values():
            for dep in spec.depends_on:
                if dep not in self._specs:
                    raise RegistryError(
                        f"collector {spec.id!r} depends on unknown collector {dep!r}"
                    )
        self.topo_order(self._specs)  # raises on a cycle

    def topo_order(self, ids: Iterable[str]) -> list[CollectorSpec]:
        """The given collectors in dependency order (dependencies first).

        Dependencies outside ``ids`` don't need to run, so they don't constrain
        the order. Ties break on (phase, id) so the order is deterministic.
        """
        chosen = {i: self.get(i) for i in ids}
        indegree = {i: 0 for i in chosen}
        dependants: dict[str, list[str]] = {i: [] for i in chosen}
        for spec in chosen.values():
            for dep in spec.depends_on:
                if dep in chosen:
                    indegree[spec.id] += 1
                    dependants[dep].append(spec.id)
        heap = [(chosen[i].phase, i) for i, d in indegree.items() if d == 0]
        heapq.heapify(heap)
        order: list[CollectorSpec] = []
        while heap:
            _, current = heapq.heappop(heap)
            order.append(chosen[current])
            for nxt in dependants[current]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    heapq.heappush(heap, (chosen[nxt].phase, nxt))
        if len(order) != len(chosen):
            stuck = sorted(i for i, d in indegree.items() if d > 0)
            raise RegistryError(f"collector dependencies form a cycle: {', '.join(stuck)}")
        return order


#: The application's registry. Tests build their own ``Registry()``.
REGISTRY = Registry()


def collector(**kwargs: Any) -> Callable[[CollectorFunc], CollectorFunc]:
    """Register a collector in the application registry (see module docstring)."""
    return REGISTRY.collector(**kwargs)
