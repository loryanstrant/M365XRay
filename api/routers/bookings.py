"""Bookings read routes and the naming-check setting (issue #20).

* ``GET /inventory/bookings`` — calendars with staff and appointment figures, the naming
  check and freshness. Organisation-wide inventory, so **adoption** (admin
  implies adoption), as ``docs/plan/insights.md`` → Page access says.
* ``GET /inventory/bookings/{id}/staff`` — one calendar's staff and roles (adoption).
* ``GET``/``PUT /inventory/bookings/settings/naming`` — the acronyms the naming check
  also looks for. Reading them is adoption (the page shows them); changing
  them is **admin**.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import CurrentUser, require_admin, require_adoption
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.bookings_naming import (
    MAX_ACRONYM_LENGTH,
    MAX_ACRONYMS,
    check_name,
    core_organisation_name,
    parse_acronyms,
)
from api.routers.concerns import concern_filter
from shared.concerns_store import object_id_set
from shared.bookings_activity import activity_state
from shared.db import get_session
from shared.models import AppConfig, CollectorRun, CollectorState, Organisation
from shared.threshold_settings import DEFAULTS, Thresholds, load_thresholds

COLLECTOR_ID = "bookings.businesses"

#: Under /inventory, not /bookings: an API prefix matching the SPA route would
#: win over the SPA fallback, so a refresh of /bookings would return JSON.
router = APIRouter(prefix="/inventory/bookings", tags=["adoption"])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def days_since(value: datetime | None, now: datetime) -> int | None:
    """Whole days from ``value`` to ``now`` (never negative)."""
    value = _aware(value)
    if value is None:
        return None
    return max(0, (now - value).days)


async def _organisation_name(session: AsyncSession) -> str | None:
    return await session.scalar(
        select(Organisation.display_name)
        .where(Organisation.deleted_at.is_(None))
        .order_by(Organisation.last_seen_run_id.desc().nulls_last(), Organisation.id)
        .limit(1)
    )


async def _acronyms(session: AsyncSession) -> list[str]:
    cfg = await session.get(AppConfig, 1)
    return parse_acronyms(cfg.bookings_name_acronyms if cfg else None)


def business_view(
    b: BookingBusiness, *, now: datetime, organisation: str | None, acronyms: list[str],
    t: Thresholds = DEFAULTS,
) -> dict[str, Any]:
    naming = check_name(b.display_name, organisation, acronyms)
    return {
        "id": b.id,
        "display_name": b.display_name,
        "email": b.email,
        "mailbox_user_id": b.mailbox_user_id,
        "business_type": b.business_type,
        "is_published": b.is_published,
        "public_url": b.public_url,
        "web_site_url": b.web_site_url,
        "created_date_time": _iso(b.created_date_time),
        "staff_count": b.staff_count,
        "administrator_count": b.administrator_count,
        "appointment_window_days": b.appointment_window_days,
        "appointments_past_30_days": b.appointments_past_30_days,
        "appointments_past_90_days": b.appointments_past_90_days,
        "appointments_in_window": b.appointments_in_window,
        "appointments_upcoming": b.appointments_upcoming,
        "last_appointment_at": _iso(b.last_appointment_at),
        "next_appointment_at": _iso(b.next_appointment_at),
        "days_since_last_appointment": days_since(b.last_appointment_at, now),
        "activity_state": activity_state(
            last_appointment_at=b.last_appointment_at, window_days=b.appointment_window_days, now=now,
            active_days=t.bookings_active_days, dormant_days=t.bookings_dormant_days,
            inactive_days=t.bookings_inactive_days),
        "named_after_organisation": naming.named_after_organisation,
        "naming_match": naming.matched,
        "demo": b.id.startswith("demo-"),
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Page KPIs from the calendar views."""
    return {
        "calendars": len(rows),
        "published": sum(1 for r in rows if r["is_published"]),
        "staff": sum(r["staff_count"] or 0 for r in rows),
        "appointments_past_90_days": sum(r["appointments_past_90_days"] or 0 for r in rows),
        "appointments_upcoming": sum(r["appointments_upcoming"] or 0 for r in rows),
        # Counted only where appointments were read: unknown is not "none".
        "without_appointments": sum(
            1 for r in rows
            if r["appointment_window_days"] is not None and r["last_appointment_at"] is None
        ),
        "named_after_organisation": sum(1 for r in rows if r["named_after_organisation"]),
    }


@router.get("", dependencies=[Depends(require_adoption)])
async def list_bookings(
    concern: str | None = Depends(concern_filter),
    user_id: str | None = Query(None, max_length=64, description="Object ID of a person: only the calendars they are the mailbox or a staff member of (drill-through from Users by manager)"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Every current Bookings calendar with its figures and naming check."""
    now = datetime.now(timezone.utc)
    organisation = await _organisation_name(session)
    acronyms = await _acronyms(session)
    t = await load_thresholds(session)
    businesses = (
        await session.execute(
            select(BookingBusiness)
            .where(BookingBusiness.deleted_at.is_(None))
            .order_by(BookingBusiness.display_name, BookingBusiness.id)
        )
    ).scalars().all()
    rows = [business_view(b, now=now, organisation=organisation, acronyms=acronyms, t=t)
            for b in businesses]
    summary = summarise(rows)
    if concern:  # admin only; the summary stays tenant-wide
        ids = await object_id_set(session, concern)
        rows = [r for r in rows if r["id"] in ids]
    if user_id and user_id.strip():
        # The footprint's Bookings count: calendars the person is the mailbox of or a staff member of.
        uid = user_id.strip().lower()
        staffed = set((await session.scalars(
            select(BookingStaffMember.business_id).where(
                BookingStaffMember.user_id == uid, BookingStaffMember.deleted_at.is_(None)))).all())
        rows = [r for r in rows if r["id"] in staffed or r["mailbox_user_id"] == uid]

    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected_at = max((b.updated_at for b in businesses if b.updated_at), default=None)
    return {
        "businesses": rows,
        "summary": summary,
        "naming": {
            "organisation_name": organisation,
            "organisation_match": core_organisation_name(organisation) or None,
            "acronyms": acronyms,
        },
        "freshness": {
            "collected_at": _iso(collected_at),
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        },
    }


@router.get("/{business_id}/staff", dependencies=[Depends(require_adoption)])
async def business_staff(
    business_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """One calendar's staff members and roles."""
    business = await session.get(BookingBusiness, business_id)
    if business is None or business.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Bookings calendar not found")
    staff = (
        await session.execute(
            select(BookingStaffMember)
            .where(BookingStaffMember.business_id == business_id,
                   BookingStaffMember.deleted_at.is_(None))
            .order_by(BookingStaffMember.display_name, BookingStaffMember.id)
        )
    ).scalars().all()
    return {
        "business_id": business.id,
        "display_name": business.display_name,
        "staff": [
            {
                "id": m.id,
                "display_name": m.display_name,
                "email_address": m.email_address,
                "user_id": m.user_id,
                "role": m.role,
                "membership_status": m.membership_status,
                "availability_is_affected_by_personal_calendar":
                    m.availability_is_affected_by_personal_calendar,
                "use_business_hours": m.use_business_hours,
            }
            for m in staff
        ],
    }


class NamingSettings(BaseModel):
    acronyms: list[str] = Field(default_factory=list, max_length=MAX_ACRONYMS)


@router.get("/settings/naming", dependencies=[Depends(require_adoption)])
async def get_naming(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    organisation = await _organisation_name(session)
    return {
        "acronyms": await _acronyms(session),
        "organisation_name": organisation,
        "organisation_match": core_organisation_name(organisation) or None,
    }


@router.put("/settings/naming")
async def put_naming(
    body: NamingSettings,
    session: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_admin),
) -> dict[str, Any]:
    acronyms = parse_acronyms(body.acronyms)
    if any(len(a) > MAX_ACRONYM_LENGTH for a in acronyms):
        raise HTTPException(
            status_code=422, detail=f"Each acronym can be at most {MAX_ACRONYM_LENGTH} characters."
        )
    if any("," in a for a in acronyms):
        raise HTTPException(status_code=422, detail="Enter one acronym per entry, without commas.")
    cfg = await session.get(AppConfig, 1)
    if cfg is None:
        cfg = AppConfig(id=1)
        session.add(cfg)
    cfg.bookings_name_acronyms = ", ".join(acronyms) or None
    cfg.updated_by = user.username
    await session.commit()
    return await get_naming(session)
