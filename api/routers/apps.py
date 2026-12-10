"""Apps read routes (issues #25, #26, #27): app registrations, service principals
and the App 360 page.

Mounted under ``/admin/apps`` — never ``/apps``, which is a SPA route. The whole
router is **admin only** (credentials, permissions and consent are security
data, ``docs/plan/access-model.md``): the role is checked on the server for every
request; the front end only hides the pages.

* ``GET /admin/apps/registrations`` (+ ``/summary``) — app registrations: credential
  expiry, owners, last sign-in.
* ``GET /admin/apps/service-principals`` (+ ``/summary``) — service principals:
  publisher, risk flags, last sign-in.
* ``GET /admin/apps/{app_id}`` — the App 360: registration and service principal
  together, joined on the client ID (``appId``).

Lists page, sort and filter on the server. Permission names come from the
collectors (tenant definitions, then the ``reference.permissions`` catalogue);
an unnamed permission shows as its ID.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.permission_catalogue import load_catalogue
from shared.app_models import (
    AppCredentialSignIn,
    Application,
    ApplicationCredential,
    ApplicationOwner,
    ApplicationPermission,
    AppSignInActivity,
    DelegatedGrant,
    ServicePrincipal,
    ServicePrincipalAppRole,
    ServicePrincipalOwner,
)
from shared.app_risk import (
    credential_status,
    normalise_guid,
    permission_risk,
    risk_level,
    split_scopes,
)
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.threshold_settings import load_thresholds
from shared.thresholds import APP_CREDENTIAL_WARN_DAYS, APP_UNUSED_DAYS
from shared.user_models import User

APPS_ID = "entra.applications"
SPS_ID = "entra.service_principals"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"
MAX_PAGE_SIZE = 500
PORTAL = "https://entra.microsoft.com/#view"

router = APIRouter(prefix="/admin/apps", tags=["admin"], dependencies=[Depends(require_admin)])

CredentialState = Literal["none", "expired", "expiring", "valid"]
Order = Literal["asc", "desc"]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _status(session: AsyncSession, collector_id: str) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == collector_id)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
    state = await session.get(CollectorState, collector_id)
    return {
        "collector": collector_id,
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
    }


async def _sign_in_status(session: AsyncSession) -> dict[str, Any]:
    """Whether the sign-in reports were read (the service principals run says so)."""
    run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == SPS_ID, CollectorRun.status.in_(("succeeded", "partial")))
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
    det = run.detail if run is not None and isinstance(run.detail, dict) else {}
    info = det.get("sign_in_activity") if isinstance(det.get("sign_in_activity"), dict) else None
    if info is None:
        any_row = await session.scalar(select(AppSignInActivity.app_id).limit(1))
        return {"available": any_row is not None,
                "reason": None if any_row else "Service principals hasn't been run yet."}
    return {"available": bool(info.get("collected")), "reason": info.get("reason")}


def _sorted(col, order: str):
    return (col.desc() if order == "desc" else col.asc()).nulls_last()


def _like(q: str) -> str:
    return f"%{q.strip().lower()}%"


# ---------------------------------------------------------------------------
# App registrations
# ---------------------------------------------------------------------------
def _cred_state_cond(state: str, now: datetime, warn_days: int = APP_CREDENTIAL_WARN_DAYS):
    """The SQL twin of :func:`shared.app_risk.credential_status` (same boundaries)."""
    latest = Application.credentials_latest_expiry
    nxt = Application.credentials_next_expiry
    warn = now + timedelta(days=warn_days)
    soonest = case((nxt.is_not(None) & (nxt >= now) & (nxt <= latest), nxt), else_=latest)
    return {
        "none": latest.is_(None),
        "expired": latest < now,
        "expiring": (latest >= now) & (soonest < warn),
        "valid": (latest >= now) & (soonest >= warn),
    }[state]


def _reg_base(query: Select) -> Select:
    return (query.select_from(Application)
            .outerjoin(AppSignInActivity, AppSignInActivity.app_id == Application.app_id)
            .where(Application.deleted_at.is_(None)))


def _reg_filters(query: Select, *, q, credential_state, owners, audience, risk, now: datetime,
                 concern: str | None = None, warn_days: int = APP_CREDENTIAL_WARN_DAYS) -> Select:
    if concern:
        query = query.where(Application.id.in_(concern_ids(concern)))
    if q:
        like = _like(q)
        query = query.where(or_(
            func.lower(Application.display_name).like(like),
            func.lower(Application.app_id).like(like),
            func.lower(Application.publisher_domain).like(like),
        ))
    if credential_state:
        query = query.where(_cred_state_cond(credential_state, now, warn_days))
    if owners == "none":
        query = query.where(Application.owner_count == 0)
    elif owners == "has":
        query = query.where(Application.owner_count > 0)
    if audience:
        query = query.where(Application.sign_in_audience == audience)
    if risk == "all":
        query = query.where(Application.required_has_all.is_(True))
    elif risk == "write":
        query = query.where(Application.required_has_write.is_(True))
    elif risk == "any":
        query = query.where(or_(Application.required_has_all.is_(True),
                                Application.required_has_write.is_(True)))
    return query


_REG_SORTS = {
    "display_name": func.lower(Application.display_name),
    "created_date_time": Application.created_date_time,
    "credentials_latest_expiry": Application.credentials_latest_expiry,
    "owner_count": Application.owner_count,
    "last_sign_in": AppSignInActivity.last_sign_in_date_time,
    "required_permission_count": Application.required_permission_count,
    "sign_in_audience": Application.sign_in_audience,
}
RegSort = Literal["display_name", "created_date_time", "credentials_latest_expiry", "owner_count",
                  "last_sign_in", "required_permission_count", "sign_in_audience"]


async def _owner_names(
    session: AsyncSession, model, key: str, ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    if not ids:
        return {}
    col = getattr(model, key)
    rows = (await session.scalars(
        select(model).where(col.in_(ids), model.deleted_at.is_(None))
        .order_by(model.display_name.asc().nulls_last(), model.owner_id))).all()
    known = set((await session.scalars(
        select(User.id).where(User.id.in_({r.owner_id for r in rows}), User.deleted_at.is_(None))
    )).all()) if rows else set()
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(getattr(r, key), []).append({
            "id": r.owner_id, "type": r.owner_type, "display_name": r.display_name,
            "user_principal_name": r.user_principal_name,
            "linkable": r.owner_type == "user" and r.owner_id in known,
        })
    return out


def _reg_item(a: Application, last_sign_in: datetime | None, owners: list[dict[str, Any]],
              has_sp: bool, now: datetime, warn_days: int = APP_CREDENTIAL_WARN_DAYS) -> dict[str, Any]:
    return {
        "id": a.id,
        "app_id": a.app_id,
        "display_name": a.display_name,
        "publisher_domain": a.publisher_domain,
        "verified_publisher_name": a.verified_publisher_name,
        "sign_in_audience": a.sign_in_audience,
        "created_date_time": _iso(a.created_date_time),
        "password_credential_count": a.password_credential_count,
        "key_credential_count": a.key_credential_count,
        "credentials_latest_expiry": _iso(a.credentials_latest_expiry),
        "credentials_next_expiry": _iso(a.credentials_next_expiry),
        "credential_state": credential_status(_aware(a.credentials_latest_expiry), now=now,
                                              warn_days=warn_days,
                                              next_end=_aware(a.credentials_next_expiry)),
        "owner_count": a.owner_count,
        "owners": owners,
        "last_sign_in_date_time": _iso(last_sign_in),
        "required_permission_count": a.required_permission_count,
        "required_has_all": a.required_has_all,
        "required_has_write": a.required_has_write,
        "has_service_principal": has_sp,
        "demo": a.id.startswith(_DEMO_GUID_PREFIX),
    }


@router.get("/registrations")
async def list_registrations(
    q: str | None = Query(None, description="Search name, client ID and publisher domain"),
    credential_state: CredentialState | None = None,
    owners: Literal["none", "has"] | None = None,
    audience: str | None = None,
    risk: Literal["all", "write", "any"] | None = None,
    concern: str | None = Depends(concern_filter),
    sort: RegSort = "display_name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    now = _now()
    t = await load_thresholds(session)
    f = dict(q=q, credential_state=credential_state, owners=owners, audience=audience, risk=risk, now=now,
             concern=concern, warn_days=t.app_credential_warn_days)
    total = await session.scalar(_reg_filters(_reg_base(select(func.count())), **f)) or 0
    rows = (await session.execute(
        _reg_filters(_reg_base(select(Application, AppSignInActivity.last_sign_in_date_time)), **f)
        .order_by(_sorted(_REG_SORTS[sort], order), Application.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    owners_by = await _owner_names(session, ApplicationOwner, "application_id", [a.id for a, _ in rows])
    with_sp = set((await session.scalars(
        select(ServicePrincipal.app_id).where(
            ServicePrincipal.app_id.in_([a.app_id for a, _ in rows if a.app_id]),
            ServicePrincipal.deleted_at.is_(None)))).all()) if rows else set()
    return {
        "items": [_reg_item(a, ls, owners_by.get(a.id, []), a.app_id in with_sp, now,
                            t.app_credential_warn_days) for a, ls in rows],
        "total": total, "page": page, "page_size": page_size,
        "sign_in_activity": await _sign_in_status(session),
        "freshness": await _status(session, APPS_ID),
    }


@router.get("/registrations/summary")
async def registrations_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    now = _now()
    base = _reg_base(select(func.count()))
    t = await load_thresholds(session)
    states = {s: await session.scalar(base.where(_cred_state_cond(s, now, t.app_credential_warn_days))) or 0
              for s in ("none", "expired", "expiring", "valid")}
    audiences = (await session.execute(
        _reg_base(select(Application.sign_in_audience, func.count()))
        .group_by(Application.sign_in_audience).order_by(Application.sign_in_audience))).all()
    return {
        "totals": {
            "registrations": await session.scalar(base) or 0,
            "without_owner": await session.scalar(base.where(Application.owner_count == 0)) or 0,
            "owners_not_read": await session.scalar(base.where(Application.owner_count.is_(None))) or 0,
            "high_privilege": await session.scalar(base.where(
                Application.required_has_all.is_(True), Application.required_has_write.is_(True))) or 0,
        },
        "credential_states": states,
        "audiences": [{"audience": a, "count": n} for a, n in audiences],
        "thresholds": {"warn_days": t.app_credential_warn_days},
        "sign_in_activity": await _sign_in_status(session),
        "freshness": await _status(session, APPS_ID),
    }


# ---------------------------------------------------------------------------
# Service principals
# ---------------------------------------------------------------------------
SpSort = Literal["display_name", "publisher", "service_principal_type", "owner_count", "app_role_count",
                 "delegated_grant_count", "risk", "last_sign_in", "created_date_time"]
_RISK_RANK = case(
    (ServicePrincipal.has_all_scope & ServicePrincipal.has_write_scope, 2),
    (ServicePrincipal.has_all_scope | ServicePrincipal.has_write_scope, 1), else_=0)
_PUBLISHER = func.lower(func.coalesce(
    ServicePrincipal.verified_publisher_name, ServicePrincipal.publisher_name,
    case((ServicePrincipal.publisher_kind == "microsoft", "Microsoft"), else_=None)))
_SP_SORTS = {
    "display_name": func.lower(ServicePrincipal.display_name),
    "publisher": _PUBLISHER,
    "service_principal_type": ServicePrincipal.service_principal_type,
    "owner_count": ServicePrincipal.owner_count,
    "app_role_count": ServicePrincipal.app_role_count,
    "delegated_grant_count": ServicePrincipal.delegated_grant_count,
    "risk": _RISK_RANK,
    "last_sign_in": AppSignInActivity.last_sign_in_date_time,
    "created_date_time": ServicePrincipal.created_date_time,
}


def _sp_base(query: Select) -> Select:
    return (query.select_from(ServicePrincipal)
            .outerjoin(AppSignInActivity, AppSignInActivity.app_id == ServicePrincipal.app_id)
            .where(ServicePrincipal.deleted_at.is_(None)))


def _sp_filters(query: Select, *, q, publisher, sp_type, risk, activity, enabled, now: datetime,
                concern: str | None = None, unused_days: int = APP_UNUSED_DAYS) -> Select:
    if concern:
        query = query.where(ServicePrincipal.id.in_(concern_ids(concern)))
    if q:
        like = _like(q)
        query = query.where(or_(
            func.lower(ServicePrincipal.display_name).like(like),
            func.lower(ServicePrincipal.app_id).like(like),
            func.lower(ServicePrincipal.verified_publisher_name).like(like),
            func.lower(ServicePrincipal.publisher_name).like(like),
        ))
    if publisher:
        query = query.where(ServicePrincipal.publisher_kind == publisher)
    if sp_type:
        query = query.where(ServicePrincipal.service_principal_type == sp_type)
    if risk == "all":
        query = query.where(ServicePrincipal.has_all_scope.is_(True))
    elif risk == "write":
        query = query.where(ServicePrincipal.has_write_scope.is_(True))
    elif risk == "high":
        query = query.where(ServicePrincipal.has_all_scope.is_(True),
                            ServicePrincipal.has_write_scope.is_(True))
    elif risk == "none":
        query = query.where(ServicePrincipal.has_all_scope.is_(False),
                            ServicePrincipal.has_write_scope.is_(False))
    last = AppSignInActivity.last_sign_in_date_time
    cutoff = now - timedelta(days=unused_days)
    if activity == "active":
        query = query.where(last > cutoff)
    elif activity == "unused":
        query = query.where(last <= cutoff)
    elif activity == "never":
        query = query.where(last.is_(None))
    if enabled is not None:
        query = query.where(ServicePrincipal.account_enabled.is_(enabled))
    return query


def _activity(last: datetime | None, available: bool, now: datetime,
              unused_days: int = APP_UNUSED_DAYS) -> str:
    if last is None:
        return "never" if available else "unknown"
    return "active" if _aware(last) > now - timedelta(days=unused_days) else "unused"


def _sp_item(s: ServicePrincipal, last: datetime | None, owners: list[dict[str, Any]],
             has_app: bool, available: bool, now: datetime,
             unused_days: int = APP_UNUSED_DAYS) -> dict[str, Any]:
    return {
        "id": s.id,
        "app_id": s.app_id,
        "display_name": s.display_name,
        "service_principal_type": s.service_principal_type,
        "account_enabled": s.account_enabled,
        "publisher_kind": s.publisher_kind,
        "publisher": s.verified_publisher_name or s.publisher_name
        or ("Microsoft" if s.publisher_kind == "microsoft" else None),
        "verified_publisher": bool(s.verified_publisher_name),
        "created_date_time": _iso(s.created_date_time),
        "owner_count": s.owner_count,
        "owners": owners,
        "app_role_count": s.app_role_count,
        "delegated_grant_count": s.delegated_grant_count,
        "has_all_scope": s.has_all_scope,
        "has_write_scope": s.has_write_scope,
        "risk": risk_level(bool(s.has_all_scope), bool(s.has_write_scope)),
        "credential_count": s.credential_count,
        "credentials_latest_expiry": _iso(s.credentials_latest_expiry),
        "last_sign_in_date_time": _iso(last),
        "activity": _activity(last, available, now, unused_days),
        "has_registration": has_app,
        "demo": s.id.startswith(_DEMO_GUID_PREFIX),
    }


@router.get("/service-principals")
async def list_service_principals(
    q: str | None = Query(None, description="Search name, client ID and publisher"),
    publisher: Literal["microsoft", "this_tenant", "other_tenant", "unknown"] | None = None,
    type: str | None = None,
    risk: Literal["all", "write", "high", "none"] | None = None,
    activity: Literal["active", "unused", "never"] | None = None,
    enabled: bool | None = None,
    concern: str | None = Depends(concern_filter),
    sort: SpSort = "display_name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    now = _now()
    t = await load_thresholds(session)
    f = dict(q=q, publisher=publisher, sp_type=type, risk=risk, activity=activity,
             enabled=enabled, now=now, concern=concern, unused_days=t.app_unused_days)
    total = await session.scalar(_sp_filters(_sp_base(select(func.count())), **f)) or 0
    rows = (await session.execute(
        _sp_filters(_sp_base(select(ServicePrincipal, AppSignInActivity.last_sign_in_date_time)), **f)
        .order_by(_sorted(_SP_SORTS[sort], order), ServicePrincipal.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    owners_by = await _owner_names(session, ServicePrincipalOwner, "service_principal_id",
                                   [s.id for s, _ in rows])
    with_app = set((await session.scalars(
        select(Application.app_id).where(
            Application.app_id.in_([s.app_id for s, _ in rows if s.app_id]),
            Application.deleted_at.is_(None)))).all()) if rows else set()
    sign_in = await _sign_in_status(session)
    return {
        "items": [_sp_item(s, ls, owners_by.get(s.id, []), s.app_id in with_app,
                           sign_in["available"], now, t.app_unused_days) for s, ls in rows],
        "total": total, "page": page, "page_size": page_size,
        "sign_in_activity": sign_in,
        "freshness": await _status(session, SPS_ID),
    }


@router.get("/service-principals/summary")
async def service_principals_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    now = _now()
    base = _sp_base(select(func.count()))
    kinds = dict((await session.execute(
        _sp_base(select(ServicePrincipal.publisher_kind, func.count()))
        .group_by(ServicePrincipal.publisher_kind))).all())
    types = (await session.execute(
        _sp_base(select(ServicePrincipal.service_principal_type, func.count()))
        .group_by(ServicePrincipal.service_principal_type)
        .order_by(ServicePrincipal.service_principal_type))).all()
    third_party = ServicePrincipal.publisher_kind != "microsoft"
    t = await load_thresholds(session)
    cutoff = now - timedelta(days=t.app_unused_days)
    return {
        "totals": {
            "service_principals": await session.scalar(base) or 0,
            "microsoft": int(kinds.get("microsoft", 0)),
            "third_party_all_scope": await session.scalar(
                base.where(third_party, ServicePrincipal.has_all_scope.is_(True))) or 0,
            "third_party_write": await session.scalar(
                base.where(third_party, ServicePrincipal.has_write_scope.is_(True))) or 0,
            "high_privilege": await session.scalar(base.where(
                third_party, ServicePrincipal.has_all_scope.is_(True),
                ServicePrincipal.has_write_scope.is_(True))) or 0,
            "unused": await session.scalar(
                base.where(AppSignInActivity.last_sign_in_date_time <= cutoff)) or 0,
            "delegated_grants": await session.scalar(
                select(func.count()).select_from(DelegatedGrant)
                .where(DelegatedGrant.deleted_at.is_(None))) or 0,
        },
        "publishers": [{"kind": k, "count": int(kinds.get(k, 0))}
                       for k in ("microsoft", "this_tenant", "other_tenant", "unknown")],
        "types": [{"type": t, "count": n} for t, n in types],
        "thresholds": {"unused_days": t.app_unused_days},
        "sign_in_activity": await _sign_in_status(session),
        "freshness": await _status(session, SPS_ID),
    }


# ---------------------------------------------------------------------------
# App 360
# ---------------------------------------------------------------------------
def _portal_links(app_id: str, reg_id: str | None, sp_id: str | None) -> dict[str, str | None]:
    return {
        "registration": f"{PORTAL}/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Overview/appId/{app_id}"
        if reg_id else None,
        "enterprise_app": f"{PORTAL}/Microsoft_AAD_IAM/ManagedAppMenuBlade/~/Overview/objectId/{sp_id}/appId/{app_id}"
        if sp_id else None,
    }


def _credentials(rows, used, now: datetime,
                 warn_days: int = APP_CREDENTIAL_WARN_DAYS) -> list[dict[str, Any]]:
    out = []
    for c in rows:
        end = _aware(c.end_date_time)
        u = used.get(c.key_id)
        out.append({
            "key_id": c.key_id, "kind": c.kind, "display_name": c.display_name,
            "start_date_time": _iso(c.start_date_time), "end_date_time": _iso(c.end_date_time),
            "state": "expired" if end and end < now else
                     "expiring" if end and end < now + timedelta(days=warn_days) else "valid",
            "last_sign_in_date_time": _iso(u.last_sign_in_date_time) if u else None,
        })
    return out


@router.get("/{app_id}")
async def app_360(app_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The registration and service principal for one client ID, together."""
    aid = normalise_guid(app_id)
    if not aid or len(aid) != 36:
        raise HTTPException(404, "App not found")
    now = _now()
    t = await load_thresholds(session)
    reg = await session.scalar(
        select(Application).where(Application.app_id == aid, Application.deleted_at.is_(None)))
    sp = await session.scalar(
        select(ServicePrincipal).where(ServicePrincipal.app_id == aid, ServicePrincipal.deleted_at.is_(None)))
    if reg is None and sp is None:
        raise HTTPException(404, "App not found")
    sign_in_status = await _sign_in_status(session)
    activity = await session.get(AppSignInActivity, aid)
    last = activity.last_sign_in_date_time if activity else None

    used = {r.key_id: r for r in (await session.scalars(
        select(AppCredentialSignIn).where(AppCredentialSignIn.app_id == aid,
                                          AppCredentialSignIn.deleted_at.is_(None)))).all()}
    credentials = _credentials((await session.scalars(
        select(ApplicationCredential)
        .where(ApplicationCredential.application_id == reg.id, ApplicationCredential.deleted_at.is_(None))
        .order_by(ApplicationCredential.end_date_time.desc().nulls_last()))).all(), used, now,
        t.app_credential_warn_days) if reg else []

    owners = {
        "registration": (await _owner_names(session, ApplicationOwner, "application_id", [reg.id])
                         ).get(reg.id, []) if reg else [],
        "service_principal": (await _owner_names(session, ServicePrincipalOwner, "service_principal_id",
                                                 [sp.id])).get(sp.id, []) if sp else [],
    }

    requested = (await session.scalars(
        select(ApplicationPermission).where(ApplicationPermission.application_id == reg.id,
                                            ApplicationPermission.deleted_at.is_(None)))).all() if reg else []
    roles = (await session.scalars(
        select(ServicePrincipalAppRole).where(ServicePrincipalAppRole.principal_id == sp.id,
                                              ServicePrincipalAppRole.deleted_at.is_(None)))).all() if sp else []
    grants = (await session.scalars(
        select(DelegatedGrant).where(DelegatedGrant.client_id == sp.id,
                                     DelegatedGrant.deleted_at.is_(None)))).all() if sp else []
    resource_app_ids = {p.resource_app_id for p in requested}
    resource_sp_ids = {r.resource_id for r in roles} | {g.resource_id for g in grants if g.resource_id}
    res_sps = {r.id: r for r in (await session.scalars(select(ServicePrincipal).where(
        or_(ServicePrincipal.app_id.in_(resource_app_ids or {""}),
            ServicePrincipal.id.in_(resource_sp_ids or {""})),
        ServicePrincipal.deleted_at.is_(None)))).all()}
    app_to_sp = {r.app_id: r for r in res_sps.values()}

    permissions: dict[tuple[str, str, str], dict[str, Any]] = {}

    def entry(resource_app_id, resource_name, name, pid, kind) -> dict[str, Any]:
        key = (resource_app_id or "", (name or pid or "").lower(), kind)
        return permissions.setdefault(key, {
            "resource_app_id": resource_app_id, "resource": resource_name, "permission_id": pid,
            "name": name, "kind": kind, "requested": False, "granted": False,
            "is_all": False, "is_write": False})

    # The permission catalogue (reference.permissions, #23) names what the tenant's own
    # resource service principals could not; the stored name always wins.
    catalogue = await load_catalogue(session)

    for p in requested:
        res = app_to_sp.get(p.resource_app_id)
        name, is_all, is_write = p.permission_name, p.is_all, p.is_write
        if not name:
            info = catalogue.resolve(p.resource_app_id, p.permission_id, p.kind)
            if info.known and info.value:
                name, is_all, is_write = info.value, info.is_broad_scope, info.is_write
        e = entry(p.resource_app_id,
                  (res.display_name if res else None) or catalogue.resource_name(p.resource_app_id),
                  name, p.permission_id, p.kind)
        e.update(requested=True, is_all=is_all, is_write=is_write)
    for r in roles:
        res = res_sps.get(r.resource_id)
        e = entry(res.app_id if res else None,
                  r.resource_display_name or (res.display_name if res else None),
                  r.permission_name, r.app_role_id, "Role")
        e.update(granted=True, is_all=r.is_all, is_write=r.is_write)
    granted_scopes: set[tuple[str | None, str]] = set()
    for g in grants:
        res = res_sps.get(g.resource_id) if g.resource_id else None
        for scope in split_scopes(g.scope):
            granted_scopes.add((res.app_id if res else None, scope.lower()))
            e = entry(res.app_id if res else None, res.display_name if res else None, scope, None, "Scope")
            is_all, is_write = permission_risk(scope)
            e.update(granted=True, is_all=is_all, is_write=is_write)
    # A requested delegated permission is granted when a tenant grant names it.
    for e in permissions.values():
        if e["requested"] and e["kind"] == "Scope" and e["name"]:
            e["granted"] = (e["resource_app_id"], e["name"].lower()) in granted_scopes
    perm_list = sorted(permissions.values(), key=lambda e: (
        (e["resource"] or "").lower(), e["kind"], (e["name"] or e["permission_id"] or "").lower()))

    user_ids = {g.principal_id for g in grants if g.principal_id}
    users = {u.id: u for u in (await session.scalars(
        select(User).where(User.id.in_(user_ids or {""}), User.deleted_at.is_(None)))).all()}
    grant_list = []
    for g in sorted(grants, key=lambda g: g.id):
        res = res_sps.get(g.resource_id) if g.resource_id else None
        u = users.get(g.principal_id) if g.principal_id else None
        grant_list.append({
            "id": g.id, "resource": res.display_name if res else None, "resource_id": g.resource_id,
            "consent_type": g.consent_type, "principal_id": g.principal_id,
            "principal": (u.display_name or u.user_principal_name) if u else None,
            "principal_linkable": u is not None,
            "scopes": split_scopes(g.scope), "is_all": g.is_all, "is_write": g.is_write,
        })

    sp_item = None
    if sp is not None:
        sp_item = _sp_item(sp, last, owners["service_principal"], reg is not None,
                           sign_in_status["available"], now, t.app_unused_days)
        sp_item.update({"app_owner_organization_id": sp.app_owner_organization_id,
                        "homepage": sp.homepage,
                        "app_role_assignment_required": sp.app_role_assignment_required,
                        "sign_in_audience": sp.sign_in_audience, "tags": sp.tags or []})
    reg_item = (_reg_item(reg, last, owners["registration"], sp is not None, now,
                          t.app_credential_warn_days) if reg else None)
    risk = (risk_level(bool(sp.has_all_scope), bool(sp.has_write_scope)) if sp else
            risk_level(bool(reg and reg.required_has_all), bool(reg and reg.required_has_write)))
    return {
        "app_id": aid,
        "display_name": (reg.display_name if reg else None) or (sp.display_name if sp else None),
        "registration": reg_item,
        "service_principal": sp_item,
        "credentials": credentials,
        "owners": owners,
        "permissions": perm_list,
        "grants": grant_list,
        "sign_in": {
            "available": sign_in_status["available"], "reason": sign_in_status["reason"],
            "last": _iso(last),
            "delegated_client": _iso(activity.delegated_client_last_sign_in) if activity else None,
            "delegated_resource": _iso(activity.delegated_resource_last_sign_in) if activity else None,
            "app_client": _iso(activity.app_client_last_sign_in) if activity else None,
            "app_resource": _iso(activity.app_resource_last_sign_in) if activity else None,
            "unused_days": t.app_unused_days,
        },
        "risk": risk,
        "portal": _portal_links(aid, reg.id if reg else None, sp.id if sp else None),
        "freshness": {"applications": await _status(session, APPS_ID),
                      "service_principals": await _status(session, SPS_ID)},
        "demo": bool((reg and reg.id.startswith(_DEMO_GUID_PREFIX))
                     or (sp and sp.id.startswith(_DEMO_GUID_PREFIX))),
    }


__all__ = ["router"]
