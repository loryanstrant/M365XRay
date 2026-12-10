"""Admin routes (admin role required).

Configure the Microsoft 365 connection (client secret encrypted, write-only),
test it, and read run status. All routes here are gated by
:func:`api.auth.require_admin`. Collection controls (``Run now``, ``Run
<collector>``) arrive with the collector framework and scheduler (issues #5, #6);
demo data with issue #8.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api import runs
from api.auth import CurrentUser, require_admin
from api.oidc import redirect_uri as entra_redirect_uri
from api.oidc import reset_app_cache, reset_group_cache
from api.schemas import (
    AppConfigIn,
    AppConfigOut,
    CollectionRunOut,
    StatusOut,
    TestConnectionOut,
)
from shared.crypto import encrypt
from shared.db import get_session
from shared.app_models import Application
from shared.concerns import own_credential_state
from shared.models import AppConfig, CollectionRun, CollectorRun
from shared.permissions import MAX_PHASE, catalogue, normalise_search_region
from shared.setup_script import build_setup_script
from shared.threshold_settings import load_thresholds
from worker.connection import check_graph_connection, check_powerplatform_connection

logger = logging.getLogger("api.admin")

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _configured(cfg: AppConfig | None) -> bool:
    return bool(cfg and cfg.tenant_id and cfg.client_id and cfg.client_secret_encrypted)


def _to_out(cfg: AppConfig | None) -> AppConfigOut:
    if cfg is None:
        return AppConfigOut()
    return AppConfigOut(
        tenant_id=cfg.tenant_id,
        client_id=cfg.client_id,
        has_client_secret=bool(cfg.client_secret_encrypted),
        report_access_group_id=cfg.report_access_group_id,
        adoption_group_id=cfg.adoption_group_id,
        admin_group_id=cfg.admin_group_id,
        time_zone=cfg.time_zone or "UTC",
        search_region=cfg.search_region,
        retention_weeks=cfg.retention_weeks or 104,
        powerplatform_enabled=bool(cfg.powerplatform_enabled),
        sharepoint_admin_list_enabled=bool(cfg.sharepoint_admin_list_enabled),
        forms_usage_enabled=bool(cfg.forms_usage_enabled),
        configured=_configured(cfg),
        updated_at=cfg.updated_at,
        updated_by=cfg.updated_by,
    )


async def _get_config(session: AsyncSession) -> AppConfig | None:
    return await session.get(AppConfig, 1)


@router.get("/config", response_model=AppConfigOut)
async def get_config(session: AsyncSession = Depends(get_session)) -> AppConfigOut:
    return _to_out(await _get_config(session))


@router.put("/config", response_model=AppConfigOut)
async def put_config(
    body: AppConfigIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AppConfigOut:
    cfg = await _get_config(session)
    if cfg is None:
        cfg = AppConfig(id=1)
        session.add(cfg)

    if body.tenant_id is not None:
        cfg.tenant_id = body.tenant_id.strip() or None
    if body.client_id is not None:
        cfg.client_id = body.client_id.strip() or None
    # Client secret is write-only: only update when a value is supplied.
    if body.client_secret:
        cfg.client_secret_encrypted = encrypt(body.client_secret)
    if body.report_access_group_id is not None:
        cfg.report_access_group_id = body.report_access_group_id.strip() or None
    if body.adoption_group_id is not None:
        cfg.adoption_group_id = body.adoption_group_id.strip() or None
    if body.admin_group_id is not None:
        cfg.admin_group_id = body.admin_group_id.strip() or None
    if body.time_zone is not None:
        tz = body.time_zone.strip() or "UTC"
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail=f"“{tz}” isn't a time zone name like Australia/Sydney."
            ) from exc
        cfg.time_zone = tz
    if body.search_region is not None:
        try:
            cfg.search_region = normalise_search_region(body.search_region)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.retention_weeks is not None:
        cfg.retention_weeks = body.retention_weeks
    if body.powerplatform_enabled is not None:
        cfg.powerplatform_enabled = body.powerplatform_enabled
    if body.sharepoint_admin_list_enabled is not None:
        cfg.sharepoint_admin_list_enabled = body.sharepoint_admin_list_enabled
    if body.forms_usage_enabled is not None:
        cfg.forms_usage_enabled = body.forms_usage_enabled
    cfg.updated_by = user.username

    await session.commit()
    await session.refresh(cfg)
    # Credentials or the access groups may have changed, so drop anything cached
    # against the old values rather than serving stale sign-in decisions.
    reset_app_cache()
    reset_group_cache()
    return _to_out(cfg)


@router.post("/test-connection", response_model=TestConnectionOut)
async def test_connection(
    session: AsyncSession = Depends(get_session),
) -> TestConnectionOut:
    cfg = await _get_config(session)
    if cfg is None:
        return TestConnectionOut(ok=False, detail="The Microsoft 365 connection is not set up yet.")
    try:
        result = await check_graph_connection(cfg)
    except ValueError as exc:
        # MSAL rejects a tenant it can't find before any request is made.
        logger.warning("Graph connection test failed: %s", exc)
        return TestConnectionOut(
            ok=False,
            detail=(
                "Microsoft couldn't find that tenant. Check the Tenant ID "
                "(a GUID, or yourtenant.onmicrosoft.com)."
            ),
        )
    return TestConnectionOut(**result)


@router.post("/powerplatform/test-connection")
async def test_powerplatform_connection(session: AsyncSession = Depends(get_session)) -> dict:
    """Test the optional Power Platform source and report exactly what is missing."""
    cfg = await _get_config(session)
    if cfg is None:
        return {"ok": False, "enabled": False, "steps": [],
                "detail": "The Microsoft 365 connection is not set up yet."}
    try:
        return await check_powerplatform_connection(cfg)
    except ValueError:
        return {"ok": False, "enabled": bool(cfg.powerplatform_enabled), "steps": [],
                "detail": "Microsoft couldn't find that tenant. Check the Tenant ID."}


@router.get("/permissions")
async def permissions_catalogue() -> dict:
    """Every application permission by phase, with the collectors that use it."""
    return catalogue()


@router.get("/setup-script", response_class=PlainTextResponse)
async def setup_script(
    request: Request,
    phase: int = Query(default=1, ge=0, le=MAX_PHASE),
    include_redirect: bool = Query(default=True),
) -> PlainTextResponse:
    """The Graph PowerShell setup script granting every permission up to ``phase``.

    Built from ``shared.permissions`` so the wizard and the Setup guide show the
    same script. The Entra sign-in redirect URI of this deployment is filled in
    unless ``include_redirect=false``.
    """
    uri = entra_redirect_uri(request) if include_redirect else None
    return PlainTextResponse(build_setup_script(phase, uri))


@router.get("/run-history")
async def run_history(
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Every collection run, newest first. Admin-only: a failed row carries its error."""
    return await runs.run_history(session, limit=max(1, min(limit, 500)))


@router.get("/status", response_model=StatusOut)
async def status(session: AsyncSession = Depends(get_session)) -> StatusOut:
    cfg = await _get_config(session)
    last = await session.scalar(
        select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(1)
    )
    last_out = (
        CollectionRunOut(
            id=last.id,
            job_name=last.job_name,
            status=last.status,
            started_at=last.started_at,
            finished_at=last.finished_at,
            stats=last.stats,
        )
        if last is not None
        else None
    )
    return StatusOut(configured=_configured(cfg), last_run=last_out)


@router.get("/overview")
async def overview(session: AsyncSession = Depends(get_session)) -> dict:
    """What an administrator needs at a glance: is it set up, and is it running."""
    from shared.version import APP_VERSION, BUILD_DATE, BUILD_TIME

    cfg = await _get_config(session)
    now = datetime.now(timezone.utc)
    recent = (
        await session.scalars(
            select(CollectionRun)
            .where(CollectionRun.started_at >= now - timedelta(days=30))
            .order_by(CollectionRun.started_at.desc())
        )
    ).all()
    latest = recent[0] if recent else None
    failures_7d = 0
    for r in recent:
        started = r.started_at if r.started_at.tzinfo else r.started_at.replace(tzinfo=timezone.utc)
        if runs.JOB_STATUS_STATE.get(r.status) == "failed" and started >= now - timedelta(days=7):
            failures_7d += 1

    limits = await load_thresholds(session)
    # X-Ray's own app credential (issue #132): the application whose app ID is the client ID.
    client_id = ((cfg.client_id if cfg else None) or "").strip().lower()
    app = (
        await session.scalar(
            select(Application).where(func.lower(Application.app_id) == client_id,
                                      Application.deleted_at.is_(None)).limit(1)
        )
        if client_id else None
    )
    latest_end = app.credentials_latest_expiry if app else None
    if latest_end is not None and latest_end.tzinfo is None:
        latest_end = latest_end.replace(tzinfo=timezone.utc)
    own_state = own_credential_state(latest_end, now=now, warn_days=limits.own_credential_warn_days)
    own_credential = {
        "state": own_state if app else "not_collected",
        "display_name": app.display_name if app else None,
        "expires_at": latest_end.isoformat() if latest_end else None,
        "days_left": (latest_end - now).days if latest_end else None,
        "warn_days": limits.own_credential_warn_days,
    }
    # Failed or stale runs (issue #132), from the collector run history.
    last_ok = await session.scalar(
        select(func.max(CollectorRun.finished_at)).where(CollectorRun.status.in_(("succeeded", "partial"))))
    ever_ran = await session.scalar(select(CollectorRun.id).limit(1)) is not None
    if last_ok is not None and last_ok.tzinfo is None:
        last_ok = last_ok.replace(tzinfo=timezone.utc)
    if not ever_ran:
        run_state = "none"
    elif last_ok is None or last_ok <= now - timedelta(days=limits.run_stale_days):
        run_state = "stale"
    else:
        run_state = "fresh"
    freshness = {"state": run_state, "last_success_at": last_ok.isoformat() if last_ok else None, "stale_days": limits.run_stale_days}

    def _set(value: str | None) -> bool:
        return bool((value or "").strip())

    def _iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    return {
        "version": APP_VERSION,
        "build_date": BUILD_DATE,
        "build_time": BUILD_TIME,
        "setup": {
            "microsoft_365": _configured(cfg),
            "admin_group": _set(cfg.admin_group_id if cfg else None),
            "adoption_group": _set(cfg.adoption_group_id if cfg else None),
            "report_access_group": _set(cfg.report_access_group_id if cfg else None),
        },
        "jobs": [
            {
                "key": "collection",
                "label": "Collection",
                "status": runs.JOB_STATUS_STATE.get(latest.status, latest.status) if latest else None,
                "started_at": _iso(latest.started_at) if latest else None,
                "finished_at": _iso(latest.finished_at) if latest else None,
            }
        ],
        "failures_last_7_days": failures_7d,
        "own_credential": own_credential,
        "run_freshness": freshness,
    }


# --- Demo data (issue #8) ---------------------------------------------------
# Explicit admin actions only. Nothing calls these on start-up or on saving
# settings; switching to real data is a deliberate Clear demo data, then a Run.


@router.post("/seed-demo")
async def seed_demo_data(
    reset: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Load the fictional demo tenant. ``reset=true`` reloads it if already loaded."""
    from scripts.demo import RealDataPresent, seed_demo

    try:
        result = await seed_demo(session, reset=reset)
    except RealDataPresent as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result.as_dict()


@router.post("/clear-demo")
async def clear_demo_data(session: AsyncSession = Depends(get_session)) -> dict:
    """Remove every demo-marked row. Real data, settings and accounts are untouched."""
    from scripts.demo import clear_demo

    removed = await clear_demo(session)
    return {"removed": removed, "demo_data": False}
