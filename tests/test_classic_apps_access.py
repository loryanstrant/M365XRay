"""Classic report endpoints, apps and access area: the service principal risk split."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP = "org-group"
ADMIN_GROUP = "admin-group"
PATH = "/api/classic/apps-access/service-principals/risk"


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


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")


async def _demo() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        await seed_demo(s)


async def test_risk_is_admin_only(client):
    await _demo()
    assert (await client.get(PATH)).status_code == 401
    assert (await client.get(PATH, headers=PERSON)).status_code == 403
    assert (await client.get(PATH, headers=ADOPTION)).status_code == 403
    assert (await client.get(PATH, headers=ADMIN)).status_code == 200


async def test_risk_counts_add_up(client):
    await _demo()
    body = (await client.get(PATH, headers=ADMIN)).json()
    assert body["total"] == 4 + 14 + 10 + 3
    for key in ("scope_risk", "write_risk"):
        assert sum(x["count"] for x in body[key]) == body["total"]
    assert body["scope_risk"][0]["count"] >= 1


async def test_risk_filters_by_publisher(client):
    await _demo()
    ms = (await client.get(PATH, params={"publisher": "microsoft"}, headers=ADMIN)).json()
    assert ms["total"] == 4 and ms["publisher"] == "microsoft"
    assert (await client.get(PATH, params={"publisher": "nonsense"}, headers=ADMIN)).status_code == 422
