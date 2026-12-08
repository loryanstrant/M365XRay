"""Demo rows for ``groups`` and ``group_owners`` (collector ``entra.groups``).

Markers: every demo group ID is a demo GUID (``00000000-0000-0000-0002-…``) and
every owner row's ``group_id`` is one, so clearing can never touch real rows.
Owners are demo people from the shared tenant (``scripts/demo/tenant.py``), so
the same demo person owns the same group on every page.

The mix is deliberately realistic: department Teams, project groups with
guests, dynamic "All staff" groups, distribution lists and mail-enabled
security groups (no owners in Graph), a Viva Engage community, a few ownerless
groups and one group that expires soon.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, DemoPerson, demo_guid
from shared.group_models import OWNER_TYPES, Group, GroupOwner

_PROJECTS = ["Aurora", "Bluebird", "Cobalt", "Driftwood", "Ember", "Fjord", "Granite", "Harbour",
             "Indigo", "Juniper", "Kestrel", "Lantern"]
_LABELS = [
    {"label_id": "00000000-0000-0000-0000-00000000aa01", "display_name": "General"},
    {"label_id": "00000000-0000-0000-0000-00000000aa02", "display_name": "Confidential"},
    {"label_id": "00000000-0000-0000-0000-00000000aa03", "display_name": "Highly confidential"},
]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _slug(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def demo_groups(rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
    """The demo groups as dicts with an ``owners`` list of demo people (not a column)."""
    t = ctx.tenant
    people = t.people
    domain = t.domain
    heads = {p.department: p for p in people if p.job_title.startswith("Head of")}
    specs: list[dict[str, Any]] = []

    def add(name: str, gtype: str, **kw: Any) -> None:
        specs.append({"name": name, "group_type": gtype, **kw})

    for dept in t.departments:
        staff = [p for p in people if p.department == dept]
        add(f"{dept} team", "m365", team=True, visibility="Private",
            owners=[heads[dept]] + rng.sample(staff, min(1, len(staff))), members=len(staff),
            guests=rng.choice([0, 0, 1, 2]), label=_LABELS[1])
        add(f"{dept} staff (dynamic)", "security", dynamic=True,
            rule=f'(user.department -eq "{dept}")', owners=[heads[dept]], members=len(staff))
    add("All staff", "m365", team=True, dynamic=True, visibility="Public",
        rule='(user.userType -eq "Member") and (user.accountEnabled -eq true)',
        owners=[people[0]], members=len(people), label=_LABELS[0])
    for i, proj in enumerate(_PROJECTS):
        owners = rng.sample(people, rng.choice([0, 1, 1, 2, 2, 3])) if i % 5 else []
        add(f"Project {proj}", "m365", team=i % 3 != 0, visibility=rng.choice(["Private", "Public"]),
            owners=owners, members=rng.randint(4, 30), guests=rng.choice([0, 0, 1, 3, 6]),
            label=rng.choice([None, _LABELS[0], _LABELS[1], _LABELS[2]]),
            expires=(i == 4))
    add("Demo community: Photography", "m365", engage=True, visibility="Public",
        owners=rng.sample(people, 2), members=46)
    add("Demo community: Sustainability", "m365", engage=True, team=True, visibility="Public",
        owners=rng.sample(people, 1), members=63, guests=1)
    add("Board papers", "m365", visibility="HiddenMembership", owners=[people[0]], members=8,
        label=_LABELS[2])
    for name in ("Sydney office", "London office", "Social club", "Announcements"):
        add(name, "distribution", members=rng.randint(10, 80), guests=rng.choice([0, 0, 2]))
    for name in ("Finance approvers", "IT on-call"):
        add(name, "mail_security", members=rng.randint(3, 12))
    for name in ("Licence: Copilot pilot", "VPN users", "Intune pilot devices",
                 "SharePoint site admins"):
        add(name, "security", owners=rng.sample(people, rng.choice([0, 1, 2])),
            members=rng.randint(5, 90))
    return specs


def _row(n: int, spec: dict[str, Any], rng: random.Random, ctx: DemoContext) -> dict[str, Any]:
    gtype = spec["group_type"]
    gid = demo_guid("group", n)
    mail_enabled = gtype != "security"
    nick = _slug(spec["name"])
    created = ctx.now - timedelta(days=rng.randint(40, 1900))
    types = (["Unified"] if gtype == "m365" else []) + (
        ["DynamicMembership"] if spec.get("dynamic") else [])
    owners = spec.get("owners") or []
    supported = gtype in OWNER_TYPES
    expires = ctx.now + timedelta(days=12) if spec.get("expires") else None
    label = spec.get("label")
    return {
        "id": gid,
        "display_name": spec["name"],
        "description": f"Demo group: {spec['name']}.",
        "mail": f"{nick}@{ctx.tenant.domain}" if mail_enabled else None,
        "mail_nickname": nick,
        "mail_enabled": mail_enabled,
        "security_enabled": gtype in ("security", "mail_security"),
        "group_types": types,
        "group_type": gtype,
        "is_dynamic": bool(spec.get("dynamic")),
        "membership_rule": spec.get("rule"),
        "membership_rule_processing_state": "On" if spec.get("dynamic") else None,
        "visibility": spec.get("visibility") if gtype == "m365" else None,
        "resource_provisioning_options": ["Team"] if spec.get("team") else [],
        "is_team": bool(spec.get("team")),
        "is_viva_engage": bool(spec.get("engage")),
        "sensitivity_labels": [label] if label and gtype == "m365" else [],
        "classification": None,
        "is_assignable_to_role": False,
        "on_premises_sync_enabled": None,
        "created_date_time": created,
        "expiration_date_time": expires,
        "renewed_date_time": created + timedelta(days=180) if gtype == "m365" else None,
        "owners_supported": supported,
        "owner_count": len(owners) if supported else None,
        "member_count": spec.get("members", 0),
        "guest_count": spec.get("guests", 0),
        "counts_collected_at": _seen_at(ctx),
        "raw_json": {"demo": True, "id": gid, "displayName": spec["name"]},
        "updated_at": _seen_at(ctx),
        "_owners": owners if supported else [],
    }


def _all_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    # Own RNG stream, so the groups and owners generators agree on the owners.
    rng = random.Random(f"{ctx.seed}:groups")
    return [_row(i + 1, spec, rng, ctx) for i, spec in enumerate(demo_groups(rng, ctx))]


@demo_generator("groups", order=40)
class GroupsDemo(DemoGenerator):
    model = Group

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [{k: v for k, v in r.items() if k != "_owners"} for r in _all_rows(ctx)]

    def demo_rows(self) -> ColumnElement[bool]:
        return Group.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("group_owners", order=41)
class GroupOwnersDemo(DemoGenerator):
    model = GroupOwner

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        out = []
        for r in _all_rows(ctx):
            p: DemoPerson
            for p in dict.fromkeys(r["_owners"]):
                out.append({
                    "group_id": r["id"],
                    "principal_id": p.object_id,
                    "principal_type": "user",
                    "display_name": p.display_name,
                    "user_principal_name": p.upn,
                    "raw_json": {"demo": True, "id": p.object_id},
                    "updated_at": _seen_at(ctx),
                })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return GroupOwner.group_id.startswith(DEMO_GUID_PREFIX)
