"""The decisions of 11 Dec 2026: SharePoint concerns and drill-through filters (#47), the storage pool estimate
(#158), the hub filter on Groups (#154) and the external shared channels concern (#163)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import concerns as C
from shared import concerns_store
from shared.concerns_external_users import external_user_rows
from shared.models import AppConfig
from shared.db import SessionLocal
from shared.sharepoint_pool import (
    ADDON_UNIT_BYTES, BASE_BYTES, PER_LICENCE_BYTES, estimate_pool, is_addon, is_eligible,
)
from shared.sharepoint_states import (
    GB, activity_state, page_view_range, page_view_slug, storage_band_label, storage_histogram, storage_range,
    storage_slug,
)
from shared.site_models import Site, SiteUsage
from shared.team_models import ExternalUserProfile
from shared.threshold_settings import DEFAULTS, effective
from shared.user_models import User

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
TODAY = NOW.date()
ORG_GROUP = "org-group"
BASE = "/inventory/sharepoint"


# ---------------------------------------------------------------------------
# Pure: stale site (#47)
# ---------------------------------------------------------------------------
def _site(i, days, **kw):
    return {"id": i, "display_name": f"Site {i}", "name": i, "web_url": f"https://x/{i}",
            "is_personal_site": False, "archive_status": None,
            "last_activity_date": TODAY - timedelta(days=days) if days is not None else None,
            "template": "GROUP", **kw}


def test_stale_site_is_180_days_by_default_and_follows_the_setting():
    rows = [_site("a", 179), _site("b", 180), _site("c", 400), _site("never", None)]
    found = [f.object_id for f in C.run_check(C.CHECKS_BY_ID["site_stale"], rows, DEFAULTS, NOW)]
    assert found == ["b", "c"]  # 180 days or more; a site with no activity date is not aged
    t = effective({"site_stale_days": 30})
    assert [f.object_id for f in C.run_check(C.CHECKS_BY_ID["site_stale"], rows, t, NOW)] == ["a", "b", "c"]


def test_stale_site_leaves_out_onedrive_and_archived_sites_and_links_to_site_360():
    rows = [_site("od", 500, is_personal_site=True), _site("old", 500, archive_status="Archived"),
            _site("a,b c", 500)]
    findings = C.run_check(C.CHECKS_BY_ID["site_stale"], rows, DEFAULTS, NOW)
    assert [f.object_id for f in findings] == ["a,b c"]
    f = findings[0]
    assert f.link == "/sharepoint-sites/a%2Cb%20c" and f.evidence["days_since_activity"] == 500
    check = C.CHECKS_BY_ID["site_stale"]
    assert check.severity == C.LOW and check.destination == "/sharepoint-sites"
    assert check.thresholds == ("site_stale_days",) and "180" in check.rule(DEFAULTS)


def test_site_stale_threshold_is_editable_in_settings():
    from shared.thresholds import EDITABLE_BY_KEY

    spec = EDITABLE_BY_KEY["site_stale_days"]
    assert spec.default == 180 and spec.group == "SharePoint"
    assert DEFAULTS.site_stale_days == 180


def test_the_activity_state_uses_the_same_threshold():
    last = TODAY - timedelta(days=100)
    assert activity_state(last, True, TODAY) == "Active"
    assert activity_state(last, True, TODAY, 100) == "Stale"
    assert activity_state(last, True, TODAY, 101) == "Active"


# ---------------------------------------------------------------------------
# Pure: "Site allows anyone links" is registered but not collected (#47)
# ---------------------------------------------------------------------------
def test_anyone_links_is_registered_as_not_collected_and_never_raises_findings():
    check = C.CHECKS_BY_ID["site_anyone_links"]
    assert check.unavailable_reason and "sharing level" in check.unavailable_reason
    rows = [{"id": "s", "sharing_capability": "On", "anonymous_link_count": 9}]
    assert C.run_check(check, rows, DEFAULTS, NOW) == []
    assert C.check_view(check, DEFAULTS)["unavailable_reason"] == check.unavailable_reason


# ---------------------------------------------------------------------------
# Pure: people in external shared channels (#163)
# ---------------------------------------------------------------------------
def test_external_channels_concern_is_registered_low_with_no_threshold():
    check = C.CHECKS_BY_ID["user_in_external_channels"]
    assert check.severity == C.LOW and check.thresholds == ()
    assert check.destination == "/shared-channels" and check.category == "teams"


def test_one_finding_per_person_with_their_partner_count():
    profiles = [{"direction": "outbound", "user_id": "u1", "tenant_id": t, "display_name": "Ann"}
                for t in ("t1", "t2", "t3")]
    profiles.append({"direction": "outbound", "user_id": "u2", "tenant_id": "t1", "display_name": "Bob"})
    rows = external_user_rows(profiles, {"t1": "Fabrikam"})
    findings = C.run_check(C.CHECKS_BY_ID["user_in_external_channels"], rows, DEFAULTS, NOW)
    assert [(f.object_id, f.evidence["tenants"]) for f in findings] == [("u1", 3), ("u2", 1)]
    assert findings[0].link == "/users/u1"


# ---------------------------------------------------------------------------
# Pure: the storage pool estimate (#158)
# ---------------------------------------------------------------------------
def _sku(part, units, plans=(), **kw):
    return {"sku_id": kw.pop("sku_id", part.lower()), "sku_part_number": part, "display_name": part,
            "applies_to": "User", "capability_status": "Enabled", "enabled_units": units,
            "service_plans": [{"service_plan_name": p, "provisioning_status": "Success"} for p in plans],
            "deleted_at": None, **kw}


def test_pool_is_1_tb_plus_10_gb_per_eligible_licence_plus_addon_units():
    skus = [
        _sku("ENTERPRISEPACK", 100, ["SHAREPOINTENTERPRISE", "EXCHANGE_S_ENTERPRISE"]),
        _sku("DESKLESSPACK", 50, ["SHAREPOINTDESKLESS"]),  # Frontline: not eligible
        _sku("SHAREPOINTSTORAGE", 500, sku_id="99049c9c-6011-4908-bf17-15f496e6519d"),
        _sku("SUSPENDED", 20, ["SHAREPOINTENTERPRISE"], capability_status="Suspended"),
        _sku("DISABLEDPLAN", 20, [], service_plans=[
            {"service_plan_name": "SHAREPOINTSTANDARD", "provisioning_status": "Disabled"}]),
    ]
    pool = estimate_pool(skus)
    assert pool["available"] and pool["label"] == "Estimated from licences"
    assert pool["eligible_licences"] == 100 and pool["addon_units"] == 500
    assert pool["estimated_bytes"] == BASE_BYTES + 100 * PER_LICENCE_BYTES + 500 * ADDON_UNIT_BYTES
    assert pool["estimated_bytes"] == (1024 + 1000 + 500) * GB
    assert [s["role"] for s in pool["skus"]] == ["Eligible licence", "Extra File Storage add-on"]


def test_pool_addon_is_found_by_part_number_or_name_and_is_never_a_licence():
    assert is_addon(_sku("SHAREPOINTSTORAGE", 1)) and is_addon({"display_name": "Office 365 Extra File Storage"})
    assert not is_eligible(_sku("SHAREPOINTSTORAGE", 1, ["SHAREPOINTENTERPRISE"]))
    assert not is_eligible(_sku("COMPANY", 1, ["SHAREPOINTENTERPRISE"], applies_to="Company"))


def test_pool_without_licences_is_not_an_estimate():
    pool = estimate_pool([])
    assert pool["available"] is False and pool["estimated_bytes"] is None and "licences.skus" in pool["reason"]
    assert estimate_pool([_sku("X", 5, ["SHAREPOINTENTERPRISE"], deleted_at=NOW)])["available"] is False


# ---------------------------------------------------------------------------
# Pure: drill-through bands (#47)
# ---------------------------------------------------------------------------
def test_band_slugs_round_trip_and_cover_every_value_once():
    assert [page_view_slug(b) for b in ("0", "1 to 10", "Over 5,000")] == ["0", "1-10", "5001+"]
    assert page_view_range("1-10") == (1, 10) and page_view_range("5001+") == (5001, None)
    assert page_view_range("nope") is None
    assert storage_slug("1 to 10 GB") == "1gb-10gb" and storage_range("1gb-10gb") == (GB, 10 * GB)
    assert storage_range("1024gb+") == (1024 * GB, None)
    # Lower bound inclusive, upper exclusive: a value on a boundary lands in the higher band.
    assert storage_band_label(GB - 1) == "Under 1 GB" and storage_band_label(GB) == "1 to 10 GB"
    assert storage_band_label(None) is None
    h = storage_histogram([0, GB, 5 * GB, None, 2000 * GB])
    assert [b["count"] for b in h["bins"]] == [1, 2, 0, 0, 1] and h["not_reported"] == 1


# ---------------------------------------------------------------------------
# Database and routes
# ---------------------------------------------------------------------------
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


async def _seed(thresholds: dict | None = None) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, thresholds=thresholds))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def _sites(client, **params):
    r = await client.get(f"{BASE}/sites", params={"kind": "site", "page_size": 200, **params}, headers=ADOPTION)
    assert r.status_code == 200, r.text
    return r.json()


async def test_every_overview_slice_drills_to_a_list_with_the_same_count(client):
    await _seed()
    ov = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()
    k, charts = ov["kpis"], ov["charts"]
    assert (await _sites(client))["total"] == k["sites"]
    for a in charts["activity"]:
        assert (await _sites(client, activity=a["slug"]))["total"] == a["count"], a
    for t in charts["templates"]:
        assert (await _sites(client, template=t["value"]))["total"] == t["count"], t
    for key, param in (("page_views", "page_views"), ("storage_bands", "storage")):
        h = charts[key]
        for b in h["bins"]:
            assert (await _sites(client, **{param: b["slug"]}))["total"] == b["count"], b
        if h["not_reported"]:
            assert (await _sites(client, **{param: h["not_reported_slug"]}))["total"] == h["not_reported"]
    yes = (await _sites(client, test_named="yes"))["total"]
    assert yes == k["test_named"]
    assert yes + (await _sites(client, test_named="no"))["total"] == k["sites"]
    stale = await _sites(client, activity="stale")
    assert stale["total"] == k["stale_sites"] and all(i["usage"]["last_activity_date"] for i in stale["items"])
    # Filters combine, and individual rows still carry the id Site 360 opens.
    both = await _sites(client, activity="stale", page_views="0")
    assert both["total"] <= stale["total"] and all(i["id"] for i in both["items"])


async def test_the_stale_threshold_moves_the_overview_the_list_and_the_concern_together(client):
    await _seed({"site_stale_days": 30})
    ov = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()
    assert ov["kpis"]["stale_days"] == 30
    assert (await _sites(client, activity="stale"))["total"] == ov["kpis"]["stale_sites"]
    async with SessionLocal() as s:
        rows = (await s.execute(
            select(Site.id, Site.is_personal_site, Site.archive_status, SiteUsage.last_activity_date)
            .join(SiteUsage, SiteUsage.site_id == Site.site_collection_id))).all()
        want = {i for i, personal, archived, last in rows
                if not personal and not archived and last is not None and (NOW.date() - last).days >= 30}
        result = await concerns_store.rebuild(s, run_id=None, thresholds=effective({"site_stale_days": 30}),
                                              now=NOW)
        await s.commit()
        got = await concerns_store.object_id_set(s, "site_stale")
    assert got == want and result["counts"]["site_stale"] == len(want)
    # The concern drills to the filtered Sites list (admin only, like every ?concern= filter).
    assert (await client.get(f"{BASE}/sites", params={"concern": "site_stale"}, headers=ADOPTION)).status_code == 403


async def test_bad_site_filters_are_422(client):
    await _seed()
    for params in ({"activity": "bogus"}, {"page_views": "7-8"}, {"storage": "1tb"}):
        assert (await client.get(f"{BASE}/sites", params=params, headers=ADOPTION)).status_code == 422


async def test_the_overview_estimates_the_pool_from_licences_beside_used_storage(client):
    await _seed()
    ov = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()
    pool = ov["storage"]["pool"]
    assert pool["label"] == "Estimated from licences" and "1 TB + 10 GB" in pool["formula"]
    if pool["available"]:
        assert pool["estimated_bytes"] >= BASE_BYTES
    assert ov["storage"]["used_bytes"] == ov["kpis"]["storage_used_bytes"]
    assert "pool" in (await client.get(f"{BASE}/storage", headers=ADOPTION)).json()


async def test_the_concerns_store_judges_sites_and_people_from_the_database(client):
    await _seed()
    async with SessionLocal() as s:
        collected = await concerns_store.collected(s)
        assert collected["site_anyone_links"] is False  # nothing can answer it yet
        assert collected["site_stale"] and collected["user_in_external_channels"]
        result = await concerns_store.rebuild(s, run_id=None, thresholds=DEFAULTS, now=NOW)
        await s.commit()
        people = {u for (u,) in (await s.execute(
            select(ExternalUserProfile.user_id).join(User, User.id == ExternalUserProfile.user_id).where(
                ExternalUserProfile.direction == "outbound", ExternalUserProfile.deleted_at.is_(None),
                User.deleted_at.is_(None)))).all()}
        found = await concerns_store.object_id_set(s, "user_in_external_channels")
    assert found == people and result["counts"]["user_in_external_channels"] == len(people)
    assert result["counts"]["site_anyone_links"] == 0


# ---------------------------------------------------------------------------
# Hub filter on Groups (#154)
# ---------------------------------------------------------------------------
HUB_A, HUB_B = "00000000-0000-4000-8000-00000000000a", "ffffffff-0000-4000-8000-00000000000b"


async def _hubs() -> list[str]:
    """Put three group sites in hubs: two in hub A (named), one in hub B (unnamed). Returns their group IDs."""
    async with SessionLocal() as s:
        sites = (await s.scalars(select(Site).where(Site.group_id.is_not(None)).order_by(Site.id).limit(3))).all()
        assert len(sites) == 3
        for site, hub in zip(sites, (HUB_A, HUB_A, HUB_B)):
            site.hub_site_id = hub
        sites[0].hub_name = "Alpha hub"
        await s.commit()
        return [x.group_id for x in sites]


async def _groups(client, **params):
    r = await client.get("/inventory/groups", params={"page_size": 200, **params}, headers=ADOPTION)
    assert r.status_code == 200, r.text
    return r.json()


async def test_groups_hub_filter_multi_select_with_no_hub(client):
    await _seed()
    before = await _groups(client)
    assert before["hub_filter"]["available"] is False and before["hub_filter"]["reason"]
    assert before["hub_filter"]["options"] == [] and all(g["hub"] is None for g in before["items"])
    total = before["total"]
    g_a1, g_a2, g_b = await _hubs()

    out = await _groups(client)
    assert out["hub_filter"]["available"] and out["hub_filter"]["reason"] is None
    names = [o["name"] for o in out["hub_filter"]["options"]]
    assert names == ["Alpha hub", HUB_B]  # A to Z; a hub with no name falls back to its ID
    by_id = {g["id"]: g for g in out["items"]}
    assert by_id[g_a1]["hub"] == {"id": HUB_A, "name": "Alpha hub"} and by_id[g_b]["hub"]["id"] == HUB_B

    assert {g["id"] for g in (await _groups(client, hub=HUB_A))["items"]} == {g_a1, g_a2}
    assert (await _groups(client, hub=f"{HUB_A},{HUB_B}"))["total"] == 3
    assert (await _groups(client, hub="none"))["total"] == total - 3
    assert (await _groups(client, hub=f"{HUB_B},none"))["total"] == total - 2

    asc = (await _groups(client, sort="hub", dir="asc"))["items"]
    assert [g["hub"]["id"] for g in asc[:3]] == [HUB_A, HUB_A, HUB_B] and asc[3]["hub"] is None
    desc = (await _groups(client, sort="hub", dir="desc"))["items"]
    assert desc[0]["hub"]["id"] == HUB_B

    one = (await client.get(f"/inventory/groups/{g_a1}", headers=ADOPTION)).json()
    assert one["hub"]["name"] == "Alpha hub"
    team = await client.get(f"/inventory/teams/{g_a1}", headers=ADOPTION)
    if team.status_code == 200:
        assert team.json()["hub"]["id"] == HUB_A
    plain = (await client.get(f"/inventory/groups/{(await _groups(client, hub='none'))['items'][0]['id']}",
                              headers=ADOPTION)).json()
    assert plain["hub"] is None


async def test_the_hub_note_says_the_admin_list_is_off(client):
    await _seed()
    async with SessionLocal() as s:
        (await s.get(AppConfig, 1)).sharepoint_admin_list_enabled = False
        await s.commit()
    facet = (await _groups(client))["hub_filter"]
    assert facet["available"] is False and "admin list is off" in facet["reason"]


def test_sanity_dates():
    assert isinstance(TODAY, date)
    with pytest.raises(KeyError):
        page_view_slug("nope")
