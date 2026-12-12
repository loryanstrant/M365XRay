"""The ``entra.users`` collector end to end: real runner, SQLite, fake Graph.

Covers a full delta round, an incremental round from the stored deltaLink
(changes, removals, licence changes, the change log), an expired token,
throttling, a missing sign-in licence or permission, and resuming from a
checkpoint.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import (
    AppConfig,
    CollectorRun,
    CollectorState,
    ObjectChange,
    Principal,
    User,
    UserLicence,
)
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.entra_users import COLLECTOR_ID, SELECT, SIGN_IN_PAGE_SIZE

PAYLOADS = Path(__file__).parent / "payloads" / "users"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["User.Read.All", "AuditLog.Read.All"]
ADELE = "aaaaaaaa-0000-4000-8000-000000000001"
BEN = "aaaaaaaa-0000-4000-8000-000000000002"
CHLOE = "aaaaaaaa-0000-4000-8000-000000000003"
GUEST = "aaaaaaaa-0000-4000-8000-0000000000a1"
E5 = "c0ffee00-0000-4000-8000-0000000000e5"
F3 = "c0ffee00-0000-4000-8000-0000000000f3"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        # The dependency has run before, so a one-collector run may go ahead.
        s.add(CollectorState(collector_id="tenant.organisation", enabled=True,
                             last_success_at=datetime(2026, 12, 1, tzinfo=timezone.utc)))
        await s.commit()


class FakeGraph:
    """Routes users/delta and users (sign-in) requests to payload files."""

    def __init__(self, *, incremental: str = "delta_incremental", signin_error: dict | None = None,
                 signin_status: int = 403, delta_override=None) -> None:
        self.seen: list[httpx.Request] = []
        self.incremental = incremental
        self.signin_error = signin_error
        self.signin_status = signin_status
        self.delta_override = delta_override

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = urlsplit(str(request.url))
        query = parse_qs(url.query)
        if url.path == "/v1.0/users/delta":
            if self.delta_override is not None:
                resp = self.delta_override(request, query)
                if resp is not None:
                    return resp
            if "$skiptoken" in query:
                return json_response(200, load("delta_page2"))
            if "$deltatoken" in query:
                return json_response(200, load(self.incremental))
            return json_response(200, load("delta_page1"))
        if url.path == "/v1.0/users":
            if self.signin_error is not None:
                return json_response(self.signin_status, self.signin_error)
            return json_response(200, load("signin_page2" if "$skiptoken" in query
                                           else "signin_page1"))
        return json_response(404, {"error": {"code": "NotFound", "message": url.path}})

    def paths(self) -> list[str]:
        return [urlsplit(str(r.url)).path for r in self.seen]


async def _run(graph: FakeGraph, *, roles=ROLES) -> int:
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(graph, roles=list(roles)),
    )


async def _row(run_id: int) -> CollectorRun:
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _users() -> dict[str, User]:
    async with SessionLocal() as s:
        return {u.id: u for u in (await s.scalars(select(User))).all()}


async def _licences() -> dict[tuple[str, str], UserLicence]:
    async with SessionLocal() as s:
        return {(r.user_id, r.sku_id): r for r in (await s.scalars(select(UserLicence))).all()}


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.title == "Users"
    assert spec.depends_on == ("tenant.organisation",)
    # AuditLog.Read.All is optional: without it only the sign-in columns are skipped.
    assert spec.permissions == ("User.Read.All",)
    assert spec.phase == 1


async def test_full_sync_collects_users_licences_principals_and_sign_ins():
    await _configure()
    graph = FakeGraph()
    run_id = await _run(graph)
    row = await _row(run_id)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.items_read == 4
    assert row.detail["complete"] is True
    assert row.detail["delta"]["full_sync"] is True and row.detail["delta"]["pages"] == 2
    assert row.detail["sign_in_activity"] == {"collected": True, "users": 4}

    # First delta request carries $select (incl. manager); later pages follow nextLink.
    first = urlsplit(str(graph.seen[0].url))
    assert first.path == "/v1.0/users/delta"
    assert parse_qs(first.query)["$select"] == [SELECT]
    signin = [r for r in graph.seen if urlsplit(str(r.url)).path == "/v1.0/users"][0]
    q = parse_qs(urlsplit(str(signin.url)).query)
    assert q["$select"] == ["id,signInActivity"] and q["$top"] == [str(SIGN_IN_PAGE_SIZE)]

    users = await _users()
    assert set(users) == {ADELE, BEN, CHLOE, GUEST}
    assert users[CHLOE].manager_id == BEN and users[BEN].manager_id == ADELE
    assert users[ADELE].manager_id is None
    assert users[GUEST].user_type == "Guest"
    assert users[ADELE].last_successful_sign_in_date_time is not None
    assert users[CHLOE].sign_in_collected_at is not None
    assert users[CHLOE].last_sign_in_date_time is None
    assert all(u.first_seen_run_id == run_id for u in users.values())

    lic = await _licences()
    assert set(lic) == {(ADELE, E5), (BEN, E5), (BEN, F3), (CHLOE, F3)}
    assert lic[(BEN, F3)].assignment_state == "ActiveWithError"

    async with SessionLocal() as s:
        principals = {(p.identifier, p.kind): p for p in (await s.scalars(select(Principal))).all()}
        state = await s.get(CollectorState, COLLECTOR_ID)
    assert principals[("ben@contoso.com", "upn")].object_id == BEN
    assert principals[("gary@fabrikam.com", "smtp")].principal_type == "guest"
    assert state.delta_link.endswith("$deltatoken=token-1")
    assert state.checkpoint is None


async def test_incremental_round_applies_changes_removals_and_logs_them():
    await _configure()
    first = await _run(FakeGraph())
    graph = FakeGraph()
    second = await _run(graph)
    row = await _row(second)
    assert row.status == "succeeded", row.error
    # Incremental: never a sweep, so unchanged Adele stays current.
    assert row.detail["complete"] is False
    assert row.detail["delta"]["full_sync"] is False
    assert row.detail["delta"]["removed"] == 1
    # The second round started from the stored deltaLink, without re-sending $select.
    delta_req = urlsplit(str(graph.seen[0].url))
    assert parse_qs(delta_req.query) == {"$deltatoken": ["token-1"]}

    users = await _users()
    assert users[ADELE].deleted_at is None and users[ADELE].last_seen_run_id == first
    assert users[CHLOE].department == "Marketing" and users[CHLOE].manager_id == ADELE
    # Columns the incremental item didn't carry keep their values.
    assert users[CHLOE].user_principal_name == "chloe@contoso.com"
    assert users[BEN].account_enabled is False and users[BEN].department == "Sales"
    assert users[GUEST].deleted_at is not None

    lic = await _licences()
    assert lic[(CHLOE, E5)].deleted_at is None
    assert lic[(CHLOE, F3)].deleted_at is not None
    assert lic[(BEN, E5)].deleted_at is None  # Ben's licences weren't in the payload

    async with SessionLocal() as s:
        changes = (await s.scalars(
            select(ObjectChange).where(ObjectChange.run_id == second)
        )).all()
        state = await s.get(CollectorState, COLLECTOR_ID)
    logged = {(c.object_id, c.field): (c.old, c.new) for c in changes if c.change == "changed"}
    assert logged[(CHLOE, "department")] == ("Sales", "Marketing")
    assert logged[(CHLOE, "job_title")] == ("Account Executive", "Marketing Lead")
    assert logged[(CHLOE, "manager_id")] == (BEN, ADELE)
    assert logged[(CHLOE, "assigned_sku_ids")] == ([F3], [E5])
    assert logged[(BEN, "account_enabled")] == (True, False)
    assert state.delta_link.endswith("$deltatoken=token-2")


async def test_full_resync_sweeps_users_missing_from_it():
    await _configure()
    await _run(FakeGraph())
    async with SessionLocal() as s:
        state = await s.get(CollectorState, COLLECTOR_ID)
        state.delta_link = None  # force a new full round
        await s.commit()

    def only_page1(request, query):
        if "$skiptoken" in query:  # page 2 now ends the round without Chloe or the guest
            return json_response(200, load("delta_empty"))
        return None

    run_id = await _run(FakeGraph(delta_override=only_page1))
    row = await _row(run_id)
    assert row.detail["complete"] is True
    users = await _users()
    assert users[CHLOE].deleted_at is not None and users[GUEST].deleted_at is not None
    assert users[ADELE].deleted_at is None
    lic = await _licences()
    assert lic[(CHLOE, F3)].deleted_at is not None


async def test_expired_delta_link_restarts_with_a_full_sync():
    await _configure()
    await _run(FakeGraph())

    def expired(request, query):
        if "$deltatoken" in query:
            return json_response(400, load("delta_expired"))
        return None

    run_id = await _run(FakeGraph(delta_override=expired))
    row = await _row(run_id)
    assert row.status == "succeeded", row.error
    assert row.detail["delta"]["resynced"] is True
    assert row.detail["delta"]["full_sync"] is True
    assert row.detail["complete"] is True
    # The run says why it read everything again (A6).
    reason = row.detail["delta"]["resync_reason"]
    assert "syncStateNotFound" in reason and "delta link had expired" in reason


def test_users_and_groups_run_at_least_every_five_days():
    """A6: delta links last seven days, so both delta collectors declare a 5-day maximum."""
    reg = load_collectors()
    assert reg.get("entra.users").max_interval_days == 5
    assert reg.get("entra.groups").max_interval_days == 5


async def test_throttled_page_is_retried():
    await _configure()
    calls = {"n": 0}

    def throttle_once(request, query):
        if "$skiptoken" in query and calls["n"] == 0:
            calls["n"] += 1
            return json_response(429, {"error": {"code": "TooManyRequests", "message": "slow"}},
                                 headers={"Retry-After": "3"})
        return None

    run_id = await _run(FakeGraph(delta_override=throttle_once))
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert row.throttle_waits >= 1
    assert len(await _users()) == 4


async def test_sign_in_licence_error_skips_only_the_sign_in_columns():
    await _configure()
    run_id = await _run(FakeGraph(signin_error=load("signin_licence_error")))
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert row.detail["sign_in_activity"]["collected"] is False
    assert "P1 or P2" in row.detail["sign_in_skip_reason"]
    users = await _users()
    assert len(users) == 4 and all(u.sign_in_collected_at is None for u in users.values())


async def test_without_auditlog_permission_sign_in_is_not_requested():
    await _configure()
    graph = FakeGraph()
    run_id = await _run(graph, roles=["User.Read.All"])
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert "/v1.0/users" not in graph.paths()
    assert "AuditLog.Read.All" in row.detail["sign_in_skip_reason"]


async def test_directory_read_all_stands_in_for_user_read_all():
    await _configure()
    run_id = await _run(FakeGraph(), roles=["Directory.Read.All", "AuditLog.Read.All"])
    assert (await _row(run_id)).status == "succeeded"


async def test_missing_user_read_all_skips_with_a_reason():
    await _configure()
    run_id = await _run(FakeGraph(), roles=["AuditLog.Read.All"])
    row = await _row(run_id)
    assert row.status == "skipped" and "User.Read.All" in row.skip_reason


async def test_resumes_from_a_checkpointed_next_link():
    await _configure()
    async with SessionLocal() as s:
        s.add(CollectorState(
            collector_id=COLLECTOR_ID, enabled=True,
            checkpoint={"run_id": 0, "data": {
                "next_link": "https://graph.microsoft.com/v1.0/users/delta?$skiptoken=page2token",
                "full": True, "select": SELECT}},
        ))
        await s.commit()
    graph = FakeGraph()
    run_id = await _run(graph)
    row = await _row(run_id)
    assert row.status == "succeeded"
    assert row.detail["resumed_from_checkpoint"] is True
    assert row.detail["delta"]["pages"] == 1
    assert "$skiptoken=page2token" in str(graph.seen[0].url)
    users = await _users()
    assert set(users) == {CHLOE, GUEST}


async def test_licence_assignment_states_fallback_when_graph_refuses_them():
    await _configure()

    def refuse_states(request, query):
        if "licenseAssignmentStates" in (query.get("$select") or [""])[0]:
            return json_response(400, {"error": {"code": "BadRequest",
                                                 "message": "Unsupported property"}})
        return None

    run_id = await _run(FakeGraph(delta_override=refuse_states))
    row = await _row(run_id)
    assert row.status == "succeeded", row.error
    assert row.detail["delta"]["licence_assignment_states"] is False
