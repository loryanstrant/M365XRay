"""``sharepoint.media_files``, ``onedrive.accounts`` and ``onedrive.files`` end to end: real
runner, SQLite, fake Graph with the live response shapes (issues #44, #45)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.files_models import (
    MediaCreatorTotal,
    MediaFile,
    MediaFileSummary,
    OneDriveAccount,
    OneDriveFile,
    OneDriveFileCount,
    OneDriveUserList,
)
from shared.history_models import Principal
from shared.models import AppConfig, CollectorRun, CollectorState, Organisation
from shared.site_models import Site
from shared.user_models import User
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

TENANT = "11111111-2222-3333-4444-555555555555"
S1 = "aaaaaaaa-0000-0000-0000-000000000001"
S2 = "aaaaaaaa-0000-0000-0000-000000000002"
DOWNLOAD = "https://reports.example.test/data/onedrive"
HOST = "contoso-my.sharepoint.com"
ACCOUNTS_ROLES = ["Reports.Read.All", "ReportSettings.Read.All"]
FILES_ROLES = ["Files.Read.All"]
REPORT = (
    "Report Refresh Date,Site Id,Site URL,Owner Display Name,Is Deleted,Last Activity Date,File Count,"
    "Active File Count,Storage Used (Byte),Storage Allocated (Byte),Owner Principal Name,Report Period\n"
    f"2026-12-08,{S1},https://{HOST}/personal/ann_contoso_com,Ann One,False,2026-12-01,120,12,5000000,1000000000,ann@contoso.com,30\n"
    f"2026-12-08,{S2},https://{HOST}/personal/gone_contoso_com,Gone,True,2026-01-01,7,0,1000,1000000000,gone@contoso.com,30\n"
)
HASHED = REPORT.replace("Ann One", "0123456789ABCDEF0123456789ABCDEF").replace(
    "ann@contoso.com", "0123456789ABCDEF0123456789ABCDEF")


async def _seed(region: str | None = "AUS", initial_domain: str | None = "contoso.onmicrosoft.com"):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted", search_region=region))
        s.add(User(id="u-ann", user_principal_name="ann@contoso.com", display_name="Ann One"))
        s.add(Organisation(id=TENANT, initial_domain=initial_domain))
        s.add(CollectorState(collector_id="entra.users", enabled=True,
                             last_success_at=datetime(2026, 12, 9, tzinfo=timezone.utc)))
        await s.commit()


async def _run(collector_id: str, handler, roles: list[str]):
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[collector_id],
        graph_factory=lambda config: make_client(handler, roles=list(roles)),
    )


async def _row(run_id: int) -> CollectorRun:
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _all(model):
    async with SessionLocal() as s:
        return list((await s.execute(select(model))).scalars())


def test_registered():
    reg = load_collectors()
    assert set(reg.get("sharepoint.media_files").permissions) == {"Files.Read.All"}
    assert set(reg.get("onedrive.files").permissions) == {"Files.Read.All", "Sites.Read.All"}
    assert reg.get("onedrive.files").title == "Loop and Whiteboard files, and OneDrive lists"
    assert set(reg.get("onedrive.accounts").permissions) == {"Reports.Read.All", "ReportSettings.Read.All"}
    assert reg.get("onedrive.accounts").phase == 4


def _hit(n: int, *, size: int = 2_000_000_000, personal: bool = True, name: str | None = None,
         email: str | None = "ann@contoso.com") -> dict:
    where = f"https://{HOST}/personal/ann_contoso_com/Documents" if personal else \
        "https://contoso.sharepoint.com/sites/team/Shared Documents"
    user = {"displayName": "Ann One"}
    if email:
        user["email"] = email
    return {"hitId": f"ITEM{n}", "rank": n, "resource": {
        "@odata.type": "#microsoft.graph.driveItem", "id": f"ITEM{n}", "name": name or f"clip{n}.mp4",
        "size": size, "webUrl": f"{where}/{name or f'clip{n}.mp4'}",
        "createdDateTime": "2026-05-01T10:00:00Z", "lastModifiedDateTime": "2026-05-02T10:00:00Z",
        "createdBy": {"user": user},
        "parentReference": {"driveId": "b!d1", "siteId": f"{HOST},{S1},bbbbbbbb-0000-0000-0000-000000000001"},
    }}


def _list_hit(n: int, *, url: str | None = None, creator: str = "Ann One",
              site: str = "ann_contoso_com") -> dict:
    return {"hitId": f"LIST{n}", "rank": n, "resource": {
        "@odata.type": "#microsoft.graph.list", "id": f"LIST{n}",
        "webUrl": url or f"https://{HOST}/personal/{site}/Lists/Todo{n}",
        "createdBy": {"user": {"displayName": creator}}}}


def _container(total: int, hits=(), aggregations=()) -> dict:
    return {"value": [{"searchTerms": [], "hitsContainers": [{
        "total": total, "moreResultsAvailable": False, "hits": list(hits),
        "aggregations": list(aggregations)}]}]}


class FakeSearch:
    """Answers ``POST /v1.0/search/query`` (and ``GET /sites/root``) from the request body.

    Datasets are lists of hits. Keyset requests (sort ``[DocId]``) are answered from the
    dataset ordered by a synthetic index document ID (the hit's position + 1, times 7); plain
    requests page with ``from`` / ``size``.
    """

    def __init__(self, *, media=None, kinds=None, lists=None, private_total=27, shared_total=27,
                 refuse_private=False, refuse_sort=False, no_docid=False, lists_status=200,
                 root="contoso.sharepoint.com") -> None:
        self.media = media if media is not None else [_hit(1), _hit(2, personal=False, size=3_000_000_000)]
        self.kinds = kinds if kinds is not None else {
            "loop": [_hit(i, name=f"plan{i}.loop") for i in (1, 2)],
            "fluid": [_hit(3, name="x.fluid", personal=False)],
            "whiteboard": [_hit(4, name="b.whiteboard")]}
        self.lists = lists if lists is not None else [_list_hit(1), _list_hit(2)]
        self.private_total, self.shared_total = private_total, shared_total
        self.refuse_private, self.refuse_sort, self.no_docid = refuse_private, refuse_sort, no_docid
        self.lists_status, self.root = lists_status, root
        self.requests: list[dict] = []
        self.root_calls = 0

    def _dataset(self, req: dict) -> list[dict]:
        kql = req["query"]["queryString"]
        if req["entityTypes"] == ["list"]:
            return self.lists
        if "filetype:mp4" in kql:
            if "size>" in kql:
                big = [h for h in self.media if h["resource"]["size"] > 104_857_600]
                return sorted(big, key=lambda h: -h["resource"]["size"])
            return self.media
        for kind in ("loop", "fluid", "whiteboard"):
            if f"filetype:{kind}" in kql and " OR " not in kql:
                return self.kinds[kind]
        return []

    @staticmethod
    def _project(hit: dict, req: dict) -> dict:
        """With ``fields`` the resource holds only those fields (plus the type and listItem)."""
        wanted = req.get("fields")
        if not wanted:
            return hit
        res = {k: v for k, v in hit["resource"].items() if k in wanted or k in ("@odata.type", "listItem")}
        return {**hit, "resource": res}

    def _with_docids(self, data: list[dict]) -> list[tuple[int, dict]]:
        out = []
        for i, h in enumerate(data):
            h = json.loads(json.dumps(h))
            docid = (i + 1) * 7
            if not self.no_docid:
                h["resource"]["listItem"] = {"fields": {"indexdocid": str(docid)}}
            out.append((docid, h))
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1.0/sites/root":
            self.root_calls += 1
            if self.root is None:
                return json_response(403, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, {"siteCollection": {"hostname": self.root}})
        assert request.url.path == "/v1.0/search/query", request.url
        req = json.loads(request.content)["requests"][0]
        self.requests.append(req)
        assert req["region"] == "AUS" and req["size"] <= 500
        private = "sharePointOneDriveOptions" in req
        if private and self.refuse_private:
            return json_response(400, {"error": {"code": "badRequest", "message": "includeContent"}})
        kql = req["query"]["queryString"]
        if req["entityTypes"] == ["list"] and self.lists_status != 200:
            return json_response(self.lists_status, {"error": {"code": "x", "message": "no"}})
        total = self.private_total if private else self.shared_total
        if "aggregations" in req:
            return json_response(200, _container(total, aggregations=[
                {"field": "fileType", "buckets": [{"key": "mp4", "count": 20}, {"key": "mov", "count": 7}]},
                {"field": "size", "buckets": [{"key": "range(,104857600)", "count": 24},
                                              {"key": "range(104857600,1073741824)", "count": 2},
                                              {"key": "range(1073741824,5368709120)", "count": 1},
                                              {"key": "range(5368709120,)", "count": 0}]}]))
        data = self._dataset(req)
        since = re.search(r"LastModifiedTime>=(\d{4}-\d{2}-\d{2})", kql)
        if since:  # an incremental read: only what changed on or after that day
            data = [h for h in data if h["resource"].get("lastModifiedDateTime", "")[:10] >= since.group(1)]
        sort = (req.get("sortProperties") or [{}])[0].get("name")
        if sort == "[DocId]":
            if self.refuse_sort:
                return json_response(400, {"error": {"code": "badRequest", "message": "sort"}})
            assert "indexdocid" in req.get("fields", ["indexdocid"])
            m = re.search(r"indexdocid>(\d+)", kql)
            last = int(m.group(1)) if m else 0
            rows = [self._project(h, req) for d, h in self._with_docids(data) if d > last]
            return json_response(200, _container(len(data), rows[req["from"]:req["from"] + req["size"]]))
        if req["size"] == 1 and "sortProperties" not in req:
            return json_response(200, _container(total))  # a count-only probe
        start = req["from"]
        return json_response(200, _container(
            len(data), [self._project(h, req) for h in data[start:start + req["size"]]]))


# --- sharepoint.media_files ---------------------------------------------------
async def test_media_files_stores_distribution_and_largest_files():
    await _seed()
    fake = FakeSearch(private_total=30, shared_total=27)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["private_index_ready"] is True and row.detail["rows_stored"] == 2
    assert row.detail["total_hits"] == 30 and row.detail["truncated"] is False
    assert row.detail["attributed_to_users"] == 1 and row.detail["enumeration"] == "keyset"
    files = {f.drive_item_id: f for f in await _all(MediaFile)}
    a = files["b!d1:ITEM1"]
    assert a.owner_user_id == "u-ann" and a.owner_resolved_by == "site_url" and a.location_kind == "onedrive"
    assert a.site_id == S1 and a.size_bytes == 2_000_000_000 and a.extension == "mp4"
    b = files["b!d1:ITEM2"]
    assert b.owner_user_id is None and b.location_kind == "site"
    summary = await _all(MediaFileSummary)
    assert {s.extension: s.file_count for s in summary if s.extension} == {"mp4": 20, "mov": 7}
    assert [s.file_count for s in summary if s.size_band] == [24, 2, 1, 0]
    assert all(s.region == "AUS" and s.run_id == row.collection_run_id for s in summary)
    assert any("sharePointOneDriveOptions" in r for r in fake.requests)


async def test_media_totals_sum_size_and_group_by_creator_email():
    await _seed()
    async with SessionLocal() as s:
        s.add(Principal(identifier="ann@contoso.com", kind="upn", object_id="u-ann"))
        await s.commit()
    media = [_hit(1, size=2_000_000_000), _hit(2, size=50_000_000), _hit(3, size=3_000_000_000, email="bo@contoso.com"),
             _hit(4, size=10, email=None)]
    row = await _row(await _run("sharepoint.media_files", FakeSearch(media=media), FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["enumerated_files"] == 4 and row.detail["total_bytes"] == 5_050_000_010
    assert row.detail["totals_complete"] is True and row.detail["files_without_creator_email"] == 1
    assert row.detail["creators_stored"] == 2 and row.detail["creators_unresolved"] == 1
    assert len(await _all(MediaFile)) == 2  # only the files over 100 MB are stored individually
    rows = await _all(MediaCreatorTotal)
    total = [r for r in rows if r.scope == "total"][0]
    assert (total.file_count, total.total_bytes) == (4, 5_050_000_010)
    by = {r.creator_email: r for r in rows if r.scope == "creator"}
    assert (by["ann@contoso.com"].file_count, by["ann@contoso.com"].total_bytes) == (2, 2_050_000_000)
    assert by["ann@contoso.com"].creator_user_id == "u-ann" and by["bo@contoso.com"].creator_user_id is None


async def test_media_files_enumerates_past_1000_by_keyset_paging():
    await _seed()
    media = [_hit(i, size=200_000_000 if i % 2 else 1000) for i in range(1, 1701)]
    fake = FakeSearch(media=media)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["enumerated_files"] == 1700 and row.detail["rows_stored"] == 850
    assert row.detail["truncated"] is False and len(await _all(MediaFile)) == 850
    keyset = [r for r in fake.requests if r.get("sortProperties")]
    assert [r["size"] for r in keyset] == [500, 500, 500, 500] and all("indexdocid" in r["fields"] for r in keyset)
    assert "indexdocid>" not in keyset[0]["query"]["queryString"]
    assert "indexdocid>3500" in keyset[1]["query"]["queryString"]


async def test_media_files_fall_back_to_the_largest_files_when_sorting_is_refused():
    await _seed()
    media = [_hit(i, size=200_000_000 + i) for i in range(1, 1301)]
    fake = FakeSearch(media=media, refuse_sort=True)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["enumeration"] == "offset" and row.detail["totals_complete"] is False
    assert row.detail["rows_stored"] == 1000 and row.detail["large_files"] == 1300
    assert row.detail["truncated"] is True and row.detail["total_bytes"] is None
    assert await _all(MediaCreatorTotal) == []
    sizes = [r["size"] for r in fake.requests if "size>" in r["query"]["queryString"]]
    assert sizes == [500, 500]


def test_media_kql_has_no_is_document_filter_and_folders_are_skipped():
    from worker.collectors import sharepoint_media_files as m

    assert "isDocument" not in m.KQL and "filetype:mp4" in m.KQL
    file_hit = _hit(1)
    assert m.is_file_hit(file_hit)
    with_facet = _hit(2)
    with_facet["resource"].pop("size")
    with_facet["resource"]["file"] = {"mimeType": "video/mp4"}
    assert m.is_file_hit(with_facet)
    folder = _hit(3)
    folder["resource"]["folder"] = {"childCount": 2}
    assert not m.is_file_hit(folder) and m.media_row(folder, {}) is None
    no_size = _hit(4)
    no_size["resource"].pop("size")
    assert not m.is_file_hit(no_size)


async def test_media_files_never_sends_is_document():
    await _seed()
    fake = FakeSearch()
    await _run("sharepoint.media_files", fake, FILES_ROLES)
    assert fake.requests and all("isDocument" not in r["query"]["queryString"] for r in fake.requests)


async def test_media_files_falls_back_to_shared_content_when_private_is_refused():
    await _seed()
    fake = FakeSearch(refuse_private=True)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded"
    assert row.detail["private_content_requested"] is False and row.detail["private_index_ready"] is None
    assert len(await _all(MediaFile)) == 2


async def test_media_files_skips_without_a_search_region():
    await _seed(region=None)
    fake = FakeSearch()
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "skipped" and "region" in (row.skip_reason or "").lower()
    assert fake.requests == [] and await _all(MediaFile) == []


# --- onedrive.files -----------------------------------------------------------
async def test_onedrive_files_counts_and_enumerates_each_kind():
    await _seed()
    fake = FakeSearch(private_total=19, shared_total=19)
    row = await _row(await _run("onedrive.files", fake, FILES_ROLES))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["counts"] == {"loop": 2, "fluid": 1, "whiteboard": 1, "list": 2}
    assert row.detail["private_index_ready"] is False and row.detail["lists"] == "counted"
    assert row.detail["truncated"] is False and row.detail["personal_host_source"] == "root_site"
    counts = {c.kind: c for c in await _all(OneDriveFileCount)}
    assert counts["loop"].hit_count == 2 and counts["loop"].truncated is False
    assert counts["list"].hit_count == 2 and counts["list"].region == "AUS"
    files = {f.name: f for f in await _all(OneDriveFile)}
    assert set(files) == {"plan1.loop", "plan2.loop", "x.fluid", "b.whiteboard"}
    assert files["plan1.loop"].owner_user_id == "u-ann" and files["x.fluid"].location_kind == "site"
    lists_req = [r for r in fake.requests if r["entityTypes"] == ["list"]][0]
    assert f'path:"https://{HOST}"' in lists_req["query"]["queryString"]


async def test_onedrive_files_enumerates_every_hit_past_1000():
    await _seed()
    kinds = {"loop": [_hit(i, name=f"p{i}.loop") for i in range(1, 1201)], "fluid": [], "whiteboard": []}
    row = await _row(await _run("onedrive.files", FakeSearch(kinds=kinds), FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["counts"]["loop"] == 1200 and row.detail["truncated"] is False
    assert len([f for f in await _all(OneDriveFile) if f.kind == "loop"]) == 1200
    assert row.detail["enumeration"]["loop"] == "keyset"


async def test_onedrive_files_fall_back_to_from_size_with_no_cap_when_sorting_is_refused():
    await _seed()
    kinds = {"loop": [_hit(i, name=f"p{i}.loop") for i in range(1, 1201)], "fluid": [], "whiteboard": []}
    row = await _row(await _run("onedrive.files", FakeSearch(kinds=kinds, refuse_sort=True), FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["enumeration"]["loop"] == "offset" and row.detail["truncated"] is False
    assert len([f for f in await _all(OneDriveFile) if f.kind == "loop"]) == 1200  # past 1,000
    assert any("refused" in n for n in row.detail["enumeration_notes"])


async def test_keyset_requests_ask_for_every_field_the_transforms_read():
    await _seed()
    fake = FakeSearch()
    await _run("onedrive.files", fake, FILES_ROLES)
    for r in fake.requests:
        if r.get("sortProperties"):
            want = {"indexdocid", "id", "webUrl", "createdBy"} if r["entityTypes"] == ["list"] else {
                "indexdocid", "id", "name", "size", "webUrl", "createdBy", "createdDateTime",
                "lastModifiedDateTime", "parentReference"}
            assert want <= set(r["fields"]), r["entityTypes"]


async def test_onedrive_files_fall_back_when_hits_carry_no_index_doc_id():
    await _seed()
    kinds = {"loop": [_hit(i, name=f"p{i}.loop") for i in range(1, 701)], "fluid": [], "whiteboard": []}
    row = await _row(await _run("onedrive.files", FakeSearch(kinds=kinds, no_docid=True), FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert len([f for f in await _all(OneDriveFile) if f.kind == "loop"]) == 700
    assert row.detail["enumeration"]["loop"] == "offset" and row.detail["truncated"] is False


async def test_onedrive_lists_are_counted_per_user_without_system_lists():
    await _seed()
    async with SessionLocal() as s:
        s.add(User(id="u-bo", user_principal_name="bo@contoso.com", display_name="Bo Two"))
        s.add(OneDriveAccount(site_id=S1, site_url=f"https://{HOST}/personal/ann_contoso_com", user_id="u-ann"))
        await s.commit()
    lists = [_list_hit(1), _list_hit(2), _list_hit(3, creator="app@sharepoint"),
             _list_hit(4, url=f"https://{HOST}/personal/ann_contoso_com/SitePages/x.aspx"),
             _list_hit(5, site="bo_contoso_com"), _list_hit(6, site="gone_contoso_com")]
    row = await _row(await _run("onedrive.files", FakeSearch(lists=lists), FILES_ROLES))
    assert row.status == "succeeded", row.error
    d = row.detail
    assert d["lists_index_total"] == 6 and d["lists_system_excluded"] == 1 and d["lists_not_list_url"] == 1
    assert d["lists_sites"] == 3 and d["lists_resolved_to_user"] == 2 and d["lists_unresolved_sites"] == 1
    assert d["counts"]["list"] == 4  # the tenant total excludes system lists
    by = {r.site_url: r for r in await _all(OneDriveUserList)}
    ann = by[f"https://{HOST}/personal/ann_contoso_com"]
    assert (ann.user_id, ann.list_count, ann.owner_resolved_by) == ("u-ann", 2, "accounts")
    bo = by[f"https://{HOST}/personal/bo_contoso_com"]
    assert (bo.user_id, bo.list_count, bo.owner_resolved_by) == ("u-bo", 1, "site_url")
    assert by[f"https://{HOST}/personal/gone_contoso_com"].user_id is None


async def test_personal_host_comes_from_the_root_site_not_the_initial_domain():
    await _seed(initial_domain="contoso.onmicrosoft.com")
    fake = FakeSearch(root="fabrikam.sharepoint.com")
    row = await _row(await _run("onedrive.files", fake, FILES_ROLES))
    assert row.detail["personal_host_source"] == "root_site"
    req = [r for r in fake.requests if r["entityTypes"] == ["list"]][0]
    assert 'path:"https://fabrikam-my.sharepoint.com"' in req["query"]["queryString"]


async def test_personal_host_falls_back_to_the_initial_domain_when_the_root_site_is_unreadable():
    await _seed(initial_domain="contoso.onmicrosoft.com")
    fake = FakeSearch(root=None)
    row = await _row(await _run("onedrive.files", fake, FILES_ROLES))
    assert row.status == "succeeded" and row.detail["personal_host_source"] == "initial_domain"
    req = [r for r in fake.requests if r["entityTypes"] == ["list"]][0]
    assert 'path:"https://contoso-my.sharepoint.com"' in req["query"]["queryString"]


async def test_onedrive_lists_failure_only_means_not_counted():
    await _seed()
    row = await _row(await _run("onedrive.files", FakeSearch(lists_status=400), FILES_ROLES))
    assert row.status == "succeeded" and row.detail["lists"].startswith("not counted")
    assert "list" not in {c.kind for c in await _all(OneDriveFileCount)}
    assert await _all(OneDriveUserList) == []


async def test_onedrive_lists_need_sites_read_all_but_files_are_still_collected():
    """Searching lists needs Sites.Read.All, not Files.Read.All; it is optional here."""
    await _seed()
    row = await _row(await _run("onedrive.files", FakeSearch(lists_status=403), FILES_ROLES))
    assert row.status == "succeeded", row.error
    assert row.detail["lists"].startswith("not counted: searching lists needs Sites.Read.All")
    assert row.detail["skipped_optional_permissions"] == ["Sites.Read.All"]
    assert row.detail["counts"]["loop"] >= 0 and "list" not in row.detail["counts"]
    assert await _all(OneDriveUserList) == []


# --- efficiency B8: weekly incremental reads, monthly full enumeration ---------------------
def _changed(hit: dict) -> dict:
    """The same hit, modified long after any watermark."""
    hit = json.loads(json.dumps(hit))
    hit["resource"]["lastModifiedDateTime"] = "2099-01-01T00:00:00Z"
    return hit


async def _age_runs(days: int) -> None:
    """Make every recorded run look ``days`` old, so the next run decides full or incremental from that."""
    from datetime import timedelta

    async with SessionLocal() as s:
        for r in (await s.execute(select(CollectorRun))).scalars():
            r.started_at = datetime.now(timezone.utc) - timedelta(days=days)
        await s.commit()


def _keyset_queries(fake: FakeSearch, entity: str = "driveItem") -> list[str]:
    return [r["query"]["queryString"] for r in fake.requests
            if r.get("sortProperties") and r["entityTypes"] == [entity]]


def test_a_read_plan_narrows_only_an_incremental_query():
    from datetime import date

    from worker.collectors.search_common import ReadPlan

    assert ReadPlan("full", None, None, "x").narrow("filetype:loop") == "filetype:loop"
    inc = ReadPlan("incremental", date(2026, 12, 1), None, "x")
    assert inc.narrow("filetype:loop") == "(filetype:loop) AND LastModifiedTime>=2026-12-01"
    assert inc.incremental and inc.detail()["read_since"] == "2026-12-01"


async def test_media_files_first_run_is_full_then_weekly_runs_read_only_what_changed():
    await _seed()
    full = FakeSearch()
    row1 = await _row(await _run("sharepoint.media_files", full, FILES_ROLES))
    assert row1.status == "succeeded", row1.error
    assert row1.detail["read_mode"] == "full" and row1.detail["read_complete"] is True
    assert all("LastModifiedTime" not in q for q in _keyset_queries(full))
    assert len(await _all(MediaFile)) == 2

    # A week later: one file changed (and grew); the other is untouched.
    fake = FakeSearch(media=[_changed(_hit(1, size=4_000_000_000)), _hit(2, personal=False, size=3_000_000_000)])
    row2 = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row2.status == "succeeded", row2.error
    assert row2.detail["read_mode"] == "incremental" and row2.detail["read_since"]
    assert all("LastModifiedTime>=" in q for q in _keyset_queries(fake))
    assert row2.detail["rows_stored"] == 1 and row2.detail["enumeration"] == "keyset"
    files = {f.drive_item_id: f for f in await _all(MediaFile)}
    assert files["b!d1:ITEM1"].size_bytes == 4_000_000_000  # updated
    assert files["b!d1:ITEM2"].deleted_at is None  # untouched file kept, not swept
    assert row2.detail["complete"] is False  # an incremental read never sweeps
    # The all-files and per-creator totals come from the last full read and are carried to the new run.
    assert row2.detail["totals_complete"] is True and row2.detail["enumerated_files"] == 2
    assert row2.detail["total_bytes"] == 5_000_000_000 and row2.detail["large_files"] == 2
    carried = [r for r in await _all(MediaCreatorTotal) if r.run_id == row2.collection_run_id]
    assert {r.scope for r in carried} == {"total", "creator"}
    assert [r.total_bytes for r in carried if r.scope == "total"] == [5_000_000_000]


async def test_media_files_full_enumeration_returns_after_28_days_and_sweeps_deleted_files():
    await _seed()
    await _run("sharepoint.media_files", FakeSearch(), FILES_ROLES)
    await _age_runs(30)
    fake = FakeSearch(media=[_hit(1)])  # the second file was deleted
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.detail["read_mode"] == "full" and "28 days" in row.detail["read_reason"]
    assert all("LastModifiedTime" not in q for q in _keyset_queries(fake))
    files = {f.drive_item_id: f for f in await _all(MediaFile)}
    assert files["b!d1:ITEM1"].deleted_at is None and files["b!d1:ITEM2"].deleted_at is not None


async def test_onedrive_files_weekly_runs_read_only_changes_and_keep_the_tenant_counts():
    await _seed()
    first = FakeSearch(private_total=19, shared_total=19)
    row1 = await _row(await _run("onedrive.files", first, FILES_ROLES))
    assert row1.detail["read_mode"] == "full" and row1.detail["read_complete"] is True
    assert all("LastModifiedTime" not in q for q in _keyset_queries(first))
    loops = [_hit(i, name=f"plan{i}.loop") for i in (1, 2)]
    kinds = {"loop": [_changed(loops[0]), loops[1]], "fluid": [_hit(3, name="x.fluid", personal=False)],
             "whiteboard": [_hit(4, name="b.whiteboard")]}
    fake = FakeSearch(kinds=kinds, private_total=23, shared_total=23)
    row2 = await _row(await _run("onedrive.files", fake, FILES_ROLES))
    assert row2.status == "succeeded", row2.error
    assert row2.detail["read_mode"] == "incremental" and row2.detail["complete"] is False
    assert all("LastModifiedTime>=" in q for q in _keyset_queries(fake))
    assert not any("LastModifiedTime" in q for q in _keyset_queries(fake, "list"))  # Lists are always counted in full
    # Only the changed loop file was read, but the tenant count still comes from the whole index.
    assert row2.detail["counts"]["loop"] == 23 and row2.detail["rows_stored"] == 1
    files = {f.name: f for f in await _all(OneDriveFile)}
    assert files["plan2.loop"].deleted_at is None  # not seen this run, and not swept either


async def test_onedrive_files_deleted_files_are_swept_by_the_monthly_full_read():
    await _seed()
    await _run("onedrive.files", FakeSearch(), FILES_ROLES)
    await _age_runs(35)
    kinds = {"loop": [_hit(1, name="plan1.loop")], "fluid": [_hit(3, name="x.fluid", personal=False)],
             "whiteboard": [_hit(4, name="b.whiteboard")]}
    row = await _row(await _run("onedrive.files", FakeSearch(kinds=kinds), FILES_ROLES))
    assert row.detail["read_mode"] == "full" and row.detail["complete"] is True
    files = {f.name: f for f in await _all(OneDriveFile)}
    assert files["plan2.loop"].deleted_at is not None and files["plan1.loop"].deleted_at is None


async def test_a_run_that_was_not_complete_cannot_be_the_base_of_an_incremental_read():
    await _seed()
    await _run("onedrive.files", FakeSearch(), FILES_ROLES)
    async with SessionLocal() as s:  # pretend that run was cut short (a cap, say)
        for r in (await s.execute(select(CollectorRun))).scalars():
            r.detail = {**(r.detail or {}), "read_complete": False}
        await s.commit()
    row = await _row(await _run("onedrive.files", FakeSearch(), FILES_ROLES))
    assert row.detail["read_mode"] == "full" and "no complete full read" in row.detail["read_reason"]


# --- onedrive.accounts --------------------------------------------------------
class FakeReport:
    def __init__(self, csv=REPORT, concealed=False) -> None:
        self.csv, self.concealed, self.auth_on_download = csv, concealed, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1.0/admin/reportSettings":
            return json_response(200, {"displayConcealedNames": self.concealed})
        if path == "/v1.0/reports/getOneDriveUsageAccountDetail(period='D30')":
            return httpx.Response(302, headers={"Location": DOWNLOAD})
        if str(request.url) == DOWNLOAD:
            self.auth_on_download.append(request.headers.get("Authorization"))
            return httpx.Response(200, content=self.csv.encode("utf-8-sig"))
        raise AssertionError(f"unexpected {request.method} {request.url}")


async def test_accounts_join_users_and_store_every_onedrive():
    await _seed()
    fake = FakeReport()
    row = await _row(await _run("onedrive.accounts", fake, ACCOUNTS_ROLES))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert fake.auth_on_download == [None]
    assert row.detail["report_rows"] == 2 and row.detail["stored"] == 2
    assert row.detail["resolved_by_upn"] == 1 and row.detail["unmatched"] == 1
    accounts = {a.site_url.rsplit("/", 1)[1]: a for a in await _all(OneDriveAccount)}
    ann = accounts["ann_contoso_com"]
    assert ann.user_id == "u-ann" and ann.resolved_by == "upn" and ann.site_id == S1
    assert ann.file_count == 120 and ann.storage_used_bytes == 5_000_000
    assert accounts["gone_contoso_com"].is_deleted and accounts["gone_contoso_com"].user_id is None
    # A second run updates in place.
    row2 = await _row(await _run("onedrive.accounts", FakeReport(), ACCOUNTS_ROLES))
    assert row2.status == "succeeded" and len(await _all(OneDriveAccount)) == 2


async def test_accounts_with_every_site_url_blank_are_stored_by_site_id():
    await _seed()
    async with SessionLocal() as s:
        s.add(Site(id=f"{HOST},{S1},bbbbbbbb-0000-0000-0000-000000000001", site_collection_id=S1,
                   web_url=f"https://{HOST}/personal/ann_contoso_com", is_personal_site=True,
                   is_site_collection_root=True))
        await s.commit()
    blank = REPORT.replace(f"https://{HOST}/personal/ann_contoso_com", "").replace(
        f"https://{HOST}/personal/gone_contoso_com", "")
    row = await _row(await _run("onedrive.accounts", FakeReport(blank), ACCOUNTS_ROLES))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["stored"] == 2 and row.detail["totals"]["accounts"] == 2
    accounts = {a.site_id: a for a in await _all(OneDriveAccount)}
    assert accounts[S1].user_id == "u-ann" and accounts[S1].resolved_by == "upn"
    assert accounts[S1].site_url == f"https://{HOST}/personal/ann_contoso_com"  # from sites
    assert accounts[S2].site_url is None and accounts[S2].is_deleted


async def test_concealed_names_keep_totals_only_and_make_the_run_partial():
    await _seed()
    row = await _row(await _run("onedrive.accounts", FakeReport(HASHED, concealed=True), ACCOUNTS_ROLES))
    assert row.status == "partial" and "conceal" in (row.error or "").lower()
    assert row.detail["names_concealed"] is True and row.detail["stored"] == 0
    assert row.detail["totals"]["accounts"] == 2 and row.detail["totals"]["files"] == 127
    assert await _all(OneDriveAccount) == []
