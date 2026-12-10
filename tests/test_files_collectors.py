"""``sharepoint.media_files``, ``onedrive.accounts`` and ``onedrive.files`` end to end: real
runner, SQLite, fake Graph with the live response shapes (issues #44, #45)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.files_models import (
    MediaFile,
    MediaFileSummary,
    OneDriveAccount,
    OneDriveFile,
    OneDriveFileCount,
)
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


def _hit(n: int, *, size: int = 2_000_000_000, personal: bool = True, name: str | None = None) -> dict:
    where = f"https://{HOST}/personal/ann_contoso_com/Documents" if personal else \
        "https://contoso.sharepoint.com/sites/team/Shared Documents"
    return {"hitId": f"ITEM{n}", "rank": n, "resource": {
        "@odata.type": "#microsoft.graph.driveItem", "id": f"ITEM{n}", "name": name or f"clip{n}.mp4",
        "size": size, "webUrl": f"{where}/{name or f'clip{n}.mp4'}",
        "createdDateTime": "2026-05-01T10:00:00Z", "lastModifiedDateTime": "2026-05-02T10:00:00Z",
        "createdBy": {"user": {"displayName": "Ann One"}},
        "parentReference": {"driveId": "b!d1", "siteId": f"{HOST},{S1},bbbbbbbb-0000-0000-0000-000000000001"},
    }}


def _container(total: int, hits=(), aggregations=()) -> dict:
    return {"value": [{"searchTerms": [], "hitsContainers": [{
        "total": total, "moreResultsAvailable": False, "hits": list(hits),
        "aggregations": list(aggregations)}]}]}


class FakeSearch:
    """Answers ``POST /v1.0/search/query`` from the request body."""

    def __init__(self, *, private_total=27, shared_total=27, refuse_private=False, lists_status=200,
                 many=0) -> None:
        self.private_total, self.shared_total = private_total, shared_total
        self.refuse_private, self.lists_status, self.many = refuse_private, lists_status, many
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1.0/search/query", request.url
        req = json.loads(request.content)["requests"][0]
        self.requests.append(req)
        assert req["region"] == "AUS" and req["size"] <= 500
        private = "sharePointOneDriveOptions" in req
        if private and self.refuse_private:
            return json_response(400, {"error": {"code": "badRequest", "message": "includeContent"}})
        kql = req["query"]["queryString"]
        if req["entityTypes"] == ["list"]:
            if self.lists_status != 200:
                return json_response(self.lists_status, {"error": {"code": "x", "message": "no"}})
            return json_response(200, _container(1645))
        total = self.private_total if private else self.shared_total
        if "aggregations" in req:
            return json_response(200, _container(total, aggregations=[
                {"field": "fileType", "buckets": [{"key": "mp4", "count": 20}, {"key": "mov", "count": 7}]},
                {"field": "size", "buckets": [{"key": "range(,104857600)", "count": 24},
                                              {"key": "range(104857600,1073741824)", "count": 2},
                                              {"key": "range(1073741824,5368709120)", "count": 1},
                                              {"key": "range(5368709120,)", "count": 0}]}]))
        if "size>" in kql:
            assert req["sortProperties"][0]["name"] == "size"
            if self.many:
                start = req["from"]
                n = max(0, min(req["size"], self.many - start))
                return json_response(200, _container(self.many, [_hit(start + i) for i in range(n)]))
            return json_response(200, _container(2, [_hit(1), _hit(2, personal=False, size=3_000_000_000)]))
        if "filetype:loop" in kql and " OR " not in kql:
            return json_response(200, _container(10, [_hit(i, name=f"plan{i}.loop") for i in (1, 2)]))
        if "filetype:fluid" in kql and " OR " not in kql:
            return json_response(200, _container(5, [_hit(3, name="x.fluid", personal=False)]))
        if "filetype:whiteboard" in kql and " OR " not in kql:
            return json_response(200, _container(4, [_hit(4, name="b.whiteboard")]))
        return json_response(200, _container(total))  # count-only probes


# --- sharepoint.media_files ---------------------------------------------------
def test_registered():
    reg = load_collectors()
    assert set(reg.get("sharepoint.media_files").permissions) == {"Files.Read.All"}
    assert set(reg.get("onedrive.files").permissions) == {"Files.Read.All"}
    assert set(reg.get("onedrive.accounts").permissions) == {"Reports.Read.All", "ReportSettings.Read.All"}
    assert reg.get("onedrive.accounts").phase == 4


async def test_media_files_stores_distribution_and_largest_files():
    await _seed()
    fake = FakeSearch(private_total=30, shared_total=27)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["private_index_ready"] is True and row.detail["rows_stored"] == 2
    assert row.detail["total_hits"] == 30 and row.detail["truncated"] is False
    assert row.detail["attributed_to_users"] == 1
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


async def test_media_files_caps_the_hits_and_pages_at_500():
    await _seed()
    fake = FakeSearch(many=1700)
    row = await _row(await _run("sharepoint.media_files", fake, FILES_ROLES))
    assert row.status == "succeeded" and row.detail["rows_stored"] == 1000
    assert row.detail["large_files"] == 1700 and row.detail["truncated"] is True
    sizes = [r["size"] for r in fake.requests if "size>" in r["query"]["queryString"]]
    assert sizes == [500, 500]
    assert len(await _all(MediaFile)) == 1000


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
    assert row.detail["counts"] == {"loop": 10, "fluid": 5, "whiteboard": 4, "list": 1645}
    assert row.detail["private_index_ready"] is False and row.detail["lists"] == "counted"
    counts = {c.kind: c for c in await _all(OneDriveFileCount)}
    assert counts["loop"].hit_count == 10 and counts["loop"].truncated is True  # 10 hits, 2 listed
    assert counts["list"].hit_count == 1645 and counts["list"].region == "AUS"
    files = {f.name: f for f in await _all(OneDriveFile)}
    assert set(files) == {"plan1.loop", "plan2.loop", "x.fluid", "b.whiteboard"}
    assert files["plan1.loop"].owner_user_id == "u-ann" and files["x.fluid"].location_kind == "site"
    lists_req = [r for r in fake.requests if r["entityTypes"] == ["list"]][0]
    assert f'path:"https://{HOST}"' in lists_req["query"]["queryString"]


async def test_onedrive_lists_failure_only_means_not_counted():
    await _seed()
    row = await _row(await _run("onedrive.files", FakeSearch(lists_status=400), FILES_ROLES))
    assert row.status == "succeeded" and row.detail["lists"].startswith("not counted")
    assert "list" not in {c.kind for c in await _all(OneDriveFileCount)}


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
