"""Collector ``security.secure_score``: Secure Score history and control profiles (issue #61).

Endpoints (Microsoft Learn, Graph v1.0, checked 10 Dec 2026; both list calls are application-permission
capable with ``SecurityEvents.Read.All`` as least privileged):

* ``GET /v1.0/security/secureScores?$top=N`` — one object per day, newest first; Microsoft holds 90
  days, so ``N = HISTORY_DAYS`` (90) reads the whole window. ``$top`` "returns the aggregated top results
  from each security API provider", so the call is read to the end of any ``nextLink``. Each row
  carries ``currentScore``, ``maxScore``, user counts, ``enabledServices``, ``averageComparativeScores``
  and ``controlScores``.
* ``GET /v1.0/security/secureScoreControlProfiles`` — every control profile (title, service, category,
  max score, tier, rank, cost, user impact, remediation, the tenant's state for it).

History is kept: a day already stored is updated, and days older than the 90 Graph returns are never
swept. Control profiles are swept like any current-state table after a complete run. One small call
each for the whole tenant, so no checkpoint is needed.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from shared.secure_score_models import SecureScore, SecureScoreControl
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import GraphError, GraphPermissionError

COLLECTOR_ID = "security.secure_score"
#: Days of history Microsoft keeps; ``$top`` of this reads all of it.
HISTORY_DAYS = 90


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _strs(value: Any) -> list[str] | None:
    return [str(v) for v in value if v is not None] if isinstance(value, list) else None


def transform_score(item: dict[str, Any]) -> dict[str, Any] | None:
    """A ``secureScore`` -> a ``secure_scores`` row (None when it has no id)."""
    sid = item.get("id")
    if not sid:
        return None
    created = parse_graph_datetime(item.get("createdDateTime"))
    score_date: date | None = created.date() if isinstance(created, datetime) else None
    return {
        "id": str(sid),
        "score_date": score_date,
        "created_date_time": created,
        "azure_tenant_id": item.get("azureTenantId"),
        "current_score": _num(item.get("currentScore")),
        "max_score": _num(item.get("maxScore")),
        "active_user_count": _int(item.get("activeUserCount")),
        "licensed_user_count": _int(item.get("licensedUserCount")),
        "enabled_services": _strs(item.get("enabledServices")),
        "average_comparative_scores": [
            {"basis": a.get("basis"), "average_score": _num(a.get("averageScore")),
             "category": a.get("controlCategory")}
            for a in item.get("averageComparativeScores") or [] if isinstance(a, dict)
        ],
        "control_scores": [
            {"control_name": c.get("controlName"), "control_category": c.get("controlCategory"),
             "score": _num(c.get("score")), "description": c.get("description")}
            for c in item.get("controlScores") or [] if isinstance(c, dict)
        ],
        "raw_json": None,
    }


def _latest_state(updates: Any) -> str | None:
    items = [u for u in updates or [] if isinstance(u, dict) and u.get("state")]
    if not items:
        return None
    items.sort(key=lambda u: str(u.get("updatedDateTime") or ""))
    return str(items[-1]["state"])


def transform_control(item: dict[str, Any]) -> dict[str, Any] | None:
    """A ``secureScoreControlProfile`` -> a ``secure_score_controls`` row."""
    cid = item.get("id")
    if not cid:
        return None
    return {
        "id": str(cid),
        "title": item.get("title"),
        "service": item.get("service"),
        "control_category": item.get("controlCategory"),
        "action_type": item.get("actionType"),
        "action_url": item.get("actionUrl"),
        "tier": item.get("tier"),
        "max_score": _num(item.get("maxScore")),
        "rank": _int(item.get("rank")),
        "implementation_cost": item.get("implementationCost"),
        "user_impact": item.get("userImpact"),
        "threats": _strs(item.get("threats")),
        "deprecated": bool(item.get("deprecated")),
        "remediation": item.get("remediation"),
        "remediation_impact": item.get("remediationImpact"),
        "state": _latest_state(item.get("controlStateUpdates")),
        "last_modified_date_time": parse_graph_datetime(item.get("lastModifiedDateTime")),
        "raw_json": None,
    }


@collector(
    id=COLLECTOR_ID,
    title="Secure Score",
    source="graph",
    permissions=["SecurityEvents.Read.All"],
    default_schedule="daily",
    phase=7,
    description="The tenant's Microsoft Secure Score by day (90 days) and its control profiles.",
)
async def collect_secure_score(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    scores: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []
    skipped = 0
    try:
        async for item in ctx.graph.paged("/security/secureScores", params={"$top": HISTORY_DAYS}):
            ctx.add_items()
            row = transform_score(item)
            if row is None:
                skipped += 1
            else:
                scores.append(row)
        async for item in ctx.graph.paged("/security/secureScoreControlProfiles"):
            ctx.add_items()
            row = transform_control(item)
            if row is None:
                skipped += 1
            else:
                controls.append(row)
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.complete = False
        result.error = f"Secure Score was not all read: {exc}"
    if scores:
        # History outlives Graph's 90 days: never swept.
        await ctx.upsert(SecureScore, scores, key=["id"], track=False)
    if controls:
        await ctx.upsert(SecureScoreControl, controls, key=["id"])
    else:
        ctx.track(SecureScoreControl)
    latest = max(scores, key=lambda r: r["score_date"] or date.min, default=None)
    result.detail.update({
        "days_read": len(scores),
        "controls_read": len(controls),
        "rows_without_id": skipped,
        "latest_date": latest["score_date"].isoformat() if latest and latest["score_date"] else None,
        "latest_score": latest["current_score"] if latest else None,
        "latest_max_score": latest["max_score"] if latest else None,
    })
    return result
