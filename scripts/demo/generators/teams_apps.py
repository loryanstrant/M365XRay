"""Demo rows for the Teams app catalogue, installs and resource-specific consent (issue #35).

Tables: ``teams_apps``, ``team_installed_apps``, ``team_permission_grants``.

A small fictional catalogue: Teams store apps that every team gets (counted, not
stored per team), store apps that ask for resource-specific consent, two apps
from "your organisation" that match demo app registrations (so the page can open
App 360), and two apps sideloaded into a few teams (one matching a registration).
Installs are spread over the demo teams (the team-provisioned demo groups).

Markers: every ID is a demo GUID (``00000000-0000-0000-…``), and team IDs are
the demo group IDs, so a demo row can never be mistaken for a tenant's.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows as _group_rows
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp
from shared.teams_apps import rsc_is_write

GRAPH = demo_guid("app", 5901)

# key, name, distribution, Entra client ID (None: no Entra app), requested RSC, share of teams
# Registrations are 5000 + n and third-party enterprise apps 5100 + n (generators/apps.py).
_APPS: list[tuple[str, str, str, str | None, list[str], float]] = [
    ("planner", "Planner", "store", None, [], 1.0),
    ("wiki", "Wiki", "store", None, [], 1.0),
    ("onenote", "OneNote", "store", None, [], 1.0),
    ("forms", "Forms", "store", None, [], 0.85),
    ("approvals", "Approvals", "store", None, [], 0.7),
    ("polly", "Poll maker", "store", demo_guid("app", 7501), ["ChannelMessage.Read.Group", "ChannelMessage.Send.Group"], 0.3),
    ("crm", "Fabrikam CRM", "store", demo_guid("app", 5101),
     ["TeamMember.Read.Group", "ChannelMessage.Read.Group"], 0.25),
    ("expenses", "Northwind Expenses", "store", demo_guid("app", 5102), ["ChatMessage.Read.Chat"], 0.15),
    ("survey", "Tailspin Survey", "store", demo_guid("app", 5103), [], 0.2),
    ("onboarding", "Onboarding bot", "organization", demo_guid("app", 5007),
     ["Channel.Create.Group", "ChannelMessage.Send.Group", "TeamsTab.ReadWrite.Group"], 0.4),
    ("helpdesk", "Helpdesk assistant", "organization", demo_guid("app", 5011),
     ["ChannelMessage.Send.Group", "TeamMember.Read.Group"], 0.5),
    ("intranet", "Intranet links", "organization", None, [], 0.6),
]
# Sideloaded apps: not in the catalogue. key, name, Entra client ID, requested RSC, number of teams
_SIDELOADED: list[tuple[str, str, str | None, list[str], int]] = [
    ("fieldbot", "Field service bot", demo_guid("app", 5005),
     ["ChannelMessage.Send.Group", "Files.ReadWrite.Group"], 2),
    ("quickpolls", "Quick polls (test)", demo_guid("app", 7502), ["ChannelMessage.Read.Group"], 1),
]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=45, second=0, microsecond=0) - timedelta(days=1)


def _app_id(n: int) -> str:
    return demo_guid("app", 7000 + n)


def _perm_type(name: str) -> str:
    return "delegated" if name.endswith((".Chat",)) else "application"


def _build(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:teams_apps")
    seen = _seen_at(ctx)
    teams = [r["id"] for r in _group_rows(ctx) if r.get("is_team")]
    out: dict[str, list[dict[str, Any]]] = {"apps": [], "installs": [], "grants": []}
    stamp = {"raw_json": {"demo": True}, "updated_at": seen}

    def rsc(names: list[str]) -> list[dict[str, str]]:
        return [{"name": n, "type": _perm_type(n)} for n in names]

    def install(app_id: str, name: str, method: str, client: str | None, names: list[str],
                where: list[str], notable: bool) -> None:
        for tid in where:
            if notable:
                out["installs"].append({
                    "team_id": tid, "installation_id": f"demo-install-{tid[-4:]}-{app_id[-4:]}",
                    "teams_app_id": app_id, "display_name": name, "distribution_method": method,
                    "version": "1.0.0", "azure_ad_app_id": client,
                    "requested_rsc_count": len(names), "consented_rsc": rsc(names) or None, **stamp})
            # The consent given at install: Write-type permissions only in some teams.
            if names and client and (method != "store" or rng.random() < 0.8):
                for n in names:
                    out["grants"].append({
                        "id": f"{tid}:demo-grant-{len(out['grants']):05d}", "team_id": tid,
                        "client_app_id": client, "client_id": None, "resource_app_id": GRAPH,
                        "permission_type": _perm_type(n).capitalize(), "permission": n,
                        "is_write": rsc_is_write(n), **stamp})

    for n, (_key, name, method, client, names, share) in enumerate(_APPS, start=1):
        app_id = _app_id(n)
        where = [t for t in teams if share >= 1.0 or rng.random() < share]
        notable = method != "store" or bool(names)
        install(app_id, name, method, client, names, where, notable)
        out["apps"].append({
            "id": app_id, "external_id": None if method == "store" else demo_guid("app", 7200 + n),
            "display_name": name, "distribution_method": method, "version": f"{1 + n % 3}.{n % 7}.0",
            "publishing_state": "published", "short_description": f"Demo app: {name}.",
            "last_modified_date_time": ctx.now - timedelta(days=rng.randint(5, 700)),
            "definition_count": 1 + n % 2, "azure_ad_app_id": client,
            "requested_rsc": rsc(names), "requested_rsc_count": len(names),
            "requested_rsc_write": any(rsc_is_write(x) for x in names),
            "install_count": len(where), "installs_collected_at": seen, **stamp})
    for m, (_key, name, client, names, count) in enumerate(_SIDELOADED, start=1):
        install(_app_id(100 + m), name, "sideloaded", client, names, rng.sample(teams, min(count, len(teams))), True)
    return out


@demo_generator("teams_apps", order=62)
class TeamsAppsDemo(DemoGenerator):
    model = TeamsApp

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["apps"]

    def demo_rows(self) -> ColumnElement[bool]:
        return TeamsApp.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("team_installed_apps", order=63)
class TeamInstalledAppsDemo(DemoGenerator):
    model = TeamInstalledApp

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["installs"]

    def demo_rows(self) -> ColumnElement[bool]:
        return TeamInstalledApp.team_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("team_permission_grants", order=64)
class TeamPermissionGrantsDemo(DemoGenerator):
    model = TeamPermissionGrant

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["grants"]

    def demo_rows(self) -> ColumnElement[bool]:
        return TeamPermissionGrant.team_id.startswith(DEMO_GUID_PREFIX)
