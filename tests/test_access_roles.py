"""Who sees what: the four-role model (docs/plan/access-model.md).

person   - any Entra sign-in; their own footprint only.
manager  - derived from the manager chain; their whole reporting line.
adoption - the adoption group; organisation views, never administration.
admin    - the admin group or the local admin; everything.

The audience routers are empty until phase 1, so these tests mount probe routes
behind the *same* router dependencies (copied from ``api.routers.audience``) on
a test app, alongside the real auth and admin routers.
"""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from api import scope
from api.auth import (
    CurrentUser,
    Roles,
    create_access_token,
    get_current_user,
    get_roles,
    require_person_in_scope,
    team_members,
)
from api.routers import admin as admin_routes
from api.routers import audience
from api.routers import auth as auth_routes
from shared.crypto import encrypt
from shared.db import SessionLocal, get_session
from shared.models import AppConfig, AppUser, CollectionRun
from shared.security import hash_password

ADMINS = "admins-group"
ADOPTION = "adoption-group"

# Fictional reporting line: mgr -> (lead, solo); lead -> (dev).
CHART = {"lead": "mgr", "solo": "mgr", "dev": "lead"}

ADMIN_PATHS = ("/admin/config", "/admin/status", "/admin/overview", "/admin/run-history")


def _probe_app() -> FastAPI:
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.include_router(admin_routes.router)

    person = APIRouter(prefix="/me", dependencies=audience.person_router.dependencies)

    @person.get("/footprint")
    async def footprint(user: CurrentUser = Depends(get_current_user)) -> dict:
        # "Me" comes from the session, never from the request.
        return {"id": user.oid}

    @person.get("/people/{person_id}")
    async def person_card(
        person_id: str,
        user: CurrentUser = Depends(get_current_user),
        roles: Roles = Depends(get_roles),
        session: AsyncSession = Depends(get_session),
    ) -> dict:
        return {"id": await require_person_in_scope(user, roles, session, person_id)}

    team = APIRouter(prefix="/team", dependencies=audience.manager_router.dependencies)

    @team.get("/members")
    async def members(
        manager_id: str | None = None,
        direct_only: bool = False,
        user: CurrentUser = Depends(get_current_user),
        roles: Roles = Depends(get_roles),
        session: AsyncSession = Depends(get_session),
    ) -> list[str]:
        return sorted(
            await team_members(
                user, roles, session, manager_id=manager_id, direct_only=direct_only
            )
        )

    org = APIRouter(prefix="/org", dependencies=audience.adoption_router.dependencies)

    @org.get("/ping")
    async def ping() -> dict:
        return {"ok": True}

    for r in (person, team, org):
        app.include_router(r)
    return app


class _Chart:
    async def __call__(self, session, manager_ids):
        return {u for u, m in CHART.items() if m in set(manager_ids)}


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc

    members = {
        ADMINS: {"adm-oid"},
        ADOPTION: {"adopt-oid", "lead"},
    }

    async def _member(principal, group_id, session):
        return principal.object_id in members.get(group_id, set())

    monkeypatch.setattr(oidc, "is_group_member", _member)
    scope.set_provider(_Chart())
    transport = httpx.ASGITransport(app=_probe_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    scope.set_provider(None)


async def _world(*, adoption: str | None = ADOPTION, admins: str | None = ADMINS) -> None:
    async with SessionLocal() as s:
        s.add(
            AppConfig(
                id=1,
                admin_group_id=admins,
                adoption_group_id=adoption,
                org_display_name="Contoso",
            )
        )
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add(AppUser(username="viewer", password_hash=hash_password("pw"), role="viewer"))
        s.add(CollectionRun(job_name="scheduled", status="failed", stats={"error": "boom"}))
        await s.commit()


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _local(client: httpx.AsyncClient, username: str) -> dict[str, str]:
    r = await client.post("/auth/login", json={"username": username, "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _me(client, headers) -> dict:
    r = await client.get("/auth/me", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _flags(me: dict) -> tuple[bool, bool, bool, bool]:
    return (me["is_admin"], me["is_adoption"], me["is_manager"], me["has_person_view"])


async def _status(client, path, headers) -> int:
    return (await client.get(path, headers=headers)).status_code


# --------------------------------------------------------------------------- #
# /auth/me contract
# --------------------------------------------------------------------------- #
async def test_auth_me_carries_exactly_the_contract_fields(client):
    await _world()
    me = await _me(client, _as("person-oid"))
    assert set(me) == {
        "username", "role", "display_name", "upn",
        "is_admin", "is_adoption", "is_manager", "has_person_view",
    }


# --------------------------------------------------------------------------- #
# Person
# --------------------------------------------------------------------------- #
async def test_a_person_sees_their_own_footprint_only(client):
    await _world()
    h = _as("person-oid")
    me = await _me(client, h)
    assert me["role"] == "viewer"
    assert _flags(me) == (False, False, False, True)

    r = await client.get("/me/footprint", headers=h)
    assert r.status_code == 200 and r.json() == {"id": "person-oid"}
    assert await _status(client, "/me/people/person-oid", h) == 200
    # Someone else's object is indistinguishable from a missing one.
    other = await client.get("/me/people/dev", headers=h)
    assert other.status_code == 404
    missing = await client.get("/me/people/no-such-person", headers=h)
    assert missing.status_code == 404 and other.json() == missing.json()

    assert await _status(client, "/team/members", h) == 403
    assert await _status(client, "/org/ping", h) == 403
    for path in ADMIN_PATHS:
        assert await _status(client, path, h) == 403, path


# --------------------------------------------------------------------------- #
# Manager
# --------------------------------------------------------------------------- #
async def test_a_manager_sees_their_whole_reporting_line(client):
    await _world()
    h = _as("mgr")
    me = await _me(client, h)
    assert _flags(me) == (False, False, True, True)

    assert (await client.get("/team/members", headers=h)).json() == ["dev", "lead", "solo"]
    direct = await client.get("/team/members", params={"direct_only": "true"}, headers=h)
    assert direct.json() == ["lead", "solo"]
    # Two levels down is still in scope; outside the line is not.
    assert await _status(client, "/me/people/dev", h) == 200
    assert await _status(client, "/me/people/person-oid", h) == 404
    # Nor is another manager's line, even one inside their own.
    assert await _status(client, "/team/members?manager_id=lead", h) == 404

    assert await _status(client, "/org/ping", h) == 403
    for path in ADMIN_PATHS:
        assert await _status(client, path, h) == 403, path


async def test_a_report_cannot_see_up_the_line(client):
    await _world()
    h = _as("dev")
    assert (await _me(client, h))["is_manager"] is False
    assert await _status(client, "/me/people/mgr", h) == 404
    assert await _status(client, "/team/members", h) == 403


# --------------------------------------------------------------------------- #
# Adoption
# --------------------------------------------------------------------------- #
async def test_adoption_sees_the_organisation_but_no_administration(client):
    await _world()
    h = _as("adopt-oid")
    me = await _me(client, h)
    assert me["role"] == "viewer"
    assert _flags(me) == (False, True, False, True)

    assert await _status(client, "/org/ping", h) == 200
    # Any manager's team, and any person (access-model.md: My team, any manager).
    assert (await client.get("/team/members?manager_id=lead", headers=h)).json() == ["dev"]
    assert await _status(client, "/me/people/dev", h) == 200
    # Adoption implies nothing for administration.
    for path in ADMIN_PATHS:
        assert await _status(client, path, h) == 403, path
    put = await client.put("/admin/config", headers=h, json={"adoption_group_id": "mine"})
    assert put.status_code == 403


async def test_adoption_and_manager_combine(client):
    await _world()
    me = await _me(client, _as("lead"))
    assert _flags(me) == (False, True, True, True)


# --------------------------------------------------------------------------- #
# Admin
# --------------------------------------------------------------------------- #
async def test_an_entra_admin_sees_everything(client):
    """Unlike the Cowork Insights sibling, administering grants reporting data."""
    await _world()
    h = _as("adm-oid")
    me = await _me(client, h)
    assert me["role"] == "admin"
    assert _flags(me) == (True, True, False, True)
    for path in ADMIN_PATHS:
        assert await _status(client, path, h) == 200, path
    assert await _status(client, "/org/ping", h) == 200
    assert (await client.get("/team/members?manager_id=mgr", headers=h)).json() == [
        "dev", "lead", "solo",
    ]
    assert await _status(client, "/me/people/dev", h) == 200
    assert await _status(client, "/me/footprint", h) == 200


async def test_the_local_admin_sees_everything_but_has_no_me(client):
    await _world()
    h = await _local(client, "admin")
    me = await _me(client, h)
    assert me["role"] == "admin"
    assert _flags(me) == (True, True, False, False)
    for path in ADMIN_PATHS:
        assert await _status(client, path, h) == 200, path
    assert await _status(client, "/org/ping", h) == 200
    assert await _status(client, "/team/members?manager_id=mgr", h) == 200
    # No directory identity: never a person or a manager.
    assert await _status(client, "/me/footprint", h) == 403


async def test_a_local_viewer_account_sees_nothing(client):
    await _world()
    h = await _local(client, "viewer")
    me = await _me(client, h)
    assert _flags(me) == (False, False, False, False)
    for path in ("/me/footprint", "/team/members", "/org/ping", *ADMIN_PATHS):
        assert await _status(client, path, h) == 403, path


async def test_a_local_account_role_cannot_be_forged_with_an_oid(client):
    """An Entra token claiming the admin role is still decided by the group."""
    await _world()
    token = create_access_token("x@contoso.com", "admin", oid="person-oid", upn="x@contoso.com")
    me = await _me(client, {"Authorization": f"Bearer {token}"})
    assert me["is_admin"] is False


# --------------------------------------------------------------------------- #
# Blank groups
# --------------------------------------------------------------------------- #
async def test_blank_groups_admit_nobody(client):
    await _world(adoption=None, admins=None)
    for oid in ("adopt-oid", "adm-oid", "lead", "person-oid"):
        me = await _me(client, _as(oid))
        assert me["is_admin"] is False and me["is_adoption"] is False, oid
        assert await _status(client, "/org/ping", _as(oid)) == 403
        assert await _status(client, "/admin/config", _as(oid)) == 403
    # The derived manager role needs no group.
    assert (await _me(client, _as("mgr")))["is_manager"] is True
    # And the break-glass account still works.
    assert await _status(client, "/admin/config", await _local(client, "admin")) == 200


# --------------------------------------------------------------------------- #
# Admin overview
# --------------------------------------------------------------------------- #
async def test_the_admin_overview_reports_setup_and_runs(client):
    await _world()
    r = await client.get("/admin/overview", headers=_as("adm-oid"))
    assert r.status_code == 200
    body = r.json()
    assert body["setup"] == {
        "microsoft_365": False,
        "admin_group": True,
        "adoption_group": True,
        "report_access_group": False,
    }
    assert body["jobs"][0]["status"] == "failed"
    assert body["failures_last_7_days"] == 1
    assert "contoso.com" not in r.text


async def test_run_history_carries_the_error_for_admins(client):
    await _world()
    rows = (await client.get("/admin/run-history", headers=_as("adm-oid"))).json()
    assert len(rows) == 1
    assert rows[0]["state"] == "failed" and rows[0]["error"] == "boom"


async def test_the_adoption_group_round_trips_through_settings(client):
    await _world()
    h = _as("adm-oid")
    r = await client.put("/admin/config", headers=h, json={"adoption_group_id": "  new-group  "})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["adoption_group_id"] == "new-group"
    assert "org_view_group_id" not in body and "exec_view_group_id" not in body


# --------------------------------------------------------------------------- #
# Membership is re-checked per request (real api.oidc.is_group_member)
# --------------------------------------------------------------------------- #
class _FakeGraph:
    def __init__(self, members: dict[str, set[str]]):
        self.members = members
        self.calls = 0
        self.fail = False

    async def check_member_groups(self, object_id, group_ids):
        self.calls += 1
        if self.fail:
            raise RuntimeError("Graph unavailable")
        return [g for g in group_ids if object_id in self.members.get(g, set())]

    async def aclose(self):
        pass


@pytest_asyncio.fixture
async def live_client(monkeypatch):
    import api.oidc as oidc

    graph = _FakeGraph({ADOPTION: {"adopt-oid"}})
    monkeypatch.setattr(oidc, "build_graph_client", lambda cfg: graph)
    oidc.reset_group_cache()
    async with SessionLocal() as s:
        s.add(
            AppConfig(
                id=1,
                tenant_id="tenant-1",
                client_id="client-1",
                client_secret_encrypted=encrypt("secret"),
                admin_group_id=ADMINS,
                adoption_group_id=ADOPTION,
            )
        )
        await s.commit()
    transport = httpx.ASGITransport(app=_probe_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c, graph, oidc
    oidc.reset_group_cache()


async def test_membership_checks_are_cached_between_requests(live_client):
    client, graph, _ = live_client
    h = _as("adopt-oid")
    assert await _status(client, "/org/ping", h) == 200
    first = graph.calls
    assert first == 2  # the admin group, then the adoption group
    assert await _status(client, "/org/ping", h) == 200
    assert await _status(client, "/auth/me", h) == 200
    assert graph.calls == first


async def test_removal_from_the_group_bites_without_a_new_token(live_client, monkeypatch):
    client, graph, oidc = live_client
    monkeypatch.setattr(oidc, "_GROUP_TTL_SECONDS", 0)  # as if the cache had expired
    h = _as("adopt-oid")
    assert await _status(client, "/org/ping", h) == 200
    graph.members[ADOPTION].discard("adopt-oid")
    assert await _status(client, "/org/ping", h) == 403
    assert (await _me(client, h))["is_adoption"] is False


async def test_a_failed_membership_check_fails_closed(live_client):
    client, graph, _ = live_client
    graph.fail = True
    h = _as("adopt-oid")
    assert await _status(client, "/org/ping", h) == 403
    me = await _me(client, h)
    assert me["is_adoption"] is False and me["is_admin"] is False
