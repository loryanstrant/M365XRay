"""Usage-report framework and ``usage.*`` collectors (issues #54, #55).

Pure parsing and concealment against payloads built from the live v1.0 headers
(``tests/payloads/usage/``), the collectors end to end (real runner, SQLite, fake
Graph) and the read API.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.principals import rows_from_user, upsert_principals
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.usage_reports import (
    COVERED_ELSEWHERE, SPEC_BY_ID, SPECS, ReportError, build, headers_of, parse_report, upns_to_resolve,
)
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

P = Path(__file__).parent / "payloads" / "usage"
TENANT = "11111111-2222-3333-4444-555555555555"
U1, U2, U3 = (f"aaaaaaaa-0000-0000-0000-00000000000{i}" for i in (1, 2, 3))
DOWNLOAD = "https://reports.example.test/data/abc"


def text(name: str) -> str:
    return (P / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Specs and pure transforms
# ---------------------------------------------------------------------------
def test_every_report_is_registered_once_and_runnable_alone():
    reg = load_collectors()
    for spec in SPECS:
        c = reg.get(spec.collector_id)
        assert c.phase == 6 and set(c.permissions) == {"Reports.Read.All", "ReportSettings.Read.All"}
    assert len(SPECS) == 12 and len({s.collector_id for s in SPECS}) == 12


def test_reports_collected_elsewhere_and_dropped_ones_have_no_spec():
    functions = {s.function for s in SPECS}
    assert not functions & set(COVERED_ELSEWHERE)
    assert not any("Skype" in f or "Forms" in f or "VivaEngage" in f for f in functions)
    assert SPEC_BY_ID["usage.engage_user"].function == "getYammerActivityUserDetail"


def test_teams_user_types_and_deleted_rows():
    spec = SPEC_BY_ID["usage.teams_user"]
    parsed = parse_report(spec, text("teams_user.csv"))
    assert len(parsed) == 3
    a = parsed[0]
    assert a.object_id == U1 and a.upn == "adele@contoso.test"
    assert a.metrics["private_chat_messages"] == 20 and a.metrics["is_licensed"] is True
    assert a.metrics["audio_seconds"] == 3930 and a.metrics["video_seconds"] == 600
    assert a.metrics["shared_channel_tenants"] == "Fabrikam"
    assert a.last_activity_date == date(2026, 12, 7) and a.period_days == 30
    res = build(spec, parsed)
    assert res.deleted == 1 and len(res.rows) == 2
    assert res.totals["rows"] == 2 and res.totals["with_activity"] == 1
    assert res.totals["sums"]["team_chat_messages"] == 10
    assert res.totals["true_counts"]["is_licensed"] == 2
    assert res.rows[0]["object_key"] == U1 and res.rows[0]["object_id"] == U1


def test_double_spaced_chrome_os_header_is_matched():
    spec = SPEC_BY_ID["usage.teams_device"]
    assert "Used Chrome OS" in headers_of(text("teams_device.csv"))
    rows = build(spec, parse_report(spec, text("teams_device.csv"))).rows
    assert rows[0]["metrics"]["chrome_os"] is False and rows[1]["metrics"]["chrome_os"] is True


def test_upn_rows_resolve_through_the_lookup_and_unresolved_are_kept_and_counted():
    spec = SPEC_BY_ID["usage.mailbox"]
    parsed = parse_report(spec, text("mailbox.csv"))
    assert upns_to_resolve(spec, parsed) == ["adele@contoso.test", "BOB@contoso.test", "stranger@fabrikam.test"]
    res = build(spec, parsed, {"adele@contoso.test": U1, "BOB@contoso.test": U2})
    by_key = {r["object_key"]: r for r in res.rows}
    assert by_key["adele@contoso.test"]["object_id"] == U1
    assert by_key["bob@contoso.test"]["object_id"] == U2 and by_key["bob@contoso.test"]["upn"] == "bob@contoso.test"
    assert by_key["stranger@fabrikam.test"]["object_id"] is None
    assert (res.resolved, res.unresolved) == (2, 1)
    assert by_key["adele@contoso.test"]["metrics"]["has_archive"] is True
    assert by_key["adele@contoso.test"]["metrics"]["created_date"] == "2024-01-02"
    assert res.partial_reason is None


def test_concealed_upn_report_keeps_totals_only_and_says_why():
    spec = SPEC_BY_ID["usage.mailbox"]
    parsed = parse_report(spec, text("mailbox_concealed.csv"))
    assert upns_to_resolve(spec, parsed) == []
    res = build(spec, parsed, names_concealed=True)
    assert res.rows == [] and res.not_joinable == 2 and res.concealed_rows == 2
    assert res.totals["rows"] == 2 and res.totals["sums"]["item_count"] == 1210
    assert "concealed" in res.partial_reason
    # The same file is recognised from the hashes when the setting can't be read.
    assert build(spec, parsed, names_concealed=None).not_joinable == 2


def test_concealed_id_report_still_joins_by_id_and_drops_the_names():
    spec = SPEC_BY_ID["usage.teams_user"]
    res = build(spec, parse_report(spec, text("teams_user_concealed.csv")), names_concealed=True)
    assert len(res.rows) == 1 and res.not_joinable == 0 and res.partial_reason is None
    row = res.rows[0]
    assert row["object_id"] == U1 and row["upn"] is None and row["display_name"] is None


def test_header_only_report_is_no_rows_and_a_missing_key_column_is_an_error():
    spec = SPEC_BY_ID["usage.engage_community"]
    assert parse_report(spec, text("engage_community_empty.csv")) == []
    assert parse_report(spec, "") == []
    with pytest.raises(ReportError):
        parse_report(SPEC_BY_ID["usage.mailbox"], "Report Refresh Date,Foo\n2026-12-08,x\n")


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.collector_id)
def test_every_spec_parses_a_row_built_from_its_own_headers(spec):
    headers = ["Report Refresh Date", "Last Activity Date", "Is Deleted", "Report Period",
               *(c.header for c in spec.columns)]
    for h in (spec.id_header, spec.upn_header, spec.name_header):
        if h and h not in headers:
            headers.append(h)
    values = {"Report Refresh Date": "2026-12-08", "Report Period": "30", "Is Deleted": "False",
              "Last Activity Date": "2026-12-01", "User Id": U1, "Team Id": U1,
              "User Principal Name": "a@contoso.test", "Group Display Name": "Community"}
    line = ",".join(values.get(h, "1") for h in headers)
    res = build(spec, parse_report(spec, ",".join(headers) + "\n" + line + "\n"), {"a@contoso.test": U1})
    assert len(res.rows) == 1 and res.rows[0]["report_id"] == spec.report_id


# ---------------------------------------------------------------------------
# Collectors end to end
# ---------------------------------------------------------------------------
async def _seed():
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        for cid in ("entra.users", "entra.groups"):
            s.add(CollectorState(collector_id=cid, enabled=True,
                                 last_success_at=datetime(2026, 12, 9, tzinfo=timezone.utc)))
        rows = [r for oid, upn in ((U1, "adele@contoso.test"), (U2, "bob@contoso.test"))
                for r in rows_from_user({"id": oid, "userPrincipalName": upn})]
        await upsert_principals(s, rows)
        await s.commit()


class FakeGraph:
    def __init__(self, files: dict[str, str], concealed=False, settings_status=200):
        self.files, self.concealed, self.settings_status = files, concealed, settings_status
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if path == "/v1.0/admin/reportSettings":
            if self.settings_status != 200:
                return json_response(self.settings_status, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, {"displayConcealedNames": self.concealed})
        if path.startswith("/v1.0/reports/"):
            fn = path.split("/")[-1].split("(")[0]
            assert "period='D30'" in path
            return httpx.Response(302, headers={"Location": f"{DOWNLOAD}/{fn}"})
        if str(request.url).startswith(DOWNLOAD):
            fn = str(request.url).rsplit("/", 1)[1]
            return httpx.Response(200, content=self.files[fn].encode("utf-8"))
        raise AssertionError(f"unexpected {request.method} {request.url}")


async def _run(collector_ids, fake):
    return await runner.run_collection(
        SessionLocal, trigger="single" if len(collector_ids) == 1 else "manual", collector_ids=collector_ids,
        graph_factory=lambda config: make_client(fake, roles=["Reports.Read.All", "ReportSettings.Read.All"]),
    )


async def _row(run_id, collector_id):
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(
            CollectorRun.collection_run_id == run_id, CollectorRun.collector_id == collector_id))).scalar_one()


async def _stored(report_id):
    async with SessionLocal() as s:
        return {r.object_key: r for r in (await s.execute(
            select(UsageReportRow).where(UsageReportRow.report_id == report_id))).scalars()}


async def test_mailbox_collector_resolves_upns_stores_snapshot_and_totals():
    await _seed()
    fake = FakeGraph({"getMailboxUsageDetail": text("mailbox.csv")})
    run_id = await _run(["usage.mailbox"], fake)
    row = await _row(run_id, "usage.mailbox")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["resolved"] == 2 and row.detail["unresolved"] == 1
    assert row.detail["principals"]["unresolved"] == 1
    # One report call per run, never per user.
    assert sum(c.startswith("/v1.0/reports/") for c in fake.calls) == 1
    stored = await _stored("mailbox")
    assert stored["adele@contoso.test"].object_id == U1
    assert stored["adele@contoso.test"].metrics["storage_bytes"] == 52428800
    assert stored["stranger@fabrikam.test"].object_id is None
    async with SessionLocal() as s:
        t = (await s.execute(select(UsageReportTotals))).scalar_one()
    assert t.report_refresh_date == date(2026, 12, 8) and t.stored_rows == 3 and t.unresolved_rows == 1
    assert t.totals["sums"]["item_count"] == 1215


async def test_second_run_updates_in_place_and_sweeps_departed_rows():
    await _seed()
    await _run(["usage.mailbox"], FakeGraph({"getMailboxUsageDetail": text("mailbox.csv")}))
    one_user = "\n".join(text("mailbox.csv").splitlines()[:2]) + "\n"
    row = await _row(await _run(["usage.mailbox"], FakeGraph({"getMailboxUsageDetail": one_user})),
                     "usage.mailbox")
    assert row.status == "succeeded"
    live = [k for k, r in (await _stored("mailbox")).items() if r.deleted_at is None]
    assert live == ["adele@contoso.test"]


async def test_concealed_upn_report_is_partial_with_totals_only():
    await _seed()
    fake = FakeGraph({"getMailboxUsageDetail": text("mailbox_concealed.csv")}, concealed=True)
    row = await _row(await _run(["usage.mailbox"], fake), "usage.mailbox")
    assert row.status == "partial"
    assert row.detail["names_concealed"] is True and "concealed" in row.detail["partial_reason"]
    assert await _stored("mailbox") == {}
    async with SessionLocal() as s:
        t = (await s.execute(select(UsageReportTotals))).scalar_one()
    assert t.names_concealed and t.stored_rows == 0 and t.totals["rows"] == 2


async def test_id_keyed_collectors_run_together_and_settings_are_read_once():
    await _seed()
    fake = FakeGraph({"getTeamsUserActivityUserDetail": text("teams_user.csv"),
                      "getTeamsDeviceUsageUserDetail": text("teams_device.csv")})
    run_id = await _run(["usage.teams_user", "usage.teams_device"], fake)
    assert (await _row(run_id, "usage.teams_user")).status == "succeeded"
    assert (await _row(run_id, "usage.teams_device")).status == "succeeded"
    assert fake.calls.count("/v1.0/admin/reportSettings") == 1
    assert set(await _stored("teams_user")) == {U1, U2}
    assert (await _stored("teams_device"))[U2].metrics["chrome_os"] is True


async def test_empty_report_and_unreadable_settings_are_not_failures():
    await _seed()
    fake = FakeGraph({"getYammerGroupsActivityDetail": text("engage_community_empty.csv")}, settings_status=403)
    row = await _row(await _run(["usage.engage_community"], fake), "usage.engage_community")
    assert row.status == "succeeded" and row.detail["stored"] == 0 and row.detail["names_concealed"] is False


# ---------------------------------------------------------------------------
# Streaming (efficiency A8): the CSV is read in chunks, never held whole
# ---------------------------------------------------------------------------
class Chunked(httpx.AsyncByteStream):
    """A response body that arrives in the given pieces."""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def __aiter__(self):
        for c in self.chunks:
            yield c


def _pieces(data: bytes, size: int) -> list[bytes]:
    return [data[i:i + size] for i in range(0, len(data), size)]


class ChunkedGraph(FakeGraph):
    def __init__(self, files, size=7, **kw):
        super().__init__(files, **kw)
        self.size = size

    def __call__(self, request):
        if str(request.url).startswith(DOWNLOAD):
            fn = str(request.url).rsplit("/", 1)[1]
            body = b"\xef\xbb\xbf" + self.files[fn].encode("utf-8")  # the BOM Microsoft puts on the file
            return httpx.Response(200, stream=Chunked(_pieces(body, self.size)))
        return super().__call__(request)


async def test_a_multi_chunk_download_is_streamed_and_parses_like_the_whole_text():
    from worker.collectors.report_stream import stream_report
    from worker.collectors.usage_reports import read_report
    from shared.usage_reports import SPEC_BY_ID, parse_report

    raw = (P / "mailbox.csv").read_bytes().decode("utf-8")
    graph = make_client(ChunkedGraph({"getMailboxUsageDetail": raw}, size=5), roles=["Reports.Read.All"])
    try:
        chunks = [c async for c in stream_report(graph, "/reports/getMailboxUsageDetail(period='D30')")]
        assert len(chunks) > 5 and "".join(chunks) == raw  # many pieces; BOM gone, even split across chunks
        spec = SPEC_BY_ID["usage.mailbox"]
        parsed, headers = await read_report(graph, spec)
        assert parsed == parse_report(spec, raw) and "Report Refresh Date" in headers
    finally:
        await graph.aclose()


async def test_the_collector_stores_the_same_rows_from_a_chunked_download():
    await _seed()
    fake = ChunkedGraph({"getMailboxUsageDetail": text("mailbox.csv")}, size=11)
    row = await _row(await _run(["usage.mailbox"], fake), "usage.mailbox")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["resolved"] == 2 and row.detail["unresolved"] == 1 and row.detail["stored"] == 3
    assert (await _stored("mailbox"))["adele@contoso.test"].metrics["storage_bytes"] == 52428800


async def test_a_missing_key_column_is_found_from_the_header_before_the_body_is_read():
    from shared.usage_reports import ReportError

    await _seed()
    bad = "Report Refresh Date,Something Else\n2026-12-08,x\n"
    row = await _row(await _run(["usage.mailbox"], ChunkedGraph({"getMailboxUsageDetail": bad})), "usage.mailbox")
    assert row.status == "failed" and ReportError.__name__ in row.error


async def test_csv_records_handle_quoted_newlines_doubled_quotes_and_one_character_chunks():
    from worker.collectors.report_stream import csv_records

    source = 'a,b\r\n"x\ny",2\r\n"he said ""hi""",3\r\n\r\nlast,4'  # no final newline

    async def chars():
        for ch in source:
            yield ch

    rows = [r async for r in csv_records(chars())]
    assert rows == [["a", "b"], ["x\ny", "2"], ['he said "hi"', "3"], [], ["last", "4"]]


async def test_a_failed_download_raises_a_graph_error():
    import pytest as _pytest

    from worker.collectors.report_stream import stream_report
    from worker.graph import GraphError

    class Broken(FakeGraph):
        def __call__(self, request):
            if str(request.url).startswith(DOWNLOAD):
                return json_response(500, {"error": {"code": "x", "message": "boom"}})
            return super().__call__(request)

    graph = make_client(Broken({}), roles=["Reports.Read.All"])
    try:
        with _pytest.raises(GraphError):
            [c async for c in stream_report(graph, "/reports/getMailboxUsageDetail(period='D30')")]
    finally:
        await graph.aclose()


# ---------------------------------------------------------------------------
# Read API
# ---------------------------------------------------------------------------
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


async def test_read_api_is_role_gated_sorted_and_joinable(client):
    await _seed()
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.adoption_group_id, cfg.admin_group_id = ORG_GROUP, ADMIN_GROUP
        await s.commit()
    await _run(["usage.mailbox"], FakeGraph({"getMailboxUsageDetail": text("mailbox.csv")}))
    base = "/inventory/usage-reports"
    assert (await client.get(base, headers=_as("person-oid"))).status_code == 403
    assert (await client.get(base)).status_code == 401
    listing = (await client.get(base, headers=_as("adoption-oid"))).json()
    titles = [i["title"] for i in listing["items"]]
    assert titles == sorted(titles, key=str.lower) and len(titles) == 12
    mailbox = next(i for i in listing["items"] if i["report_id"] == "mailbox")
    assert mailbox["stored_rows"] == 3 and mailbox["latest"]["unresolved_rows"] == 1
    assert {c["collector_id"] for c in listing["covered_elsewhere"]} == {
        "onedrive.accounts", "sharepoint.sites", "groups.mailbox_activity"}
    rows = (await client.get(f"{base}/mailbox", headers=_as("admin-oid"))).json()
    assert rows["total"] == 3
    # A-Z by display name by default (Adele, Bob, Stranger).
    assert [r["display_name"] for r in rows["items"]] == ["Adele Vance", "Bob Test", "Stranger"]
    only = (await client.get(f"{base}/mailbox?unresolved=true", headers=_as("admin-oid"))).json()
    assert [r["object_key"] for r in only["items"]] == ["stranger@fabrikam.test"]
    obj = (await client.get(f"{base}/object/{U1.upper()}", headers=_as("admin-oid"))).json()
    assert [r["report_id"] for r in obj["items"]] == ["mailbox"]
    assert (await client.get(f"{base}/nope", headers=_as("admin-oid"))).status_code == 404


# ---------------------------------------------------------------------------
# Exact live headers (v1.0, D30, 10 Dec 2026) and demo data
# ---------------------------------------------------------------------------
_APP_NAMES = ("Outlook", "Word", "Excel", "PowerPoint", "OneNote", "Teams")
_FILES = ("Viewed Or Edited File Count, Synced File Count, Shared Internally File Count, "
          "Shared Externally File Count, Visited Page Count, Assigned Products, Report Period")
LIVE_HEADERS = {
    "getTeamsUserActivityUserDetail": "Report Refresh Date, User Id, User Principal Name, Last Activity Date, Is Deleted, Deleted Date, Assigned Products, Team Chat Message Count, Private Chat Message Count, Call Count, Meeting Count, Meetings Organized Count, Meetings Attended Count, Ad Hoc Meetings Organized Count, Ad Hoc Meetings Attended Count, Scheduled One-time Meetings Organized Count, Scheduled One-time Meetings Attended Count, Scheduled Recurring Meetings Organized Count, Scheduled Recurring Meetings Attended Count, Audio Duration, Video Duration, Screen Share Duration, Audio Duration In Seconds, Video Duration In Seconds, Screen Share Duration In Seconds, Has Other Action, Urgent Messages, Post Messages, Tenant Display Name, Shared Channel Tenant Display Names, Reply Messages, Is Licensed, Report Period",
    "getTeamsTeamActivityDetail": "Report Refresh Date, Team Id, Team Name, Last Activity Date, Team Type, Is Deleted, Report Period, Active Users, Active Channels, Channel Messages, Reactions, Meetings Organized, Post Messages, Reply Messages, Urgent Messages, Mentions, Guests, Active Shared Channels, Active External Users",
    "getTeamsDeviceUsageUserDetail": "Report Refresh Date, User Id, User Principal Name, Last Activity Date, Is Deleted, Deleted Date, Used Web, Used Windows Phone, Used iOS, Used Mac, Used Android Phone, Used Windows, Used  Chrome OS, Used Linux, Is Licensed, Report Period",
    "getMailboxUsageDetail": "Report Refresh Date, User Principal Name, Display Name, Is Deleted, Deleted Date, Created Date, Last Activity Date, Item Count, Storage Used (Byte), Issue Warning Quota (Byte), Prohibit Send Quota (Byte), Prohibit Send/Receive Quota (Byte), Deleted Item Count, Deleted Item Size (Byte), Deleted Item Quota (Byte), Has Archive, Report Period",
    "getEmailActivityUserDetail": "Report Refresh Date, User Principal Name, Display Name, Is Deleted, Deleted Date, Last Activity Date, Send Count, Receive Count, Read Count, Meeting Created Count, Meeting Interacted Count, Assigned Products, Report Period",
    "getEmailAppUsageUserDetail": "Report Refresh Date, User Principal Name, Display Name, Is Deleted, Deleted Date, Last Activity Date, Mail For Mac, Outlook For Mac, Outlook For Windows, Outlook For Mobile, Other For Mobile, Outlook For Web, POP3 App, IMAP4 App, SMTP App, Report Period",
    "getOneDriveActivityUserDetail": "Report Refresh Date, User Principal Name, Is Deleted, Deleted Date, Last Activity Date, " + _FILES,
    "getSharePointActivityUserDetail": "Report Refresh Date, User Principal Name, Is Deleted, Deleted Date, Last Activity Date, " + _FILES,
    "getYammerActivityUserDetail": "Report Refresh Date, User Principal Name, Display Name, User State, State Change Date, Last Activity Date, Posted Count, Read Count, Liked Count, Assigned Products, Report Period",
    "getYammerGroupsActivityDetail": "Report Refresh Date, Group Display Name, Is Deleted, Owner Principal Name, Last Activity Date, Group Type, Office 365 Connected, Member Count, Posted Count, Read Count, Liked Count, Report Period, Network Display Name",
    "getM365AppUserDetail": "Report Refresh Date, User Principal Name, Last Activation Date, Last Activity Date, Report Period, Windows, Mac, Mobile, Web, " + ", ".join(_APP_NAMES) + ", "
    + ", ".join(f"{a} ({p})" for p in ("Windows", "Mac", "Mobile", "Web") for a in _APP_NAMES),
    "getOffice365ActiveUserDetail": "Report Refresh Date, User Principal Name, Display Name, Is Deleted, Deleted Date, Has Exchange License, Has OneDrive License, Has SharePoint License, Has Skype For Business License, Has Yammer License, Has Teams License, Exchange Last Activity Date, OneDrive Last Activity Date, SharePoint Last Activity Date, Skype For Business Last Activity Date, Yammer Last Activity Date, Teams Last Activity Date, Exchange License Assign Date, OneDrive License Assign Date, SharePoint License Assign Date, Skype For Business License Assign Date, Yammer License Assign Date, Teams License Assign Date, Assigned Products",
}


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.collector_id)
def test_every_spec_column_exists_in_the_exact_live_header_row(spec):
    live = LIVE_HEADERS[spec.function].split(", ")
    # Header matching collapses whitespace, so the two-space Chrome OS header still matches.
    from shared.usage_reports import _header
    normalised = {_header(h) for h in live}
    missing = [c.header for c in spec.columns if c.header not in normalised]
    assert not missing
    for h in (spec.id_header, spec.upn_header, spec.name_header):
        assert h is None or h in normalised
    # A payload from the exact live header row parses, with every column typed.
    values = {"Report Refresh Date": "2026-12-08", "Last Activity Date": "2026-12-01", "Is Deleted": "False",
              "Report Period": "30", "User Id": U1, "Team Id": U1, "User Principal Name": "a@contoso.test",
              "Group Display Name": "Community"}
    line = ",".join(values.get(h, "1") for h in live)
    parsed = parse_report(spec, ",".join(live) + "\n" + line + "\n")
    assert len(parsed) == 1 and len(parsed[0].metrics) == len(spec.columns)


async def test_demo_usage_data_joins_to_demo_users_and_clears():
    from scripts.demo import seed_demo
    from shared.models import User
    async with SessionLocal() as s:
        await seed_demo(s)
        user_ids = set((await s.execute(select(User.id))).scalars())
        rows = (await s.execute(select(UsageReportRow))).scalars().all()
        totals = (await s.execute(select(UsageReportTotals))).scalars().all()
    by_report = {}
    for r in rows:
        by_report.setdefault(r.report_id, []).append(r)
    assert {"teams_user", "teams_team", "mailbox", "m365_apps"} <= set(by_report)
    assert {r.object_id for r in by_report["mailbox"]} <= user_ids
    assert len(totals) == len(SPECS) and next(t for t in totals if t.report_id == "mailbox").stored_rows > 0
