"""Run now, Run <collector>, the queue and the schedule endpoints (issue #6)."""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

import shared.schedule_models  # noqa: F401  (register the tables)
from api.routers import runs as runs_router
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser, CollectionRun, CollectorRun, CollectorState
from shared.schedule_models import RunRequest
from shared.security import hash_password
from worker.collectors.registry import Registry


def _registry() -> Registry:
    reg = Registry()

    async def _noop(ctx):  # noqa: ANN001
        return None

    reg.collector(id="tenant.organisation", title="Organisation", source="graph",
                  permissions=["Organization.Read.All"], phase=1)(_noop)
    reg.collector(id="licences.skus", title="Licences", source="graph",
                  depends_on=["tenant.organisation"], default_schedule="daily", phase=1)(_noop)
    return reg


@pytest_asyncio.fixture
async def client():
    from api.main import app

    reg = _registry()
    app.dependency_overrides[runs_router.get_registry] = lambda: reg
    try:
        async with LifespanManager(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                yield c
    finally:
        app.dependency_overrides.pop(runs_router.get_registry, None)


async def _login(client, username: str, role: str) -> dict[str, str]:
    async with SessionLocal() as s:
        s.add(AppUser(username=username, password_hash=hash_password("pw"), role=role))
        await s.commit()
    r = await client.post("/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.asyncio
async def test_run_controls_are_admin_only(client):
    viewer = await _login(client, "viewer", "viewer")
    for method, path, body in [
        ("POST", "/admin/runs", {"collector_id": None}),
        ("GET", "/admin/run-queue", None),
        ("DELETE", "/admin/run-queue/1", None),
        ("GET", "/admin/schedule", None),
        ("PUT", "/admin/schedule", {"enabled": False}),
        ("PUT", "/admin/collectors/licences.skus/schedule", {"schedule": "off"}),
    ]:
        r = await client.request(method, path, json=body, headers=viewer)
        assert r.status_code == 403, (method, path, r.status_code)
        r = await client.request(method, path, json=body)
        assert r.status_code == 401, (method, path, r.status_code)
    async with SessionLocal() as s:
        assert (await s.execute(select(RunRequest))).scalars().all() == []


@pytest.mark.asyncio
async def test_run_now_and_run_collector_queue_requests(client):
    h = await _login(client, "admin", "admin")
    r = await client.post("/admin/runs", json={"collector_id": None}, headers=h)
    assert r.status_code == 202
    body = r.json()
    assert body["deduplicated"] is False and body["ahead"] == 0
    assert body["request"]["trigger"] == "manual"
    assert body["request"]["label"] == "Run now (all collectors)"
    assert body["request"]["requested_by"] == "admin"

    r = await client.post("/admin/runs", json={"collector_id": "licences.skus"}, headers=h)
    assert r.status_code == 202
    one = r.json()
    assert one["ahead"] == 1
    assert one["request"]["trigger"] == "single"
    assert one["request"]["collector_id"] == "licences.skus"
    assert one["request"]["label"] == "Run Licences"

    again = await client.post("/admin/runs", json={"collector_id": "licences.skus"}, headers=h)
    assert again.json()["deduplicated"] is True
    assert again.json()["request"]["id"] == one["request"]["id"]

    queue = (await client.get("/admin/run-queue", headers=h)).json()
    assert [q["label"] for q in queue] == ["Run now (all collectors)", "Run Licences"]
    assert {q["status"] for q in queue} == {"queued"}


@pytest.mark.asyncio
async def test_unknown_collector_is_404(client):
    h = await _login(client, "admin", "admin")
    r = await client.post("/admin/runs", json={"collector_id": "no.such"}, headers=h)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_run_now_with_no_collectors_is_409(client):
    from api.main import app

    app.dependency_overrides[runs_router.get_registry] = lambda: Registry()
    h = await _login(client, "admin", "admin")
    r = await client.post("/admin/runs", json={"collector_id": None}, headers=h)
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_cancel_a_queued_request_but_not_a_running_one(client):
    h = await _login(client, "admin", "admin")
    queued = (await client.post("/admin/runs", json={}, headers=h)).json()["request"]
    async with SessionLocal() as s:
        running = RunRequest(trigger="single", collector_ids=["licences.skus"], status="running")
        s.add(running)
        await s.commit()
        running_id = running.id

    assert (await client.delete(f"/admin/run-queue/{running_id}", headers=h)).status_code == 409
    assert (await client.delete(f"/admin/run-queue/{queued['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"/admin/run-queue/{queued['id']}", headers=h)).status_code == 404
    queue = (await client.get("/admin/run-queue", headers=h)).json()
    assert [q["id"] for q in queue] == [running_id]
    assert queue[0]["status"] == "running"


@pytest.mark.asyncio
async def test_schedule_defaults_and_update(client):
    h = await _login(client, "admin", "admin")
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, time_zone="Australia/Sydney"))
        await s.commit()
    got = (await client.get("/admin/schedule", headers=h)).json()
    assert (got["enabled"], got["day_of_week"], got["time"]) == (True, 5, "01:00")
    assert got["time_zone"] == "Australia/Sydney"
    assert got["next_run_at"] is not None
    assert got["choices"] == ["daily", "weekly", "fortnightly", "monthly", "off"]
    assert [c["id"] for c in got["collectors"]] == ["licences.skus", "tenant.organisation"]
    lic = got["collectors"][0]
    assert (lic["default_schedule"], lic["override"], lic["effective"], lic["enabled"]) == (
        "daily", None, "daily", True
    )

    r = await client.put("/admin/schedule", json={"day_of_week": 0, "time": "3:05"}, headers=h)
    assert r.status_code == 200
    assert (r.json()["day_of_week"], r.json()["time"]) == (0, "03:05")

    r = await client.put("/admin/schedule", json={"enabled": False}, headers=h)
    assert r.json()["enabled"] is False and r.json()["next_run_at"] is None

    assert (await client.put("/admin/schedule", json={"time": "25:00"}, headers=h)).status_code == 422
    assert (await client.put("/admin/schedule", json={"day_of_week": 7}, headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_collector_override_off_and_back(client):
    h = await _login(client, "admin", "admin")
    path = "/admin/collectors/tenant.organisation/schedule"
    r = await client.put(path, json={"schedule": "off"}, headers=h)
    assert r.status_code == 200
    org = next(c for c in r.json()["collectors"] if c["id"] == "tenant.organisation")
    assert (org["override"], org["effective"], org["enabled"]) == ("off", "off", False)
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "tenant.organisation")
        assert state.enabled is False and state.schedule_override == "off"

    r = await client.put(path, json={"schedule": "fortnightly"}, headers=h)
    org = next(c for c in r.json()["collectors"] if c["id"] == "tenant.organisation")
    assert (org["override"], org["effective"], org["enabled"]) == ("fortnightly", "fortnightly", True)

    r = await client.put(path, json={"schedule": None}, headers=h)
    org = next(c for c in r.json()["collectors"] if c["id"] == "tenant.organisation")
    assert (org["override"], org["effective"]) == (None, "weekly")

    assert (await client.put(path, json={"schedule": "hourly"}, headers=h)).status_code == 422
    r = await client.put("/admin/collectors/no.such/schedule", json={"schedule": "off"}, headers=h)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_schedule_shows_each_collectors_last_run(client):
    h = await _login(client, "admin", "admin")
    async with SessionLocal() as s:
        run = CollectionRun(job_name="manual", trigger="manual", status="partial")
        s.add(run)
        await s.flush()
        s.add_all([
            CollectorRun(collection_run_id=run.id, collector_id="licences.skus", status="failed"),
            CollectorRun(collection_run_id=run.id, collector_id="licences.skus",
                         status="succeeded"),
        ])
        await s.commit()
    got = (await client.get("/admin/schedule", headers=h)).json()
    by_id = {c["id"]: c for c in got["collectors"]}
    assert by_id["licences.skus"]["last_status"] == "succeeded"
    assert by_id["tenant.organisation"]["last_status"] is None
