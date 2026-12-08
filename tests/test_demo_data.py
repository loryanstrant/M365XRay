"""Demo data (issue #8): opt-in, fictional, idempotent, and never touches secrets."""
from __future__ import annotations

import random
from datetime import datetime, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import (
    DEMO_TENANT_ID,
    RealDataPresent,
    build_tenant,
    clear_demo,
    demo_guid,
    demo_id,
    demo_status,
    all_generators,
    seed_demo,
)
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator, unregister
from shared.crypto import encrypt
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser, CollectionRun
from shared.security import hash_password

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


async def _count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


# --------------------------------------------------------------------------- #
# The fictional tenant


def test_tenant_is_obviously_fictional_and_deterministic() -> None:
    import uuid

    t = build_tenant()
    uuid.UUID(DEMO_TENANT_ID)  # a valid GUID
    assert t.tenant_id == DEMO_TENANT_ID
    assert t.domain.endswith(".example")
    assert t.people[0].key == "user-001"
    assert t.people[0].display_name == "Demo User 001"
    assert all(p.upn.endswith("@contoso-demo.example") for p in t.people)
    assert all(p.object_id.startswith("00000000-0000-0000-") for p in t.people)
    assert build_tenant() == build_tenant()


def test_manager_tree_has_one_root_and_no_cycles() -> None:
    t = build_tenant(people=120)
    assert len(t.people) == 120
    roots = [p for p in t.people if p.manager_key is None]
    assert [r.key for r in roots] == ["user-001"]
    for p in t.people:
        seen, cur = set(), p
        while cur.manager_key is not None:
            assert cur.key not in seen
            seen.add(cur.key)
            cur = t.person(cur.manager_key)
        assert cur.key == "user-001"
    # Every department head reports to the chief executive.
    assert len(t.reports_of("user-001")) == len(t.departments)


def test_id_helpers() -> None:
    assert demo_id("group", 7) == "demo-group-007"
    assert demo_guid("user", 1) == "00000000-0000-0000-0001-000000000001"
    with pytest.raises(ValueError):
        demo_guid("not-a-kind", 1)


# --------------------------------------------------------------------------- #
# Registry


def test_registry_order_and_collection_runs_registered() -> None:
    gens = all_generators()
    assert "collection_runs" in [g.table for g in gens]
    keys = [(g.order, g.table) for g in gens]
    assert keys == sorted(keys)


def test_registry_orders_new_generators_and_refuses_protected_tables() -> None:
    class _Early:  # registration only reads the table name; no real table needed
        __tablename__ = "demo_test_early"

    try:

        @demo_generator("demo_test_early", order=1)
        class EarlyDemo(DemoGenerator):
            model = _Early

        tables = [g.table for g in all_generators()]
        assert tables.index("demo_test_early") < tables.index("collection_runs")
        with pytest.raises(ValueError):

            @demo_generator("demo_test_early", order=2)
            class Duplicate(DemoGenerator):
                model = _Early
    finally:
        unregister("demo_test_early")
    assert "demo_test_early" not in [g.table for g in all_generators()]

    for table in ("app_config", "app_users"):
        with pytest.raises(ValueError):

            @demo_generator(table, order=99)
            class Forbidden(DemoGenerator):
                model = AppUser if table == "app_users" else AppConfig


def test_generator_output_is_deterministic_for_a_seed() -> None:
    def run(seed: int) -> dict:
        ctx = DemoContext(tenant=build_tenant(seed), now=NOW, seed=seed)
        return {
            g.table: g.generate(random.Random(f"{seed}:{g.table}"), ctx) for g in all_generators()
        }

    assert run(8) == run(8)
    assert run(8) != run(9)


# --------------------------------------------------------------------------- #
# Seed and clear


@pytest.mark.asyncio
async def test_seed_is_idempotent(session) -> None:
    first = await seed_demo(session, now=NOW)
    assert first.status == "seeded"
    n = await _count(session, CollectionRun)
    assert n == first.counts["collection_runs"] > 0

    again = await seed_demo(session, now=NOW)
    assert again.status == "already_loaded"
    assert await _count(session, CollectionRun) == n

    reset = await seed_demo(session, reset=True, now=NOW)
    assert reset.status == "seeded"
    assert await _count(session, CollectionRun) == n


@pytest.mark.asyncio
async def test_clear_is_idempotent_and_spares_secrets_and_accounts(session) -> None:
    session.add(AppConfig(id=1, tenant_id="t", client_id="c", client_secret_encrypted=encrypt("s")))
    session.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
    await session.commit()

    await seed_demo(session, now=NOW)
    assert (await demo_status(session))["demo_data"] is True
    removed = await clear_demo(session)
    assert removed["collection_runs"] > 0
    assert await clear_demo(session) == {}
    assert (await demo_status(session))["demo_data"] is False

    assert await _count(session, CollectionRun) == 0
    cfg = await session.get(AppConfig, 1)
    assert cfg.client_secret_encrypted and cfg.tenant_id == "t"
    assert await _count(session, AppUser) == 1


@pytest.mark.asyncio
async def test_clear_leaves_real_runs_and_seed_refuses_to_mix(session) -> None:
    session.add(CollectionRun(job_name="scheduled", status="success", started_at=NOW))
    await session.commit()

    with pytest.raises(RealDataPresent):
        await seed_demo(session, now=NOW)
    await clear_demo(session)
    assert await _count(session, CollectionRun) == 1


# --------------------------------------------------------------------------- #
# Endpoints


@pytest_asyncio.fixture
async def client():
    from api.main import app

    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def _admin_headers() -> dict[str, str]:
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    return {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}


async def _viewer_headers() -> dict[str, str]:
    async with SessionLocal() as s:
        s.add(AppUser(username="viewer", password_hash=hash_password("pw"), role="viewer"))
        await s.commit()
    return {"Authorization": f"Bearer {create_access_token('viewer', 'viewer')}"}


@pytest.mark.asyncio
async def test_nothing_is_seeded_on_startup(client) -> None:
    import inspect

    import api.main as main_mod

    # The start-up path must not even know about demo data.
    assert "demo" not in inspect.getsource(main_mod.lifespan)
    assert "demo" not in inspect.getsource(main_mod._seed_admin_from_env)
    async with SessionLocal() as s:
        assert await _count(s, CollectionRun) == 0
        assert (await demo_status(s))["demo_data"] is False


@pytest.mark.asyncio
async def test_endpoints_are_admin_only(client) -> None:
    viewer = await _viewer_headers()
    for path in ("/admin/seed-demo", "/admin/seed-demo?reset=true", "/admin/clear-demo"):
        assert (await client.post(path)).status_code == 401
        assert (await client.post(path, headers=viewer)).status_code == 403
    async with SessionLocal() as s:
        assert await _count(s, CollectionRun) == 0


@pytest.mark.asyncio
async def test_admin_load_and_clear_round_trip(client) -> None:
    admin = await _admin_headers()
    viewer = await _viewer_headers()

    r = await client.get("/metrics/demo-status", headers=viewer)
    assert r.status_code == 200 and r.json() == {"demo_data": False}
    assert (await client.get("/metrics/demo-status")).status_code == 401

    r = await client.post("/admin/seed-demo", headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "seeded"
    assert (await client.get("/metrics/demo-status", headers=viewer)).json()["demo_data"] is True
    r = await client.post("/admin/seed-demo", headers=admin)
    assert r.json()["status"] == "already_loaded"
    r = await client.post("/admin/seed-demo?reset=true", headers=admin)
    assert r.json()["status"] == "seeded"

    history = (await client.get("/admin/run-history", headers=admin)).json()
    assert history and {h["kind"] for h in history} == {"Demo data (fictional)"}

    r = await client.post("/admin/clear-demo", headers=admin)
    assert r.status_code == 200 and r.json()["removed"]["collection_runs"] > 0
    assert (await client.get("/metrics/demo-status", headers=viewer)).json()["demo_data"] is False


@pytest.mark.asyncio
async def test_seed_endpoint_refuses_when_real_data_exists(client) -> None:
    admin = await _admin_headers()
    async with SessionLocal() as s:
        s.add(CollectionRun(job_name="manual", status="success", started_at=NOW))
        await s.commit()
    r = await client.post("/admin/seed-demo", headers=admin)
    assert r.status_code == 409
    assert "mix" in r.json()["detail"]


@pytest.mark.asyncio
async def test_cli_seed_function_wraps_the_same_service() -> None:
    from scripts import seed_demo as cli

    first = await cli.seed(reset=False)
    assert first["status"] == "seeded"
    assert (await cli.seed(reset=False))["status"] == "already_loaded"
    assert (await cli.seed(reset=True))["status"] == "seeded"
    assert (await cli.clear())["collection_runs"] > 0
