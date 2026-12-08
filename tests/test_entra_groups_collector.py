"""The ``entra.groups`` collector end to end: real runner, SQLite, fake Graph.

Graph goes through ``httpx.MockTransport``. The delta pages are synthetic
Contoso payloads in ``tests/payloads/groups/``; ``$batch`` answers are built
per request by :class:`FakeGraph` from a small in-memory directory.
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


def _user(oid: str, name: str) -> dict:
    return {"@odata.type": "#microsoft.graph.user", "id": oid, "displayName": name,
            "userPrincipalName": f"{name.split()[0].lower()}@contoso.com"}


class FakeGraph:
    """A tiny fake of the Graph endpoints the collector calls."""

    def __init__(self) -> None:
        self.members = {G[0]: 25, G[1]: 300, G[2]: 40, G[3]: 6, G[4]: 51}
        self.guests = {G[0]: 3, G[1]: 0, G[2]: 2, G[3]: 0, G[4]: 1}
        self.owners: dict[str, list[dict]] = {
            G[0]: [_user(U1, "Adele Vance"), _user(U2, "Alex Wilber")],
            G[1]: [],
            G[4]: [{"@odata.type": "#microsoft.graph.servicePrincipal", "id": SP,
                    "displayName": "Provisioning app"}],
        }
        self.delta = {"": "delta_page_1", "page2": "delta_page_2", "round1": "delta_incremental"}
        self.engage_status = 200
        self.licence_error = False
        self.batch_status: dict[str, int] = {}
        self.requests: list[httpx.Request] = []
        self.batch_items: list[dict] = []

    def _item(self, req: dict) -> dict:
        url = urlsplit(req["url"])
        parts = unquote(url.path).strip("/").split("/")
        gid, rel = parts[1], parts[2]
        status = self.batch_status.get(f"{gid}:{'/'.join(parts[2:])}")
        if status:
            return {"id": req["id"], "status": status, "body": {"error": {"code": "x"}}}
        if gid not in self.members:
            return {"id": req["id"], "status": 404, "body": {"error": {"code": "Request_ResourceNotFound"}}}
        if rel == "owners":
            body = {"value": self.owners.get(gid, [])}
        elif len(parts) > 3:  # members/microsoft.graph.user + guest filter
            assert req["headers"]["ConsistencyLevel"] == "eventual"
            body = {"@odata.count": self.guests[gid], "value": []}
        else:
            assert req["headers"]["ConsistencyLevel"] == "eventual"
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
            return json_response(200, load(self.delta[token]))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


async def _run(fake: FakeGraph, *, roles=ROLES) -> CollectorRun:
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


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.permissions == ("Group.Read.All",)
    assert spec.depends_on == ()
    assert spec.phase == 1 and spec.default_schedule == "weekly"
    assert spec.title == "Groups"


async def test_full_sync_collects_groups_owners_and_counts():
    await _configure()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["sync"] == "full" and row.detail["complete"] is True
    assert row.detail["groups_detailed"] == 5 and row.detail["owners"] == 3
    assert row.detail["viva_engage_source"].startswith("creationOptions")
    # beta engage + 2 delta pages + one $batch (5 groups × 2 counts + 3 owner calls = 13 items)
    assert row.api_calls == 4
    assert len(fake.batch_items) == 13

    delta = [r for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    assert parse_qs(urlsplit(str(delta[0].url)).query)["$select"] == [SELECT]

    groups = await _groups()
    m = groups[G[0]]
    assert (m.group_type, m.is_team, m.is_viva_engage) == ("m365", True, True)
    assert (m.owner_count, m.member_count, m.guest_count) == (2, 25, 3)
    assert m.counts_collected_at is not None
    dyn = groups[G[1]]
    assert dyn.is_dynamic and dyn.owner_count == 0 and dyn.member_count == 300
    dl, mesg = groups[G[2]], groups[G[3]]
    assert (dl.group_type, dl.owners_supported, dl.owner_count) == ("distribution", False, None)
    assert (mesg.group_type, mesg.owners_supported) == ("mail_security", False)
    assert dl.member_count == 40 and dl.guest_count == 2
    # No owners request for distribution / mail-enabled security groups.
    assert not [i for i in fake.batch_items if i["url"].startswith(f"/groups/{G[2]}/owners")]
    assert groups[G[4]].is_viva_engage  # resourceBehaviorOptions on v1.0

    assert await _owners() == {(G[0], U1), (G[0], U2), (G[4], SP)}
    async with SessionLocal() as s:
        sp = await s.get(GroupOwner, (G[4], SP))
        state = await s.get(CollectorState, COLLECTOR_ID)
        principal = await s.get(Principal, ("marketing@contoso.com", "smtp"))
    assert sp.principal_type == "service_principal"
    assert state.delta_link.endswith("deltatoken=round1")
    assert state.checkpoint is None
    assert principal is not None and principal.object_id == G[0]


async def test_incremental_round_updates_removes_and_refreshes_owners():
    await _configure()
    fake = FakeGraph()
    await _run(fake)
    # Between runs: Alex stops owning Marketing; the DL is deleted (delta @removed).
    fake.owners[G[0]] = [_user(U1, "Adele Vance")]
    fake.members[G[0]] = 26
    del fake.members[G[2]]
    fake.requests.clear()
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert row.detail["sync"] == "incremental"
    assert row.detail["complete"] is False  # no sweep in an incremental round
    assert row.detail["groups_changed"] == 1 and row.detail["groups_removed"] == 1

    delta = [r for r in fake.requests if r.url.path == "/v1.0/groups/delta"]
    assert "deltatoken=round1" in str(delta[0].url)

    groups = await _groups()
    assert groups[G[0]].display_name == "Contoso Marketing and Comms"
    assert groups[G[0]].member_count == 26 and groups[G[0]].owner_count == 1
    assert groups[G[2]].deleted_at is not None
    # Unchanged groups were not in the round but are still current.
    assert all(groups[g].deleted_at is None for g in (G[1], G[3], G[4]))
    assert await _owners() == {(G[0], U1), (G[4], SP)}

    async with SessionLocal() as s:
        changes = (await s.execute(
            select(ObjectChange).where(ObjectChange.object_type == "group",
                                       ObjectChange.change == "changed")
        )).scalars().all()
    assert [(c.object_id, c.field) for c in changes] == [(G[0], "display_name")]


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


async def test_detail_errors_make_the_run_partial_and_keep_the_old_delta_link():
    await _configure()
    fake = FakeGraph()
    fake.batch_status[f"{G[0]}:owners"] = 500
    row = await _run(fake)
    assert row.status == "partial"
    assert row.detail["detail_errors"] == 1
    assert "1 group" in row.error
    async with SessionLocal() as s:
        state = await s.get(CollectorState, COLLECTOR_ID)
    assert state.delta_link is None  # stored only on success
    groups = await _groups()
    assert len(groups) == 5 and groups[G[0]].owner_count is None


async def test_full_resync_sweeps_groups_and_their_owners():
    await _configure()
    fake = FakeGraph()
    await _run(fake)
    # The stored link has expired: Graph answers 410 and the collector starts over,
    # and this time the Photography community is gone.
    page2 = load("delta_page_2")
    page2["value"] = page2["value"][:2]
    (PAYLOADS / "_tmp_page2.json").write_text(json.dumps(page2), encoding="utf-8")
    try:
        fake.delta["page2"] = "_tmp_page2"
        original = fake.__call__

        def expired(request: httpx.Request) -> httpx.Response:
            if "deltatoken=round1" in str(request.url):
                fake.requests.append(request)
                return json_response(410, {"error": {"code": "syncStateNotFound", "message": "gone"}})
            return original(request)

        run_id = await runner.run_collection(
            SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
            graph_factory=lambda config: make_client(expired, roles=ROLES),
        )
    finally:
        (PAYLOADS / "_tmp_page2.json").unlink(missing_ok=True)
    async with SessionLocal() as s:
        row = (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()
    assert row.status == "succeeded", row.error
    assert row.detail["sync"] == "full" and row.detail["delta_resynced"] is True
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
