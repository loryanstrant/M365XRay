"""The ``bookings.businesses`` collector end to end: real runner, SQLite, fake Graph.

Graph goes through ``httpx.MockTransport``; payloads are fictional
(``tests/payloads/bookings/``). Covers query splitting, ``$batch``, paging,
throttling, a missing permission, partial failures and soft deletion.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from sqlalchemy import select

from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import bookings_businesses as bb
from worker.collectors import load_collectors, runner

PAYLOADS = Path(__file__).parent / "payloads" / "bookings"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Bookings.Read.All"]
NOW = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
LIST_PATH = "/v1.0/solutions/bookingBusinesses"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch):
    monkeypatch.setattr(bb, "utc_now", lambda: NOW)


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


class FakeBookings:
    """Serves list, ``$batch`` (details + staff) and calendarView from a business list."""

    def __init__(self, names: dict[str, str], *, list_limit: int = 500) -> None:
        self.names = names  # id → displayName
        self.list_limit = list_limit
        self.queries: list[str | None] = []
        self.batch_items: list[dict] = []
        self.calendar_calls: list[str] = []
        self.detail_status: dict[str, int] = {}
        self.calendar_status: dict[str, int] = {}
        self.list_responses: list[httpx.Response] = []

    def _list(self, request: httpx.Request) -> httpx.Response:
        if self.list_responses:
            return self.list_responses.pop(0)
        q = parse_qs(urlsplit(str(request.url)).query).get("query", [None])[0]
        self.queries.append(q)
        ids = [i for i, n in self.names.items() if q is None or q.lower() in n.lower()]
        value = [{"id": i, "displayName": self.names[i]} for i in ids[: self.list_limit]]
        return json_response(200, {"value": value})

    def _item(self, item: dict) -> dict:
        self.batch_items.append(item)
        path = unquote(item["url"])
        assert path.startswith("/solutions/bookingBusinesses/")
        rest = path[len("/solutions/bookingBusinesses/"):]
        if rest.endswith("/staffMembers"):
            assert item.get("headers", {}).get("Prefer") == "include-unknown-enum-members"
            return {"id": item["id"], "status": 200, "body": load("staff_members")}
        bid = rest
        status = self.detail_status.get(bid, 200)
        if status != 200:
            return {"id": item["id"], "status": status,
                    "body": {"error": {"code": "ErrorItemNotFound", "message": "Not found"}}}
        detail = {**load("business_detail"), "id": bid, "displayName": self.names[bid],
                  "email": bid}
        return {"id": item["id"], "status": 200, "body": detail}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        path = unquote(url.path)
        if request.method == "GET" and path == LIST_PATH:
            return self._list(request)
        if request.method == "POST" and path == "/v1.0/$batch":
            body = json.loads(request.content)
            return json_response(200, {"responses": [self._item(i) for i in body["requests"]]})
        if path.endswith("/calendarView"):
            bid = path[len(LIST_PATH) + 1: -len("/calendarView")]
            self.calendar_calls.append(bid)
            status = self.calendar_status.get(bid, 200)
            if status != 200:
                return json_response(status, {"error": {"code": "InternalServerError",
                                                         "message": "Boom"}})
            if "ContosoITDesk" not in bid:
                return json_response(200, load("calendar_view_empty"))
            if "skiptoken" in url.query:
                return json_response(200, load("calendar_view_page2"))
            qs = parse_qs(url.query)
            assert qs["start"] == ["2025-12-08T00:00:00Z"] and qs["end"] == ["2027-03-08T00:00:00Z"]
            return json_response(200, load("calendar_view"))
        raise AssertionError(f"unexpected request {request.method} {request.url}")


def _three() -> dict[str, str]:
    return {i["id"]: i["displayName"] for i in load("businesses_list")["value"]}


async def _run(fake, *, roles=ROLES) -> int:
    return await runner.run_collection(
        SessionLocal,
        trigger="single",
        collector_ids=[bb.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )


async def _row(run_id: int) -> CollectorRun:
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _businesses() -> dict[str, BookingBusiness]:
    async with SessionLocal() as s:
        return {b.id: b for b in (await s.execute(select(BookingBusiness))).scalars().all()}


async def _staff() -> list[BookingStaffMember]:
    async with SessionLocal() as s:
        return list((await s.execute(select(BookingStaffMember))).scalars().all())


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(bb.COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.permissions == ("Bookings.Read.All",)
    assert spec.phase == 1
    assert spec.default_schedule == "weekly"
    assert spec.title == "Bookings"


async def test_collects_calendars_staff_and_appointment_figures():
    await _configure()
    fake = FakeBookings(_three())
    run_id = await _run(fake)

    row = await _row(run_id)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert fake.queries == [None]  # under 500: one list call, no splitting
    assert row.detail["businesses_written"] == 3
    assert row.detail["staff_written"] == 9
    assert row.detail["list_complete"] is True
    assert row.items_read == 3 + 9
    # One $batch of 6 items; one calendarView per business, plus a second page.
    assert len(fake.batch_items) == 6
    assert sorted(fake.calendar_calls) == sorted(
        ["ContosoITDesk@contoso.com"] * 2 + ["FinanceClinic@contoso.com", "LabTours@contoso.com"]
    )

    rows = await _businesses()
    desk = rows["ContosoITDesk@contoso.com"]
    assert desk.display_name == "Contoso IT desk"
    assert desk.is_published is True
    assert desk.staff_count == 3 and desk.administrator_count == 1
    assert desk.appointments_past_90_days == 2
    assert desk.appointments_in_window == 3
    assert desk.appointments_upcoming == 2
    assert desk.last_appointment_at.replace(tzinfo=timezone.utc) == datetime(
        2026, 12, 1, 23, 0, tzinfo=timezone.utc)
    assert desk.first_seen_run_id == run_id and desk.deleted_at is None
    tours = rows["LabTours@contoso.com"]
    assert tours.appointments_in_window == 0 and tours.last_appointment_at is None
    staff = await _staff()
    assert {s.role for s in staff} == {"administrator", "scheduler", "externalGuest"}


async def test_full_list_is_split_with_query(monkeypatch):
    monkeypatch.setattr(bb, "LIST_LIMIT", 3)
    monkeypatch.setattr(bb, "QUERY_ALPHABET", "abc")
    names = {f"cal{n}@contoso.com": name for n, name in enumerate(
        ["aa1", "ab2", "ba3", "bb4", "c5", "ca6", "cc7"])}
    await _configure()
    fake = FakeBookings(names, list_limit=3)
    run_id = await _run(fake)

    row = await _row(run_id)
    assert row.status == "succeeded", row.error
    assert row.detail["list_queries"] == 13  # 1 + 3 + 9
    assert sorted(q for q in fake.queries if q) == sorted(
        ["a", "b", "c", "aa", "ab", "ac", "ba", "bb", "bc", "ca", "cb", "cc"])
    assert set(await _businesses()) == set(names)


async def test_still_full_at_the_deepest_query_is_partial_and_sweeps_nothing(monkeypatch):
    await _configure()
    first = await _run(FakeBookings(_three()))
    assert (await _row(first)).status == "succeeded"

    monkeypatch.setattr(bb, "LIST_LIMIT", 1)
    monkeypatch.setattr(bb, "QUERY_ALPHABET", "o")
    # "o", "oo" … all still match both names, so the deepest query is full too.
    fake = FakeBookings({"ContosoITDesk@contoso.com": "Zoo room one"} | {
        "Other@contoso.com": "Zoo room two"}, list_limit=1)
    second = await _run(fake)
    row = await _row(second)
    assert row.status == "partial"
    assert row.detail["list_complete"] is False
    assert "list_note" in row.detail
    # Finance clinic and Lab tours were not seen, but nothing is removed.
    assert all(b.deleted_at is None for b in (await _businesses()).values())


async def test_removed_calendar_and_its_staff_are_soft_deleted():
    await _configure()
    await _run(FakeBookings(_three()))
    names = _three()
    names.pop("LabTours@contoso.com")
    second = await _run(FakeBookings(names))
    row = await _row(second)
    assert row.status == "succeeded"
    rows = await _businesses()
    assert rows["LabTours@contoso.com"].deleted_at is not None
    assert rows["FinanceClinic@contoso.com"].deleted_at is None
    gone = [s for s in await _staff() if s.business_id == "LabTours@contoso.com"]
    assert gone and all(s.deleted_at is not None for s in gone)


async def test_calendar_deleted_between_list_and_get_is_left_out():
    await _configure()
    fake = FakeBookings(_three())
    fake.detail_status["FinanceClinic@contoso.com"] = 404
    run_id = await _run(fake)
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert set(await _businesses()) == {"ContosoITDesk@contoso.com", "LabTours@contoso.com"}


async def test_unreadable_appointments_make_the_run_partial():
    await _configure()
    fake = FakeBookings(_three())
    fake.calendar_status["LabTours@contoso.com"] = 500
    run_id = await _run(fake)
    row = await _row(run_id)
    assert row.status == "partial"
    assert row.detail["failures"] == 1
    tours = (await _businesses())["LabTours@contoso.com"]
    assert tours.appointments_in_window is None and tours.staff_count == 3


async def test_throttled_list_is_retried():
    await _configure()
    fake = FakeBookings(_three())
    fake.list_responses.append(json_response(
        429, {"error": {"code": "TooManyRequests", "message": "Slow down"}},
        headers={"Retry-After": "2"}))
    run_id = await _run(fake)
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert row.throttle_waits >= 1
    assert len(await _businesses()) == 3


async def test_missing_permission_is_skipped_with_a_reason():
    await _configure()
    run_id = await _run(FakeBookings(_three()), roles=["Organization.Read.All"])
    row = await _row(run_id)
    assert row.status == "skipped"
    assert "Bookings.Read.All" in (row.skip_reason or "")
    assert await _businesses() == {}


async def test_forbidden_list_is_skipped_not_failed():
    await _configure()
    fake = FakeBookings(_three())
    fake.list_responses.append(json_response(
        403, {"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}}))
    run_id = await _run(fake)
    row = await _row(run_id)
    assert row.status == "skipped", row.error


async def test_empty_tenant_succeeds_with_no_rows():
    await _configure()
    run_id = await _run(FakeBookings({}))
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert row.detail["businesses_listed"] == 0
