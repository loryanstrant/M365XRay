"""Authentication: JWT issuance and role-based dependencies.

Password gate backed by the ``app_users`` table (bcrypt), plus Entra sign-in
(see :mod:`api.oidc`). Tokens are signed HS256 JWTs carrying the username
(``sub``), the role, and — for Entra sign-ins — the Entra object ID, UPN and
display name so the personal view can filter to the signed-in person and the
UI can greet them by name.

Access follows the four-role model in ``docs/plan/access-model.md``: person,
manager, adoption and admin, each re-checked on every request. Routers gate
on :func:`require_person`, :func:`require_manager`, :func:`require_adoption`
and :func:`require_admin`; object-level scope (whose data) is decided by
:func:`person_in_scope` / :func:`team_members` and the manager chain in
:mod:`api.scope`. Unlike the Cowork Insights sibling, an administrator sees
everything, reporting data included.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.config import settings
from shared.db import get_session
from shared.models import AppConfig, AppUser
from shared.security import verify_password

_ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    username: str
    role: str
    # Present only for Entra sign-ins. The password admin has no directory
    # identity, so there is no "me" to filter their data down to.
    oid: str | None = None
    upn: str | None = None
    # The Entra ``name`` claim. Absent for the password admin, and absent from
    # tokens issued before display names were carried — callers must cope with
    # None rather than assume it is set.
    display_name: str | None = None

    @property
    def has_person_view(self) -> bool:
        """An Entra object ID to scope "me" to. The object ID is the identity
        key (a UPN alone is not), and local accounts never have one."""
        return bool(self.oid)


def create_access_token(
    username: str,
    role: str,
    *,
    oid: str | None = None,
    upn: str | None = None,
    display_name: str | None = None,
) -> str:
    """Issue a signed JWT for the given user."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    payload: dict[str, object] = {"sub": username, "role": role, "exp": expire}
    if oid:
        payload["oid"] = oid
    if upn:
        payload["upn"] = upn
    if display_name:
        payload["name"] = display_name
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGORITHM)


async def authenticate_user(
    session: AsyncSession, username: str, password: str
) -> AppUser | None:
    """Return the user when credentials are valid, else ``None``."""
    user = await session.scalar(
        select(AppUser).where(AppUser.username == username)
    )
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_session),
) -> CurrentUser:
    """Resolve and validate the bearer token into a :class:`CurrentUser`.

    A signed token can't be revoked, so what it claims is re-checked against
    the current state on every request:

    * a local password account must still exist, and its role comes from the
      database, not the token, so deleting or demoting it bites at once;
    * an Entra sign-in must still be in the report-access group, when one is
      set (membership is cached for a few minutes).
    """
    if creds is None or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            creds.credentials, settings.secret_key, algorithms=[_ALGORITHM]
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    username = payload.get("sub")
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token"
        )
    oid = payload.get("oid")
    role = payload.get("role", "viewer")
    if oid:
        # Entra sign-ins are always minted as viewers; anything more comes from
        # the groups, per request. Never trust a role claim beside an oid.
        role = "viewer"
        cfg = await session.get(AppConfig, 1)
        group_id = (cfg.report_access_group_id if cfg else None) or ""
        if group_id:
            from api.oidc import Principal, is_group_member

            principal = Principal(object_id=oid, name=username, groups=[])
            if not await is_group_member(principal, group_id, session):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="You are no longer in the group allowed to use this report.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
    else:
        account = await session.scalar(select(AppUser).where(AppUser.username == username))
        if account is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This account no longer exists.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        role = account.role
    return CurrentUser(
        username=username,
        role=role,
        oid=oid,
        upn=payload.get("upn"),
        display_name=payload.get("name"),
    )




# --------------------------------------------------------------------------- #
# The four roles (docs/plan/access-model.md)
#
#   person   - any Entra sign-in: their own footprint.
#   manager  - derived: the signed-in person has direct reports in the
#              collected manager chain; sees their whole reporting line.
#   adoption - member of the adoption group: organisation-wide views.
#   admin    - member of the admin group, or the local admin: everything.
#
# Every grant is re-evaluated per request. Group checks are cached for a few
# minutes in api.oidc, a token lives for hours, so removing someone from a
# group bites in minutes rather than at their next sign-in. A blank group
# admits nobody, and a failed membership check denies.
# --------------------------------------------------------------------------- #
async def _in_group(user: CurrentUser, group_id: str | None, session: AsyncSession) -> bool:
    """Membership of a configured group. A blank group admits nobody."""
    if not group_id or not user.oid:
        return False
    from api.oidc import Principal, is_group_member

    principal = Principal(object_id=user.oid, name=user.username, groups=[])
    return await is_group_member(principal, group_id, session)


async def is_admin(user: CurrentUser, session: AsyncSession) -> bool:
    """Whether this user administers the app.

    True for a local password account whose ``app_users`` row carries the admin
    role (the break-glass path, which must not depend on the group it is used to
    configure), and for members of the configured Entra admin group. An unset
    admin group grants admin to nobody. :func:`get_current_user` has already
    replaced a local account's token role with its current database role.
    """
    if user.role == "admin" and not user.oid:
        return True
    cfg = await session.get(AppConfig, 1)
    return await _in_group(user, cfg.admin_group_id if cfg else None, session)


async def is_adoption(user: CurrentUser, session: AsyncSession) -> bool:
    """Whether this user sees the organisation-wide views. Admin implies it."""
    if await is_admin(user, session):
        return True
    cfg = await session.get(AppConfig, 1)
    return await _in_group(user, cfg.adoption_group_id if cfg else None, session)


async def is_manager(user: CurrentUser, session: AsyncSession) -> bool:
    """Whether the signed-in person has at least one direct report.

    Local password accounts have no directory identity, so they are never
    managers. Until the ``users`` table is collected (phase 1) nobody is.
    """
    if not user.oid:
        return False
    from api import scope

    return await scope.has_direct_reports(session, user.oid)


class Roles(BaseModel):
    """What the signed-in user may see, resolved once per request."""

    is_admin: bool = False
    is_adoption: bool = False
    is_manager: bool = False
    # An Entra identity to scope a personal view to. Never true for a local
    # password account, which has no "me" in the directory.
    has_person_view: bool = False


async def resolve_roles(user: CurrentUser, session: AsyncSession) -> Roles:
    admin = await is_admin(user, session)
    return Roles(
        is_admin=admin,
        is_adoption=admin or await is_adoption(user, session),
        is_manager=await is_manager(user, session),
        has_person_view=user.has_person_view,
    )


async def get_roles(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Roles:
    """Dependency form of :func:`resolve_roles`.

    FastAPI caches a dependency within one request, so a route and its
    router's guard share one evaluation rather than checking groups twice.
    """
    return await resolve_roles(user, session)


async def effective_role(user: CurrentUser, session: AsyncSession) -> str:
    """The role label the UI shows: ``admin`` when the admin group says so.

    The token's own role claim is not enough: an Entra sign-in is always issued
    as a viewer, and admin is decided per request from group membership.
    """
    return "admin" if await is_admin(user, session) else user.role


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def require_person(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
) -> CurrentUser:
    """Routes about "me": they need a directory identity to be about.

    Admins with an Entra identity pass like anyone else; the local admin does
    not, because there is no directory user behind it.
    """
    if not roles.has_person_view:
        raise _forbidden(
            "Personal views need a Microsoft sign-in. Local accounts have no directory identity."
        )
    return user


async def require_manager(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
) -> CurrentUser:
    """Team routes: managers see their own line; adoption and admin see any."""
    if not (roles.is_manager or roles.is_adoption):
        raise _forbidden("Team views are for people with direct reports.")
    return user


async def require_adoption(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
) -> CurrentUser:
    """Organisation-wide views. Admin implies adoption."""
    if not roles.is_adoption:
        raise _forbidden(
            "Organisation-wide reporting is limited to an approved group. "
            "Ask your administrator if you need access."
        )
    return user


async def require_admin(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
) -> CurrentUser:
    """Administration, security pages, Settings and Run history."""
    if not roles.is_admin:
        raise _forbidden("Admin role required")
    return user


# --------------------------------------------------------------------------- #
# Object scope: whose data this user may see
# --------------------------------------------------------------------------- #
async def team_members(
    user: CurrentUser,
    roles: Roles,
    session: AsyncSession,
    *,
    manager_id: str | None = None,
    direct_only: bool = False,
) -> set[str]:
    """The reporting line a team view shows.

    With no ``manager_id`` (or the caller's own), the caller's own line. Another
    manager's line is open to adoption and admin only; for anyone else it is
    out of scope and raises 404, as if that manager did not exist.
    """
    from api import scope

    if manager_id is None or manager_id == user.oid:
        return await scope.reporting_line(session, user.oid, direct_only=direct_only)
    if not roles.is_adoption:
        raise scope.not_found()
    return await scope.reporting_line(session, manager_id, direct_only=direct_only)


async def person_in_scope(
    user: CurrentUser, roles: Roles, session: AsyncSession, person_id: str
) -> bool:
    """Whether this user may see one person's footprint.

    Themselves; anyone in their reporting line; anyone at all for adoption and
    admin (adoption sees any manager's team, admin sees everything).
    """
    from api import scope

    if roles.is_adoption:
        return True
    if not user.oid:
        return False
    if person_id == user.oid:
        return True
    return person_id in await scope.reporting_line(session, user.oid)


async def require_person_in_scope(
    user: CurrentUser, roles: Roles, session: AsyncSession, person_id: str
) -> str:
    """Return ``person_id`` when visible, else raise 404 - never 403, so an
    object outside your scope is indistinguishable from one that is not there."""
    from api import scope

    if not await person_in_scope(user, roles, session, person_id):
        raise scope.not_found()
    return person_id


__all__ = [
    "CurrentUser",
    "Roles",
    "authenticate_user",
    "create_access_token",
    "effective_role",
    "get_current_user",
    "get_roles",
    "get_session",
    "is_admin",
    "is_adoption",
    "is_manager",
    "person_in_scope",
    "require_admin",
    "require_adoption",
    "require_manager",
    "require_person",
    "require_person_in_scope",
    "resolve_roles",
    "team_members",
]
