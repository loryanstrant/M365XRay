"""``/inventory/sharepoint`` overview, storage, hubs, team storage and Site 360 (issues #47, #165)."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.concern_models import Concern
from shared.db import SessionLocal
from shared.models import AppConfig
from shared.site_models import Site

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
BASE = "/inventory/sharepoint"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _config(seed: bool = False) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    if seed:
        async with SessionLocal() as s:
            await seed_demo(s, now=NOW)
            await s.commit()


async def test_requires_the_adoption_role(client):
    await _config()
    for path in ("/overview", "/storage", "/hubs", "/team-storage", "/site-360/x"):
        assert (await client.get(BASE + path)).status_code == 401
        assert (await client.get(BASE + path, headers=_as("someone"))).status_code == 403


async def test_empty_before_collection(client):
    await _config()
    body = (await client.get(BASE + "/overview", headers=ADOPTION)).json()
    assert body["kpis"]["sites"] == 0 and body["kpis"]["hubs"] is None
    assert all(b["count"] == 0 for b in body["charts"]["page_views"]["bins"])
    assert (await client.get(BASE + "/hubs", headers=ADOPTION)).json()["hubs"] == []
    assert (await client.get(BASE + "/site-360/nope", headers=ADOPTION)).status_code == 404


async def test_overview_every_site_lands_in_one_bin_and_quota_is_labelled(client):
    await _config(seed=True)
    body = (await client.get(BASE + "/overview", headers=ADOPTION)).json()
    k, charts = body["kpis"], body["charts"]
    assert k["sites"] > 0
    unknown = sum(a["count"] for a in charts["activity"] if a["label"] == "Unknown")
    for key in ("page_views", "file_counts"):
        h = charts[key]
        assert sum(b["count"] for b in h["bins"]) + h["not_reported"] == k["sites"] - unknown
    assert sum(a["count"] for a in charts["activity"]) == k["sites"]
    assert "sum of per-site quotas" in body["storage"]["note"]
    assert sum(t["value"] for t in charts["storage_treemap"]) == k["storage_used_bytes"]


async def test_storage_a_to_z_with_quota_label(client):
    await _config(seed=True)
    body = (await client.get(BASE + "/storage", headers=ADOPTION)).json()
    names = [i["name"].lower() for i in body["items"]]
    assert names == sorted(names)
    assert body["summary"]["quota_label"] == "Sum of site quotas"


async def test_site_360_and_team_storage(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        site = (await s.scalars(select(Site).where(Site.is_personal_site.is_(False)).limit(1))).first()
    body = (await client.get(f"{BASE}/site-360/{site.id}", headers=ADOPTION)).json()
    assert body["site"]["id"] == site.id
    assert body["state"] in ("Active", "Stale", "Never active", "Unknown")
    names = [li["name"].lower() for li in body["lists"]]
    assert names == sorted(names)
    ts = (await client.get(BASE + "/team-storage", headers=ADOPTION)).json()
    keys = [(i["team"].lower(), (i["channel"] or "").lower()) for i in ts["items"]]
    assert keys == sorted(keys)
    # a standard channel never repeats the team site's storage
    assert all(i["storage_used_bytes"] is None for i in ts["items"] if i["type"] == "standard")


async def test_site_360_lists_its_concerns(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        site = (await s.scalars(select(Site).where(Site.is_personal_site.is_(False)).limit(1))).first()
        s.add(Concern(check_id="site_stale", object_type="site", object_id=site.id, object_name="x",
                      severity="low", evidence={}))
        await s.commit()
    body = (await client.get(f"{BASE}/site-360/{site.id}", headers=ADOPTION)).json()
    assert [c["check_id"] for c in body["concerns"]] == ["site_stale"]
    assert body["concerns"][0]["title"] == "Stale SharePoint site"
    assert body["state"] == body["site"]["activity_state"]


async def test_hubs_hidden_without_admin_list_data(client):
    await _config(seed=True)
    body = (await client.get(BASE + "/hubs", headers=ADOPTION)).json()
    assert body["admin_list"]["has_data"] is False and body["hubs"] == []
