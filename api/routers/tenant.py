"""Tenant read routes (issue #10): the organisation and its verified domains.

Organisation-wide inventory, so it belongs to the **adoption** audience
(``docs/plan/access-model.md``; admin implies adoption).

"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption as require_audience
from shared.db import get_session
from shared.models import CollectorRun, CollectorState, Organisation, VerifiedDomain

COLLECTOR_ID = "tenant.organisation"
#: The demo tenant's IDs start with this (scripts/demo/tenant.py).
_DEMO_GUID_PREFIX = "00000000-0000-0000-"

router = APIRouter(
    prefix="/tenant", tags=["adoption"], dependencies=[Depends(require_audience)]
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _domain(d: VerifiedDomain) -> dict[str, Any]:
    return {
        "name": d.name,
        "is_default": bool(d.is_default),
        "is_initial": bool(d.is_initial),
        "type": d.domain_type,
        "capabilities": list(d.capabilities or []),
        "first_seen_run_id": d.first_seen_run_id,
    }


async def organisation_view(session: AsyncSession) -> dict[str, Any]:
    """The current organisation, its verified domains and how fresh they are."""
    # Collected rows first; demo rows (never seen by a run) only when no real one.
    org = await session.scalar(
        select(Organisation)
        .where(Organisation.deleted_at.is_(None))
        .order_by(Organisation.last_seen_run_id.desc().nulls_last(), Organisation.id)
        .limit(1)
    )
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)

    domains: list[dict[str, Any]] = []
    organisation: dict[str, Any] | None = None
    if org is not None:
        rows = (
            await session.execute(
                select(VerifiedDomain)
                .where(VerifiedDomain.tenant_id == org.id, VerifiedDomain.deleted_at.is_(None))
                # Default first, then initial, then by name.
                .order_by(
                    VerifiedDomain.is_default.desc(),
                    VerifiedDomain.is_initial.desc(),
                    VerifiedDomain.name,
                )
            )
        ).scalars().all()
        domains = [_domain(d) for d in rows]
        organisation = {
            "tenant_id": org.id,
            "display_name": org.display_name,
            "tenant_type": org.tenant_type,
            "country_letter_code": org.country_letter_code,
            "country": org.country,
            "city": org.city,
            "state": org.state,
            "preferred_language": org.preferred_language,
            "default_usage_location": org.default_usage_location,
            "created_date_time": _iso(org.created_date_time),
            "on_premises_sync_enabled": org.on_premises_sync_enabled,
            "on_premises_last_sync_date_time": _iso(org.on_premises_last_sync_date_time),
            "multi_geo_enabled": org.multi_geo_enabled,
            "default_domain": org.default_domain,
            "initial_domain": org.initial_domain,
            "demo": org.id.startswith(_DEMO_GUID_PREFIX),
        }

    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "organisation": organisation,
        "domains": domains,
        "freshness": {
            # When the rows on screen were last written (a run, or the demo seed).
            "collected_at": _iso(org.updated_at) if org is not None else None,
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
            "setup_link": detail.get("setup_link"),
        },
    }


@router.get("/organisation")
async def get_organisation(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Organisation details and verified domains for the Overview."""
    return await organisation_view(session)
