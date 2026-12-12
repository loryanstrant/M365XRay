"""The ``entra.guests`` collector end to end: real runner, SQLite, fake Graph.

Guests come from the ``users`` table (seeded here as ``entra.users`` would
leave it); ``$batch`` sponsor answers are built per request by
:class:`FakeGraph` from a small in-memory directory of synthetic payloads.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, unquote_plus, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.guest_models import Guest, UserSponsor
from shared.history_models import ObjectChange, RunMetric
from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from shared.user_models import User
from tests.payloads.framework.fakes import json_response, make_client
from worker import derive
from worker.collectors import load_collectors, runner
from worker.collectors.entra_guests import COLLECTOR_ID

PAYLOADS = Path(__file__).parent / "payloads" / "guests"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["User.Read.All"]
NOW = datetime.now(timezone.utc)
G = [f"eeeeeeee-0000-4000-8000-00000000000{i}" for i in range(1, 6)]
MEMBER = "aaaaaaaa-0000-4000-8000-000000000001"
SPONSOR_GROUP = "cccccccc-0000-4000-8000-000000000001"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self) -> None:
        self.sponsors: dict[str, str] = {
            G[0]: "sponsors_user_and_group",
            G[1]: "sponsors_empty",
            G[2]: "sponsors_paged_1",
            G[3]: "sponsors_empty",
        }
        #: Guests whose ``$expand`` comes back at the cap of 20 (the full list is then re-read).
        self.capped: set[str] = {G[2]}
        self.page_size = 100
        self.status: dict[str, int] = {}
        self.throttle_once: set[str] = set()
        self.requests: list[httpx.Request] = []
        self.batch_items: list[dict] = []

    def _item(self, req: dict) -> dict:
        parts = unquote(urlsplit(req["url"]).path).strip("/").split("/")
        assert parts[0] == "users" and parts[2] == "sponsors"
        assert "$select=id,displayName,mail,userPrincipalName" in unquote(req["url"])
        gid = parts[1]
        if gid in self.throttle_once:
            self.throttle_once.discard(gid)
            return {"id": req["id"], "status": 429, "headers": {"Retry-After": "0"},
                    "body": {"error": {"code": "TooManyRequests"}}}
        if gid in self.status:
            return {"id": req["id"], "status": self.status[gid],
                    "body": load("error_forbidden") if self.status[gid] == 403 else {}}
        if gid not in self.sponsors:
            return {"id": req["id"], "status": 404, "body": load("error_not_found")}
        return {"id": req["id"], "status": 200, "headers": {}, "body": load(self.sponsors[gid])}

    def _list(self, url) -> httpx.Response:
        q = unquote_plus(url.query)  # the client form-encodes spaces as "+"
        assert "$filter=userType eq 'Guest'" in q
        assert "$expand=sponsors($select=id,displayName,mail,userPrincipalName)" in q or "skiptoken" in q
        ids = list(self.sponsors)  # the guests Graph knows
        start = int(q.split("skiptoken=p")[1]) if "skiptoken=p" in q else 0
        page = ids[start:start + self.page_size]
        value = []
        for gid in page:
            if gid in self.capped:
                spons = [{"@odata.type": "#microsoft.graph.user", "id": f"bbbbbbbb-0000-4000-8000-{i:012d}"}
                         for i in range(20)]
            else:
                spons = load(self.sponsors[gid])["value"]
            value.append({"id": gid, "sponsors": spons})
        body: dict = {"value": value}
        if start + self.page_size < len(ids):
            body["@odata.nextLink"] = (
                f"https://graph.microsoft.com/v1.0/users?$filter=userType eq 'Guest'&$skiptoken=p{start + self.page_size}")
        return json_response(200, body)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        if url.path == "/v1.0/users":
            return self._list(url)
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batch_items.extend(reqs)
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path == f"/v1.0/users/{G[2]}/sponsors" and "skiptoken=page2" in url.query:
            return json_response(200, load("sponsors_paged_2"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


def _user(uid: str, name: str, **kw) -> User:
    base = dict(id=uid, display_name=name, user_type="Guest", account_enabled=True,
                first_seen_run_id=1, last_seen_run_id=1, sign_in_collected_at=NOW)
    base.update(kw)
    return User(**base)


async def _seed(*, users_succeeded: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        if users_succeeded:
            s.add(CollectorState(collector_id="entra.users", enabled=True, last_success_at=NOW))
        s.add_all([
            _user(MEMBER, "Adele Vance", user_type="Member"),
            _user(G[0], "Pat Partner", mail="pat@fabrikam.example",
                  last_successful_sign_in_date_time=NOW - timedelta(days=5)),
            _user(G[1], "Lee Supplier",
                  user_principal_name="lee_northwind.example#EXT#@contoso.onmicrosoft.com",
                  external_user_state="PendingAcceptance"),
            _user(G[2], "Kim Consultant", mail="kim@tailspin.example", user_type="guest",
                  last_successful_sign_in_date_time=NOW - timedelta(days=400)),
            _user(G[3], "Old Guest", mail="old@fabrikam.example",
                  last_successful_sign_in_date_time=NOW - timedelta(days=200)),
            _user(G[4], "Deleted Guest", mail="gone@fabrikam.example", deleted_at=NOW),
        ])
        await s.commit()


async def _run(fake: FakeGraph, *, roles=ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _guests() -> dict[str, Guest]:
    async with SessionLocal() as s:
        return {g.id: g for g in (await s.execute(select(Guest))).scalars().all()}


async def _sponsors(current: bool = True) -> set[tuple[str, str]]:
    async with SessionLocal() as s:
        rows = (await s.execute(select(UserSponsor))).scalars().all()
    return {(r.user_id, r.sponsor_id) for r in rows if not current or r.deleted_at is None}


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph" and spec.title == "Guests"
    assert spec.permissions == ("User.Read.All",)
    assert spec.depends_on == ("entra.users",)
    assert spec.phase == 1 and spec.default_schedule == "weekly"


async def test_collects_sponsors_domain_and_activity():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["guests"] == 4 and row.detail["sponsors"] == 4
    assert row.detail["guests_without_sponsor"] == 2
    # One list request carries every guest's sponsors (the member and the deleted guest
    # aren't stored as guests). Only the guest at the expand cap is re-read, through $batch,
    # plus the second page of that guest's sponsors: 3 calls, not one per guest.
    assert [i["id"] for i in fake.batch_items] == [G[2]] and row.api_calls == 3
    assert row.detail["sponsor_fallback_reads"] == 1
    listed = [r for r in fake.requests if r.url.path == "/v1.0/users"]
    assert parse_qs(urlsplit(str(listed[0].url)).query)["$top"] == ["999"]  # A9

    guests = await _guests()
    assert set(guests) == set(G[:4])
    assert (guests[G[0]].domain, guests[G[0]].activity_state, guests[G[0]].sponsor_count) == (
        "fabrikam.example", "active", 2)
    assert (guests[G[1]].domain, guests[G[1]].activity_state, guests[G[1]].sponsor_count) == (
        "northwind.example", "never_signed_in", 0)
    assert (guests[G[2]].activity_state, guests[G[2]].sponsor_count) == ("stale", 2)
    assert guests[G[3]].activity_state == "inactive"
    assert all(g.sponsors_collected_at is not None for g in guests.values())
    assert await _sponsors() == {
        (G[0], MEMBER), (G[0], SPONSOR_GROUP),
        (G[2], "aaaaaaaa-0000-4000-8000-000000000002"),
        (G[2], "aaaaaaaa-0000-4000-8000-000000000003"),
    }
    async with SessionLocal() as s:
        grp = await s.get(UserSponsor, (G[0], SPONSOR_GROUP))
        state = await s.get(CollectorState, COLLECTOR_ID)
        added = (await s.execute(select(ObjectChange).where(
            ObjectChange.object_type == "user_sponsor", ObjectChange.change == "added"))).all()
    assert grp.sponsor_type == "group"
    assert state.checkpoint is None and state.last_success_at is not None
    assert len(added) == 4


async def test_second_run_retires_removed_sponsors_and_departed_guests():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    # Between runs: Pat loses the group sponsor; Kim leaves the tenant (Users soft-deletes).
    fake.sponsors[G[0]] = "sponsors_empty"
    async with SessionLocal() as s:
        (await s.get(User, G[2])).deleted_at = NOW
        await s.commit()
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert await _sponsors() == set()
    guests = await _guests()
    assert guests[G[2]].deleted_at is not None  # swept: not a current guest any more
    assert guests[G[0]].deleted_at is None and guests[G[0]].sponsor_count == 0


async def test_guest_gone_from_graph_is_soft_deleted():
    await _seed()
    fake = FakeGraph()
    del fake.sponsors[G[3]]  # no longer listed: deleted after Users ran
    row = await _run(fake)
    assert row.status == "succeeded"
    guests = await _guests()
    assert G[3] not in guests or guests[G[3]].deleted_at is not None


async def test_throttled_batch_items_are_retried():
    await _seed()
    fake = FakeGraph()
    fake.throttle_once = {G[2]}
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert (await _guests())[G[2]].sponsor_count == 2


async def test_item_errors_make_the_run_partial_and_keep_stored_sponsors():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.status[G[2]] = 500  # the capped guest's fallback read fails
    row = await _run(fake)
    assert row.status == "partial"
    assert row.detail["sponsor_errors"] == 1 and "1 guest" in row.error
    # Not complete, so nothing was swept and Pat's sponsors stand.
    assert (G[0], SPONSOR_GROUP) in await _sponsors()
    assert (G[2], "aaaaaaaa-0000-4000-8000-000000000002") in await _sponsors()
    assert (await _guests())[G[2]].sponsor_count == 2


async def test_all_forbidden_fails_as_a_permission_problem():
    await _seed()
    fake = FakeGraph()
    fake.status = {g: 403 for g in G}
    row = await _run(fake)
    assert row.status == "skipped"
    assert "User.Read.All" in (row.skip_reason or "")


async def test_missing_permission_is_skipped_with_a_reason():
    await _seed()
    row = await _run(FakeGraph(), roles=[])
    assert row.status == "skipped" and "User.Read.All" in row.skip_reason


async def test_needs_users_to_have_run():
    await _seed(users_succeeded=False)
    row = await _run(FakeGraph())
    assert row.status == "skipped" and "Users" in row.skip_reason


async def test_resumes_from_a_checkpoint():
    await _seed()
    next_link = "https://graph.microsoft.com/v1.0/users?$filter=userType eq 'Guest'&$skiptoken=p2"
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id=COLLECTOR_ID, enabled=True,
                             checkpoint={"run_id": 1, "data": {"next_link": next_link}}))
        await s.commit()
    fake = FakeGraph()
    fake.page_size = 2
    row = await _run(fake)
    assert row.status == "succeeded"
    assert row.detail.get("resumed_from_checkpoint") is True
    # Only the guests after the checkpoint were read.
    assert set(await _sponsors()) == {(G[2], "aaaaaaaa-0000-4000-8000-000000000002"),
                                       (G[2], "aaaaaaaa-0000-4000-8000-000000000003")}


async def test_derive_step_rebuilds_activity_for_every_guest_and_adds_metrics():
    await _seed()
    async with SessionLocal() as s:
        run = CollectionRun(job_name="manual", trigger="manual", status="succeeded",
                            started_at=NOW)
        s.add(run)
        await s.commit()
        run_id = run.id
    # Guests never ran: derive still gives every current guest a state.
    await derive.run_derive(SessionLocal, run_id)
    guests = await _guests()
    assert set(guests) == set(G[:4])
    assert guests[G[0]].activity_state == "active" and guests[G[0]].sponsor_count is None
    async with SessionLocal() as s:
        metrics = {(m.metric, m.dimension): m.value for m in (await s.scalars(
            select(RunMetric).where(RunMetric.run_id == run_id))).all()}
        stats = (await s.get(CollectionRun, run_id)).stats
    assert stats["derive"]["steps"]["guests.activity"]["status"] == "succeeded"
    assert metrics[("guests.total", "")] == 4
    assert metrics[("guests.activity", "active")] == 1
    assert metrics[("guests.activity", "never_signed_in")] == 1
    assert metrics[("guests.activity", "stale")] == 1
    assert metrics[("guests.domains", "")] == 3

    # A guest whose user is deleted later drops out on the next derive.
    async with SessionLocal() as s:
        (await s.get(User, G[1])).deleted_at = NOW
        await s.commit()
    await derive.run_derive(SessionLocal, run_id)
    assert (await _guests())[G[1]].deleted_at is not None
