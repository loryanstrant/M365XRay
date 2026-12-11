"""Media files, OneDrive accounts and Loop / Whiteboard files read APIs (issues #44, #45):
role gates, sorting, filtering and content. Uses the demo tenant."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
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


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")
MEDIA, ACCOUNTS, FILES = "/inventory/media-files", "/inventory/onedrive/accounts", "/inventory/onedrive/files"


async def _demo() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        await seed_demo(s)


async def test_role_gates(client):
    await _demo()
    for path, allowed in ((MEDIA, {"admin"}), (FILES, {"admin"}),
                          (ACCOUNTS, {"admin", "adoption"}), (f"{ACCOUNTS}/summary", {"admin", "adoption"})):
        assert (await client.get(path)).status_code == 401, path
        assert (await client.get(path, headers=PERSON)).status_code == 403, path
        ok_adoption = 200 if "adoption" in allowed else 403
        assert (await client.get(path, headers=ADOPTION)).status_code == ok_adoption, path
        assert (await client.get(path, headers=ADMIN)).status_code == 200, path


async def test_paths_are_not_spa_routes(client):
    from api.main import app

    paths = list(app.openapi()["paths"])
    for spa in ("/media-files", "/onedrive-accounts", "/onedrive-files"):
        assert spa not in paths
    assert MEDIA in paths and ACCOUNTS in paths and FILES in paths


async def test_media_files_are_a_to_z_with_summary(client):
    await _demo()
    body = (await client.get(MEDIA, headers=ADMIN)).json()
    names = [i["name"].lower() for i in body["items"]]
    assert body["total"] == len(names) == 60 and names == sorted(names)
    assert {i["location_kind"] for i in body["items"]} == {"site", "onedrive"}
    owned = [i for i in body["items"] if i["location_kind"] == "onedrive"]
    assert all(i["owner_name"] and i["owner_upn"] for i in owned)
    s = body["summary"]
    assert [b["band"] for b in s["by_size_band"]][0] == "Under 100 MB" and len(s["by_size_band"]) == 4
    exts = [e["extension"] for e in s["by_extension"]]
    assert exts == sorted(exts) and "mp4" in exts and s["region"] == "DEMO"


async def test_accounts_page_sort_and_filter_on_the_server(client):
    await _demo()
    r = (await client.get(ACCOUNTS, params={"page_size": 500}, headers=ADOPTION)).json()
    owners = [(i["owner_display_name"] or i["owner_upn"]).lower() for i in r["items"]]
    assert r["total"] == 123 and owners == sorted(owners)  # A to Z by default

    r = (await client.get(ACCOUNTS, params={"sort": "storage_used", "order": "desc", "page_size": 5},
                          headers=ADOPTION)).json()
    used = [i["storage_used_bytes"] for i in r["items"]]
    assert len(used) == 5 and used == sorted(used, reverse=True) and r["total"] == 123

    deleted = (await client.get(ACCOUNTS, params={"state": "deleted"}, headers=ADOPTION)).json()
    assert deleted["total"] == 1 and deleted["items"][0]["is_deleted"]
    unmatched = (await client.get(ACCOUNTS, params={"matched": "no"}, headers=ADOPTION)).json()
    assert unmatched["total"] == 3 and all(i["user_id"] is None for i in unmatched["items"])
    found = (await client.get(ACCOUNTS, params={"q": "former user 2"}, headers=ADOPTION)).json()
    assert found["total"] == 1
    paged = (await client.get(ACCOUNTS, params={"page": 2, "page_size": 100}, headers=ADOPTION)).json()
    assert len(paged["items"]) == 23

    assert (await client.get(ACCOUNTS, params={"sort": "nonsense"}, headers=ADOPTION)).status_code == 422


async def test_accounts_summary_totals(client):
    await _demo()
    s = (await client.get(f"{ACCOUNTS}/summary", headers=ADOPTION)).json()
    t = s["totals"]
    assert t["accounts"] == 123 and t["matched"] == 120 and t["deleted"] == 1
    assert t["storage_used_bytes"] > 0 and s["names_concealed"] is False


async def test_onedrive_files_have_counts_and_rows(client):
    await _demo()
    body = (await client.get(FILES, headers=ADMIN)).json()
    names = [i["name"].lower() for i in body["items"]]
    assert body["total"] == 45 and names == sorted(names)
    assert {c["kind"]: c["hit_count"] for c in body["counts"]} == {
        "fluid": 14, "list": 310, "loop": 130, "whiteboard": 47}
    assert {i["kind"] for i in body["items"]} <= {"loop", "fluid", "whiteboard"}


async def test_nothing_collected_gives_empty_lists(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    assert (await client.get(MEDIA, headers=ADMIN)).json()["summary"]["by_extension"] == []
    assert (await client.get(FILES, headers=ADMIN)).json()["counts"] == []
    assert (await client.get(f"{ACCOUNTS}/summary", headers=ADMIN)).json()["totals"]["accounts"] == 0


USER_LISTS = "/inventory/onedrive/lists"


async def test_onedrive_user_lists_are_adoption_gated_sorted_and_counts_only(client):
    await _demo()
    assert (await client.get(USER_LISTS)).status_code == 401
    assert (await client.get(USER_LISTS, headers=PERSON)).status_code == 403
    body = (await client.get(USER_LISTS, headers=ADOPTION, params={"page_size": 200})).json()
    assert body["total"] > 0 and (await client.get(USER_LISTS, headers=ADMIN)).status_code == 200
    names = [(i["user_name"] or i["user_upn"] or i["site_url"]).lower() for i in body["items"]]
    assert names == sorted(names)
    assert all(set(i) == {"site_url", "user_id", "user_name", "user_upn", "list_count", "resolved_by"}
               for i in body["items"])
    assert body["summary"]["lists"] == sum(i["list_count"] for i in body["items"])
    top = (await client.get(USER_LISTS, headers=ADOPTION, params={"sort": "lists", "order": "desc"})).json()
    counts = [i["list_count"] for i in top["items"]]
    assert counts == sorted(counts, reverse=True)
    one = body["items"][0]["user_name"]
    found = (await client.get(USER_LISTS, headers=ADOPTION, params={"q": one.lower()})).json()
    assert found["total"] >= 1 and all(one.lower() in (i["user_name"] or "").lower() for i in found["items"])
    assert (await client.get(USER_LISTS, headers=ADOPTION, params={"matched": "no"})).json()["total"] == 0


async def test_media_files_report_all_files_total_storage_and_top_creators(client):
    await _demo()
    body = (await client.get(MEDIA, headers=ADMIN)).json()
    assert body["summary"]["all_files"] > 0 and body["summary"]["total_bytes"] > 0
    names = [(c["creator_name"] or c["creator_email"]).lower() for c in body["creators"]]
    assert body["creators"] and names == sorted(names)
    assert all(c["file_count"] > 0 and c["total_bytes"] > 0 for c in body["creators"])


async def test_media_items_carry_a_size_band_and_a_site_360_reference(client):
    await _demo()
    items = (await client.get(MEDIA, headers=ADMIN)).json()["items"]
    assert all("site_360_id" in i and "site_name" in i for i in items)
    assert all(i["size_band"] in (None, "Under 100 MB", "100 MB to 1 GB", "1 to 5 GB", "Over 5 GB") for i in items)
    assert any(i["size_band"] for i in items)


async def test_accounts_have_percentages_and_sort_by_them(client):
    await _demo()
    r = (await client.get(ACCOUNTS, params={"sort": "pct_used", "order": "desc", "page_size": 200}, headers=ADOPTION)).json()
    with_pct = [i["pct_used"] for i in r["items"] if i["pct_used"] is not None]
    assert with_pct and with_pct == sorted(with_pct, reverse=True)
    assert all("pct_active" in i for i in r["items"])
    assert (await client.get(ACCOUNTS, params={"sort": "pct_active"}, headers=ADOPTION)).status_code == 200


async def test_accounts_summary_has_the_top_storage_and_percent_used_charts(client):
    await _demo()
    charts = (await client.get(f"{ACCOUNTS}/summary", headers=ADOPTION)).json()["charts"]
    used = [t["storage_used_bytes"] for t in charts["top_storage"]]
    assert 0 < len(used) <= 10 and used == sorted(used, reverse=True)
    h = charts["pct_used"]
    assert [b["label"] for b in h["bins"]][0] == "Under 10%" and len(h["bins"]) == 6
    # every live (not deleted) account is in exactly one band or in "not reported"
    assert sum(b["count"] for b in h["bins"]) + h["not_reported"] == 122


async def test_onedrive_files_have_a_per_person_table_a_to_z(client):
    await _demo()
    body = (await client.get(FILES, headers=ADMIN)).json()
    names = [p["name"].lower() for p in body["people"]]
    assert body["people"] and names == sorted(names)
    assert all(set(p) == {"user_id", "name", "upn", "loop_files", "whiteboard_files", "lists"} for p in body["people"])
    assert sum(p["loop_files"] + p["whiteboard_files"] for p in body["people"]) <= body["total"]
