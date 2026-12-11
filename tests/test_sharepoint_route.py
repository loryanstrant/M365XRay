"""``/inventory/sharepoint``: role-gated, filtered, sorted and paged, on the demo seed."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig
from shared.site_models import Site, SiteList, SiteUsage

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
SITES = "/inventory/sharepoint/sites"
LISTS = "/inventory/sharepoint/lists"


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


async def test_requires_sign_in_and_the_adoption_role(client):
    await _config()
    for url in (SITES, LISTS):
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=_as("someone"))).status_code == 403


async def test_empty_before_collection(client):
    await _config()
    body = (await client.get(SITES, headers=ADOPTION)).json()
    assert body["items"] == [] and body["total"] == 0 and body["summary"]["sites"] == 0
    assert (await client.get(LISTS, headers=ADOPTION)).json()["total"] == 0


async def test_sites_a_to_z_with_usage_and_summary(client):
    await _config(seed=True)
    body = (await client.get(SITES, headers=ADOPTION, params={"page_size": 200})).json()
    items = body["items"]
    assert body["total"] == len(items) > 10
    names = [i["name"].lower() for i in items]
    assert names == sorted(names)
    assert body["summary"]["sites"] == body["total"]
    assert body["summary"]["storage_used_bytes"] == sum(i["usage"]["storage_used_bytes"] for i in items if i["usage"])
    assert body["summary"]["personal"] == sum(i["is_personal_site"] for i in items)
    assert all(i["hub_name"] is None and i["sharing_capability"] is None for i in items)
    assert body["tenant_settings"] is None and body["freshness"]["collected_at"]


async def test_site_sorts_filters_and_pages(client):
    await _config(seed=True)
    r = (await client.get(SITES, headers=ADOPTION, params={"sort": "storage", "order": "desc", "page_size": 200})).json()
    used = [i["usage"]["storage_used_bytes"] for i in r["items"] if i["usage"]]
    assert used == sorted(used, reverse=True)
    personal = (await client.get(SITES, headers=ADOPTION, params={"kind": "personal", "page_size": 200})).json()
    assert personal["total"] > 0 and all(i["is_personal_site"] for i in personal["items"])
    other = (await client.get(SITES, headers=ADOPTION, params={"kind": "site"})).json()
    assert personal["total"] + other["total"] == r["total"]
    with_group = (await client.get(SITES, headers=ADOPTION, params={"group": "yes", "page_size": 200})).json()
    assert with_group["total"] > 0 and all(i["group_id"] for i in with_group["items"])
    one = r["items"][0]
    found = (await client.get(SITES, headers=ADOPTION, params={"q": one["name"][:5]})).json()
    assert any(i["id"] == one["id"] for i in found["items"])
    p2 = (await client.get(SITES, headers=ADOPTION, params={"page": 2, "page_size": 5})).json()
    assert len(p2["items"]) == 5 and p2["page"] == 2


async def test_sites_carry_state_days_since_and_the_admin_list_flag(client):
    await _config(seed=True)
    r = (await client.get(SITES, headers=ADOPTION, params={"page_size": 200})).json()
    assert {i["activity_state"] for i in r["items"]} <= {"Active", "Stale", "Never active", "Unknown"}
    assert all((i["days_since_activity"] is None) == (not (i["usage"] and i["usage"]["last_activity_date"]))
               for i in r["items"])
    assert all(i["usage"] is None or "root_web_template" in i["usage"] for i in r["items"])
    assert r["admin_list"]["has_data"] is False and r["facets"]["sharing"] == []
    # the optional-source filters accept their values and match nothing while the source is off
    for params in ({"hub": "yes"}, {"sharing": "ExternalUserSharingOnly"}, {"guest": "yes"}):
        assert (await client.get(SITES, headers=ADOPTION, params=params)).json()["total"] == 0
    assert (await client.get(SITES, headers=ADOPTION, params={"hub": "no"})).json()["total"] == r["total"]


async def test_sites_created_filter_and_new_sorts(client):
    await _config(seed=True)
    everything = (await client.get(SITES, headers=ADOPTION)).json()["total"]
    recent = (await client.get(SITES, headers=ADOPTION, params={"created": "1y"})).json()["total"]
    older = (await client.get(SITES, headers=ADOPTION, params={"created": "older"})).json()["total"]
    assert recent + older <= everything  # the two bands never overlap
    assert (await client.get(SITES, headers=ADOPTION, params={"created": "bogus"})).status_code == 422
    for sort in ("template", "active_files", "quota", "hub", "sharing"):
        assert (await client.get(SITES, headers=ADOPTION, params={"sort": sort})).status_code == 200


async def test_lists_histogram_and_group_hub_filters(client):
    await _config(seed=True)
    body = (await client.get(LISTS, headers=ADOPTION)).json()
    h = body["histogram"]
    assert [b["label"] for b in h["bins"]][0] == "0" and len(h["bins"]) == 6
    assert sum(b["count"] for b in h["bins"]) + h["not_counted"] == body["summary"]["lists"]
    assert body["admin_list"]["has_data"] is False
    yes = (await client.get(LISTS, headers=ADOPTION, params={"group": "yes"})).json()["total"]
    no = (await client.get(LISTS, headers=ADOPTION, params={"group": "no"})).json()["total"]
    assert yes + no == body["total"]
    assert (await client.get(LISTS, headers=ADOPTION, params={"hub": "yes"})).json()["total"] == 0


async def test_lists_a_to_z_filter_by_template_and_site(client):
    await _config(seed=True)
    body = (await client.get(LISTS, headers=ADOPTION, params={"page_size": 200})).json()
    items = body["items"]
    assert body["total"] == len(items) > 10 and body["summary"]["lists"] == body["total"]
    names = [i["name"].lower() for i in items]
    assert names == sorted(names)
    assert all(i["item_count"] is not None and i["site_name"] for i in items)
    assert body["summary"]["counted"] == body["total"] and body["summary"]["large"] >= 1
    big = (await client.get(LISTS, headers=ADOPTION, params={"large": "yes", "page_size": 200})).json()
    assert big["total"] == body["summary"]["large"]
    assert all(i["item_count"] >= 100_000 or i["item_count_capped"] for i in big["items"])
    assert any(i["item_count_capped"] for i in big["items"])
    concern = (await client.get(LISTS, headers=ADOPTION, params={"concern": "large_list"})).json()
    assert concern["total"] == big["total"]
    small = (await client.get(LISTS, headers=ADOPTION, params={"large": "no", "page_size": 200})).json()
    assert small["total"] + big["total"] == body["total"]
    top = (await client.get(LISTS, headers=ADOPTION, params={"sort": "items", "order": "desc"})).json()
    assert top["items"][0]["item_count"] == 100_000
    assert "documentLibrary" in body["templates"]
    docs = (await client.get(LISTS, headers=ADOPTION, params={"template": "documentLibrary", "page_size": 200})).json()
    assert docs["total"] > 0 and all(i["template"] == "documentLibrary" for i in docs["items"])
    site = items[0]["site_id"]
    mine = (await client.get(LISTS, headers=ADOPTION, params={"site_id": site, "page_size": 200})).json()
    assert mine["total"] > 0 and all(i["site_id"] == site for i in mine["items"])
    by_site = (await client.get(LISTS, headers=ADOPTION, params={"sort": "site", "order": "desc", "page_size": 200})).json()
    sites = [i["site_name"].lower() for i in by_site["items"]]
    assert sites == sorted(sites, reverse=True)


async def test_lists_default_to_generic_lists_with_a_toggle_for_libraries(client):
    await _config(seed=True)
    default = (await client.get(LISTS, headers=ADOPTION, params={"page_size": 200})).json()
    assert default["total"] > 0 and default["include_libraries"] is False
    assert {i["template"] for i in default["items"]} == {"genericList"}
    assert default["summary"]["lists"] == default["total"]
    everything = (await client.get(LISTS, headers=ADOPTION, params={"libraries": "true", "page_size": 200})).json()
    assert everything["total"] > default["total"] and everything["include_libraries"] is True
    assert "documentLibrary" in {i["template"] for i in everything["items"]}
    assert everything["summary"]["lists"] == everything["total"]
    # An explicit template wins over the default; the large-list concern is generic lists only.
    docs = (await client.get(LISTS, headers=ADOPTION, params={"template": "documentLibrary"})).json()
    assert docs["total"] > 0 and {i["template"] for i in docs["items"]} == {"documentLibrary"}
    concern = (await client.get(LISTS, headers=ADOPTION,
                                params={"concern": "large_list", "libraries": "true", "page_size": 200})).json()
    assert concern["total"] > 0 and {i["template"] for i in concern["items"]} == {"genericList"}


async def test_clearing_demo_data_removes_the_sharepoint_rows(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        for model in (Site, SiteUsage, SiteList):
            assert await s.scalar(select(func.count()).select_from(model)) > 0
        await clear_demo(s)
        await s.commit()
        for model in (Site, SiteUsage, SiteList):
            assert await s.scalar(select(func.count()).select_from(model)) == 0
