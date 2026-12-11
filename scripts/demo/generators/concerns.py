"""Demo rows for ``concerns`` (issue #29) and their trend in ``run_metrics``.

The findings come from the same pure checks the ``concerns.build`` derive step
runs (:mod:`shared.concerns`), fed with the demo rows already seeded, so the
Concerns page and the filtered destination lists agree with the demo tables.
Default thresholds (demo data never reads Settings).

Marker: the row's run is a demo run (``collection_runs.job_name == "demo"``).
"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import ColumnElement, select

from scripts.demo.generators.collection_runs import DEMO_JOB_NAME
from scripts.demo.generators.run_metrics import metric_contributor
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from shared import concerns as C
from shared.concern_models import Concern
from shared.concerns_external_users import external_user_rows
from shared.concerns_store import finding_row
from shared.models import CollectionRun
from shared.threshold_settings import DEFAULTS


def _rows(ctx: DemoContext, table: str) -> list[dict[str, Any]]:
    """The seeded rows of ``table`` as plain dicts (no lazy loads)."""
    return [{k: v for k, v in o.__dict__.items() if not k.startswith("_")}
            for o in ctx.inserted.get(table, [])]


def _current(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("deleted_at") is None]


def _latest_run(ctx: DemoContext) -> Any:
    runs = [r for r in ctx.inserted.get("collection_runs", []) if r.status == "succeeded"]
    return max(runs, key=lambda r: (r.started_at, r.id)) if runs else None


def _group_activity_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    names = {g["id"]: g.get("display_name") for g in _rows(ctx, "groups")}
    return [{**r, "display_name": names.get(r["group_id"])} for r in _rows(ctx, "group_activity")]
def _calendar_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    users = {u["id"]: u for u in _current(_rows(ctx, "users"))}
    return [{**p, "user_name": users.get(p["user_id"], {}).get("display_name"),
             "user_principal_name": users.get(p["user_id"], {}).get("user_principal_name")}
            for p in _current(_rows(ctx, "calendar_permissions"))]


def _site_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    usage = {u["site_id"]: u for u in _current(_rows(ctx, "site_usage"))}
    out = []
    for s in _current(_rows(ctx, "sites")):
        u = usage.get(s.get("site_collection_id"))
        if u is not None and u.get("last_activity_date") is not None:
            out.append({**s, "last_activity_date": u["last_activity_date"],
                        "template": u.get("root_web_template")})
    return out


def _external_user_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    users = {u["id"]: u for u in _current(_rows(ctx, "users"))}
    tenants = {t["tenant_id"]: t.get("display_name") for t in _current(_rows(ctx, "external_tenants"))}
    profiles = [{**p, "display_name": users[p["user_id"]].get("display_name") or p.get("display_name"),
                 "user_principal_name": users[p["user_id"]].get("user_principal_name")}
                for p in _current(_rows(ctx, "external_user_profiles")) if p["user_id"] in users]
    return external_user_rows(profiles, tenants)


def _powerbi_workspace_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    admins = {a["workspace_id"] for a in _current(_rows(ctx, "powerbi_item_access"))
              if a.get("item_id") is None and a.get("access_right") == "Admin"}
    return [{**w, "admin_users": 1 if w["id"] in admins else 0}
            for w in _current(_rows(ctx, "powerbi_workspaces"))]


def _powerbi_model_rows(ctx: DemoContext) -> list[dict[str, Any]]:
    names = {w["id"]: w.get("name") for w in _rows(ctx, "powerbi_workspaces")}
    return [{**i, "workspace_name": names.get(i.get("workspace_id"))}
            for i in _current(_rows(ctx, "powerbi_items")) if i.get("item_type") == "semantic_model"]


def demo_findings(ctx: DemoContext) -> list[tuple[C.Check, C.Finding]]:
    users = _current(_rows(ctx, "users"))
    guests = {g["id"]: g for g in _current(_rows(ctx, "guests"))}
    sign_ins = {r["app_id"]: r.get("last_sign_in_date_time")
                for r in _current(_rows(ctx, "app_sign_in_activity"))}
    defs = _rows(ctx, "role_definitions")
    assignments = _rows(ctx, "role_assignments")
    org = next((o.get("display_name") for o in _rows(ctx, "organisation")), None)
    site_names = {s["id"]: s.get("display_name") for s in _rows(ctx, "sites")}
    sources: dict[str, tuple[list[dict[str, Any]], dict[str, Any]]] = {
        "site_lists": ([{**r, "site_name": site_names.get(r["site_id"])}
                        for r in _current(_rows(ctx, "site_lists"))], {}),
        "sites": (_site_rows(ctx), {}),
        "site_sharing": ([], {}),  # the sharing level is not collected: no findings (issue #47)
        "external_user_profiles": (_external_user_rows(ctx), {}),
        "applications": (_current(_rows(ctx, "applications")), {}),
        "service_principals": (
            C.sp_rows(_rows(ctx, "service_principals"), _rows(ctx, "service_principal_app_roles"),
                      _rows(ctx, "delegated_grants"), sign_ins),
            {"sign_in_available": bool(sign_ins)}),
        "role_assignments": (C.assignment_rows(assignments, defs), {}),
        "admins": (C.admin_rows(assignments, defs, {u["id"]: u for u in users}), {}),
        "guests": (C.guest_rows(users, guests), {}),
        "groups": (_current(_rows(ctx, "groups")), {}),
        "group_activity": (_group_activity_rows(ctx), {}),
        "shared_channels": (C.shared_channel_rows(
            _current(_rows(ctx, "channels")), _current(_rows(ctx, "shared_channel_members")),
            {t["id"]: t.get("display_name") for t in _rows(ctx, "teams")}), {}),
        "devices": (_current(_rows(ctx, "devices")), {}),
        "licence_skus": (_current(_rows(ctx, "licence_skus")),
                         {"ignored_skus": {i["sku_id"] for i in _rows(ctx, "licence_sku_ignores")}}),
        "bookings": (_current(_rows(ctx, "bookings_businesses")),
                     {"organisation_name": org, "acronyms": []}),
        "calendar_sharing": (_calendar_rows(ctx), {}),
        "powerbi_widely_shared": (_current(_rows(ctx, "powerbi_widely_shared")), {}),
        "powerbi_workspaces": (_powerbi_workspace_rows(ctx), {}),
        "powerbi_models": (C.semantic_model_rows(_powerbi_model_rows(ctx)), {}),
        "teams_apps": (
            C.teams_app_rows(
                _rows(ctx, "teams_apps"),
                [i for i in _current(_rows(ctx, "team_installed_apps"))
                 if i.get("distribution_method") == "sideloaded"
                 and i["teams_app_id"] not in {a["id"] for a in _rows(ctx, "teams_apps")}],
                _current(_rows(ctx, "team_permission_grants"))), {}),
        # X-Ray's own app and its own runs (issue #132) have no demo rows: demo data never
        # carries the configured client ID or real run failures, so these checks find nothing.
        "own_app": ([], {}),
        "runs_collectors": ([], {}),
        "runs_overall": ([], {}),
    }
    out: list[tuple[C.Check, C.Finding]] = []
    for check in C.CHECKS:
        rows, extra = sources[check.source]
        out.extend((check, f) for f in C.run_check(check, rows, DEFAULTS, ctx.now, extra))
    return out


@demo_generator("concerns", order=880)
class ConcernsDemo(DemoGenerator):
    model = Concern

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        run = _latest_run(ctx)
        run_id = run.id if run is not None else None
        rows = [finding_row(check, f, run_id) for check, f in demo_findings(ctx)]
        for r in rows:
            r["created_at"] = (run.finished_at or run.started_at) if run is not None else ctx.now
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return Concern.run_id.in_(
            select(CollectionRun.id).where(CollectionRun.job_name == DEMO_JOB_NAME))


@metric_contributor
def concerns_trend(rng: random.Random, ctx: DemoContext, runs: list[Any]) -> list[dict[str, Any]]:
    """Per-check counts for every succeeded demo run: the latest matches ``concerns``;
    older runs drift a little, so the sparklines have a shape."""
    counts: dict[str, int] = {c.id: 0 for c in C.CHECKS}
    for row in ctx.inserted.get("concerns", []):
        counts[row.check_id] = counts.get(row.check_id, 0) + 1
    ok = [r for r in sorted(runs, key=lambda r: (r.started_at, r.id)) if r.status == "succeeded"]
    out: list[dict[str, Any]] = []
    drift = dict(counts)
    for age, run in enumerate(reversed(ok)):
        at = run.finished_at or run.started_at
        if age:
            drift = {k: max(0, v + rng.randint(-1, 2)) for k, v in drift.items()}
        for check_id, n in sorted(drift.items()):
            out.append({"run_id": run.id, "metric": C.METRIC_CHECK, "dimension": check_id,
                        "value": n, "recorded_at": at})
        out.append({"run_id": run.id, "metric": C.METRIC_TOTAL, "dimension": "",
                    "value": sum(drift.values()), "recorded_at": at})
    return out
