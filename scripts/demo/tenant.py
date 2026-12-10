"""The shared fictional tenant every demo generator draws on.

One deterministic "Contoso demo" organisation: a tenant ID, a domain, people
``user-001`` … with a realistic manager tree, and departments. Generators for
later collectors (users, groups, sites …) read their objects from here, so the
same demo person owns the same demo group on every page.

Everything here is obviously fictional on sight:

* text IDs start with ``demo-`` (:func:`demo_id`);
* GUIDs start with eight zero groups (``00000000-0000-0000-…``), see
  :func:`demo_guid`, so a column typed as UUID can still hold a demo value;
* people are "Demo User 001" at ``user-001@contoso-demo.example`` — the
  ``.example`` top-level domain is reserved and can never be a real tenant.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

DEMO_PREFIX = "demo-"
#: Every demo GUID starts with this; use it as the marker for GUID-keyed tables.
DEMO_GUID_PREFIX = "00000000-0000-0000-"
#: Valid GUID, obviously fake: all zeros ending in "de" (demo).
DEMO_TENANT_ID = "00000000-0000-0000-0000-0000000000de"
DEMO_TENANT_NAME = "Contoso (demo)"
DEMO_DOMAIN = "contoso-demo.example"
#: Default seed, so ``seed_demo`` produces the same data every time.
DEFAULT_SEED = 8

# Four hex digits per object kind, used in the fourth GUID group.
_GUID_KINDS = {
    "tenant": "0000",
    "user": "0001",
    "group": "0002",
    "site": "0003",
    "device": "0004",
    "app": "0005",
    "service_principal": "0006",
    "team": "0007",
    "sku": "0008",
    "role": "0024",  # issue #24: admin role definitions
    "pbi_workspace": "0b01",  # issues #51, #52: Power BI
    "pbi_item": "0b02",
    "pbi_datasource": "0b03",
}

DEPARTMENTS = [
    "Finance",
    "Human Resources",
    "Information Technology",
    "Marketing",
    "Operations",
    "Research and Development",
    "Sales",
]

CITIES = ["Sydney", "Melbourne", "Auckland", "London", "Seattle"]


def demo_id(kind: str, n: int, width: int = 3) -> str:
    """A text ID that reads as demo data: ``demo_id("group", 7) == "demo-group-007"``."""
    return f"{DEMO_PREFIX}{kind}-{n:0{width}d}"


def demo_guid(kind: str, n: int) -> str:
    """A valid GUID that reads as demo data.

    ``demo_guid("user", 1) == "00000000-0000-0000-0001-000000000001"``. Unknown
    kinds raise, so two collectors can't silently share a range.
    """
    try:
        code = _GUID_KINDS[kind]
    except KeyError as exc:
        raise ValueError(f"No demo GUID range for {kind!r}; add one to _GUID_KINDS.") from exc
    if not 0 <= n < 10**12:
        raise ValueError("Demo GUID number out of range.")
    return f"{DEMO_GUID_PREFIX}{code}-{n:012d}"


def is_demo_guid(value: str | None) -> bool:
    return bool(value) and str(value).startswith(DEMO_GUID_PREFIX)


def is_demo_id(value: str | None) -> bool:
    return bool(value) and (str(value).startswith(DEMO_PREFIX) or is_demo_guid(value))


@dataclass(frozen=True)
class DemoPerson:
    number: int
    object_id: str  # demo GUID — the Entra object ID stand-in
    key: str  # "user-001"
    display_name: str  # "Demo User 001"
    given_name: str
    surname: str
    upn: str
    mail: str
    department: str
    job_title: str
    city: str
    manager_key: str | None  # key of their manager, None for the chief executive


@dataclass
class DemoTenant:
    tenant_id: str
    name: str
    domain: str
    departments: list[str]
    people: list[DemoPerson] = field(default_factory=list)

    def person(self, key: str) -> DemoPerson:
        return self._by_key[key]

    def reports_of(self, key: str) -> list[DemoPerson]:
        return [p for p in self.people if p.manager_key == key]

    def __post_init__(self) -> None:
        self._by_key = {p.key: p for p in self.people}


def _person(n: int, department: str, title: str, city: str, manager: str | None) -> DemoPerson:
    key = f"user-{n:03d}"
    return DemoPerson(
        number=n,
        object_id=demo_guid("user", n),
        key=key,
        display_name=f"Demo User {n:03d}",
        given_name="Demo",
        surname=f"User {n:03d}",
        upn=f"{key}@{DEMO_DOMAIN}",
        mail=f"{key}@{DEMO_DOMAIN}",
        department=department,
        job_title=title,
        city=city,
        manager_key=manager,
    )


def build_tenant(seed: int = DEFAULT_SEED, people: int = 120) -> DemoTenant:
    """Build the demo organisation. Same seed and size, same tenant.

    Shape: one chief executive; a head per department reporting to them; team
    leads (one per roughly eight staff) reporting to their head; everyone else
    reporting to a team lead in their department.
    """
    if people < 1 + len(DEPARTMENTS):
        raise ValueError("The demo tenant needs at least one person per department plus a chief executive.")
    rng = random.Random(f"{seed}:tenant")
    out: list[DemoPerson] = [_person(1, "Executive", "Chief Executive Officer", CITIES[0], None)]
    n = 2
    heads: dict[str, str] = {}
    for dept in DEPARTMENTS:
        p = _person(n, dept, f"Head of {dept}", rng.choice(CITIES), out[0].key)
        out.append(p)
        heads[dept] = p.key
        n += 1

    remaining = people - len(out)
    # Spread the rest across departments, then carve each department into teams.
    by_dept: dict[str, int] = {d: 0 for d in DEPARTMENTS}
    for i in range(remaining):
        dept = DEPARTMENTS[i] if i < len(DEPARTMENTS) else rng.choice(DEPARTMENTS)
        by_dept[dept] += 1
    for dept in DEPARTMENTS:
        count = by_dept[dept]
        leads_needed = max(1, round(count / 9)) if count >= 4 else 0
        leads: list[str] = []
        for _ in range(min(leads_needed, count)):
            p = _person(n, dept, f"{dept} Team Lead", rng.choice(CITIES), heads[dept])
            out.append(p)
            leads.append(p.key)
            n += 1
        for _ in range(count - len(leads)):
            manager = rng.choice(leads) if leads else heads[dept]
            p = _person(n, dept, f"{dept} Specialist", rng.choice(CITIES), manager)
            out.append(p)
            n += 1

    return DemoTenant(
        tenant_id=DEMO_TENANT_ID,
        name=DEMO_TENANT_NAME,
        domain=DEMO_DOMAIN,
        departments=list(DEPARTMENTS),
        people=out,
    )
