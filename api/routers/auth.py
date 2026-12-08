"""Authentication routes: password login, current user, and Entra sign-in.

Entra sign-in is run by the app itself (see ``api.oidc``), so it works on any
host rather than only on Azure. The password gate remains the first-run and
break-glass route; administration is otherwise granted by the Entra admin group,
evaluated per request rather than stamped into the token.
"""
from __future__ import annotations

import logging
import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import (
    CurrentUser,
    Roles,
    authenticate_user,
    create_access_token,
    get_current_user,
    get_roles,
)
from api.oidc import (
    STATE_COOKIE,
    STATE_TTL_SECONDS,
    OidcNotConfigured,
    begin_flow,
    complete_flow,
    is_configured,
    is_group_member,
    redirect_uri,
)
from api.schemas import AuthConfigOut, LoginIn, TokenOut, UserOut
from shared.config import settings
from shared.db import get_session
from shared.version import BUILD_DATE, BUILD_TIME
from shared.models import AppConfig

logger = logging.getLogger("api.auth")

router = APIRouter(prefix="/auth", tags=["auth"])

# Cookie is scoped to the sign-in endpoints so it is never sent with API calls.
_COOKIE_PATH = "/auth/oidc"


def _is_https(request: Request) -> bool:
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    return (forwarded or request.url.scheme) == "https"


# Password sign-in throttling. Failures are counted three ways within the window:
#
#   * per username *from one address* (5): stops guessing at an account without
#     letting a stranger lock the real administrator out from somewhere else;
#   * per address (20): stops one source working through many usernames;
#   * per username across all addresses (50): a high ceiling that still caps
#     guessing spread over many addresses.
#
# Kept in memory: a restart clears it, and with several API replicas each counts
# separately — enough to stop guessing, which is the point.
_FAIL_WINDOW = 15 * 60
_MAX_PER_PAIR = 5
_MAX_PER_ADDRESS = 20
_MAX_PER_USER = 50
# Expired entries are only dropped when their own key is looked at, so a flood of
# invented usernames would otherwise accumulate. Sweep once the table gets big.
_PRUNE_AT = 5000
_failures: dict[str, list[float]] = {}


def _client_address(request: Request) -> str:
    """The address the connection really came from, as far as we can tell.

    ``X-Forwarded-For`` is a list that each proxy appends to; everything to the
    left of the entries our own proxies added was written by the client. Taking the
    first entry (as this used to) therefore lets anyone choose the address they are
    counted under. We take the entry ``trusted_proxy_hops`` from the right instead.
    """
    peer = request.client.host if request.client else "unknown"
    hops = settings.trusted_proxy_hops
    if hops <= 0:
        return peer
    parts = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    if len(parts) >= hops:
        return parts[-hops]
    # Fewer entries than proxies we trust: the header didn't come via our proxy.
    return peer


def _recent(key: str, now: float) -> list[float]:
    times = [t for t in _failures.get(key, []) if now - t < _FAIL_WINDOW]
    if times:
        _failures[key] = times
    else:
        _failures.pop(key, None)
    return times


def _prune(now: float) -> None:
    if len(_failures) >= _PRUNE_AT:
        for key in list(_failures):
            _recent(key, now)


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn, request: Request, session: AsyncSession = Depends(get_session)
) -> TokenOut:
    now = time.monotonic()
    _prune(now)
    username = body.username.strip().lower()
    address = _client_address(request)
    pair_key = f"pair:{username}|{address}"
    user_key = f"user:{username}"
    addr_key = f"addr:{address}"
    if (
        len(_recent(pair_key, now)) >= _MAX_PER_PAIR
        or len(_recent(addr_key, now)) >= _MAX_PER_ADDRESS
        or len(_recent(user_key, now)) >= _MAX_PER_USER
    ):
        logger.warning("Sign-in locked for %s from %s", username, address)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-ins. Wait 15 minutes and try again.",
        )
    user = await authenticate_user(session, body.username, body.password)
    if user is None:
        for key in (pair_key, user_key, addr_key):
            _failures.setdefault(key, []).append(now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    _failures.pop(pair_key, None)
    token = create_access_token(user.username, user.role)
    return TokenOut(access_token=token, username=user.username, role=user.role)


@router.get("/config", response_model=AuthConfigOut)
async def auth_config(
    request: Request, session: AsyncSession = Depends(get_session)
) -> AuthConfigOut:
    """Tell the SPA whether Entra sign-in is available, and show the redirect URI.

    The redirect URI is returned even when sign-in is not yet configured, so the
    Settings page can display the exact value to register in Entra.
    """
    cfg = await session.get(AppConfig, 1)
    return AuthConfigOut(
        entra_enabled=is_configured(cfg),
        redirect_uri=redirect_uri(request),
        build_date=BUILD_DATE,
        build_time=BUILD_TIME,
    )


@router.get("/oidc/start")
async def oidc_start(
    request: Request, session: AsyncSession = Depends(get_session)
) -> RedirectResponse:
    """Redirect the browser to Entra to sign in."""
    cfg = await session.get(AppConfig, 1)
    try:
        auth_uri, state = await begin_flow(cfg, request)
    except OidcNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    response = RedirectResponse(auth_uri, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_TTL_SECONDS,
        httponly=True,
        secure=_is_https(request),
        # Lax (not Strict) so the cookie survives the top-level redirect back
        # from Entra; the flow is a GET navigation, so Lax is sufficient.
        samesite="lax",
        path=_COOKIE_PATH,
    )
    return response


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request, session: AsyncSession = Depends(get_session)
) -> RedirectResponse:
    """Complete sign-in and hand the app's own token back to the SPA.

    The token travels in the URL fragment: fragments are never sent to a server,
    so it cannot leak into access logs or a Referer header. The SPA stores it and
    strips it from the address bar immediately.
    """
    cfg = await session.get(AppConfig, 1)
    cookie = request.cookies.get(STATE_COOKIE, "")

    def _fail(message: str) -> RedirectResponse:
        logger.info("Entra sign-in failed: %s", message)
        resp = RedirectResponse(
            f"/#sso_error={quote(message)}", status_code=status.HTTP_302_FOUND
        )
        resp.delete_cookie(STATE_COOKIE, path=_COOKIE_PATH)
        return resp

    if not cookie:
        return _fail("Sign-in session expired. Please try again.")

    try:
        principal = await complete_flow(cfg, cookie, dict(request.query_params))
    except (OidcNotConfigured, ValueError) as exc:
        return _fail(str(exc))

    group_id = (cfg.report_access_group_id if cfg else None) or ""
    if group_id and not await is_group_member(principal, group_id, session):
        return _fail("You are not a member of the group allowed to view this report.")

    # Entra sign-ins are always minted as viewers. Administrator rights are
    # decided per request from the admin group (see api.auth.is_admin), so the
    # role in the token is a floor, never the final word.
    token = create_access_token(
        principal.name,
        "viewer",
        oid=principal.object_id,
        upn=principal.name,
        display_name=principal.display_name,
    )
    response = RedirectResponse(f"/#sso={token}", status_code=status.HTTP_302_FOUND)
    response.delete_cookie(STATE_COOKIE, path=_COOKIE_PATH)
    return response


@router.get("/me", response_model=UserOut)
async def me(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
) -> UserOut:
    """Who is signed in and which of the four roles they hold right now.

    The flags are evaluated on this request (group membership, the manager
    chain), so the UI hides exactly what the server would refuse.
    """
    return UserOut(
        username=user.username,
        role="admin" if roles.is_admin else user.role,
        display_name=user.display_name,
        upn=user.upn,
        is_admin=roles.is_admin,
        is_adoption=roles.is_adoption,
        is_manager=roles.is_manager,
        has_person_view=roles.has_person_view,
    )
