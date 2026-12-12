"""The ``entra.devices`` collector end to end: real runner, SQLite, fake Graph.

Graph goes through ``httpx.MockTransport``; payloads are fictional Contoso data in
``tests/payloads/devices/``.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.device_models import Device, DeviceOwner
from shared.models import AppConfig, CollectorRun, Principal
from tests.payloads.framework.fakes import Sleeps, json_response, make_client
from tests.payloads.framework.fakes import load as load_framework
from worker.collectors import load_collectors, runner
from worker.collectors.entra_devices import COLLECTOR_ID, OWNERS_EXPAND, SELECT, USERS_EXPAND

PAYLOADS = Path(__file__).parent / "payloads" / "devices"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Device.Read.All"]
DEV5 = "dddddddd-0000-4000-8000-000000000005"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


def _batch_response(request: httpx.Request, *, status: int = 200) -> httpx.Response:
    body = json.loads(request.content)
    responses = []
    for item in body["requests"]:
        assert item["url"].startswith(f"/devices/{DEV5}/registeredUsers")
        responses.append({"id": item["id"], "status": status, "headers": {},
                          "body": load("registered_users_page1") if status == 200 else
                          load_framework("error_permission")})
    return json_response(200, {"responses": responses})


def tenant_handler(seen: list[httpx.Request] | None = None, *, batch_status: int = 200):
    """Two pages of devices; device 5 has 20+ users and is re-read through $batch."""
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        url = str(request.url)
        if request.method == "POST" and url.endswith("/$batch"):
            return _batch_response(request, status=batch_status)
        if "registeredUsers" in urlsplit(url).path and "skiptoken=more" in url:
            return json_response(200, load("registered_users_page2"))
        if "skiptoken=page2" in url:
            return json_response(200, load("devices_page2"))
        return json_response(200, load("devices_page1"))
    return handler


async def _run(handler, *, roles=ROLES, sleeps=None) -> int:
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(handler, roles=list(roles), sleeps=sleeps),
    )


async def _collector_row(run_id: int) -> CollectorRun:
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _all(model):
    async with SessionLocal() as s:
        return (await s.execute(select(model))).scalars().all()


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.permissions == ("Device.Read.All",)
    assert spec.phase == 1
    assert spec.default_schedule == "daily"
    assert spec.title == "Devices"


async def test_collects_devices_owners_and_users():
    await _configure()
    seen: list[httpx.Request] = []
    run_id = await _run(tenant_handler(seen))
    row = await _collector_row(run_id)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["devices"] == 5
    assert row.detail["mode"] == "single_pass"
    assert row.detail["relationships_reread"] == 1
    assert row.detail["complete"] is True

    first = urlsplit(str(seen[0].url))
    assert first.path == "/v1.0/devices"
    q = parse_qs(first.query)
    assert q["$select"] == [SELECT]
    assert q["$expand"] == [f"{OWNERS_EXPAND},{USERS_EXPAND}"]
    assert q["$top"] == ["999"]  # A9: honoured live, ~10x fewer pages
    # list page 1, page 2, one $batch, one next page of the re-read relationship.
    assert row.api_calls == 4

    devices = {d.id: d for d in await _all(Device)}
    assert len(devices) == 5
    assert all(d.first_seen_run_id == run_id and d.deleted_at is None for d in devices.values())
    links = await _all(DeviceOwner)
    dev5_users = {x.user_id for x in links if x.device_id == DEV5 and x.relationship == "user"}
    assert len(dev5_users) == 22  # 20 expanded + the full read's second page

    principals = await _all(Principal)
    assert any(p.kind == "upn" and p.identifier == "person1@contoso.com" for p in principals)
    assert all(p.source == "entra.devices" for p in principals)


async def test_principals_written_by_entra_users_are_not_overwritten():
    await _configure()
    async with SessionLocal() as s:
        s.add(Principal(identifier="person1@contoso.com", kind="upn",
                        object_id="aaaaaaaa-0000-4000-8000-000000000001", source="entra.users"))
        await s.commit()
    await _run(tenant_handler())
    async with SessionLocal() as s:
        p = await s.get(Principal, ("person1@contoso.com", "upn"))
    assert p.source == "entra.users"


async def test_second_run_soft_deletes_removed_devices_and_links():
    await _configure()
    first = await _run(tenant_handler())

    def one(request):
        return json_response(200, load("devices_one_removed"))

    second = await _run(one)
    row = await _collector_row(second)
    assert row.status == "succeeded"
    devices = {d.id: d for d in await _all(Device)}
    live = [d for d in devices.values() if d.deleted_at is None]
    assert len(live) == 1 and live[0].last_seen_run_id == second
    gone = [d for d in devices.values() if d.deleted_at is not None]
    assert len(gone) == 4 and all(d.last_seen_run_id == first for d in gone)
    live_links = [x for x in await _all(DeviceOwner) if x.deleted_at is None]
    assert {(x.relationship, x.user_id[-1]) for x in live_links} == {("owner", "1"), ("user", "1")}


async def test_falls_back_to_two_passes_when_double_expand_is_refused():
    await _configure()
    seen: list[str] = []
    tops: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = parse_qs(urlsplit(str(request.url)).query)
        expand = query.get("$expand", [""])[0]
        seen.append(expand)
        tops.append(query.get("$top", [""])[0])
        if OWNERS_EXPAND in expand and USERS_EXPAND in expand:
            return json_response(400, load("error_double_expand"))
        if expand == OWNERS_EXPAND:
            return json_response(200, load("devices_owners_only"))
        return json_response(200, load("devices_users_only"))

    row = await _collector_row(await _run(handler))
    assert row.status == "succeeded", row.error
    assert row.detail["mode"] == "two_pass"
    assert seen == [f"{OWNERS_EXPAND},{USERS_EXPAND}", OWNERS_EXPAND, USERS_EXPAND]
    assert tops == ["999", "999", "999"]  # both passes ask for 999 a page too
    links = {(x.relationship, x.user_id[-1]) for x in await _all(DeviceOwner)}
    assert links == {("owner", "1"), ("user", "1"), ("user", "2")}


async def test_failed_reread_is_partial_and_sweeps_nothing():
    await _configure()
    await _run(tenant_handler())
    run_id = await _run(tenant_handler(batch_status=403))
    row = await _collector_row(run_id)
    assert row.status == "partial"
    assert row.rows_deleted == 0
    assert "1 device" in row.error
    assert all(d.deleted_at is None for d in await _all(Device))


async def test_throttled_then_succeeds():
    await _configure()
    calls = {"n": 0}
    sleeps = Sleeps()
    inner = tenant_handler()

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return json_response(429, load_framework("throttled"), {"Retry-After": "4"})
        return inner(request)

    row = await _collector_row(await _run(handler, sleeps=sleeps))
    assert row.status == "succeeded"
    # The fake sleep doesn't pass real time, so later calls also wait out the host pause.
    assert row.throttle_waits >= 1 and sleeps.calls[0] == 4.0


async def test_empty_tenant_succeeds_with_nothing():
    await _configure()
    row = await _collector_row(await _run(lambda r: json_response(200, load("devices_empty"))))
    assert row.status == "succeeded"
    assert row.detail["devices"] == 0
    assert await _all(Device) == []


async def test_names_missing_without_a_user_permission_is_reported():
    await _configure()
    payload = {"value": [{**load("devices_owners_only")["value"][0],
                          "registeredOwners": [{"id": "aaaaaaaa-0000-4000-8000-000000000001"}],
                          "registeredUsers": []}]}
    row = await _collector_row(await _run(lambda r: json_response(200, payload)))
    assert row.status == "succeeded"
    assert row.detail["names_returned"] is False


async def test_skipped_without_the_permission():
    await _configure()
    called = []
    row = await _collector_row(await _run(tenant_handler(called), roles=["User.Read.All"]))
    assert row.status == "skipped"
    assert "Device.Read.All" in row.skip_reason
    assert called == []


async def test_directory_read_all_also_satisfies_it():
    await _configure()
    row = await _collector_row(await _run(tenant_handler(), roles=["Directory.Read.All"]))
    assert row.status == "succeeded"


async def test_graph_403_is_skipped_not_failed():
    await _configure()
    row = await _collector_row(
        await _run(lambda r: json_response(403, load_framework("error_permission")))
    )
    assert row.status == "skipped"
