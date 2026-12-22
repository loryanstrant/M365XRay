"""``groups.mailbox_activity`` end to end: real runner, SQLite, fake Graph (issue #38)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import json
from urllib.parse import unquote, urlsplit

import httpx
import pytest
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_activity_models import GroupReportActivity
from shared.group_models import Group
from datetime import datetime, timezone

from shared.models import AppConfig, CollectorRun, CollectorState
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import groups_mailbox_activity as gma
from worker.collectors import load_collectors, runner

P = Path(__file__).parent / "payloads" / "group_activity"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Reports.Read.All", "ReportSettings.Read.All"]
G1, G2, G3 = (f"11111111-0000-0000-0000-00000000000{i}" for i in (1, 2, 3))
DOWNLOAD = "https://reports.example.test/data/abc"


async def _seed(ids=(G1, G2, G3)):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        for i, gid in enumerate(ids):
            s.add(Group(id=gid, display_name=f"Group {i}", group_type="m365"))
        s.add(CollectorState(collector_id="entra.groups", enabled=True,
                             last_success_at=datetime(2026, 12, 9, tzinfo=timezone.utc)))
        await s.commit()


class FakeGraph:
    def __init__(self, csv="report.csv", concealed=False, settings_status=200, report_status=302):
        self.csv, self.concealed = csv, concealed
        self.settings_status, self.report_status = settings_status, report_status
        self.calls: list[str] = []
        self.auth_on_download: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(request.url.path)
        if request.url.path == "/v1.0/admin/reportSettings":
            if self.settings_status != 200:
                return json_response(self.settings_status, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, {"displayConcealedNames": self.concealed})
        if request.url.path == "/v1.0/reports/getOffice365GroupsActivityDetail(period='D180')":
            if self.report_status == 403:
                return json_response(403, {"error": {"code": "Forbidden", "message": "no"}})
            return httpx.Response(302, headers={"Location": DOWNLOAD})
        if url == DOWNLOAD:
            self.auth_on_download.append(request.headers.get("Authorization"))
            return httpx.Response(200, content=(P / self.csv).read_bytes())
        raise AssertionError(f"unexpected {request.method} {url}")


async def _run(fake):
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[gma.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(ROLES)),
    )


async def _row(run_id):
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _stored():
    async with SessionLocal() as s:
        return {r.group_id: r for r in (await s.execute(select(GroupReportActivity))).scalars()}


def test_registered():
    spec = load_collectors().get(gma.COLLECTOR_ID)
    assert spec.phase == 3 and spec.depends_on == ("entra.groups",)
    assert set(spec.permissions) == {"Reports.Read.All", "ReportSettings.Read.All", "Group.Read.All"}


async def test_collects_the_report_and_follows_the_redirect_without_credentials():
    await _seed()
    fake = FakeGraph()
    row = await _row(await _run(fake))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["report_rows"] == 5 and row.detail["stored"] == 3
    assert row.detail["deleted_groups"] == 1 and row.detail["unknown_group"] == 1
    assert fake.auth_on_download == [None]
    # One report call, one settings call: never one per group.
    assert fake.calls.count("/v1.0/reports/getOffice365GroupsActivityDetail(period='D180')") == 1
    stored = await _stored()
    a = stored[G1]
    assert a.last_activity_date == date(2026, 12, 5) and a.mailbox_active and a.sharepoint_active
    assert a.mailbox_received_count == 45 and a.mailbox_storage_bytes == 14400000
    assert stored[G2].last_activity_date is None and not stored[G2].mailbox_active
    assert stored[G3].engage_active


async def test_second_run_updates_in_place():
    await _seed()
    await _run(FakeGraph())
    row = await _row(await _run(FakeGraph()))
    assert row.status == "succeeded" and len(await _stored()) == 3


async def test_concealed_report_is_partial_but_stores_what_it_can_join():
    await _seed()
    row = await _row(await _run(FakeGraph("report_concealed.csv", concealed=True)))
    assert row.status == "partial"
    assert row.detail["names_concealed"] is True and row.detail["unresolved"] == 1
    stored = await _stored()
    assert list(stored) == [G1] and stored[G1].report_group_name is None


async def test_settings_permission_missing_is_not_fatal():
    await _seed()
    row = await _row(await _run(FakeGraph(settings_status=403)))
    assert row.status == "succeeded" and row.detail["names_concealed"] is False


async def test_report_forbidden_is_a_failure_with_the_reason():
    await _seed()
    row = await _row(await _run(FakeGraph(report_status=403)))
    assert row.status in ("failed", "skipped")
    assert len(await _stored()) == 0


# --- optional newest conversation per group (issue #156) --------------------------
class ConversationGraph(FakeGraph):
    """The report fakes plus ``$batch`` answers for the conversations calls."""

    def __init__(self, *, orderable=True, status=200, **kw):
        super().__init__(**kw)
        self.orderable, self.status = orderable, status
        self.asked: list[str] = []
        self.dates = {G1: ["2026-12-01T10:00:00Z", "2026-12-07T08:30:00Z"], G2: [], G3: ["2026-11-02T00:00:00Z"]}

    def _item(self, req):
        parts = unquote(urlsplit(req["url"]).path).strip("/").split("/")
        gid, ordered = parts[1], "orderby" in req["url"]
        self.asked.append(req["url"])
        if self.status != 200:
            return {"id": req["id"], "status": self.status, "body": {"error": {"code": "x"}}}
        if ordered and not self.orderable:
            return {"id": req["id"], "status": 400, "body": {"error": {"code": "BadRequest"}}}
        dates = sorted(self.dates[gid], reverse=True)
        value = [{"id": f"c{i}", "lastDeliveredDateTime": d} for i, d in enumerate(dates)]
        return {"id": req["id"], "status": 200, "body": {"value": value[:1] if ordered else value}}

    def __call__(self, request):
        if request.url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        return super().__call__(request)


async def _run_with(fake, roles):
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[gma.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )


def test_newest_delivered_takes_the_latest_date():
    body = {"value": [{"lastDeliveredDateTime": "2026-12-01T00:00:00Z"},
                      {"lastDeliveredDateTime": "2026-12-05T00:00:00Z"}, {"id": "no date"}]}
    assert gma.newest_delivered(body) == datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert gma.newest_delivered({"value": []}) is None and gma.newest_delivered(None) is None


async def test_reads_the_newest_conversation_for_every_group_in_the_report():
    await _seed()
    fake = ConversationGraph()
    row = await _row(await _run_with(fake, [*ROLES, "Group.Read.All"]))
    assert row.status == "succeeded", row.error or row.skip_reason
    stored = await _stored()
    # The report can miss mail, so groups it shows as quiet are asked too.
    assert not stored[G2].mailbox_active
    assert {u.split("/")[2] for u in fake.asked} == set(stored) == {G1, G2, G3}
    assert stored[G2].last_delivered_at is None and stored[G2].last_delivered_checked_at is not None
    assert stored[G1].last_delivered_at.replace(tzinfo=timezone.utc) == datetime(2026, 12, 7, 8, 30, tzinfo=timezone.utc)
    assert stored[G1].last_delivered_checked_at is not None
    assert row.detail["last_delivered"]["ordered_supported"] is True
    # The report's own columns are untouched.
    assert stored[G1].mailbox_received_count == 45


async def test_falls_back_to_the_first_page_when_ordering_is_not_supported():
    await _seed()
    fake = ConversationGraph(orderable=False)
    row = await _row(await _run_with(fake, [*ROLES, "Group.Read.All"]))
    assert row.status == "succeeded", row.error or row.skip_reason
    stored = await _stored()
    assert stored[G1].last_delivered_at.replace(tzinfo=timezone.utc) == datetime(2026, 12, 7, 8, 30, tzinfo=timezone.utc)
    assert row.detail["last_delivered"]["ordered_supported"] is False


async def test_conversations_are_skipped_without_group_read_all_or_when_refused():
    await _seed()
    fake = ConversationGraph()
    row = await _row(await _run_with(fake, ROLES))
    assert row.status == "succeeded" and fake.asked == []
    assert "Group.Read.All" in row.detail["last_delivered"]["skipped"]
    assert all(r.last_delivered_at is None for r in (await _stored()).values())

    refused = ConversationGraph(status=403)
    row = await _row(await _run_with(refused, [*ROLES, "Group.Read.All"]))
    assert row.status == "succeeded" and row.detail["last_delivered"]["refused"] > 0
    assert all(r.last_delivered_at is None for r in (await _stored()).values())


async def test_a_recent_check_is_not_repeated():
    await _seed()
    first = ConversationGraph()
    await _run_with(first, [*ROLES, "Group.Read.All"])
    second = ConversationGraph()
    await _run_with(second, [*ROLES, "Group.Read.All"])
    assert first.asked and second.asked == []
