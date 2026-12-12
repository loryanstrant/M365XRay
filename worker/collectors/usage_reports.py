"""Usage-report collectors ``usage.*`` (issues #54 and #55): one small collector per report.

The shared work is in :mod:`shared.usage_reports` (the table of report specs and
the pure parser). This module is the runtime half: fetch one report (one call
for the tenant; reports are throttled to 14 requests per 10 minutes), read the
concealed-names setting, resolve UPNs through the principals lookup, store the
latest snapshot per object and the tenant totals.

Each report is registered as its own collector and runs on its own::

    python -m worker.run usage.mailbox

Permissions: ``Reports.Read.All`` (the report) and ``ReportSettings.Read.All``
(optional here: if the setting can't be read, concealment is detected from the
names). Checked against Microsoft Learn on 10 Dec 2026; see ``collectors.md``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shared.principals import Resolver
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.usage_reports import (
    FORMS_SPEC, SPECS, Parsed, ReportSpec, build, header_row, row_dict, transform_row, upns_to_resolve,
    validate,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.report_stream import csv_records, stream_report
from worker.collectors.groups_mailbox_activity import names_concealed
from worker.collectors.registry import collector
from worker.graph import GraphError

PERMISSIONS = ["Reports.Read.All", "ReportSettings.Read.All"]
_CHUNK = 1000

# One settings call per run is enough when several usage collectors run together.
_settings_cache: dict[str, Any] = {"graph": None, "run_id": None, "value": None}


async def _concealed(ctx: CollectorContext) -> bool | None:
    # Keyed on the run and the (held) client, so a new run always reads it again.
    if _settings_cache["graph"] is ctx.graph and _settings_cache["run_id"] == ctx.run_id:
        return _settings_cache["value"]
    value = await names_concealed(ctx.graph)
    _settings_cache.update(graph=ctx.graph, run_id=ctx.run_id, value=value)
    return value


async def read_report(graph: Any, spec: ReportSpec) -> tuple[list[Parsed], list[str]]:
    """Download a report as a stream and parse it row by row: the file text is never held whole.

    Returns the typed rows and the header names. The key column is checked as soon as the header
    arrives (a report that changed shape fails before the body is read).
    """
    headers: list[str] | None = None
    parsed: list[Parsed] = []
    async for values in csv_records(stream_report(graph, spec.url)):
        if headers is None:
            headers = header_row(values)
            validate(spec, headers)
            continue
        row = row_dict(headers, values)
        if row is not None:
            parsed.append(transform_row(spec, row))
    return parsed, headers or []


async def collect_report(spec: ReportSpec, ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    concealed = await _concealed(ctx)
    parsed, headers = await read_report(ctx.graph, spec)
    ctx.add_items(len(parsed))
    if spec.beta:
        # A beta report's columns are not guaranteed: show what it really had.
        result.detail["report_headers"] = headers[:60]

    resolver = Resolver()
    resolved: dict[str, str] = {}
    upns = upns_to_resolve(spec, parsed, names_concealed=concealed)
    if upns:
        async with ctx.session_factory() as session:
            resolved = await resolver.resolve(session, upns)
    res = build(spec, parsed, resolved, names_concealed=concealed)

    scope = {"report_id": spec.report_id}
    ctx.track(UsageReportRow, scope=scope)
    for start in range(0, len(res.rows), _CHUNK):
        await ctx.upsert(UsageReportRow, res.rows[start:start + _CHUNK],
                         key=["report_id", "object_key"], scope=scope)

    reason = res.partial_reason
    any_concealed = bool(concealed) or res.concealed_rows > 0
    refresh = res.refresh_date or datetime.now(timezone.utc).date()
    async with ctx.session_factory() as session:
        row = await session.get(UsageReportTotals, (spec.report_id, refresh))
        if row is None:
            row = UsageReportTotals(report_id=spec.report_id, report_refresh_date=refresh)
            session.add(row)
        row.run_id = ctx.run_id
        row.period_days = res.period_days
        row.report_rows = res.report_rows
        row.stored_rows = len(res.rows)
        row.unresolved_rows = res.unresolved
        row.concealed_rows = res.concealed_rows
        row.names_concealed = any_concealed
        row.totals = res.totals
        await session.commit()

    if reason:
        # Tenant totals only for the rows that couldn't be joined: what is stored is right,
        # but absence from it doesn't mean the object is gone, so nothing is swept.
        result.status = "partial"
        result.complete = False
    result.detail.update({
        "report": spec.function,
        "period": spec.period,
        "report_rows": res.report_rows,
        "stored": len(res.rows),
        "deleted_in_report": res.deleted,
        "names_concealed": any_concealed,
        "concealed_rows": res.concealed_rows,
        "not_joinable": res.not_joinable,
        "resolved": res.resolved,
        "unresolved": res.unresolved,
        "report_refresh_date": refresh.isoformat(),
    })
    if reason:
        result.detail["partial_reason"] = reason
    if upns:
        result.detail["principals"] = resolver.telemetry()
    return result


def register(spec: ReportSpec) -> None:
    """Register one report as its own collector."""
    user_keyed = spec.key_kind in ("user_id", "upn")
    depends = ["entra.users"] if user_keyed else ["entra.groups"] if spec.key_kind == "team_id" else []

    async def run(ctx: CollectorContext) -> CollectorResult:
        return await collect_report(spec, ctx)

    run.__name__ = f"collect_{spec.report_id}"
    collector(
        id=spec.collector_id, title=spec.title, source="graph", depends_on=depends,
        permissions=PERMISSIONS, default_schedule="weekly", phase=6,
        description=f"{spec.description} From {spec.function} (last 30 days).",
    )(run)


for _spec in SPECS:
    register(_spec)


# ---------------------------------------------------------------------------
# Forms (issue #142): optional, beta only
# ---------------------------------------------------------------------------

def forms_skip_reason(status: int | None, detail: str) -> str:
    """The plain-language reason a refused Forms report call is skipped, not failed."""
    return (
        f"The beta Forms usage report was refused (HTTP {status}): {detail[:200]}. "
        "Microsoft can remove or change a beta report without notice, and some tenants don't have it. "
        "Nothing else is affected; the report is asked for again on the next run."
    )


async def collect_forms(ctx: CollectorContext) -> CollectorResult:
    """``usage.forms``: the beta Forms report, always requested, skipped when refused."""
    try:
        result = await collect_report(FORMS_SPEC, ctx)
    except GraphError as exc:
        # 400 (no such function on this tenant), 403 and 404 (not served) end as skipped.
        if exc.status in (400, 403, 404):
            ctx.skip(forms_skip_reason(exc.status, str(exc)))
        raise
    result.detail["beta"] = True
    return result


def register_forms() -> None:
    """Register ``usage.forms``. It stays out of ``SPECS`` (the twelve v1.0 reports)."""
    collector(
        id=FORMS_SPEC.collector_id, title=FORMS_SPEC.title, source="graph", depends_on=["entra.users"],
        permissions=PERMISSIONS, default_schedule="weekly", phase=6,
        description=f"{FORMS_SPEC.description} From {FORMS_SPEC.function} on the beta endpoint "
                    "(last 30 days). Always requested; skipped with a reason when Microsoft refuses the beta report.",
    )(collect_forms)


register_forms()
