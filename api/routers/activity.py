"""Activity page read routes (issue #56), mounted under ``/inventory/activity``.

Never ``/activity``, which is the SPA route. Organisation-wide, so **adoption**
(admin implies adoption), gated at the router (``docs/plan/access-model.md``).

* ``GET /inventory/activity/summary``: the population, which usage reports were
  collected, active people per workload and the per-report trend.
* ``GET /inventory/activity/tab/{tab}``: one tab's per-person table, "how many
  people" counts and top lists.
* ``GET /inventory/activity/gaps``: the adoption-gap cards and a per-person table
  with a column per gap, optionally narrowed to one gap.

Every route takes the same population and filters. The default population is the
licensed, enabled members (:mod:`shared.population`); ``population=all`` is the
"show all users" switch. People missing from a collected report count as zero,
and a report that was never collected says so (see :mod:`api.adoption_gaps`).
Concealed reports show tenant totals only.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.adoption_gaps import compute_gaps, report_state
from api.auth import require_adoption
from shared import activity_tabs as at
from shared.db import get_session
from shared.population import (
    DEFAULT_POPULATION, POPULATION_LABELS, count_population, population_conditions,
)
from shared.threshold_settings import load_thresholds
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.user_models import User

#: Most people one table returns (A to Z); counts and top lists always use everyone.
MAX_ROWS = 5000
TOP_N = 5

router = APIRouter(prefix="/inventory/activity", tags=["adoption"], dependencies=[Depends(require_adoption)])

_POPULATION = Query(DEFAULT_POPULATION, pattern="^(licensed_enabled|members|all)$",
                    description="licensed_enabled (default), members or all")


def _conds(population: str, department: str | None, company: str | None, country: str | None,
           office: str | None, sku_id: str | None) -> list[Any]:
    return population_conditions(population, department=department, company=company, country=country,
                                 office=office, sku_id=sku_id)


async def _population_info(session: AsyncSession, population: str, conds: list[Any]) -> dict[str, Any]:
    return {
        "kind": population, "label": POPULATION_LABELS[population],
        "count": int(await session.scalar(select(func.count()).select_from(User).where(*conds)) or 0),
        "licensed_enabled": await count_population(session, "licensed_enabled"),
        "members": await count_population(session, "members"),
        "all_users": await count_population(session, "all"),
    }


def _person(u: Any) -> dict[str, Any]:
    return {"id": u.id, "display_name": u.display_name, "user_principal_name": u.user_principal_name,
            "department": u.department, "company_name": u.company_name, "country": u.country,
            "office_location": u.office_location}


async def _people(session: AsyncSession, conds: list[Any]) -> list[Any]:
    """The population, A to Z by name (people without a name last)."""
    return list((await session.execute(
        select(User.id, User.display_name, User.user_principal_name, User.department, User.company_name,
               User.country, User.office_location)
        .where(*conds)
        .order_by(func.lower(User.display_name).asc().nulls_last(), User.id))).all())


async def _report_rows(session: AsyncSession, reports: tuple[str, ...], conds: list[Any]
                       ) -> dict[str, dict[str, dict[str, Any]]]:
    """``{report: {user id: metrics}}`` for the people in ``conds``."""
    out: dict[str, dict[str, dict[str, Any]]] = {r: {} for r in reports}
    rows = (await session.execute(
        select(UsageReportRow.report_id, UsageReportRow.object_id, UsageReportRow.metrics)
        .join(User, User.id == UsageReportRow.object_id)
        .where(UsageReportRow.report_id.in_(reports), UsageReportRow.deleted_at.is_(None), *conds))).all()
    for report, uid, metrics in rows:
        out[report][uid] = metrics or {}
    return out


def _state_view(s: dict[str, Any]) -> dict[str, Any]:
    return {"report_id": s["report_id"], "collected": s["collected"], "concealed": s["concealed"],
            "reason": s["reason"], "refresh_date": s["refresh_date"], "period_days": s["period_days"]}


@router.get("/summary")
async def summary(
    population: str = _POPULATION, department: str | None = None, company: str | None = None,
    country: str | None = None, office: str | None = None, sku_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The population, report availability, active people per workload and the trend."""
    conds = _conds(population, department, company, country, office, sku_id)
    info = await _population_info(session, population, conds)
    workload = at.TABS_BY_ID["workload"]
    states = {r: _state_view(await report_state(session, r))
              for r in sorted({r for t in at.TABS for r in t.reports})}
    rows = (await _report_rows(session, ("m365_active_users",), conds))["m365_active_users"]
    ws = states["m365_active_users"]
    workloads = []
    for c in workload.counts:
        value = (sum(1 for m in rows.values() if at.count_hit(c, m, refresh=ws["refresh_date"],
                                                              period_days=ws["period_days"]))
                 if ws["collected"] else None)
        workloads.append({"key": c.key, "label": c.label, "value": value, "base": info["count"],
                          "available": ws["collected"], "reason": ws["reason"]})
    trend = []
    for report, label in at.TREND_REPORTS:
        points = (await session.execute(
            select(UsageReportTotals.report_refresh_date, UsageReportTotals.totals)
            .where(UsageReportTotals.report_id == report)
            .order_by(UsageReportTotals.report_refresh_date))).all()
        trend.append({"report_id": report, "label": label,
                      "points": [{"date": d.isoformat(), "value": int((t or {}).get("with_activity") or 0)}
                                 for d, t in points]})
    return {"population": info, "reports": [states[k] for k in sorted(states)],
            "workloads": workloads, "trend": trend,
            "tabs": [{"id": t.id, "label": t.label} for t in at.TABS] + [{"id": "gaps", "label": "Adoption gaps"}]}


@router.get("/tab/{tab_id}")
async def tab_view(
    tab_id: str,
    population: str = _POPULATION, department: str | None = None, company: str | None = None,
    country: str | None = None, office: str | None = None, sku_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One tab: a row per person (A to Z, at most ``MAX_ROWS``), counts and top lists."""
    tab = at.TABS_BY_ID.get(tab_id)
    if tab is None:
        raise HTTPException(404, "Unknown Activity tab.")
    conds = _conds(population, department, company, country, office, sku_id)
    info = await _population_info(session, population, conds)
    states = {r: await report_state(session, r) for r in tab.reports}
    collected = {r: s["collected"] for r, s in states.items()}
    data = await _report_rows(session, tab.reports, conds)
    people = await _people(session, conds)

    rows = []
    for u in people[:MAX_ROWS]:
        per_report = {r: data[r].get(u.id) for r in tab.reports}
        values = {c.key: at.column_value(per_report[c.report], c, collected=collected[c.report])
                  for c in tab.columns}
        for key, _h, _k in tab.derived:
            values[key] = at.derived(tab, key, per_report, collected)
        rows.append({**_person(u), "values": values,
                     "in_report": {r: per_report[r] is not None for r in tab.reports}})

    counts = []
    for c in tab.counts:
        s = states[c.report]
        value = (sum(1 for m in data[c.report].values()
                     if at.count_hit(c, m, refresh=s["refresh_date"], period_days=s["period_days"]))
                 if s["collected"] else None)
        counts.append({"key": c.key, "label": c.label, "group": c.group, "value": value,
                       "base": info["count"], "available": s["collected"],
                       "reason": s["reason"]})
    tops = []
    names = {u.id: u.display_name or u.user_principal_name or u.id for u in people}
    for t in tab.tops:
        ranked = sorted(((uid, at._num(m.get(t.metric))) for uid, m in data[t.report].items()),
                        key=lambda kv: (-kv[1], names.get(kv[0], "").lower(), kv[0]))
        tops.append({"key": t.key, "title": t.title, "available": states[t.report]["collected"],
                     "items": [{"id": uid, "name": names.get(uid, uid), "value": v}
                               for uid, v in ranked[:TOP_N] if v > 0]})

    columns = [{"key": c.key, "header": c.header, "kind": c.kind, "report": c.report} for c in tab.columns]
    columns += [{"key": k, "header": h, "kind": kind, "report": None} for k, h, kind in tab.derived]
    return {
        "tab": tab.id, "label": tab.label, "description": tab.description, "population": info,
        "reports": [_state_view(s) for s in states.values()],
        "columns": columns, "rows": rows, "total": len(people), "truncated": len(people) > MAX_ROWS,
        "counts": counts, "tops": tops,
        "concealed_note": ("Names are concealed in the Microsoft 365 admin centre, so per-person figures "
                           "can't be shown for the reports marked concealed; only tenant totals are kept.")
        if any(s["concealed"] and not s["collected"] for s in states.values()) else None,
    }


@router.get("/gaps")
async def gaps_view(
    population: str = _POPULATION, department: str | None = None, company: str | None = None,
    country: str | None = None, office: str | None = None, sku_id: str | None = None,
    n: int | None = Query(None, ge=1, le=100000, description="Override the 'fewer than N' setting"),
    gap: str | None = Query(None, description="Only the people in this gap card"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The adoption-gap cards and a per-person table with a column per gap."""
    conds = _conds(population, department, company, country, office, sku_id)
    info = await _population_info(session, population, conds)
    setting = (await load_thresholds(session)).adoption_gap_threshold
    threshold = n if n is not None else setting
    result = await compute_gaps(session, conds, threshold)
    keys = [c["key"] for c in result.cards]
    if gap is not None and gap not in keys:
        raise HTTPException(404, "Unknown adoption gap.")
    available = {c["key"] for c in result.cards if c["available"]}
    people = await _people(session, conds)
    if gap is not None:
        people = [u for u in people if u.id in result.gap[gap]]
    rows = []
    for u in people[:MAX_ROWS]:
        flags: dict[str, bool | None] = {}
        for k in keys:
            if k not in available or u.id in result.unknown.get(k, set()):
                flags[k] = None
            else:
                flags[k] = u.id in result.gap[k]
        rows.append({**_person(u), "gaps": flags, "gap_count": sum(1 for v in flags.values() if v)})
    return {
        "population": info, "threshold": threshold, "default_threshold": setting,
        "cards": result.cards, "rows": rows, "total": len(people), "truncated": len(people) > MAX_ROWS,
        "columns": [{"key": c["key"], "header": c["label"]} for c in result.cards],
        "gap": gap,
    }


__all__ = ["router"]
