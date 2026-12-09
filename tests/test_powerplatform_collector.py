"""The ``powerplatform.*`` collectors end to end: real runner, SQLite, fake Power Platform API."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.history_models import Principal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.powerplatform_models import PpApp, PpConnection, PpEnvironment, PpFlow, PpResourceConnector
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

PAYLOADS = Path(__file__).parent / "payloads" / "powerplatform"
E1 = "e1111111-0000-4000-8000-000000000001"
E2 = "e2222222-0000-4000-8000-000000000002"
U1 = "aaaaaaaa-0000-4000-8000-0000000000a1"
IDS = ["powerplatform.environments", "powerplatform.apps", "powerplatform.flows", "powerplatform.connections"]
FORBIDDEN = {"error": {"code": "Forbidden", "message": "Caller is not an authorized app"}}


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakePowerPlatform:
    """The admin APIs: BAP environments, PowerApps admin apps / connections, Flow admin flows."""

    def __init__(self) -> None:
        self.refuse_all = False
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        if self.refuse_all:
            return json_response(403, FORBIDDEN)
        parts = url.path.split("/")
        if url.hostname == "api.bap.microsoft.com":
            assert "api-version=2021-04-01" in url.query and "expand=properties.capacity" in url.query
            return json_response(200, load("environments_page2" if "skiptoken=page2" in url.query else "environments_page1"))
        assert url.hostname in ("api.powerapps.com", "api.flow.microsoft.com")
        assert "api-version=2016-11-01" in url.query
        env, leaf = parts[6], parts[-1]
        if leaf == "apps":
            if env == E2:
                return json_response(200, {"value": []})
            return json_response(200, load("apps_env1_page2" if "skiptoken=page2" in url.query else "apps_env1_page1"))
        if leaf == "flows":
            return json_response(200, load("flows_env1") if env == E1 else {"value": []})
        if leaf == "connections":
            return json_response(200, load("connections_env1")) if env == E1 else httpx.Response(204)
        return json_response(404, {"error": {"code": "NotFound"}})


async def _seed(*, enabled: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="11111111-2222-3333-4444-555555555555",
                        client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted", powerplatform_enabled=enabled))
        s.add(CollectorState(collector_id="entra.users", enabled=True, last_success_at=datetime.now(timezone.utc)))
        s.add(Principal(identifier=U1, kind="object_id", object_id=U1, principal_type="user"))
        s.add(Principal(identifier="user-001@contoso-demo.example", kind="upn", object_id=U1, principal_type="user"))
        await s.commit()


async def _run(fake: FakePowerPlatform, ids: list[str]) -> dict[str, CollectorRun]:
    run_id = await runner.run_collection(
        SessionLocal, trigger="manual", collector_ids=ids,
        graph_factory=lambda config: make_client(fake),
    )
    async with SessionLocal() as s:
        rows = (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalars().all()
    return {r.collector_id: r for r in rows}


def test_registered_as_an_optional_source():
    reg = load_collectors()
    for cid in IDS:
        spec = reg.get(cid)
        assert spec.source == "powerplatform" and spec.optional and spec.phase == 5
    assert reg.get("powerplatform.apps").depends_on == ("powerplatform.environments", "entra.users")


async def test_collects_everything_and_resolves_owners():
    await _seed()
    fake = FakePowerPlatform()
    runs = await _run(fake, IDS)
    assert {k: v.status for k, v in runs.items()} == {k: "succeeded" for k in IDS}, {
        k: v.error or v.skip_reason for k, v in runs.items()}

    async with SessionLocal() as s:
        envs = {e.id: e for e in (await s.execute(select(PpEnvironment))).scalars()}
        apps = {a.id: a for a in (await s.execute(select(PpApp))).scalars()}
        flows = {f.id: f for f in (await s.execute(select(PpFlow))).scalars()}
        conns = {c.id: c for c in (await s.execute(select(PpConnection))).scalars()}
        links = (await s.execute(select(PpResourceConnector))).scalars().all()
    assert set(envs) == {E1, E2} and envs[E1].is_default
    # Both pages of apps; owner resolved for the known user, kept raw and unresolved for the other.
    assert len(apps) == 2
    leave = apps["a1111111-0000-4000-8000-000000000001"]
    orphan = apps["a2222222-0000-4000-8000-000000000002"]
    assert leave.owner_object_id == U1 and leave.owner_id == U1 and leave.connector_count == 2
    assert orphan.owner_object_id is None and orphan.owner_id == "ffffffff-0000-4000-8000-0000000000ff"
    assert runs["powerplatform.apps"].detail["owners_unresolved"] == 1
    assert runs["powerplatform.apps"].detail["principals"]["unresolved"] == 1
    assert len(flows) == 2 and runs["powerplatform.flows"].detail["environments_read"] == 2
    assert envs[E1].capacity[0]["capacityType"] == "Database" and envs[E2].dataverse_id is None
    assert flows["f1111111-0000-4000-8000-000000000001"].owner_object_id == U1
    # Connections: creator resolved, no secrets stored, 204 means none.
    assert conns["c1111111-0000-4000-8000-000000000001"].created_by_object_id == U1
    assert conns["c1111111-0000-4000-8000-000000000001"].status == "error"
    assert len(conns) == 2
    assert conns["c2222222-0000-4000-8000-000000000002"].created_by_object_id is None
    # "Which apps and flows use connector X".
    sql = {(r.resource_type, r.resource_id) for r in links if r.connector_id == "shared_sql"}
    assert sql == {("app", "a1111111-0000-4000-8000-000000000001")}
    assert {r.resource_type for r in links} == {"app", "flow"}
    # The token request for this host asks for its own scope (checked in the client test).
    assert {r.url.host for r in fake.requests} == {"api.bap.microsoft.com", "api.powerapps.com",
                                                    "api.flow.microsoft.com"}


async def test_a_refusal_skips_with_a_reason_and_the_setup_link():
    await _seed()
    fake = FakePowerPlatform()
    fake.refuse_all = True
    runs = await _run(fake, ["powerplatform.environments"])
    row = runs["powerplatform.environments"]
    assert row.status == "skipped"
    assert "not registered as a Power Platform management app" in row.skip_reason
    assert row.detail["setup_anchor"] == "power-platform"


async def test_not_switched_on_is_skipped_without_calling_anything():
    await _seed(enabled=False)
    fake = FakePowerPlatform()
    runs = await _run(fake, ["powerplatform.environments"])
    assert runs["powerplatform.environments"].status == "skipped"
    assert "optional source" in runs["powerplatform.environments"].skip_reason
    assert fake.requests == []


async def test_a_removed_app_is_retired_on_the_next_complete_run():
    await _seed()
    fake = FakePowerPlatform()
    await _run(fake, IDS)
    orphan = load("apps_env1_page2")
    orphan["value"] = []
    original = fake.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        if "skiptoken=page2" in str(request.url):
            return json_response(200, orphan)
        return original(request)

    run_id = await runner.run_collection(SessionLocal, trigger="manual", collector_ids=["powerplatform.apps"],
                                         graph_factory=lambda config: make_client(handler))
    assert run_id
    async with SessionLocal() as s:
        apps = {a.id: a for a in (await s.execute(select(PpApp))).scalars()}
    assert apps["a2222222-0000-4000-8000-000000000002"].deleted_at is not None
    assert apps["a1111111-0000-4000-8000-000000000001"].deleted_at is None
