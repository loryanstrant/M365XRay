"""``sharepoint.sites`` and ``sharepoint.lists`` end to end: real runner, SQLite, fake Graph.

Shapes are the ones a live tenant returned on 10 Dec 2026 (synthetic values): getAllSites
honours ``$select`` and ``$top=999``; the usage report's Site Id is the site-collection
GUID; lists carry no item count and ``$filter`` on ``list/hidden`` is a 400.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_details_models import GroupDetail
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.site_models import Site, SiteList, SiteUsage
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

TENANT = "11111111-2222-3333-4444-555555555555"
HOST = "contoso.sharepoint.example"
DOWNLOAD = "https://reports.example.test/data/sites"
SITE_ROLES = ["Sites.Read.All", "Reports.Read.All", "ReportSettings.Read.All"]
ADMIN_HOST = "contoso-admin.sharepoint.example"
ADMIN_LIST = "DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS"
HEADER = ("Report Refresh Date,Site Id,Site URL,Owner Display Name,Is Deleted,Last Activity Date,File Count,"
          "Active File Count,Page View Count,Visited Page Count,Storage Used (Byte),Storage Allocated (Byte),"
          "Root Web Template,Owner Principal Name,Report Period")


def cid(n: int) -> str:
    return f"aaaaaaaa-0000-0000-0000-{n:012d}"


def sid(n: int) -> str:
    return f"{HOST},{cid(n)},bbbbbbbb-0000-0000-0000-{n:012d}"


def site_item(n: int, personal: bool = False) -> dict:
    return {"id": sid(n), "name": f"site{n}", "displayName": f"Site {n}",
            "webUrl": f"https://{HOST}/sites/site{n}", "isPersonalSite": personal,
            "createdDateTime": "2025-01-02T03:04:05Z", "lastModifiedDateTime": "2026-11-01T00:00:00Z",
            "root": {}, "siteCollection": {"hostname": HOST},
            "sharepointIds": {"siteId": cid(n), "webId": f"bbbbbbbb-0000-0000-0000-{n:012d}"}}


class FakeGraph:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.first_query: dict[str, list[str]] = {}
        self.settings_status = 200
        self.report_status = 302
        self.batches: list[list[str]] = []  # site ids per batch call
        self.list_status: dict[int, int] = {}  # site number -> status
        self.item_totals: dict[str, int] = {}  # list id -> items (default 7)
        self.item_calls: list[tuple[str, dict[str, list[str]]]] = []  # (list id, query)
        self.list_urls: list[str] = []
        self.admin_status = 200
        self.admin_items: list[dict] = []
        self.admin_queries: list[dict[str, list[str]]] = []
        # List item delta (B9): token=latest answers a delta link; a link is answered with the
        # changes in ``delta_changes[list id]``. ``delta_status`` makes every delta call fail.
        self.delta_status = 200
        self.delta_calls: list[dict[str, list[str]]] = []
        self.delta_changes: dict[str, list[dict]] = {}
        self.lists = {
            "default": [
                {"id": "l1", "displayName": "Documents", "webUrl": "https://x/d",
                 "lastModifiedDateTime": "2026-11-02T00:00:00Z",
                 "list": {"template": "genericList", "hidden": False, "contentTypesEnabled": False}},
                {"id": "l2", "displayName": "appdata", "list": {"template": "genericList", "hidden": True}},
            ]
        }
        self.csv_rows = [
            f"2026-12-08,{cid(1)},https://{HOST}/sites/site1,Alex Doe,False,2026-12-05,120,30,500,40,1048576,"
            "26843545600,GROUP,alex@contoso.example,30",
            f"2026-12-08,{cid(99)},https://{HOST}/sites/gone,Nobody,False,,1,0,0,0,1,1,STS,n@contoso.example,30",
        ]

    def _lists_item(self, req: dict) -> dict:
        path = unquote(urlsplit(req["url"]).path)
        site = path.split("/")[2]
        n = int(site.split(",")[1].rsplit("-", 1)[1])
        self.batches[-1].append(site)
        self.list_urls.append(req["url"])
        status = self.list_status.get(n, 200)
        if status != 200:
            return {"id": req["id"], "status": status, "body": {"error": {"code": "x", "message": "m"}}}
        return {"id": req["id"], "status": 200, "headers": {}, "body": {"value": self.lists.get(n, self.lists["default"])}}

    def _items(self, url, request) -> httpx.Response:
        parts = unquote(url.path).split("/")  # '', v1.0, sites, <id>, lists, <list>, items
        lid, q = parts[5], parse_qs(url.query)
        self.item_calls.append((lid, q))
        total = self.item_totals.get(lid, 7)
        size = 5000 if total > 1000 else 3
        start = int(q.get("$skiptoken", ["0"])[0])
        end = min(total, start + size)
        body: dict = {"value": [
            {"id": str(i), "lastModifiedDateTime": f"2026-10-{1 + i % 28:02d}T00:00:00Z"} for i in range(start, end)]}
        if end < total:
            body["@odata.nextLink"] = f"{request.url.copy_with(query=None)}?$skiptoken={end}"
        return json_response(200, body)

    def _delta(self, url, request) -> httpx.Response:
        parts = unquote(url.path).split("/")
        lid, q = parts[5], parse_qs(url.query)
        self.delta_calls.append({"list": [lid], **q})
        if self.delta_status != 200:
            return json_response(self.delta_status, {"error": {"code": "resyncRequired", "message": "gone"}})
        link = f"{request.url.copy_with(query=None)}?token=next{len(self.delta_calls)}"
        if q.get("token") == ["latest"]:
            return json_response(200, {"value": [], "@odata.deltaLink": link})
        return json_response(200, {"value": self.delta_changes.get(lid, []), "@odata.deltaLink": link})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        self.calls.append(url.path)
        if "/lists/" in url.path and url.path.endswith("/items/delta"):
            return self._delta(url, request)
        if url.path == f"/v1.0/sites/{ADMIN_HOST}/lists/{ADMIN_LIST}/items":
            self.admin_queries.append(parse_qs(url.query))
            if self.admin_status != 200:
                return json_response(self.admin_status, {"error": {"code": "x", "message": "no"}})
            return json_response(200, {"value": self.admin_items})
        if "/lists/" in url.path and url.path.endswith("/items"):
            return self._items(url, request)
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batches.append([])
            return json_response(200, {"responses": [self._lists_item(r) for r in reqs]})
        if url.path == "/v1.0/sites/getAllSites":
            q = parse_qs(url.query)
            if "$skiptoken" in q:
                return json_response(200, {"value": [site_item(3), site_item(4, personal=True)]})
            self.first_query = q
            return json_response(200, {
                "value": [site_item(1), site_item(2)],
                "@odata.nextLink": f"https://graph.microsoft.com/v1.0/sites/getAllSites?$skiptoken=abc"})
        if url.path == "/v1.0/sites/root":
            return json_response(200, {"siteCollection": {"hostname": HOST}})
        if url.path == "/v1.0/admin/reportSettings":
            return json_response(200, {"displayConcealedNames": False})
        if url.path == "/v1.0/reports/getSharePointSiteUsageDetail(period='D30')":
            if self.report_status == 403:
                return json_response(403, {"error": {"code": "Forbidden", "message": "no"}})
            if self.report_status == 500:
                return json_response(500, {"error": {"code": "x", "message": "boom"}})
            return httpx.Response(302, headers={"Location": DOWNLOAD})
        if str(request.url) == DOWNLOAD:
            return httpx.Response(200, content=("﻿" + HEADER + "\n" + "\n".join(self.csv_rows)).encode())
        if url.path == "/v1.0/admin/sharepoint/settings":
            if self.settings_status != 200:
                return json_response(self.settings_status, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, {"sharingCapability": "externalUserSharingOnly",
                                       "sharingBlockedDomainList": ["a.example", "b.example"]})
        raise AssertionError(f"unexpected {request.method} {request.url}")


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        now = datetime.now(timezone.utc)
        for dep in ("entra.groups", "sharepoint.sites"):
            s.add(CollectorState(collector_id=dep, enabled=True, last_success_at=now))
        s.add(GroupDetail(group_id="g-1", site_id=sid(2), site_status="found"))
        await s.commit()


async def _run(fake: FakeGraph, collector_id: str, roles=SITE_ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[collector_id],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _all(model):
    async with SessionLocal() as s:
        return list((await s.execute(select(model))).scalars())


def test_registered():
    reg = load_collectors()
    sites, lists = reg.get("sharepoint.sites"), reg.get("sharepoint.lists")
    assert sites.phase == 4 and sites.depends_on == ("entra.groups",)
    assert set(sites.permissions) == {"Sites.Read.All", "Reports.Read.All", "ReportSettings.Read.All"}
    assert lists.depends_on == ("sharepoint.sites",) and set(lists.permissions) == {"Sites.Read.All"}


async def test_sites_are_collected_with_select_top_and_paging():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake, "sharepoint.sites")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert fake.first_query["$top"] == ["999"] and "siteCollection" in fake.first_query["$select"][0]
    sites = {s.id: s for s in await _all(Site)}
    assert set(sites) == {sid(1), sid(2), sid(3), sid(4)}
    assert sites[sid(4)].is_personal_site and not sites[sid(1)].is_personal_site
    assert sites[sid(1)].site_collection_id == cid(1)
    assert sites[sid(2)].group_id == "g-1" and sites[sid(1)].group_id is None
    # Hub, sharing capability and label aren't available from Graph v1.0.
    assert sites[sid(1)].hub_name is None and sites[sid(1)].sharing_capability is None
    assert row.detail["sites"] == 4 and row.detail["usage_rows"] == 2


async def test_usage_joins_on_site_id_not_url():
    await _seed()
    await _run(FakeGraph(), "sharepoint.sites")
    usage = {u.site_id: u for u in await _all(SiteUsage)}
    assert set(usage) == {cid(1), cid(99)}
    u = usage[cid(1)]
    assert u.file_count == 120 and u.storage_used_bytes == 1048576 and u.last_activity_date == date(2026, 12, 5)
    sites = {s.id: s for s in await _all(Site)}
    assert sites[sid(1)].owner_display_name == "Alex Doe" and sites[sid(2)].owner_display_name is None


async def test_tenant_settings_are_skipped_with_a_reason_when_not_granted():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake, "sharepoint.sites")
    ts = row.detail["tenant_settings"]
    assert ts["status"] == "skipped" and "SharePointTenantSettings.Read.All" in ts["reason"]
    assert "/v1.0/admin/sharepoint/settings" not in fake.calls


async def test_tenant_settings_are_collected_when_granted_and_a_403_is_not_fatal():
    await _seed()
    row = await _run(FakeGraph(), "sharepoint.sites", roles=[*SITE_ROLES, "SharePointTenantSettings.Read.All"])
    ts = row.detail["tenant_settings"]
    assert row.status == "succeeded" and ts["status"] == "collected"
    assert ts["sharingCapability"] == "externalUserSharingOnly" and ts["sharingBlockedDomainList_count"] == 2
    bad = FakeGraph()
    bad.settings_status = 403
    row = await _run(bad, "sharepoint.sites", roles=[*SITE_ROLES, "SharePointTenantSettings.Read.All"])
    assert row.status == "succeeded" and row.detail["tenant_settings"]["status"] == "skipped"


async def test_a_failed_usage_report_makes_the_run_partial_but_keeps_the_sites():
    await _seed()
    fake = FakeGraph()
    fake.report_status = 500
    row = await _run(fake, "sharepoint.sites")
    assert row.status == "partial" and "usage report" in row.error
    assert len(await _all(Site)) == 4 and await _all(SiteUsage) == []


async def test_a_site_that_disappears_is_soft_deleted_after_a_complete_run():
    await _seed()
    async with SessionLocal() as s:
        s.add(Site(id=sid(50), site_collection_id=cid(50), display_name="Old"))
        await s.commit()
    row = await _run(FakeGraph(), "sharepoint.sites")
    assert row.status == "succeeded"
    sites = {s.id: s for s in await _all(Site)}
    assert sites[sid(50)].deleted_at is not None and sites[sid(1)].deleted_at is None


async def _seed_sites_for_lists(n_sites=3):
    await _seed()
    async with SessionLocal() as s:
        for n in range(1, n_sites + 1):
            s.add(Site(id=sid(n), site_collection_id=cid(n), display_name=f"Site {n}",
                       last_modified_at=datetime(2026, 11, 1, tzinfo=timezone.utc)))
        s.add(Site(id=sid(8), site_collection_id=cid(8), is_personal_site=True))
        s.add(Site(id=sid(9), site_collection_id=cid(9), archive_status="fullyArchived"))
        await s.commit()


async def test_lists_keep_visible_lists_and_skip_personal_and_archived_sites():
    await _seed_sites_for_lists()
    fake = FakeGraph()
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    read = [s for b in fake.batches for s in b]
    assert sorted(read) == [sid(1), sid(2), sid(3)]
    lists = await _all(SiteList)
    assert len(lists) == 3 and {li.id for li in lists} == {"l1"}  # the hidden list is dropped
    assert all(li.template == "genericList" for li in lists)
    # Items are counted by paging (3 a page here): 7 items, 3 pages, newest modified time kept.
    assert all(li.item_count == 7 and li.item_pages == 3 and not li.item_count_capped for li in lists)
    assert all(li.last_item_modified_at is not None and li.item_count_collected_at for li in lists)
    sites = {s.id: s for s in await _all(Site)}
    assert sites[sid(1)].list_count == 1 and sites[sid(1)].lists_collected_at is not None
    assert sites[sid(8)].list_count is None
    assert row.detail["lists"] == 3 and row.detail["sites_read"] == 3
    assert row.detail["lists_counted"] == 3 and row.detail["item_pages_fetched"] == 9
    # Only id and lastModifiedDateTime are asked for, 5000 at a time, and never $orderby.
    q = fake.item_calls[0][1]
    assert q["$select"] == ["id,lastModifiedDateTime"] and q["$top"] == ["5000"] and "$orderby" not in q


async def test_unchanged_sites_are_not_read_again_but_changed_ones_are():
    await _seed_sites_for_lists()
    await _run(FakeGraph(), "sharepoint.lists", roles=["Sites.Read.All"])
    again = FakeGraph()
    row = await _run(again, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded" and again.batches == [] and row.detail["sites_unchanged"] == 3
    assert again.item_calls == [] and row.detail["lists_count_unchanged"] == 3  # lists unchanged: no recount
    async with SessionLocal() as s:
        site = await s.get(Site, sid(2))
        site.last_modified_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        await s.commit()
    changed = FakeGraph()
    await _run(changed, "sharepoint.lists", roles=["Sites.Read.All"])
    assert [x for b in changed.batches for x in b] == [sid(2)]


async def test_stale_sites_are_read_again_after_30_days():
    await _seed_sites_for_lists(1)
    await _run(FakeGraph(), "sharepoint.lists", roles=["Sites.Read.All"])
    async with SessionLocal() as s:
        site = await s.get(Site, sid(1))
        site.lists_collected_at = datetime.now(timezone.utc) - timedelta(days=31)
        await s.commit()
    fake = FakeGraph()
    await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert [x for b in fake.batches for x in b] == [sid(1)]


async def test_a_list_that_is_gone_or_now_hidden_is_soft_deleted():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = [
        {"id": "l1", "displayName": "Documents", "list": {"template": "documentLibrary", "hidden": False}},
        {"id": "l3", "displayName": "Tasks", "list": {"template": "genericList", "hidden": False}},
    ]
    await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert {li.id for li in await _all(SiteList) if li.deleted_at is None} == {"l1", "l3"}
    async with SessionLocal() as s:
        site = await s.get(Site, sid(1))
        site.lists_collected_at = None
        await s.commit()
    fake2 = FakeGraph()
    fake2.lists[1] = [{"id": "l1", "displayName": "Documents", "list": {"template": "documentLibrary", "hidden": True}}]
    await _run(fake2, "sharepoint.lists", roles=["Sites.Read.All"])
    assert [li for li in await _all(SiteList) if li.deleted_at is None] == []


async def test_not_found_is_counted_and_other_errors_make_the_run_partial():
    await _seed_sites_for_lists()
    fake = FakeGraph()
    fake.list_status = {1: 404, 2: 500}
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "partial"
    assert row.detail["sites_not_found"] == 1 and row.detail["errors"] == 1 and row.detail["lists"] == 1


async def test_a_list_that_changed_is_recounted():
    await _seed_sites_for_lists(2)
    await _run(FakeGraph(), "sharepoint.lists", roles=["Sites.Read.All"])
    async with SessionLocal() as s:
        li = (await s.execute(select(SiteList).where(SiteList.site_id == sid(1)))).scalars().first()
        li.last_modified_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        await s.commit()
    fake = FakeGraph()
    fake.item_totals["l1"] = 11
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert len(fake.item_calls) == 4 and row.detail["lists_counted"] == 1  # 11 items, 3 a page
    counts = {li.site_id: li.item_count for li in await _all(SiteList)}
    assert counts[sid(1)] == 11 and counts[sid(2)] == 7


async def test_counting_stops_at_100000_and_marks_the_list_capped():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = [
        {"id": "big", "displayName": "Big", "list": {"template": "genericList", "hidden": False}},
        {"id": "exact", "displayName": "Exact", "list": {"template": "genericList", "hidden": False}},
    ]
    fake.item_totals = {"big": 100_001, "exact": 100_000}
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded"
    by_id = {li.id: li for li in await _all(SiteList)}
    big, exact = by_id["big"], by_id["exact"]
    assert big.item_count == 100_000 and big.item_count_capped is True and big.item_pages == 20
    # Exactly 100,000 with nothing after it is a real count, not a capped one.
    assert exact.item_count == 100_000 and exact.item_count_capped is False
    assert row.detail["lists_capped"] == 1


async def test_item_count_errors_make_the_run_partial():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake._items = lambda url, request: json_response(500, {"error": {"code": "x", "message": "m"}})
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "partial" and row.detail["count_errors"] == 1


async def test_a_list_deleted_between_the_passes_is_skipped():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake._items = lambda url, request: json_response(404, {"error": {"code": "x", "message": "m"}})
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded" and row.detail["lists_count_not_found"] == 1


# --- issue #137: small lists are counted from the expand -----------------------
def _items(n: int) -> list[dict]:
    return [{"id": str(i), "lastModifiedDateTime": f"2026-10-{1 + i % 28:02d}T00:00:00Z"} for i in range(n)]


async def test_small_lists_are_counted_from_the_expand_and_only_full_ones_are_paged():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = [
        {"id": "g1", "displayName": "Tasks", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"}, "items": _items(5)},
        {"id": "g2", "displayName": "Big", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"}, "items": _items(200)},
        {"id": "g3", "displayName": "No expand", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"}},
        {"id": "g4", "displayName": "More", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"}, "items": _items(3),
         "items@odata.nextLink": "https://graph.microsoft.com/v1.0/x"},
        {"id": "g5", "displayName": "Empty", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"}, "items": []},
    ]
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    assert "$expand=items($select=lastModifiedDateTime)" in fake.list_urls[0]
    by = {li.id: li for li in await _all(SiteList)}
    assert (by["g1"].item_count, by["g1"].item_pages, by["g1"].item_count_capped) == (5, 0, False)
    assert by["g1"].last_item_modified_at is not None and by["g1"].item_count_collected_at is not None
    assert by["g5"].item_count == 0
    assert {c[0] for c in fake.item_calls} == {"g2", "g3", "g4"}  # 200 or more, absent, or continued
    assert by["g2"].item_count == 7 and by["g2"].item_pages == 3
    assert row.detail["lists_counted_inline"] == 2 and row.detail["lists_counted"] == 3


async def test_an_earlier_count_survives_when_the_expand_cannot_count_the_list():
    await _seed_sites_for_lists(1)
    first = FakeGraph()
    first.lists[1] = [{"id": "g1", "displayName": "Tasks", "lastModifiedDateTime": "2026-01-01T00:00:00Z", "list": {"template": "genericList"},
                       "items": _items(5)}]
    await _run(first, "sharepoint.lists", roles=["Sites.Read.All"])
    async with SessionLocal() as s:  # the site has changed since: it is read again
        site = (await s.execute(select(Site).where(Site.id == sid(1)))).scalar_one()
        site.last_modified_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        await s.commit()
    again = FakeGraph()
    again.lists[1] = [{"id": "g1", "displayName": "Tasks", "lastModifiedDateTime": "2020-01-01T00:00:00Z", "list": {"template": "genericList"},
                       "items": _items(200)}]
    await _run(again, "sharepoint.lists", roles=["Sites.Read.All"])
    li = (await _all(SiteList))[0]
    assert li.item_count == 5 and again.item_calls == []  # unchanged since it was counted: not paged


# --- issue #133: the optional admin list --------------------------------------
def _admin_items() -> list[dict]:
    return [
        {"id": "1", "fields": {"SiteId": "{" + cid(1).upper() + "}", "ExternalSharing": "ExternalUserAndGuestSharing",
                               "HubSiteId": cid(2), "AllowGuestUserSignIn": True,
                               "CreatedBy": "alex@contoso.example", "State": 2, "ArchiveStatus": "NotArchived",
                               "AnonymousLinkCount": 4, "CompanyLinkCount": 9}},
        {"id": "2", "fields": {"SiteId": cid(2), "ExternalSharing": "Disabled", "HubSiteId": cid(2)}},
        {"id": "3", "fields": {"Title": "no site id"}},
    ]


async def test_the_admin_list_is_always_read_without_any_settings_switch():
    await _seed()
    fake = FakeGraph()
    fake.admin_items = _admin_items()
    row = await _run(fake, "sharepoint.sites")
    assert row.detail["admin_list"]["status"] == "collected"
    assert any("DO_NOT_DELETE" in c for c in fake.calls)
    assert not hasattr(AppConfig, "sharepoint_admin_list_enabled")


async def test_the_admin_list_fills_the_five_columns():
    await _seed()
    fake = FakeGraph()
    fake.admin_items = _admin_items()
    row = await _run(fake, "sharepoint.sites")
    assert row.status == "succeeded", row.error
    d = row.detail["admin_list"]
    assert d["status"] == "collected" and d["items_read"] == 3 and d["site_collections"] == 2
    sites = {s.id: s for s in await _all(Site)}
    one, two, three = sites[sid(1)], sites[sid(2)], sites[sid(3)]
    assert one.sharing_capability == "ExternalUserAndGuestSharing" and one.lock_state_code == 2
    assert (one.admin_archive_status, one.anonymous_link_count, one.company_link_count) == ("NotArchived", 4, 9)
    assert one.hub_site_id == cid(2) and one.hub_name == "Site 2" and one.allow_guest_sign_in is True
    assert one.created_by == "alex@contoso.example"
    assert two.hub_site_id == cid(2) and two.sharing_capability == "Disabled" and two.allow_guest_sign_in is None
    assert three.sharing_capability is None and three.hub_site_id is None


async def test_a_missing_admin_list_is_a_warning_and_keeps_what_was_known():
    await _seed()
    ok = FakeGraph()
    ok.admin_items = _admin_items()
    await _run(ok, "sharepoint.sites")
    gone = FakeGraph()
    gone.admin_status = 404
    row = await _run(gone, "sharepoint.sites")
    assert row.status == "succeeded"
    assert row.detail["admin_list"]["status"] == "unavailable"
    assert "couldn't be read" in row.detail["admin_list"]["reason"]
    sites = {s.id: s for s in await _all(Site)}
    assert sites[sid(1)].sharing_capability == "ExternalUserAndGuestSharing"


async def test_an_admin_list_without_recognisable_site_ids_lists_field_names_only():
    await _seed()
    fake = FakeGraph()
    fake.admin_items = [{"id": "1", "fields": {"Title": "x", "Other": "y"}}]
    row = await _run(fake, "sharepoint.sites")
    d = row.detail["admin_list"]
    assert row.status == "succeeded" and d["status"] == "unavailable" and d["field_names"] == ["Other", "Title"]


# --- efficiency A2: only generic lists are counted ------------------------------
def _meta(lid: str, template: str, *, hidden: bool = False, system: bool = False, items: list | None = None) -> dict:
    item = {"id": lid, "displayName": lid, "lastModifiedDateTime": "2026-01-01T00:00:00Z",
            "list": {"template": template, "hidden": hidden}}
    if system:
        item["system"] = {}
    if items is not None:
        item["items"] = items
    return item


async def test_only_generic_lists_are_counted_and_the_rest_keep_metadata_without_a_count():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = [
        _meta("gen", "genericList"),
        _meta("docs", "documentLibrary", items=_items(5)),  # the expand could count it: still not counted
        _meta("pages", "webPageLibrary"),
        _meta("cal", "events"),
        _meta("todo", "tasks"),
        _meta("news", "announcements"),
        _meta("talk", "discussionBoard"),
        _meta("sys", "genericList", system=True),
        _meta("secret", "genericList", hidden=True),
    ]
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    by = {li.id: li for li in await _all(SiteList)}
    assert set(by) == {"gen", "docs", "pages", "cal", "todo", "news", "talk", "sys"}  # hidden dropped, rest kept
    assert by["gen"].item_count == 7
    for lid in ("docs", "pages", "cal", "todo", "news", "talk", "sys"):
        assert by[lid].item_count is None and by[lid].item_count_collected_at is None, lid
    assert {c[0] for c in fake.item_calls} == {"gen"}  # nothing else was paged
    assert row.detail["lists_not_counted"] == 7 and row.detail["lists_counted"] == 1


async def test_a_count_an_earlier_version_stored_for_a_library_is_cleared_on_the_next_read():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = [_meta("docs", "documentLibrary")]
    await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    async with SessionLocal() as s:
        li = (await s.execute(select(SiteList))).scalars().one()
        li.item_count, li.item_count_collected_at = 900, datetime.now(timezone.utc)
        site = await s.get(Site, sid(1))
        site.lists_collected_at = None  # read the site again
        await s.commit()
    again = FakeGraph()
    again.lists[1] = [_meta("docs", "documentLibrary")]
    await _run(again, "sharepoint.lists", roles=["Sites.Read.All"])
    async with SessionLocal() as s:
        docs = (await s.execute(select(SiteList).where(SiteList.id == "docs"))).scalars().one()
    assert docs.item_count is None


def test_not_counted_reasons_say_why():
    from shared.list_counting import is_counted_list, not_counted_reason

    assert is_counted_list("genericList") and not_counted_reason("genericList") is None
    assert not is_counted_list("genericList", is_hidden=True) and not is_counted_list("genericList", is_system=True)
    assert "Document libraries" in not_counted_reason("documentLibrary")
    assert "generic lists" in not_counted_reason("events") and "events" in not_counted_reason("tasks")
    assert "Hidden" in not_counted_reason("genericList", is_hidden=True)
    assert "System" in not_counted_reason("genericList", is_system=True)
    assert not_counted_reason(None).startswith("Only generic lists")


def test_the_lists_api_shows_not_counted_with_the_reason_never_zero():
    from api.routers.sharepoint import list_item

    lib = list_item(SiteList(site_id="s", id="l", template="documentLibrary", item_count=900,
                             item_count_capped=False, is_hidden=False, is_system=False), None)
    assert lib["item_count"] is None and lib["not_counted_reason"].startswith("Document libraries")
    gen = list_item(SiteList(site_id="s", id="g", template="genericList", item_count=0,
                             item_count_capped=False, is_hidden=False, is_system=False), None)
    assert gen["item_count"] == 0 and gen["not_counted_reason"] is None
    waiting = list_item(SiteList(site_id="s", id="w", template="genericList", item_count=None,
                                 item_count_capped=False, is_hidden=False, is_system=False), None)
    assert waiting["item_count"] is None and waiting["not_counted_reason"] is None


async def test_a_small_generic_list_gets_no_delta_link():
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert fake.delta_calls == []  # 7 items: counted in one page, nothing to keep up to date
    assert (await _all(SiteList))[0].items_delta_link is None


# --- efficiency B9: list item delta for large generic lists ---------------------------
BIG = [{"id": "big", "displayName": "Big", "lastModifiedDateTime": "2026-11-01T00:00:00Z",
        "list": {"template": "genericList", "hidden": False}}]


async def _big_list_counted(total: int = 6000) -> FakeGraph:
    await _seed_sites_for_lists(1)
    fake = FakeGraph()
    fake.lists[1] = BIG
    fake.item_totals["big"] = total
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    return fake


async def _touch_list(**changes) -> None:
    async with SessionLocal() as s:
        li = (await s.execute(select(SiteList))).scalars().one()
        li.last_modified_at = datetime.now(timezone.utc) + timedelta(minutes=5)
        for k, v in changes.items():
            setattr(li, k, v)
        await s.commit()


async def test_a_large_list_is_counted_in_full_once_and_a_delta_link_is_kept():
    first = await _big_list_counted()
    assert len(first.item_calls) == 2  # 6,000 items at 5,000 a page
    assert [c["token"] for c in first.delta_calls] == [["latest"]]  # a link for the list's state now, no items read
    li = (await _all(SiteList))[0]
    assert li.item_count == 6000 and li.items_delta_link and li.items_delta_at and li.items_full_count_at


async def test_later_runs_read_only_the_changes_and_keep_the_count_exact():
    await _big_list_counted()
    await _touch_list()
    fake = FakeGraph()
    fake.delta_changes["big"] = [
        {"id": "n1", "createdDateTime": "2099-01-01T00:00:00Z", "lastModifiedDateTime": "2099-01-01T00:00:00Z"},
        {"id": "n2", "createdDateTime": "2099-01-02T00:00:00Z", "lastModifiedDateTime": "2099-01-02T00:00:00Z"},
        {"id": "old", "createdDateTime": "2020-01-01T00:00:00Z", "lastModifiedDateTime": "2026-12-01T00:00:00Z"},  # an edit
        {"id": "gone", "deleted": {"state": "deleted"}},
    ]
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    assert fake.item_calls == []  # no item was paged
    assert len(fake.delta_calls) == 1 and "token" in fake.delta_calls[0]
    li = (await _all(SiteList))[0]
    assert li.item_count == 6000 + 2 - 1 and not li.item_count_capped and li.item_pages == 1
    assert li.last_item_modified_at.replace(tzinfo=None) == datetime(2099, 1, 2)
    assert li.items_delta_link and li.items_full_count_at is not None
    assert row.detail["lists_counted_by_delta"] == 1 and row.detail["lists_counted_in_full"] == 0
    # The new link is used next time.
    await _touch_list()
    again = FakeGraph()
    again.delta_changes["big"] = []
    await _run(again, "sharepoint.lists", roles=["Sites.Read.All"])
    assert again.item_calls == [] and again.delta_calls[0]["token"][0].startswith("next")
    assert (await _all(SiteList))[0].item_count == 6001


async def test_an_unchanged_list_is_not_read_at_all():
    await _big_list_counted()
    fake = FakeGraph()  # the list date hasn't moved since the count
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert fake.item_calls == [] and fake.delta_calls == [] and row.detail["lists_count_unchanged"] == 1


async def test_a_refused_or_expired_delta_link_falls_back_to_a_full_count():
    await _big_list_counted()
    await _touch_list()
    fake = FakeGraph()
    fake.item_totals["big"] = 6010
    fake.delta_status = 410  # resyncRequired: the link expired
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    li = (await _all(SiteList))[0]
    assert li.item_count == 6010 and len(fake.item_calls) == 2
    assert row.detail["delta_fallbacks"] == 1 and row.detail["lists_counted_in_full"] == 1
    assert li.items_delta_link is None  # the list can't give a new link now: counted in full next time


async def test_a_list_last_counted_in_full_over_90_days_ago_is_counted_in_full_again():
    await _big_list_counted()
    await _touch_list(items_full_count_at=datetime.now(timezone.utc) - timedelta(days=91))
    fake = FakeGraph()
    fake.item_totals["big"] = 6003
    row = await _run(fake, "sharepoint.lists", roles=["Sites.Read.All"])
    assert len(fake.item_calls) == 2 and row.detail["lists_counted_in_full"] == 1
    assert [c.get("token") for c in fake.delta_calls] == [["latest"]]  # only a fresh link, no delta read
    li = (await _all(SiteList))[0]
    assert li.item_count == 6003 and li.items_full_count_at is not None


class _Req:
    """A stand-in graph for ``delta_count``: serves the given bodies in order."""

    def __init__(self, *bodies: dict) -> None:
        self.bodies, self.urls = list(bodies), []

    async def request(self, url, params=None, **_kw):
        self.urls.append(url)
        return self.bodies.pop(0)


def _row(count: int, **kw):
    from worker.collectors.sharepoint_sites import ListRow

    base = dict(site_id="s", id="l", modified=None, count=count, counted_at=None, template="genericList",
                is_hidden=False, is_system=False, capped=False, newest=None, delta_link="https://x/delta?token=a",
                delta_at=datetime(2026, 12, 1, tzinfo=timezone.utc), full_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    return ListRow(**{**base, **kw})


async def test_delta_count_follows_pages_counts_adds_and_removes_and_never_goes_below_zero():
    from types import SimpleNamespace

    from worker.collectors.sharepoint_sites import delta_count

    added = {"id": "a", "createdDateTime": "2026-12-05T00:00:00Z", "lastModifiedDateTime": "2026-12-05T00:00:00Z"}
    edited = {"id": "e", "createdDateTime": "2026-01-05T00:00:00Z", "lastModifiedDateTime": "2026-12-06T00:00:00Z"}
    ctx = SimpleNamespace(graph=_Req(
        {"value": [added, edited], "@odata.nextLink": "https://x/delta?page=2"},
        {"value": [{"id": "d1", "deleted": {}}, {"id": "d2", "deleted": {}}, "junk"],
         "@odata.deltaLink": "https://x/delta?token=b"}))
    out = await delta_count(ctx, _row(300))
    assert out["item_count"] == 300 + 1 - 2 and out["item_pages"] == 2 and out["items_delta_link"].endswith("token=b")
    assert out["last_item_modified_at"] == datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert ctx.graph.urls == ["https://x/delta?token=a", "https://x/delta?page=2"]
    # More removals than the count held (an item created and deleted between syncs): clamped at 0.
    low = await delta_count(SimpleNamespace(graph=_Req({"value": [{"id": "x", "deleted": {}}] * 5,
                                                         "@odata.deltaLink": "https://x/d"})), _row(3))
    assert low["item_count"] == 0 and low["clamped"] is True


async def test_delta_count_over_the_cap_is_stored_capped_and_drops_the_link():
    from types import SimpleNamespace

    from worker.collectors.sharepoint_common import ITEM_COUNT_CAP
    from worker.collectors.sharepoint_sites import delta_count

    new = [{"id": str(i), "createdDateTime": "2099-01-01T00:00:00Z"} for i in range(3)]
    out = await delta_count(SimpleNamespace(graph=_Req({"value": new, "@odata.deltaLink": "https://x/d"})),
                            _row(ITEM_COUNT_CAP - 2))
    assert out["item_count"] == ITEM_COUNT_CAP and out["item_count_capped"] is True and out["items_delta_link"] is None


async def test_a_delta_response_without_a_link_is_an_error_so_the_caller_falls_back():
    from types import SimpleNamespace

    import pytest

    from worker.collectors.sharepoint_sites import delta_count
    from worker.graph import GraphError

    with pytest.raises(GraphError):
        await delta_count(SimpleNamespace(graph=_Req({"value": []})), _row(300))


def test_a_delta_link_is_used_only_for_large_uncapped_lists_with_a_recent_full_count():
    from worker.collectors.sharepoint_sites import _delta_usable

    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    assert _delta_usable(_row(300), now)
    assert not _delta_usable(_row(199), now)  # small: a page is as cheap
    assert not _delta_usable(_row(300, capped=True), now)
    assert not _delta_usable(_row(300, delta_link=None), now)
    assert not _delta_usable(_row(300, full_at=datetime(2026, 9, 1, tzinfo=timezone.utc)), now)  # over 90 days


async def test_the_admin_list_asks_only_for_the_fields_the_transform_reads():
    await _seed()
    fake = FakeGraph()
    fake.admin_items = _admin_items()
    await _run(fake, "sharepoint.sites")
    expand = fake.admin_queries[0]["$expand"][0]
    assert expand.startswith("fields($select=") and "SiteId" in expand and "AnonymousLinkCount" in expand
    assert "Title" not in expand


async def test_the_admin_list_falls_back_to_all_fields_when_the_field_list_is_refused():
    await _seed()

    class Picky(FakeGraph):
        def __call__(self, request):
            query = parse_qs(request.url.query.decode())
            if "DO_NOT_DELETE" in request.url.path and "$select" in query.get("$expand", [""])[0]:
                self.admin_queries.append(query)
                return json_response(400, {"error": {"code": "invalidRequest", "message": "no"}})
            return super().__call__(request)

    fake = Picky()
    fake.admin_items = _admin_items()
    row = await _run(fake, "sharepoint.sites")
    assert row.detail["admin_list"]["status"] == "collected"
    assert fake.admin_queries[-1]["$expand"] == ["fields"]
