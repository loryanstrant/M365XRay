"""Demo rows for ``pp_environments``, ``pp_apps`` and ``pp_flows`` (issue #50).

Environment, app and flow IDs are ``demo-...`` text IDs, which is the marker, so
clearing can never touch real rows. Owners are demo people (their demo object
IDs), with a handful left unresolved the way a real tenant has owners who are
service principals or have left, so the unresolved count has something to show.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_PREFIX, demo_id
from shared.powerplatform_models import (
    PpApp, PpConnection, PpCustomConnector, PpDlpPolicy, PpEnvironment, PpFlow, PpResourceConnector,
)

_ENVIRONMENTS = [
    ("Contoso (default)", "Default", True),
    ("Production", "Production", False),
    ("UAT", "Sandbox", False),
    ("Development", "Sandbox", False),
    ("HR solutions", "Production", False),
    ("Finance solutions", "Production", False),
    ("Personal productivity", "Developer", False),
    ("Hackathon", "Trial", False),
]
_APP_NAMES = ["Leave request", "Asset check-out", "Site inspection", "Expense capture", "Visitor sign-in",
              "Training tracker", "Incident report", "Room booking", "Onboarding checklist", "Stock count"]
_FLOW_NAMES = ["Approve leave", "Notify on new file", "Weekly digest", "Sync contacts", "Collect feedback",
               "Archive old requests", "Create task from email", "Escalate overdue items", "Daily export"]
_CONNECTORS = [("shared_sharepointonline", "SharePoint", "standard"), ("shared_office365", "Office 365 Outlook", "standard"),
               ("shared_teams", "Microsoft Teams", "standard"), ("shared_approvals", "Approvals", "standard"),
               ("shared_sql", "SQL Server", "premium"), ("shared_commondataserviceforapps", "Microsoft Dataverse", "premium")]
_FLOW_STATES = ["started", "started", "started", "stopped", "suspended"]
_TRIGGERS = ["Request", "Recurrence", "OpenApiConnection", "OpenApiConnectionWebhook"]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=7, second=0, microsecond=0) - timedelta(days=3)


def _env_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:pp_environments")
    seen = _seen_at(ctx)
    rows = []
    for n, (name, kind, default) in enumerate(_ENVIRONMENTS, start=1):
        has_dv = kind != "Developer" or rng.random() < 0.5
        rows.append({
            "id": demo_id("ppenv", n), "display_name": name, "type": kind, "is_default": default,
            "state": "Ready", "azure_region": "australiaeast", "geo": "au",
            "created_date_time": ctx.now - timedelta(days=rng.randint(60, 900)),
            "created_by_id": ctx.tenant.people[0].object_id, "created_by_type": "User",
            "dataverse_id": demo_id("ppdv", n) if has_dv else None,
            "dataverse_url": f"https://demo-{n:03d}.crm6.dynamics.example/" if has_dv else None,
            "security_group_id": None, "environment_group_id": None,
            "protection_level": "Basic", "capacity": [{"capacityType": "Database", "actualConsumption": round(rng.uniform(0.1, 40), 1), "capacityUnit": "MB"}], "raw_json": {"demo": True}, "updated_at": seen,
        })
    return rows


def _connectors(rng: random.Random) -> list[dict[str, Any]]:
    picks = rng.sample(_CONNECTORS, rng.randint(1, 3))
    return [{"id": i, "name": n, "tier": t} for i, n, t in sorted(picks, key=lambda c: c[1])]


def _owner(rng: random.Random, ctx: DemoContext) -> tuple[str, str | None, str | None, str | None]:
    """(raw owner id, upn, name, resolved object id); about 1 in 12 unresolved."""
    person = rng.choice(ctx.tenant.people)
    if rng.random() < 0.08:
        gone = demo_id("ppowner", rng.randint(1, 5))
        return gone, None, "Former maker", None
    return person.object_id, person.upn, person.display_name, person.object_id


def _apps(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:pp_apps")
    seen = _seen_at(ctx)
    rows = []
    n = 0
    for env in _env_rows(ctx):
        for _ in range(rng.randint(2, 9) if env["type"] != "Trial" else 1):
            n += 1
            owner_id, upn, name, resolved = _owner(rng, ctx)
            created = ctx.now - timedelta(days=rng.randint(10, 700))
            connectors = _connectors(rng)
            rows.append({
                "id": demo_id("ppapp", n), "environment_id": env["id"],
                "display_name": f"{_APP_NAMES[n % len(_APP_NAMES)]} {n}", "app_type": "canvas",
                "owner_id": owner_id, "owner_upn": upn, "owner_name": name, "owner_object_id": resolved,
                "created_by_id": owner_id, "created_date_time": created,
                "last_modified_by_id": owner_id,
                "last_modified_date_time": min(ctx.now, created + timedelta(days=rng.randint(0, 600))),
                "shared_users_count": rng.choice([0, 0, 1, 3, 12, 40]), "shared_groups_count": rng.choice([0, 0, 1, 2]),
                "connectors": connectors, "connector_count": len(connectors),
                "has_premium_connector": any(c["tier"] == "premium" for c in connectors),
                "raw_json": {"demo": True}, "updated_at": seen,
            })
    return rows


def _flows(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:pp_flows")
    seen = _seen_at(ctx)
    rows = []
    n = 0
    for env in _env_rows(ctx):
        if not env["dataverse_id"]:
            continue
        for _ in range(rng.randint(2, 12)):
            n += 1
            owner_id, _upn, _name, resolved = _owner(rng, ctx)
            created = ctx.now - timedelta(days=rng.randint(10, 700))
            connectors = _connectors(rng)
            rows.append({
                "id": demo_id("ppflow", n), "environment_id": env["id"],
                "display_name": f"{_FLOW_NAMES[n % len(_FLOW_NAMES)]} {n}",
                "state": rng.choice(_FLOW_STATES), "trigger_type": rng.choice(_TRIGGERS),
                "owner_id": owner_id, "owner_object_id": resolved, "created_by_id": owner_id,
                "created_date_time": created,
                "last_modified_date_time": min(ctx.now, created + timedelta(days=rng.randint(0, 600))),
                "connectors": connectors, "connector_count": len(connectors),
                "raw_json": {"demo": True}, "updated_at": seen,
            })
    return rows


@demo_generator("pp_environments", order=55)
class PpEnvironmentsDemo(DemoGenerator):
    model = PpEnvironment

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _env_rows(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpEnvironment.id.startswith(DEMO_PREFIX)


@demo_generator("pp_apps", order=56)
class PpAppsDemo(DemoGenerator):
    model = PpApp

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _apps(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpApp.id.startswith(DEMO_PREFIX)


@demo_generator("pp_flows", order=57)
class PpFlowsDemo(DemoGenerator):
    model = PpFlow

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _flows(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpFlow.id.startswith(DEMO_PREFIX)


def _links(ctx: DemoContext) -> list[dict[str, Any]]:
    seen = _seen_at(ctx)
    rows: list[dict[str, Any]] = []
    for kind, source in (("app", _apps(ctx)), ("flow", _flows(ctx))):
        for r in source:
            for c in r["connectors"]:
                rows.append({"resource_type": kind, "resource_id": r["id"], "connector_id": c["id"],
                             "environment_id": r["environment_id"], "connector_name": c["name"],
                             "tier": c["tier"], "raw_json": {"demo": True}, "updated_at": seen})
    return rows


def _connections(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:pp_connections")
    seen = _seen_at(ctx)
    rows = []
    n = 0
    for env in _env_rows(ctx):
        for _ in range(rng.randint(2, 8)):
            n += 1
            cid, cname, _tier = rng.choice(_CONNECTORS)
            owner_id, upn, _name, resolved = _owner(rng, ctx)
            rows.append({
                "id": demo_id("ppconn", n), "environment_id": env["id"], "connector_id": cid,
                "connector_name": cname, "display_name": f"{cname} connection {n}",
                "created_by_id": owner_id, "created_by_upn": upn, "created_by_object_id": resolved,
                "created_date_time": ctx.now - timedelta(days=rng.randint(5, 600)),
                "status": rng.choice(["connected", "connected", "connected", "error"]),
                "raw_json": {"demo": True}, "updated_at": seen,
            })
    return rows


@demo_generator("pp_resource_connectors", order=58)
class PpResourceConnectorsDemo(DemoGenerator):
    model = PpResourceConnector

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _links(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpResourceConnector.resource_id.startswith(DEMO_PREFIX)


@demo_generator("pp_connections", order=59)
class PpConnectionsDemo(DemoGenerator):
    model = PpConnection

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _connections(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpConnection.id.startswith(DEMO_PREFIX)


def _custom_connectors(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:pp_custom_connectors")
    seen = _seen_at(ctx)
    rows = []
    for n, name in enumerate(["Asset register API", "Payroll gateway", "Ticketing service", "Parcel tracker"], start=1):
        env = demo_id("ppenv", 1 + (n % 5))
        person = ctx.tenant.people[n % len(ctx.tenant.people)]
        made = ctx.now - timedelta(days=rng.randint(30, 500))
        rows.append({
            "id": demo_id("ppcc", n), "environment_id": env, "display_name": name,
            "publisher": "Contoso demo IT", "description": None,
            "created_by_id": person.object_id if n != 4 else None,
            "created_by_upn": person.upn, "created_by_name": person.display_name,
            "created_by_object_id": person.object_id if n != 4 else None,
            "created_date_time": made, "last_modified_date_time": made + timedelta(days=rng.randint(0, 20)),
            "raw_json": {"demo": True}, "updated_at": seen,
        })
    return rows


def _dlp(ctx: DemoContext) -> list[dict[str, Any]]:
    seen = _seen_at(ctx)

    def group(ids: list[tuple[str, str]]) -> list[dict[str, Any]]:
        return [{"id": i, "name": n, "type": "Microsoft.PowerApps/apis"} for i, n in ids]

    biz = [("shared_sharepointonline", "SharePoint"), ("shared_office365", "Office 365 Outlook")]
    non = [("shared_twitter", "X"), ("shared_rss", "RSS")]
    blocked = [("shared_dropbox", "Dropbox")]
    rows = []
    for n, (name, scope, etype, envs) in enumerate([
            ("Tenant baseline", "tenant", "AllEnvironments", []),
            ("Finance lock-down", "environment", "OnlyEnvironments", [6]),
            ("Everything but the sandbox", "tenant", "ExceptEnvironments", [4])], start=1):
        groups = {"business": group(biz), "non_business": group(non[: n]), "blocked": group(blocked if n > 1 else [])}
        rows.append({
            "id": demo_id("ppdlp", n), "display_name": name, "scope": scope, "environment_type": etype,
            "environments": [{"id": demo_id("ppenv", e), "name": _ENVIRONMENTS[e - 1][0]} for e in envs],
            "environment_count": len(envs), "created_by": ctx.tenant.people[0].display_name,
            "created_date_time": ctx.now - timedelta(days=200 + n * 30),
            "last_modified_by": ctx.tenant.people[0].display_name,
            "last_modified_date_time": ctx.now - timedelta(days=10 * n),
            "default_classification": "non_business", "connector_groups": groups,
            "business_count": len(groups["business"]), "non_business_count": len(groups["non_business"]),
            "blocked_count": len(groups["blocked"]), "raw_json": {"demo": True}, "updated_at": seen,
        })
    return rows


@demo_generator("pp_custom_connectors", order=60)
class PpCustomConnectorsDemo(DemoGenerator):
    model = PpCustomConnector

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _custom_connectors(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpCustomConnector.id.startswith(DEMO_PREFIX)


@demo_generator("pp_dlp_policies", order=61)
class PpDlpPoliciesDemo(DemoGenerator):
    model = PpDlpPolicy

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _dlp(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PpDlpPolicy.id.startswith(DEMO_PREFIX)
