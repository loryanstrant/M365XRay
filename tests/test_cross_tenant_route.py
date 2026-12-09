"""``/inventory/cross-tenant``: admin only on the server, comparison payload (issue #28)."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP, ADMIN_GROUP = "org-group", "admin-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id == "adoption-oid") or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid):
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")
URL = "/inventory/cross-tenant"


async def _seed():
    from datetime import datetime, timezone
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        s.add(CrossTenantDefault(id="default", trust_mfa=False, auto_redeem_inbound=False))
        s.add(CrossTenantPartner(tenant_id="t-b", display_name="Beta", trust_mfa=True))
        s.add(CrossTenantPartner(tenant_id="t-a", display_name="Alpha"))
        s.add(CrossTenantPartner(tenant_id="t-c", display_name="Gone", deleted_at=datetime.now(timezone.utc)))
        await s.commit()


async def test_admin_only(client):
    await _seed()
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=PERSON)).status_code == 403
    assert (await client.get(URL, headers=ADOPTION)).status_code == 403
    assert (await client.get(URL, headers=ADMIN)).status_code == 200


async def test_empty(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    body = (await client.get(URL, headers=ADMIN)).json()
    assert body["partners"] == [] and body["has_default"] is False
    assert body["summary"]["partners"] == 0


async def test_compares_partners_with_the_default(client):
    await _seed()
    body = (await client.get(URL, headers=ADMIN)).json()
    assert [p["display_name"] for p in body["partners"]] == ["Alpha", "Beta"]  # deleted hidden
    alpha, beta = body["partners"]
    assert alpha["status"] == "default" and alpha["differences"] == 0
    assert beta["status"] == "differs" and beta["differences"] == 1
    mfa = next(s for s in beta["settings"] if s["key"] == "trust_mfa")
    assert mfa["state"] == "differs" and mfa["partner"] == "Yes" and mfa["default"] == "No"
    assert body["summary"]["differ"] == 1 and body["summary"]["default_only"] == 1
    assert len(body["default"]) == 9


async def test_demo_data(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
        await s.commit()
    body = (await client.get(URL, headers=ADMIN)).json()
    assert body["summary"]["partners"] == 10
    assert body["has_default"] is True
    statuses = {p["status"] for p in body["partners"]}
    assert statuses == {"default", "customised", "differs"}
    assert body["summary"]["unnamed"] == 1
