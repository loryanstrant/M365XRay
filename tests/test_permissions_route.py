"""``GET /inventory/permissions``: admin only, filters, sorting and paging."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password

ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}
VIEWER = {"Authorization": f"Bearer {create_access_token('viewer@contoso.com', 'viewer', oid='v', upn='v@contoso.com')}"}


@pytest_asyncio.fixture
async def client():
    from api.main import app

    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def _setup() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)


async def test_admin_only(client):
    await _setup()
    assert (await client.get("/inventory/permissions")).status_code == 401
    assert (await client.get("/inventory/permissions", headers=VIEWER)).status_code == 403


async def test_default_sort_is_alphabetical_and_filters_work(client):
    await _setup()
    d = (await client.get("/inventory/permissions?page_size=200", headers=ADMIN)).json()
    values = [p["value"] for p in d["permissions"]]
    assert values == sorted(values)
    assert d["summary"]["resources"] == 3 and d["total"] == d["summary"]["permissions"]
    assert len(d["resources"]) == 3

    w = (await client.get("/inventory/permissions?risk=write&type=Role", headers=ADMIN)).json()
    assert w["total"] > 0 and all(p["is_write"] and p["type"] == "Role" for p in w["permissions"])
    u = (await client.get("/inventory/permissions?consent=user", headers=ADMIN)).json()
    assert u["total"] > 0 and not any(p["admin_consent_required"] for p in u["permissions"])
    q = (await client.get("/inventory/permissions?q=leave", headers=ADMIN)).json()
    assert q["total"] == 2
    r = (await client.get("/inventory/permissions?sort=value&order=desc&page_size=3", headers=ADMIN)).json()
    assert len(r["permissions"]) == 3
    assert r["permissions"][0]["value"] >= r["permissions"][1]["value"]
