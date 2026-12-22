"""Demo rows for ``usage_report_rows`` and ``usage_report_totals`` (collectors ``usage.*``).

Built from the report specs, so every report is covered and the column set can
never drift. People are the shared demo tenant's users (object IDs, UPNs), teams
and Viva Engage communities are the demo groups, so the usage data joins to
``users`` and ``groups`` for rehearsing the correlation analysis. A tenth of the
people are quiet (no activity in the period), a few are heavy users.

Markers: row ``object_id`` starts with the demo GUID prefix; totals rows use
``run_id = 0``.
"""
from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.group_report_activity import group_kinds
from scripts.demo.generators.groups import _all_rows, _seen_at
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.usage_reports import (
    BOOL, DATE, INT, NAME, SECONDS, SPECS, STR, TEAM_ID, Parsed, ReportSpec, add_totals,
)


def _objects(spec: ReportSpec, ctx: DemoContext) -> list[dict[str, Any]]:
    """The demo objects a report is about: ``object_id``, key, upn, name."""
    if spec.key_kind == TEAM_ID:
        return [{"id": g["id"], "key": g["id"], "upn": None, "name": g["display_name"]}
                for g in _all_rows(ctx) if g["is_team"]]
    if spec.key_kind == NAME:
        return [{"id": g["id"], "key": g["display_name"].lower(), "upn": None, "name": g["display_name"]}
                for g in _all_rows(ctx) if g["is_viva_engage"]]
    use_id = spec.id_header is not None
    return [{"id": p.object_id, "key": p.object_id if use_id else p.upn.lower(),
             "upn": p.upn, "name": p.display_name} for p in ctx.tenant.people]


def _metrics(spec: ReportSpec, r: random.Random, level: float, key: str = "", refresh: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in spec.columns:
        if c.type == INT:
            out[c.key] = int(r.random() * 40 * level) if level else 0
        elif c.type == SECONDS:
            out[c.key] = int(r.random() * 5400 * level) if level else 0
        elif c.type == BOOL:
            out[c.key] = r.random() < (0.2 + 0.7 * level)
        elif c.type == DATE:
            out[c.key] = None
            if c.key.endswith("_last_activity") and level and refresh is not None:
                # Per-workload last activity (Activity page). Its own generator, so the
                # main stream (and every other demo figure) is unchanged.
                d = random.Random(f"{key}:{spec.report_id}:{c.key}")
                if d.random() < 0.3 + 0.6 * min(level, 1.0):
                    out[c.key] = (refresh - timedelta(days=d.randint(0, 28))).isoformat()
        elif c.type == STR:
            out[c.key] = None
    return out


def _spec_rows(spec: ReportSpec, ctx: DemoContext) -> list[dict[str, Any]]:
    r = random.Random(f"{ctx.seed}:usage:{spec.report_id}")
    today = ctx.now.date()
    refresh = today - timedelta(days=2)
    # A quiet group's team is quiet in Teams too, so the group activity states still spread.
    kinds = group_kinds(ctx) if spec.key_kind == TEAM_ID else {}
    rows = []
    for o in _objects(spec, ctx):
        roll = r.random()
        level = 0.0 if roll < 0.1 or kinds.get(o["id"]) in ("quiet", "silent") else 2.5 if roll > 0.9 else r.random()
        last = None if level == 0.0 else refresh - timedelta(days=r.randint(0, 28))
        metrics = _metrics(spec, r, level, o["key"], refresh)
        if spec.key_kind == TEAM_ID:
            metrics["channel_messages"] = metrics["post_messages"] + metrics["reply_messages"]
        rows.append({
            "report_id": spec.report_id, "object_key": o["key"], "object_id": o["id"],
            "resolved_by": "object_id" if spec.id_header else "name" if spec.key_kind == NAME else "principal",
            "upn": o["upn"], "display_name": o["name"] if spec.name_header else None,
            "report_refresh_date": refresh, "last_activity_date": last, "period_days": 30,
            "metrics": metrics,
            "raw_json": {"demo": True}, "updated_at": _seen_at(ctx),
        })
    return rows


@demo_generator("usage_report_rows", order=47)
class UsageReportRowsDemo(DemoGenerator):
    model = UsageReportRow

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [row for spec in SPECS for row in _spec_rows(spec, ctx)]

    def demo_rows(self) -> ColumnElement[bool]:
        return UsageReportRow.object_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("usage_report_totals", order=48)
class UsageReportTotalsDemo(DemoGenerator):
    model = UsageReportTotals

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        out = []
        for spec in SPECS:
            rows = _spec_rows(spec, ctx)
            totals: dict[str, Any] = {}
            for row in rows:
                add_totals(spec, totals, Parsed(
                    row["object_key"], row["object_id"], row["upn"], row["display_name"],
                    row["report_refresh_date"], row["last_activity_date"], 30, False, row["metrics"]))
            out.append({
                "report_id": spec.report_id, "report_refresh_date": rows[0]["report_refresh_date"]
                if rows else ctx.now.date(), "run_id": 0, "period_days": 30,
                "report_rows": len(rows), "stored_rows": len(rows), "unresolved_rows": 0,
                "concealed_rows": 0, "names_concealed": False, "totals": totals,
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return UsageReportTotals.run_id == 0
