"""Demo rows for ``role_definitions`` and ``role_assignments`` (collector ``entra.role_assignments``, issue #24).

Role definitions use demo GUIDs (``demo_guid("role", n)``) under real role names.
Assignments pick demo people from the shared tenant: some of them haven't signed in
for months (so "inactive admins" has something to show), some hold permanent
privileged roles, some are eligible (PIM, time-bound), plus a demo group and two
demo service principals.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows as demo_group_rows
from scripts.demo.generators.users import demo_users
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.role_activity import admin_activity, is_inactive
from shared.role_models import RoleAssignment, RoleDefinition

#: (name, privileged, description)
ROLES: list[tuple[str, bool, str]] = [
    ("Global Administrator", True, "Manage all aspects of Microsoft Entra ID and Microsoft 365."),
    ("Privileged Role Administrator", True, "Manage role assignments in Microsoft Entra ID."),
    ("Security Administrator", True, "Manage security features and read security information."),
    ("Exchange Administrator", True, "Manage Exchange Online."),
    ("SharePoint Administrator", True, "Manage SharePoint and OneDrive."),
    ("User Administrator", True, "Manage users and groups, and reset passwords."),
    ("Application Administrator", True, "Manage app registrations and enterprise applications."),
    ("Helpdesk Administrator", True, "Reset passwords for non-administrators."),
    ("Teams Administrator", False, "Manage Microsoft Teams."),
    ("License Administrator", False, "Manage product licences on users and groups."),
    ("Billing Administrator", False, "Manage billing and subscriptions."),
    ("Global Reader", False, "Read everything a Global Administrator can, but change nothing."),
    ("Reports Reader", False, "Read usage and sign-in reports."),
]
SERVICE_PRINCIPALS = ["Demo Backup Service", "Demo Automation App"]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _roles() -> dict[str, str]:
    return {name: demo_guid("role", n) for n, (name, _p, _d) in enumerate(ROLES, start=1)}


def _assignments(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:role_assignments")
    users = demo_users(random.Random(f"{ctx.seed}:users"), ctx)
    members = [u for u in users if u["user_type"] == "Member" and u["account_enabled"]]
    state = {u["id"]: admin_activity(u, now=ctx.now)[0] for u in members}
    inactive = [u for u in members if is_inactive(state[u["id"]])]
    active = [u for u in members if state[u["id"]] == "active"]
    rng.shuffle(inactive)
    rng.shuffle(active)
    groups = demo_group_rows(ctx)
    role = _roles()
    now = ctx.now
    out: list[dict[str, Any]] = []
    n = 0

    def add(role_name: str, who: dict[str, Any] | tuple[str, str, str], kind: str, *,
            days: int | None = None, member_type: str = "Direct") -> None:
        nonlocal n
        n += 1
        if isinstance(who, tuple):
            pid, ptype, pname = who
        else:
            pid, ptype, pname = who["id"], "user", who["display_name"]
        permanent = days is None
        start = now - timedelta(days=rng.randint(10, 400))
        activated = kind == "active" and not permanent
        out.append({
            "id": f"{kind}:{demo_guid('role', 1000 + n)}",
            "kind": kind, "source": "pim",
            "role_definition_id": role[role_name],
            "principal_id": pid, "principal_type": ptype, "principal_display_name": pname,
            "directory_scope_id": "/", "app_scope_id": None,
            "assignment_type": ("Activated" if activated else "Assigned") if kind == "active" else None,
            "member_type": member_type, "status": "Provisioned",
            "start_at": start, "end_at": None if permanent else now + timedelta(days=days),
            "permanent": permanent, "raw_json": {"demo": True},
            "updated_at": _seen_at(ctx),
        })

    # Global Administrator: a few permanent (one inactive), two eligible time-bound.
    add("Global Administrator", active[0], "active")
    add("Global Administrator", active[1], "active")
    if inactive:
        add("Global Administrator", inactive[0], "active")
    add("Global Administrator", active[2], "eligible", days=180)
    add("Global Administrator", active[3], "eligible", days=90)
    add("Privileged Role Administrator", active[4], "active")
    add("Privileged Role Administrator", active[0], "eligible", days=365)
    for i, who in enumerate(inactive[1:4]):
        add(["Exchange Administrator", "SharePoint Administrator", "Security Administrator"][i],
            who, "active")
    add("Security Administrator", active[5], "active")
    add("Security Administrator", active[6], "eligible", days=120)
    add("User Administrator", active[7], "active")
    add("User Administrator", active[8], "active", days=14)
    add("Helpdesk Administrator", active[9], "active")
    add("Helpdesk Administrator", active[10], "eligible")
    if groups:
        g = groups[0]
        add("Helpdesk Administrator", (g["id"], "group", g["display_name"]), "active")
        add("Teams Administrator", (groups[1]["id"], "group", groups[1]["display_name"]), "eligible",
            days=200)
    for i, name in enumerate(SERVICE_PRINCIPALS, start=1):
        add("Application Administrator" if i == 1 else "Exchange Administrator",
            (demo_guid("service_principal", i), "servicePrincipal", name), "active")
    add("Teams Administrator", active[11], "active")
    add("License Administrator", active[12], "active")
    add("Billing Administrator", active[13], "active")
    add("Global Reader", active[14], "active")
    add("Global Reader", active[15], "active")
    add("Reports Reader", active[16], "active")
    for u in inactive[4:6]:
        add("Reports Reader", u, "active")
    return out


@demo_generator("role_definitions", order=34)
class RoleDefinitionsDemo(DemoGenerator):
    model = RoleDefinition

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        ids = _roles()
        return [{
            "id": ids[name], "display_name": name, "description": desc, "template_id": ids[name],
            "is_built_in": True, "is_enabled": True, "is_privileged": priv,
            "raw_json": {"demo": True}, "updated_at": _seen_at(ctx),
        } for name, priv, desc in ROLES]

    def demo_rows(self) -> ColumnElement[bool]:
        return RoleDefinition.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("role_assignments", order=35)
class RoleAssignmentsDemo(DemoGenerator):
    model = RoleAssignment

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _assignments(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return RoleAssignment.role_definition_id.startswith(DEMO_GUID_PREFIX)
