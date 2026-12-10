"""The retention setting on the admin config endpoints (issue #7)."""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager

from shared.db import SessionLocal
from shared.models import AppUser
from shared.security import hash_password


@pytest_asyncio.fixture
async def client():
    from api.main import app

    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def _admin(client: httpx.AsyncClient) -> dict[str, str]:
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    r = await client.post("/auth/login", json={"username": "admin", "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.asyncio
async def test_default_is_104_weeks(client) -> None:
    h = await _admin(client)
    r = await client.get("/admin/config", headers=h)
    assert r.status_code == 200
    assert r.json()["retention_weeks"] == 104


@pytest.mark.asyncio
async def test_set_and_keep_retention(client) -> None:
    h = await _admin(client)
    r = await client.put("/admin/config", json={"retention_weeks": 52}, headers=h)
    assert r.status_code == 200 and r.json()["retention_weeks"] == 52
    # A save that leaves the field out (the main Settings form) does not reset it.
    r = await client.put("/admin/config", json={"time_zone": "Australia/Sydney"}, headers=h)
    assert r.json()["retention_weeks"] == 52


@pytest.mark.asyncio
@pytest.mark.parametrize("weeks", [0, 3, 261, -1])
async def test_out_of_range_is_refused(client, weeks: int) -> None:
    h = await _admin(client)
    r = await client.put("/admin/config", json={"retention_weeks": weeks}, headers=h)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_only_admins_can_change_it(client) -> None:
    r = await client.put("/admin/config", json={"retention_weeks": 52})
    assert r.status_code in (401, 403)
