"""Auth + admin API tests (login, RBAC, config write-only secret)."""
from __future__ import annotations

import httpx
import pytest
from asgi_lifespan import LifespanManager

from api.main import app
from shared.models import AppUser
from shared.security import hash_password


async def _seed_user(session, username: str, password: str, role: str) -> None:
    session.add(
        AppUser(username=username, password_hash=hash_password(password), role=role)
    )
    await session.commit()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def _login(client: httpx.AsyncClient, username: str, password: str) -> str:
    resp = await client.post(
        "/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_login_bad_credentials(session):
    await _seed_user(session, "admin", "secret", "admin")
    async with LifespanManager(app), _client() as client:
        resp = await client.post(
            "/auth/login", json={"username": "admin", "password": "wrong"}
        )
        assert resp.status_code == 401


@pytest.mark.asyncio
async def test_admin_config_requires_auth(session):
    async with LifespanManager(app), _client() as client:
        assert (await client.get("/admin/config")).status_code == 401


@pytest.mark.asyncio
async def test_viewer_cannot_write_config(session):
    await _seed_user(session, "viewer", "pw", "viewer")
    async with LifespanManager(app), _client() as client:
        token = await _login(client, "viewer", "pw")
        headers = {"Authorization": f"Bearer {token}"}
        resp = await client.put(
            "/admin/config", headers=headers, json={"tenant_id": "t"}
        )
        assert resp.status_code == 403


@pytest.mark.asyncio
async def test_admin_config_roundtrip_secret_write_only(session):
    await _seed_user(session, "admin", "pw", "admin")
    async with LifespanManager(app), _client() as client:
        token = await _login(client, "admin", "pw")
        headers = {"Authorization": f"Bearer {token}"}

        # /auth/me reflects the role
        me = await client.get("/auth/me", headers=headers)
        assert me.json() == {
            "username": "admin",
            "role": "admin",
            # The password admin has no directory identity, so no display name.
            "display_name": None,
            # ...nor a UPN: it signs in with an account name, not a directory
            # identity, so the sidebar shows the account name alone.
            "upn": None,
            # Admin sees everything, so adoption comes with it. With no
            # directory identity there is no "me": never a person or manager.
            "is_admin": True,
            "is_adoption": True,
            "is_manager": False,
            "has_person_view": False,
        }

        # Save config including a client secret
        resp = await client.put(
            "/admin/config",
            headers=headers,
            json={
                "tenant_id": "tenant-1",
                "client_id": "client-1",
                "client_secret": "super-secret",
                "report_access_group_id": "  group-1  ",
                "time_zone": "Australia/Sydney",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["configured"] is True
        assert body["has_client_secret"] is True
        assert body["report_access_group_id"] == "group-1"  # trimmed
        assert body["time_zone"] == "Australia/Sydney"
        assert body["updated_by"] == "admin"
        assert "client_secret" not in body  # secret never returned

        # Re-read: secret still not exposed, values persisted
        got = (await client.get("/admin/config", headers=headers)).json()
        assert got["has_client_secret"] is True
        assert got.get("client_secret") is None
        assert got["tenant_id"] == "tenant-1"

        # Partial update without secret keeps the stored secret
        resp = await client.put(
            "/admin/config", headers=headers, json={"client_id": "client-2"}
        )
        assert resp.json()["has_client_secret"] is True
        assert resp.json()["client_id"] == "client-2"
        assert resp.json()["tenant_id"] == "tenant-1"

        # A blank value clears the field rather than storing whitespace.
        resp = await client.put(
            "/admin/config", headers=headers, json={"report_access_group_id": "   "}
        )
        assert resp.json()["report_access_group_id"] is None


@pytest.mark.asyncio
async def test_status_endpoint(session):
    await _seed_user(session, "admin", "pw", "admin")
    async with LifespanManager(app), _client() as client:
        token = await _login(client, "admin", "pw")
        headers = {"Authorization": f"Bearer {token}"}
        resp = await client.get("/admin/status", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["configured"] is False
        assert body["last_run"] is None


@pytest.mark.asyncio
async def test_admin_cannot_save_an_unknown_time_zone(session):
    await _seed_user(session, "admin", "pw", "admin")
    async with LifespanManager(app), _client() as client:
        token = await _login(client, "admin", "pw")
        headers = {"Authorization": f"Bearer {token}"}
        resp = await client.put(
            "/admin/config", headers=headers, json={"time_zone": "Mars/Olympus_Mons"}
        )
        assert resp.status_code == 422
        assert "time zone" in resp.json()["detail"]
        # Blank falls back to UTC.
        resp = await client.put("/admin/config", headers=headers, json={"time_zone": ""})
        assert resp.status_code == 200
        assert resp.json()["time_zone"] == "UTC"


@pytest.mark.asyncio
async def test_metrics_about_and_freshness_need_sign_in(session):
    await _seed_user(session, "viewer", "pw", "viewer")
    async with LifespanManager(app), _client() as client:
        assert (await client.get("/metrics/about")).status_code == 401
        assert (await client.get("/metrics/freshness")).status_code == 401
        token = await _login(client, "viewer", "pw")
        headers = {"Authorization": f"Bearer {token}"}
        about = (await client.get("/metrics/about", headers=headers)).json()
        assert set(about) == {"version", "build_date", "build_time"}
        fresh = (await client.get("/metrics/freshness", headers=headers)).json()
        assert fresh == {"last_run_at": None, "last_run_status": None}
