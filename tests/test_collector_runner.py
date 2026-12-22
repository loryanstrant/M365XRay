"""The collection runner, end to end against SQLite with test-only collectors.

No real collectors exist yet (``tenant.organisation`` is issue #10), so each
test builds its own ``Registry`` of fake collectors. Graph goes through
``httpx.MockTransport``; no network.
"""
from __future__ import annotations

import asyncio
import itertools
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import DateTime, Integer, Text, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from api import runs
from shared.db import SessionLocal, engine
from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from tests.payloads.framework.fakes import Sleeps, json_response, load, make_client
from worker.collectors import runner
from worker.collectors.base import CollectorResult
from worker.collectors.registry import Registry


# -- a test-only object table --------------------------------------------------
class _Base(DeclarativeBase):
    pass


class Thing(_Base):
    __tablename__ = "framework_test_things"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    first_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    deleted_at = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at = mapped_column(DateTime(timezone=True), nullable=True)


@pytest_asyncio.fixture(autouse=True)
async def _things_table():
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.drop_all)


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="contoso.onmicrosoft.com", client_id="app",
                        client_secret_encrypted="encrypted"))
        await s.commit()


def _graph_factory(roles, handler=None, sleeps=None):
    handler = handler or (lambda r: json_response(200, load("empty_page")))
    return lambda config: make_client(handler, roles=roles, sleeps=sleeps)


async def _collector_rows(run_id: int) -> dict[str, CollectorRun]:
    async with SessionLocal() as s:
        rows = (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalars().all()
    return {r.collector_id: r for r in rows}


async def _run(reg, *, roles=("Thing.Read.All",), handler=None, sleeps=None, **kw):
    return await runner.run_collection(
        SessionLocal, registry=reg,
        graph_factory=_graph_factory(list(roles), handler, sleeps),
        trigger=kw.pop("trigger", "manual"), **kw,
    )


async def _things() -> dict[str, Thing]:
    async with SessionLocal() as s:
        return {t.id: t for t in (await s.execute(select(Thing))).scalars().all()}


# -- DAG ----------------------------------------------------------------------
async def test_runs_in_dependency_order_and_records_telemetry():
    await _configure()
    reg = Registry()
    order: list[str] = []

    @reg.collector(id="test.child", title="Child", source="graph",
                   depends_on=["test.parent"], permissions=["Thing.Read.All"], phase=1)
    async def child(ctx):
        order.append("child")

    @reg.collector(id="test.parent", title="Parent", source="graph",
                   permissions=["Thing.Read.All"], phase=1)
    async def parent(ctx):
        order.append("parent")
        rows = [{"id": i["id"], "name": i["displayName"]}
                async for i in ctx.graph.paged("/users")]
        ctx.add_items(len(rows))
        await ctx.upsert(Thing, rows, key=["id"])

    def handler(request):
        if "skiptoken" in str(request.url):
            return json_response(200, load("users_page2"))
        return json_response(200, load("users_page1"))

    run_id = await _run(reg, handler=handler)
    assert order == ["parent", "child"]
    rows = await _collector_rows(run_id)
    p = rows["test.parent"]
    assert p.status == "succeeded"
    assert (p.items_read, p.rows_inserted, p.rows_updated, p.rows_deleted) == (3, 3, 0, 0)
    assert p.api_calls == 2 and p.throttle_waits == 0
    assert p.started_at is not None and p.finished_at is not None
    assert rows["test.child"].status == "succeeded" and rows["test.child"].api_calls == 0

    async with SessionLocal() as s:
        run = await s.get(CollectionRun, run_id)
        state = await s.get(CollectorState, "test.parent")
    assert run.status == "succeeded" and run.trigger == "manual" and run.collector_id is None
    assert run.stats["succeeded"] == 2
    assert state.last_success_run_id == run_id and state.last_success_at is not None


async def test_failed_dependency_skips_its_dependants_with_a_reason():
    await _configure()
    reg = Registry()
    ran: list[str] = []

    @reg.collector(id="test.parent", title="Parent", source="graph", phase=1)
    async def parent(ctx):
        raise RuntimeError("boom")

    @reg.collector(id="test.child", title="Child", source="graph", depends_on=["test.parent"], phase=1)
    async def child(ctx):
        ran.append("child")

    @reg.collector(id="test.grandchild", title="Grandchild", source="graph",
                   depends_on=["test.child"], phase=1)
    async def grandchild(ctx):
        ran.append("grandchild")

    @reg.collector(id="test.other", title="Other", source="graph", phase=1)
    async def other(ctx):
        ran.append("other")

    run_id = await _run(reg)
    rows = await _collector_rows(run_id)
    assert ran == ["other"]
    assert rows["test.parent"].status == "failed"
    assert "RuntimeError: boom" in rows["test.parent"].error
    assert rows["test.child"].status == "skipped"
    assert "Parent (test.parent) failed in this run" in rows["test.child"].skip_reason
    assert rows["test.grandchild"].status == "skipped"
    assert "Child (test.child) skipped" in rows["test.grandchild"].skip_reason
    async with SessionLocal() as s:
        run = await s.get(CollectionRun, run_id)
    assert run.status == "partial" and "test.parent" in run.stats["error"]


async def test_single_collector_run_reuses_existing_dependency_data():
    await _configure()
    reg = Registry()
    ran: list[str] = []

    @reg.collector(id="test.parent", title="Parent", source="graph", phase=1)
    async def parent(ctx):
        ran.append("parent")

    @reg.collector(id="test.child", title="Child", source="graph", depends_on=["test.parent"], phase=1)
    async def child(ctx):
        ran.append("child")

    # Never collected: the dependant is skipped and told what to run first.
    run_id = await _run(reg, trigger="single", collector_ids=["test.child"])
    row = (await _collector_rows(run_id))["test.child"]
    assert row.status == "skipped" and "Run Parent first" in row.skip_reason
    assert ran == []

    await _run(reg, trigger="single", collector_ids=["test.parent"])
    ran.clear()
    run_id = await _run(reg, trigger="single", collector_ids=["test.child"])
    assert ran == ["child"]  # the parent is not re-collected
    async with SessionLocal() as s:
        run = await s.get(CollectionRun, run_id)
    assert run.trigger == "single" and run.collector_id == "test.child"
    assert run.job_name == "single"


async def test_disabled_collectors_are_left_out_of_a_full_run():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.a", title="A", source="graph", phase=1)
    async def a(ctx):
        pass

    @reg.collector(id="test.b", title="B", source="graph", phase=1)
    async def b(ctx):
        pass

    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="test.b", enabled=False))
        await s.commit()
    rows = await _collector_rows(await _run(reg))
    assert set(rows) == {"test.a"}
    # …but can still be run on its own.
    rows = await _collector_rows(await _run(reg, trigger="single", collector_ids=["test.b"]))
    assert rows["test.b"].status == "succeeded"


async def test_unknown_collector_and_bad_trigger_are_refused():
    reg = Registry()
    with pytest.raises(runner.UnknownCollectorError):
        await _run(reg, collector_ids=["test.nope"])
    with pytest.raises(ValueError):
        await _run(reg, trigger="sometimes")


# -- prerequisites ---------------------------------------------------------------
async def test_missing_permission_is_skipped_with_reason_and_setup_link():
    await _configure()
    reg = Registry()
    ran: list[str] = []

    @reg.collector(id="test.users", title="Users", source="graph",
                   permissions=["User.Read.All", "AuditLog.Read.All"], phase=1)
    async def users(ctx):
        ran.append("users")

    run_id = await _run(reg, roles=["User.Read.All"])
    row = (await _collector_rows(run_id))["test.users"]
    assert ran == []
    assert row.status == "skipped"
    assert "AuditLog.Read.All application permission" in row.skip_reason
    assert row.detail["setup_link"] == "/setup-guide#permissions"
    async with SessionLocal() as s:
        assert (await s.get(CollectionRun, run_id)).status == "skipped"


async def test_broader_permission_satisfies_a_narrower_one():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.groups", title="Groups", source="graph",
                   permissions=["Group.Read.All", "Sites.Read.All"], phase=1)
    async def groups(ctx):
        pass

    run_id = await _run(reg, roles=["Directory.Read.All", "Sites.ReadWrite.All"])
    assert (await _collector_rows(run_id))["test.groups"].status == "succeeded"


async def test_unconfigured_connection_and_optional_sources_are_skipped():
    reg = Registry()  # no AppConfig row at all

    @reg.collector(id="test.graph", title="Graph thing", source="graph", phase=1)
    async def graph_thing(ctx):
        raise AssertionError("must not run")

    @reg.collector(id="test.pbi", title="Power BI thing", source="powerbi", phase=5)
    async def pbi(ctx):
        raise AssertionError("must not run")

    @reg.collector(id="test.pp", title="Power Platform thing", source="powerplatform", phase=5)
    async def pp(ctx):
        raise AssertionError("must not run")

    @reg.collector(id="test.ref", title="Reference", source="reference", phase=1)
    async def ref(ctx):
        assert ctx.graph is None

    rows = await _collector_rows(await _run(reg))
    assert rows["test.graph"].status == "skipped"
    assert "isn't set up yet" in rows["test.graph"].skip_reason
    assert rows["test.graph"].detail["setup_anchor"] == "connection"
    assert rows["test.pbi"].status == "skipped" and "Power BI isn't set up" in rows["test.pbi"].skip_reason
    assert rows["test.pp"].status == "skipped" and rows["test.pp"].detail["setup_anchor"] == "connection"
    assert rows["test.ref"].status == "succeeded"


async def test_graph_403_and_licence_errors_become_skips():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.perm", title="Perm", source="graph", phase=1)
    async def perm(ctx):
        await ctx.graph.request("/denied")

    @reg.collector(id="test.licence", title="Sign-ins", source="graph", phase=1)
    async def licence(ctx):
        await ctx.graph.request("/premium")

    def handler(request):
        if request.url.path.endswith("/denied"):
            return json_response(403, load("error_permission"))
        return json_response(403, load("error_licence"))

    rows = await _collector_rows(await _run(reg, handler=handler))
    assert rows["test.perm"].status == "skipped"
    assert "permission" in rows["test.perm"].skip_reason
    assert rows["test.licence"].status == "skipped"
    assert "licence" in rows["test.licence"].skip_reason
    assert rows["test.licence"].detail["setup_anchor"] == "licences"
    assert rows["test.perm"].api_calls == 1


async def test_token_failure_fails_graph_collectors():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.x", title="X", source="graph", phase=1)
    async def x(ctx):
        raise AssertionError("must not run")

    def broken(config):
        raise RuntimeError("AADSTS7000215: Invalid client secret provided.")

    run_id = await runner.run_collection(SessionLocal, registry=reg, trigger="manual",
                                         graph_factory=broken)
    row = (await _collector_rows(run_id))["test.x"]
    assert row.status == "failed" and "Invalid client secret" in row.error


async def test_throttling_is_recorded_per_collector():
    await _configure()
    reg = Registry()
    sleeps = Sleeps()
    calls = {"n": 0}

    @reg.collector(id="test.t", title="T", source="graph", phase=1)
    async def t(ctx):
        await ctx.graph.request("/users")

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return json_response(429, load("throttled"), {"Retry-After": "12"})
        return json_response(200, load("empty_page"))

    row = (await _collector_rows(await _run(reg, handler=handler, sleeps=sleeps)))["test.t"]
    assert (row.api_calls, row.throttle_waits, row.throttle_seconds) == (2, 1, 12.0)
    assert sleeps.calls == [12.0]


# -- soft delete --------------------------------------------------------------------
def _thing_collector(reg: Registry, data: dict):
    @reg.collector(id="test.things", title="Things", source="graph", phase=1)
    async def things(ctx):
        await ctx.upsert(Thing, [{"id": k, "name": v} for k, v in data["rows"].items()], key=["id"])
        if data.get("status"):
            return CollectorResult(status=data["status"])
        if data.get("fail"):
            raise RuntimeError("halfway")
        return None


async def test_soft_delete_happens_only_after_a_complete_successful_run():
    await _configure()
    reg = Registry()
    data = {"rows": {"a": "A", "b": "B", "c": "C"}}
    _thing_collector(reg, data)
    first = await _run(reg)

    # Partial: c missing, but nothing is deleted.
    data.update(rows={"a": "A", "b": "B2"}, status="partial")
    second = await _run(reg)
    things = await _things()
    assert things["c"].deleted_at is None
    row = (await _collector_rows(second))["test.things"]
    assert row.status == "partial" and row.rows_deleted == 0 and row.rows_updated == 1

    # Failed: also no deletion.
    data.update(rows={"a": "A"}, status=None, fail=True)
    await _run(reg)
    assert all(t.deleted_at is None for t in (await _things()).values())

    # Complete: b and c weren't seen, so they are soft-deleted (never removed).
    data.update(rows={"a": "A"}, fail=False)
    fourth = await _run(reg)
    things = await _things()
    assert things["a"].deleted_at is None
    assert things["b"].deleted_at is not None and things["c"].deleted_at is not None
    assert things["a"].first_seen_run_id == first and things["a"].last_seen_run_id == fourth
    row = (await _collector_rows(fourth))["test.things"]
    assert row.rows_deleted == 2 and row.detail["complete"] is True

    # An object that comes back is restored and counted as updated.
    data.update(rows={"a": "A", "b": "B2"})
    fifth = await _run(reg)
    assert (await _things())["b"].deleted_at is None
    assert (await _collector_rows(fifth))["test.things"].rows_updated == 1


async def test_incomplete_result_skips_the_sweep_but_honours_removed_items():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.delta", title="Delta", source="graph", phase=1)
    async def delta(ctx):
        sync = ctx.graph.delta("/groups/delta", delta_link=ctx.delta_link)
        upserts, removed = [], []
        async for item in sync:
            (removed if "@removed" in item else upserts).append(item)
        await ctx.upsert(Thing, [{"id": i["id"], "name": i["displayName"]} for i in upserts], key=["id"])
        await ctx.mark_deleted(Thing, key="id", ids=[i["id"] for i in removed])
        ctx.set_delta_link(sync.delta_link)
        ctx.result.complete = sync.full_sync
        ctx.add_items(len(upserts) + len(removed))

    def handler(request):
        url = str(request.url)
        if "deltatoken" in url:
            return json_response(200, load("delta_incremental"))
        if "skiptoken" in url:
            return json_response(200, load("delta_page2"))
        return json_response(200, load("delta_page1"))

    await _run(reg, handler=handler)
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "test.delta")
    assert state.delta_link == load("delta_page2")["@odata.deltaLink"]
    assert len(await _things()) == 2

    run_id = await _run(reg, handler=handler)
    things = await _things()
    g1, g2 = "10000000-0000-4000-8000-000000000001", "10000000-0000-4000-8000-000000000002"
    assert things[g1].deleted_at is not None  # @removed
    assert things[g2].name == "Contoso Sales and Service"
    row = (await _collector_rows(run_id))["test.delta"]
    assert row.rows_deleted == 1 and row.detail["complete"] is False
    async with SessionLocal() as s:
        assert (await s.get(CollectorState, "test.delta")).delta_link.endswith("next-round-token")


# -- checkpoints -----------------------------------------------------------------------
async def test_checkpoint_resumes_after_a_failure_and_clears_on_success():
    await _configure()
    reg = Registry()
    items = [f"item{i}" for i in range(6)]
    state = {"fail_at": 3, "processed": []}

    @reg.collector(id="test.fanout", title="Fan-out", source="graph", phase=1)
    async def fanout(ctx):
        start = (ctx.checkpoint or {}).get("next", 0)
        for i in range(start, len(items)):
            if i == state["fail_at"]:
                raise RuntimeError("worker restarted")
            await ctx.upsert(Thing, [{"id": items[i], "name": str(i)}], key=["id"])
            state["processed"].append(i)
            await ctx.save_checkpoint({"next": i + 1})

    # Seed an object from before this enumeration began: it must be swept at the end.
    async with SessionLocal() as s:
        s.add(Thing(id="stale", name="x", first_seen_run_id=0, last_seen_run_id=0))
        await s.commit()

    first = await _run(reg)
    async with SessionLocal() as s:
        cp = (await s.get(CollectorState, "test.fanout")).checkpoint
    assert cp["data"] == {"next": 3} and cp["run_id"] == first
    assert (await _collector_rows(first))["test.fanout"].status == "failed"

    state["fail_at"] = None
    second = await _run(reg)
    assert state["processed"] == [0, 1, 2, 3, 4, 5]  # resumed at 3, not restarted
    row = (await _collector_rows(second))["test.fanout"]
    assert row.status == "succeeded" and row.detail["resumed_from_checkpoint"] is True
    things = await _things()
    # Rows seen before the restart (run 1) survive; only the stale one is swept.
    assert all(things[i].deleted_at is None for i in items)
    assert things["stale"].deleted_at is not None and row.rows_deleted == 1
    async with SessionLocal() as s:
        assert (await s.get(CollectorState, "test.fanout")).checkpoint is None


# -- locking and Run history ----------------------------------------------------------------
async def test_one_collection_at_a_time():
    await _configure()
    reg = Registry()
    gate = asyncio.Event()

    @reg.collector(id="test.slow", title="Slow", source="reference", phase=1)
    async def slow(ctx):
        await gate.wait()

    first = asyncio.create_task(_run(reg))
    await asyncio.sleep(0.05)
    with pytest.raises(runner.CollectionBusyError):
        await _run(reg, wait=False)
    second = asyncio.create_task(_run(reg))  # queues behind the first
    await asyncio.sleep(0.05)
    assert not second.done()
    gate.set()
    a, b = await asyncio.gather(first, second)
    assert b > a


async def test_run_history_nests_collector_rows():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.ok", title="OK", source="graph", phase=1)
    async def ok(ctx):
        ctx.add_items(5)

    @reg.collector(id="test.denied", title="Denied", source="graph",
                   permissions=["Nope.Read.All"], phase=1)
    async def denied(ctx):
        pass

    run_id = await _run(reg)
    async with SessionLocal() as s:
        history = await runs.run_history(s)
    entry = history[0]
    assert entry["id"] == run_id and entry["trigger"] == "manual"
    assert entry["state"] == "succeeded"  # a skip is not a failure
    by_id = {c["collector_id"]: c for c in entry["collectors"]}
    assert by_id["test.ok"]["state"] == "succeeded" and by_id["test.ok"]["items_read"] == 5
    assert by_id["test.denied"]["state"] == "skipped"
    assert by_id["test.denied"]["setup_link"] == "/setup-guide#permissions"
    assert "Nope.Read.All" in by_id["test.denied"]["skip_reason"]


# -- time limits, monotonic duration and database timeouts ------------------------------
async def test_a_collector_at_its_time_limit_ends_partial_and_keeps_its_checkpoint():
    await _configure()
    reg = Registry()
    ran: list[str] = []

    # Long enough for the writes below even on a slow CI runner; the sleep is what hits it.
    @reg.collector(id="test.long", title="Long", source="reference", phase=1,
                   time_limit_seconds=0.5)
    async def long(ctx):
        await ctx.upsert(Thing, [{"id": "a", "name": "A"}], key=["id"])
        ctx.add_items(1)
        await ctx.save_checkpoint({"next": 1})
        await asyncio.sleep(30)  # never finishes on its own

    @reg.collector(id="test.after", title="After", source="reference", phase=2,
                   depends_on=["test.long"])
    async def after(ctx):
        ran.append("after")

    run_id = await _run(reg)
    rows = await _collector_rows(run_id)
    row = rows["test.long"]
    assert row.status == "partial"
    assert "time limit for Long" in row.error and "continues from its last checkpoint" in row.error
    assert row.detail["stopped_at_time_limit"] is True and row.detail["complete"] is False
    assert row.items_read == 1 and row.rows_inserted == 1
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "test.long")
    assert state.checkpoint["data"] == {"next": 1}  # the next run resumes from here
    assert "a" in await _things()  # what it read is kept
    # A partial run is good enough for its dependants, as with any other partial.
    assert ran == ["after"] and rows["test.after"].status == "succeeded"


async def test_the_default_time_limit_applies_and_says_when_there_is_no_checkpoint(monkeypatch):
    await _configure()
    reg = Registry()
    monkeypatch.setattr(runner, "DEFAULT_TIME_LIMIT_SECONDS", 0.05)

    @reg.collector(id="test.stuck", title="Stuck", source="reference", phase=1)
    async def stuck(ctx):
        await asyncio.sleep(30)

    @reg.collector(id="test.unlimited", title="Unlimited", source="reference", phase=1,
                   time_limit_seconds=0)
    async def unlimited(ctx):
        await asyncio.sleep(0.1)  # longer than the default here, but no limit applies

    rows = await _collector_rows(await _run(reg))
    assert rows["test.stuck"].status == "partial"
    assert "starts again from the beginning" in rows["test.stuck"].error
    assert rows["test.unlimited"].status == "succeeded"


async def test_a_collectors_own_timeout_is_a_failure_not_the_time_limit():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.own", title="Own", source="reference", phase=1)
    async def own(ctx):
        raise TimeoutError("upstream took too long")

    row = (await _collector_rows(await _run(reg)))["test.own"]
    assert row.status == "failed" and "upstream took too long" in row.error
    assert "stopped_at_time_limit" not in row.detail


async def test_monotonic_duration_is_recorded_and_a_suspended_host_is_flagged(monkeypatch):
    await _configure()
    reg = Registry()

    @reg.collector(id="test.sleepy", title="Sleepy", source="reference", phase=1)
    async def sleepy(ctx):
        ctx.add_items(1)

    # Each wall-clock reading is an hour after the last (the PC slept in between);
    # the monotonic clock moves one second.
    base = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
    wall, mono = itertools.count(), itertools.count()
    monkeypatch.setattr(runner, "_now", lambda: base + timedelta(hours=next(wall)))
    monkeypatch.setattr(runner, "_monotonic", lambda: float(next(mono)))

    run_id = await _run(reg)
    row = (await _collector_rows(run_id))["test.sleepy"]
    assert row.active_seconds is not None and row.active_seconds < 10
    async with SessionLocal() as s:
        run = await s.get(CollectionRun, run_id)
        history = await runs.run_history(s)
    assert run.active_seconds is not None and run.active_seconds < 10
    entry = next(e for e in history if e["id"] == run_id)
    assert entry["duration_seconds"] >= 3600
    assert entry["suspended_seconds"] >= 3600 - 10
    collector = entry["collectors"][0]
    assert collector["active_seconds"] == row.active_seconds
    assert collector["suspended_seconds"] >= 3600 - 10


async def test_a_run_on_an_awake_host_is_not_flagged():
    await _configure()
    reg = Registry()

    @reg.collector(id="test.quick", title="Quick", source="reference", phase=1)
    async def quick(ctx):
        pass

    run_id = await _run(reg)
    async with SessionLocal() as s:
        entry = next(e for e in await runs.run_history(s) if e["id"] == run_id)
    assert entry["active_seconds"] is not None
    assert entry["suspended_seconds"] is None
    assert entry["collectors"][0]["suspended_seconds"] is None


async def test_collector_sessions_get_postgres_statement_and_lock_timeouts():
    timed = runner.with_db_timeouts(SessionLocal)
    assert timed.kw["bind"] is SessionLocal.kw["bind"]
    session = timed()
    try:
        assert isinstance(session.sync_session, runner._CollectorSession)
    finally:
        await session.close()

    class Conn:
        def __init__(self, dialect: str) -> None:
            self.dialect = SimpleNamespace(name=dialect)
            self.sql: list[str] = []

        def exec_driver_sql(self, sql: str) -> None:
            self.sql.append(sql)

    pg, lite = Conn("postgresql"), Conn("sqlite")
    runner._apply_db_timeouts(None, None, pg)
    runner._apply_db_timeouts(None, None, lite)
    assert pg.sql == [
        f"SET LOCAL statement_timeout = {int(runner.STATEMENT_TIMEOUT_SECONDS * 1000)}",
        f"SET LOCAL lock_timeout = {int(runner.LOCK_TIMEOUT_SECONDS * 1000)}",
    ]
    assert (runner.STATEMENT_TIMEOUT_SECONDS, runner.LOCK_TIMEOUT_SECONDS) == (600, 30)
    assert lite.sql == []
