"""Demo rows for the Teams apps each person has installed (collector ``teams.user_apps``, issue #181).

Tables: ``user_teams_app_counts`` (one row per licensed demo member) and ``user_teams_apps`` (only the apps that
are not built in: the demo organisation's own apps, now and then a sideloaded one). Built-in installs run to
about 60 to 70 per person, as they do on a real tenant. Keyed on demo user IDs and demo app IDs, so clearing
can never touch real rows. Deterministic for a seed.
"""
from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.teams_apps import _APPS, _app_id, _seen_at
from scripts.demo.generators.users import demo_users
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount

# Organisation apps (not built in) and sideloaded apps, with the share of people that have each.
_ORG = [(n, name) for n, (_k, name, method, _c, _r, _s) in enumerate(_APPS, start=1) if method == "organization"]
_SIDELOADED = [(101, "Field service bot", 0.03), (102, "Quick polls (test)", 0.01)]


def _build(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:teams_user_apps")
    users = demo_users(random.Random(f"{ctx.seed}:users"), ctx)
    seen = _seen_at(ctx)
    out: dict[str, list[dict[str, Any]]] = {"counts": [], "apps": []}
    for u in users:
        if u["user_type"] != "Member" or not u["_skus"]:
            continue
        builtin = rng.randint(58, 70)
        mine: list[tuple[int, str, str]] = []
        for n, name in _ORG:
            if rng.random() < 0.3:
                mine.append((n, name, "organization"))
        for n, name, share in _SIDELOADED:
            if rng.random() < share:
                mine.append((n, name, "sideloaded"))
        for n, name, method in mine:
            out["apps"].append({
                "user_id": u["id"], "teams_app_id": _app_id(n),
                "installation_id": f"demo-user-install-{u['id'][-6:]}-{n}", "display_name": name,
                "distribution_method": method, "version": "1.0.0", "publishing_state": "published",
                "raw_json": {"demo": True}, "updated_at": seen})
        out["counts"].append({
            "user_id": u["id"], "total_installs": builtin + len(mine), "builtin_installs": builtin,
            "other_installs": len(mine), "collected_at": seen - timedelta(days=rng.randint(0, 6)),
            "raw_json": {"demo": True}, "updated_at": seen})
    return out


@demo_generator("user_teams_app_counts", order=65)
class UserTeamsAppCountsDemo(DemoGenerator):
    model = UserTeamsAppCount

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["counts"]

    def demo_rows(self) -> ColumnElement[bool]:
        return UserTeamsAppCount.user_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("user_teams_apps", order=66)
class UserTeamsAppsDemo(DemoGenerator):
    model = UserTeamsApp

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["apps"]

    def demo_rows(self) -> ColumnElement[bool]:
        return UserTeamsApp.user_id.startswith(DEMO_GUID_PREFIX)
