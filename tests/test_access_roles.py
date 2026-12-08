"""Who sees what.

Administering the app and reading reporting data are separate permissions: the
admin group grants Administration only, and reporting groups add access back.
A blank organisation-view or executive-view group admits nobody. (Issue #4
replaces these groups with the four-role model; these tests pin the scaffold's
behaviour until then.)
"""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser, CollectionRun
from shared.security import hash_password

ADMINS = "admins-group"
ORG = "org-group"
EXEC = "exec-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    members = {
        ADMINS: {"adm-oid", "adm-org-oid"},
        ORG: {"org-oid", "adm-org-oid"},
        EXEC: {"exec-oid"},
    }

    async def _member(principal, group_id, session):
        return principal.object_id in members.get(group_id, set())

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def _world(*, org_group: str | None = ORG, exec_group: str | None = EXEC) -> None:
    async with SessionLocal() as s:
        s.add(
            AppConfig(
                id=1,
                admin_group_id=ADMINS,
                org_view_group_id=org_group,
                exec_view_group_id=exec_group,
                org_display_name="Contoso",
            )
        )
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add(CollectionRun(job_name="scheduled", status="failed", stats={"error": "boom"}))
        await s.commit()


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _local_admin(client: httpx.AsyncClient) -> dict[str, str]:
    r = await client.post("/auth/login", json={"username": "admin", "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _me(client, headers) -> dict:
    return (await client.get("/auth/me", headers=headers)).json()


ADMIN_PATHS = ("/admin/config", "/admin/status", "/admin/overview", "/admin/run-history")


@pytest.mark.asyncio
async def test_an_admin_account_sees_administration_only(client):
    """A dedicated admin account in the admin group alone: no reporting views."""
    await _world()
    h = _as("adm-oid")
    me = await _me(client, h)
    assert me["role"] == "admin"
    assert me["can_view_org"] is False and me["can_view_exec"] is False
    assert me["has_personal_view"] is False
    for path in ADMIN_PATHS:
        assert (await client.get(path, headers=h)).status_code == 200, path


@pytest.mark.asyncio
async def test_a_reporting_group_adds_access_back_to_an_admin(client):
    await _world()
    me = await _me(client, _as("adm-org-oid"))
    assert me["role"] == "admin"
    # The organisation view implies the executive one.
    assert me["can_view_org"] is True and me["can_view_exec"] is True
    assert me["has_personal_view"] is True


@pytest.mark.asyncio
async def test_the_local_admin_sees_no_reporting_data(client):
    await _world()
    h = await _local_admin(client)
    me = await _me(client, h)
    assert me["role"] == "admin"
    assert me["can_view_org"] is False and me["can_view_exec"] is False
    assert me["has_personal_view"] is False
    assert (await client.get("/admin/overview", headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_a_plain_signed_in_person_has_a_personal_view_only(client):
    await _world()
    h = _as("person-oid")
    me = await _me(client, h)
    assert me["role"] == "viewer"
    assert me["can_view_org"] is False and me["can_view_exec"] is False
    assert me["has_personal_view"] is True
    for path in ADMIN_PATHS:
        assert (await client.get(path, headers=h)).status_code == 403, path
    # Freshness and About are for anyone signed in.
    assert (await client.get("/metrics/freshness", headers=h)).status_code == 200
    assert (await client.get("/metrics/about", headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_the_executive_group_grants_exec_but_not_org(client):
    await _world()
    me = await _me(client, _as("exec-oid"))
    assert me["can_view_exec"] is True and me["can_view_org"] is False


@pytest.mark.asyncio
async def test_blank_reporting_groups_admit_nobody(client):
    await _world(org_group=None, exec_group=None)
    for oid in ("org-oid", "exec-oid", "adm-org-oid", "person-oid"):
        me = await _me(client, _as(oid))
        assert me["can_view_org"] is False and me["can_view_exec"] is False, oid


@pytest.mark.asyncio
async def test_the_admin_overview_reports_setup_and_runs(client):
    await _world()
    r = await client.get("/admin/overview", headers=_as("adm-oid"))
    assert r.status_code == 200
    body = r.json()
    assert body["setup"] == {
        "microsoft_365": False,
        "admin_group": True,
        "org_view_group": True,
        "exec_view_group": True,
        "report_access_group": False,
    }
    assert body["jobs"][0]["status"] == "failed"
    assert body["failures_last_7_days"] == 1
    assert "contoso.com" not in r.text
    # Not for anyone outside the admin group.
    assert (await client.get("/admin/overview", headers=_as("org-oid"))).status_code == 403


@pytest.mark.asyncio
async def test_run_history_carries_the_error_for_admins(client):
    await _world()
    rows = (await client.get("/admin/run-history", headers=_as("adm-oid"))).json()
    assert len(rows) == 1
    assert rows[0]["state"] == "failed" and rows[0]["error"] == "boom"
