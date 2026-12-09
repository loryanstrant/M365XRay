"""``reference.permissions`` end to end: real runner, database, fake Graph."""
from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, ReferencePermission
from shared.permission_catalogue import load_catalogue
from shared.permissions import GRAPH_APP_ID
from tests.payloads.framework.fakes import json_response, make_client
from tests.payloads.permissions.service_principals import (
    CONTOSO_API, EMPTY_API, contoso_sp, empty_sp, graph_sp,
)
from worker.collectors import reference_permissions as rp
from worker.collectors import load_collectors, runner

TENANT = "11111111-2222-3333-4444-555555555555"


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


class FakeGraph:
    def __init__(self, sps: dict[str, dict | int]) -> None:
        self.sps = sps  # appId -> payload, or an HTTP status to fail with
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        query = parse_qs(urlsplit(str(request.url)).query)
        flt = query["$filter"][0]
        assert flt.startswith("appId eq '") and "appRoles" in query["$select"][0]
        app_id = flt.split("'")[1]
        self.asked.append(app_id)
        item = self.sps.get(app_id)
        if isinstance(item, int):
            return json_response(item, {"error": {"code": "Boom", "message": "x"}})
        return json_response(200, {"value": [item] if item else []})


async def _run(fake, roles=("Application.Read.All",)) -> CollectorRun:
    load_collectors()
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[rp.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _rows() -> list[ReferencePermission]:
    async with SessionLocal() as s:
        return list((await s.execute(select(ReferencePermission))).scalars())


async def test_collects_graph_and_registered_resources():
    await _configure()
    registered = {"n": 0}

    async def source(session):
        registered["n"] += 1
        return [CONTOSO_API, EMPTY_API]

    rp._SOURCES.clear()
    rp.register_resource_source(source)
    try:
        fake = FakeGraph({GRAPH_APP_ID: graph_sp(), CONTOSO_API: contoso_sp(), EMPTY_API: empty_sp()})
        row = await _run(fake)
    finally:
        rp._SOURCES.clear()
    assert row.status == "succeeded", row.error
    assert CONTOSO_API in fake.asked and GRAPH_APP_ID in fake.asked
    rows = await _rows()
    assert {r.resource_app_id for r in rows} == {GRAPH_APP_ID, CONTOSO_API}
    assert row.detail["resources_read"] >= 3
    async with SessionLocal() as s:
        cat = await load_catalogue(s)
    info = cat.resolve(CONTOSO_API, "44444444-0000-4000-8000-000000000001", "Role")
    assert info.name == "Orders.FullControl.All" and info.is_write and info.is_broad_scope


async def test_removed_permission_is_soft_deleted_on_the_next_complete_run():
    await _configure()
    rp._SOURCES.clear()
    sp = graph_sp()
    await _run(FakeGraph({GRAPH_APP_ID: sp}))
    sp["oauth2PermissionScopes"] = sp["oauth2PermissionScopes"][:1]
    row = await _run(FakeGraph({GRAPH_APP_ID: sp}))
    assert row.status in ("succeeded", "partial")
    live = [r for r in await _rows() if r.deleted_at is None and r.permission_type == "Scope"]
    assert len(live) == 1


async def test_failed_resource_is_partial_and_keeps_rows():
    await _configure()
    rp._SOURCES.clear()
    await _run(FakeGraph({GRAPH_APP_ID: graph_sp()}))
    before = len([r for r in await _rows() if r.deleted_at is None])
    row = await _run(FakeGraph({GRAPH_APP_ID: 500}))
    assert row.status == "partial"
    assert "Microsoft Graph" in (row.error or "")
    assert len([r for r in await _rows() if r.deleted_at is None]) == before


async def test_missing_permission_is_skipped():
    await _configure()
    row = await _run(FakeGraph({}), roles=("User.Read.All",))
    assert row.status == "skipped"
    assert "Application.Read.All" in (row.skip_reason or "")
