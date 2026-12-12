"""The ``entra.groups`` collector end to end: real runner, SQLite, fake Graph.

Graph goes through ``httpx.MockTransport``. The delta pages are synthetic
Contoso payloads in ``tests/payloads/groups/`` (with ``owners@delta`` and
``members@delta``); ``$batch`` count answers are built per request by
:class:`FakeGraph` from a small in-memory directory.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_models import Group, GroupOwner
from shared.history_models import ObjectChange, Principal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.user_models import User
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.entra_groups import COLLECTOR_ID, SELECT, SELECT_NO_LABELS

PAYLOADS = Path(__file__).parent / "payloads" / "groups"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Group.Read.All"]
G = [f"11111111-0000-0000-0000-00000000000{i}" for i in range(1, 6)]
U1 = "aaaaaaaa-0000-0000-0000-000000000001"
U2 = "aaaaaaaa-0000-0000-0000-000000000002"
SP = "bbbbbbbb-0000-0000-0000-000000000001"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    """A tiny fake of the Graph endpoints the collector calls."""

    def __init__(self) -> None:
        self.members = {G[0]: 25, G[1]: 300, G[2]: 40, G[3]: 6, G[4]: 51}
        self.guests = {G[0]: 3, G[1]: 0, G[2]: 2, G[3]: 0, G[4]: 1}
        self.delta = {"": "delta_page_1", "page2": "delta_page_2", "round1": "delta_incremental",
                      "round2": "delta_unchanged"}
        self.delta_status: dict[str, int] = {}
        self.engage_status = 200
        self.licence_error = False
        self.batch_status: dict[str, int] = {}
        self.requests: list[httpx.Request] = []
        self.batch_items: list[dict] = []

    def _item(self, req: dict) -> dict:
        url = urlsplit(req["url"])
        parts = unquote(url.path).strip("/").split("/")
        gid, rel = parts[1], parts[2]
        assert rel == "members", "owners now come from delta, never from a per-group call"
        status = self.batch_status.get(f"{gid}:{'/'.join(parts[2:])}")
        if status:
            return {"id": req["id"], "status": status, "body": {"error": {"code": "x"}}}
        if gid not in self.members:
            return {"id": req["id"], "status": 404, "body": {"error": {"code": "Request_ResourceNotFound"}}}
        assert req["headers"]["ConsistencyLevel"] == "eventual"
        if len(parts) > 3:  # members/microsoft.graph.user + guest filter
            body = {"@odata.count": self.guests[gid], "value": []}
        else:
            body = {"@odata.count": self.members[gid], "value": [{"id": "x"}]}
        return {"id": req["id"], "status": 200, "headers": {}, "body": body}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        query = parse_qs(url.query)
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batch_items.extend(reqs)
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path == "/beta/groups":
            if self.engage_status != 200:
                return json_response(self.engage_status, {"error": {"code": "Request_UnsupportedQuery",
                                                                    "message": "Unsupported"}})
            return json_response(200, load("engage_beta"))
        if url.path == "/v1.0/groups/delta":
            if self.licence_error and "assignedLabels" in query.get("$select", [""])[0]:
                return json_response(400, load("licence_error"))
            token = (query.get("$skiptoken") or query.get("$deltatoken") or [""])[0]
            if token in self.delta_status:
                return json_response(self.delta_status[token],
                                     {"error": {"code": "BadRequest", "message": "boom"}})
            return json_response(200, load(self.delta[token]))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


async def _run(fake, *, roles=ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal,
        trigger="single",
        collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _groups() -> dict[str, Group]:
    async with SessionLocal() as s:
        return {g.id: g for g in (await s.execute(select(Group))).scalars().all()}


async def _owners(current: bool = True) -> set[tuple[str, str]]:
    async with SessionLocal() as s:
        rows = (await s.execute(select(GroupOwner))).scalars().all()
    return {(o.group_id, o.principal_id) for o in rows if not current or o.deleted_at is None}


def _counted(fake: FakeGraph) -> list[str]:
    """Groups whose member count was read, in request order."""
    return [i["url"].split("/")[2] for i in fake.batch_items if i["id"].endswith(":members")]


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.permissions == ("Group.Read.All",)
    assert spec.depends_on == ()
    assert spec.phase == 1 and spec.default_schedule == "weekly"
    assert spec.max_interval_days == 5  # A6: delta links expire after seven days
    assert spec.title == "Groups"


async def test_full_sync_collects_groups_owners_and_counts():
    await _configure()
    async with SessionLocal() as s:
        s.add(User(id=U1, display_name="Adele Vance", user_principal_name="adele@contoso.com"))
        await s.commit()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["sync"] == "full" and row.detail["complete"] is True
    assert row.detail["groups_detailed"] == 5 and row.detail["owners_added"] == 3
    assert row.detail["members_added"] == 3 and row.detail["delta_pages"] == 2
    assert row.detail["viva_engage_source"].startswith("creationOptions")
    # beta engage + 2 delta pages + one $batch (5 groups × 2 counts = 10 items): no owner calls.
    assert row.api_calls == 4
    assert len(fake.batch_items) == 10

    delta = [r for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    assert parse_qs(urlsplit(str(delta[0].url)).query)["$select"] == [SELECT]
    assert "$expand" not in str(delta[0].url)

    groups = await _groups()
    m = groups[G[0]]
    # The split members-only item on page 2 didn't blank the group's properties.
    assert (m.display_name, m.group_type, m.is_team, m.is_viva_engage) == (
        "Contoso Marketing", "m365", True, True)
    assert (m.owner_count, m.member_count, m.guest_count) == (2, 25, 3)
    assert m.counts_collected_at is not None and m.counts_due is False
    dyn = groups[G[1]]
    assert dyn.is_dynamic and dyn.owner_count == 0 and dyn.member_count == 300
    dl, mesg = groups[G[2]], groups[G[3]]
    assert (dl.group_type, dl.owners_supported, dl.owner_count) == ("distribution", False, None)
    assert (mesg.group_type, mesg.owners_supported) == ("mail_security", False)
    assert dl.member_count == 40 and dl.guest_count == 2
    assert groups[G[4]].is_viva_engage  # resourceBehaviorOptions on v1.0
    assert groups[G[4]].owner_count == 1

    assert await _owners() == {(G[0], U1), (G[0], U2), (G[4], SP)}
    async with SessionLocal() as s:
        adele = await s.get(GroupOwner, (G[0], U1))
        alex = await s.get(GroupOwner, (G[0], U2))
        sp = await s.get(GroupOwner, (G[4], SP))
        state = await s.get(CollectorState, COLLECTOR_ID)
        principal = await s.get(Principal, ("marketing@contoso.com", "smtp"))
    # Names come from stored users; an owner not stored yet has none (yet).
    assert (adele.display_name, adele.user_principal_name) == ("Adele Vance", "adele@contoso.com")
    assert alex.display_name is None and alex.principal_type == "user"
    assert sp.principal_type == "service_principal"
    assert state.delta_link.endswith("deltatoken=round1")
    assert state.checkpoint is None
    assert principal is not None and principal.object_id == G[0]


async def test_incremental_round_applies_owner_removals_and_recounts_changed_groups():
    await _configure()
    fake = FakeGraph()
    await _run(fake)
    # Between runs: Alex stops owning Marketing (owners@delta @removed), a member joins
    # Marketing, and the DL is deleted (delta @removed on the group).
    fake.members[G[0]] = 26
    del fake.members[G[2]]
    fake.requests.clear()
    fake.batch_items.clear()
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert row.detail["sync"] == "incremental"
    assert row.detail["complete"] is False  # no sweep in an incremental round
    assert row.detail["groups_changed"] == 1 and row.detail["groups_removed"] == 1
    assert row.detail["owners_removed"] == 1 and row.detail["members_added"] == 1

    delta = [r for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    assert "deltatoken=round1" in str(delta[0].url)

    # Counts: the changed group plus a rolling one-seventh of the other three live groups
    # (ceil(3 / 7) = 1, the oldest-counted first, ties by ID).
    assert row.detail["counts_rolling"] == 1
    assert _counted(fake) == [G[0], G[1]]

    groups = await _groups()
    assert groups[G[0]].display_name == "Contoso Marketing and Comms"
    assert groups[G[0]].member_count == 26 and groups[G[0]].owner_count == 1
    assert groups[G[2]].deleted_at is not None
    # Unchanged groups were not in the round but are still current.
    assert all(groups[g].deleted_at is None for g in (G[1], G[3], G[4]))
    assert await _owners() == {(G[0], U1), (G[4], SP)}
    assert (G[0], U2) in await _owners(current=False)  # soft-deleted, not removed

    async with SessionLocal() as s:
        changes = (await s.execute(
            select(ObjectChange).where(ObjectChange.object_type == "group",
                                       ObjectChange.change == "changed")
        )).scalars().all()
    assert [(c.object_id, c.field) for c in changes] == [(G[0], "display_name")]


async def test_rolling_recount_covers_every_group_within_seven_runs():
    await _configure()
    fake = FakeGraph()
    fake.delta["round1"] = "delta_unchanged"
    await _run(fake)
    first = {gid: g.counts_collected_at for gid, g in (await _groups()).items()}
    recounted: list[str] = []
    for _ in range(7):
        fake.batch_items.clear()
        row = await _run(fake)
        assert row.status == "succeeded", row.error
        assert row.detail["groups_touched"] == 0
        recounted += _counted(fake)
    # Nothing changed, so each run recounts ceil(5 / 7) = 1 group, oldest first, and
    # every group has been recounted within seven runs.
    assert set(G) <= set(recounted)
    after = await _groups()
    assert all(after[g].counts_collected_at > first[g] for g in G)
    assert not any(g.counts_due for g in after.values())


async def test_delta_pass_is_checkpointed_per_page_and_resumes():
    await _configure()
    fake = FakeGraph()
    fake.delta_status["page2"] = 400  # the run stops after writing page 1
    row = await _run(fake)
    assert row.status == "failed"
    async with SessionLocal() as s:
        state = await s.get(CollectorState, COLLECTOR_ID)
    data = state.checkpoint["data"]
    assert data["stage"] == "delta" and data["next_link"].endswith("skiptoken=page2")
    assert set(await _groups()) == {G[0], G[1]}  # page 1 is already written
    assert (G[0], U1) in await _owners()

    fake.delta_status.clear()
    fake.requests.clear()
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    delta = [str(r.url) for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    # Resumed at page 2: page 1 isn't read again.
    assert len(delta) == 1 and "skiptoken=page2" in delta[0]
    assert row.detail["sync"] == "full" and row.detail["complete"] is True
    groups = await _groups()
    assert set(groups) == set(G) and all(g.deleted_at is None for g in groups.values())
    # Owners written before the restart survive the full-round sweep.
    assert await _owners() == {(G[0], U1), (G[0], U2), (G[4], SP)}
    assert groups[G[0]].owner_count == 2


async def test_licence_error_on_labels_retries_without_them():
    await _configure()
    fake = FakeGraph()
    fake.licence_error = True
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert row.detail["sensitivity_labels"].startswith("not available")
    selects = [parse_qs(urlsplit(str(r.url)).query).get("$select", [""])[0]
               for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    assert selects[0] == SELECT and SELECT_NO_LABELS in selects[1:]


async def test_beta_engage_refused_falls_back_to_v1():
    await _configure()
    fake = FakeGraph()
    fake.engage_status = 400
    row = await _run(fake)
    assert row.status == "succeeded"
    assert "beta lookup refused" in row.detail["viva_engage_source"]
    groups = await _groups()
    assert groups[G[0]].is_viva_engage is False
    assert groups[G[4]].is_viva_engage is True


async def test_count_errors_make_the_run_partial_and_stay_due():
    await _configure()
    fake = FakeGraph()
    fake.batch_status[f"{G[0]}:members"] = 500
    row = await _run(fake)
    assert row.status == "partial"
    assert row.detail["detail_errors"] == 1
    assert "1 group" in row.error
    async with SessionLocal() as s:
        state = await s.get(CollectorState, COLLECTOR_ID)
    assert state.delta_link is None  # stored only on success
    groups = await _groups()
    assert len(groups) == 5 and groups[G[0]].member_count is None
    assert groups[G[0]].counts_due is True  # read again next run
    assert groups[G[0]].owner_count == 2  # owners came from delta all the same


async def test_expired_delta_link_falls_back_to_a_full_round_and_says_why():
    await _configure()
    fake = FakeGraph()
    await _run(fake)
    # The stored link has expired: Graph answers 410 and the collector starts over,
    # and this time the Photography community is gone.
    page2 = load("delta_page_2")
    page2["value"] = page2["value"][:2]
    original = fake.__call__

    def expired(request: httpx.Request) -> httpx.Response:
        if "deltatoken=round1" in str(request.url):
            fake.requests.append(request)
            return json_response(410, {"error": {"code": "syncStateNotFound", "message": "gone"}})
        if "skiptoken=page2" in str(request.url):
            fake.requests.append(request)
            return json_response(200, page2)
        return original(request)

    row = await _run(expired)
    assert row.status == "succeeded", row.error
    assert row.detail["sync"] == "full" and row.detail["delta_resynced"] is True
    assert "syncStateNotFound" in row.detail["delta_resync_reason"]
    groups = await _groups()
    assert groups[G[4]].deleted_at is not None
    assert (G[4], SP) not in await _owners()


async def test_skipped_without_the_permission():
    await _configure()
    fake = FakeGraph()
    row = await _run(fake, roles=["User.Read.All"])
    assert row.status == "skipped"
    assert "Group.Read.All" in row.skip_reason
    assert fake.requests == []


async def test_directory_read_all_also_satisfies_it():
    await _configure()
    row = await _run(FakeGraph(), roles=["Directory.Read.All"])
    assert row.status == "succeeded"
