"""``groups.mailbox_activity`` end to end: real runner, SQLite, fake Graph (issue #38)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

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
    assert set(spec.permissions) == {"Reports.Read.All", "ReportSettings.Read.All"}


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
