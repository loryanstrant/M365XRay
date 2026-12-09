"""The ``groups.planner`` collector end to end: real runner, SQLite, fake Graph."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_models import Group
from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from shared.planner_models import PlannerPlan
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import groups_planner, load_collectors, runner
from worker.collectors.groups_planner import COLLECTOR_ID

PAYLOADS = Path(__file__).parent / "payloads" / "planner"
TENANT = "11111111-2222-3333-4444-555555555555"
NOW = datetime.now(timezone.utc)
G = [f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in range(1, 6)]
P1, P2, P3 = (f"plan-000000000000000000000000{i}" for i in (1, 2, 3))


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self) -> None:
        # G[0]: two plans, G[1]: none, G[2]: one plan, G[3]: 404 (deleted since Groups ran)
        self.plans = {G[0]: "plans_two", G[1]: "plans_empty", G[2]: "plans_one"}
        self.buckets = {P1: "buckets_three", P2: "buckets_one", P3: "buckets_one"}
        self.tasks = {P1: "tasks_basic", P2: "tasks_paged_1", P3: "tasks_empty"}
        self.status: dict[str, int] = {}
        self.throttle_once: set[str] = set()
        self.batch_items: list[dict] = []
        self.requests: list[httpx.Request] = []

    def _item(self, req: dict) -> dict:
        url = unquote(req["url"])
        parts = urlsplit(url).path.strip("/").split("/")
        key = req["id"]
        if key in self.throttle_once:
            self.throttle_once.discard(key)
            return {"id": key, "status": 429, "headers": {"Retry-After": "0"},
                    "body": {"error": {"code": "TooManyRequests"}}}
        if parts[0] == "groups":
            assert parts[2:] == ["planner", "plans"]
            gid = parts[1]
            if gid in self.status:
                return {"id": key, "status": self.status[gid], "body": load("error_forbidden")}
            if gid not in self.plans:
                return {"id": key, "status": 404, "body": load("error_not_found")}
            return {"id": key, "status": 200, "body": load(self.plans[gid])}
        assert parts[0] == "planner" and parts[1] == "plans"
        pid, what = parts[2], parts[3]
        if what == "tasks":
            assert "$select=id,createdDateTime,percentComplete" in url
        source = self.buckets if what == "buckets" else self.tasks
        return {"id": key, "status": 200, "body": load(source[pid])}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batch_items.extend(reqs)
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path == f"/v1.0/planner/plans/{P2}/tasks" and "skiptoken=page2" in url.query:
            return json_response(200, load("tasks_paged_2"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _seed(*, groups_succeeded: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        if groups_succeeded:
            s.add(CollectorState(collector_id="entra.groups", enabled=True, last_success_at=NOW))
        s.add_all([
            Group(id=G[0], display_name="Alpha", group_type="m365", first_seen_run_id=1, last_seen_run_id=1),
            Group(id=G[1], display_name="Beta", group_type="m365", first_seen_run_id=1, last_seen_run_id=1),
            Group(id=G[2], display_name="Gamma", group_type="m365", first_seen_run_id=1, last_seen_run_id=1),
            Group(id=G[3], display_name="Delta", group_type="m365", first_seen_run_id=1, last_seen_run_id=1),
            Group(id=G[4], display_name="Security only", group_type="security"),
        ])
        await s.commit()


async def _run(fake: FakeGraph, *, roles=("Tasks.Read.All",)) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _plans(current: bool = True) -> dict[str, PlannerPlan]:
    async with SessionLocal() as s:
        rows = (await s.execute(select(PlannerPlan))).scalars().all()
    return {p.id: p for p in rows if not current or p.deleted_at is None}


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph" and spec.title == "Planner"
    assert spec.permissions == ("Tasks.Read.All",)
    assert spec.depends_on == ("entra.groups",)
    assert spec.phase == 3


async def test_collects_plans_with_bucket_and_task_counts():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["groups_checked"] == 4 and row.detail["groups_with_plans"] == 2
    assert row.detail["plans"] == 3 and row.detail["groups_gone"] == 1
    # Plan lists for the four M365 groups (not the security group), then buckets + tasks for 3 plans.
    assert sum(1 for i in fake.batch_items if i["url"].startswith("/groups/")) == 4
    assert sum(1 for i in fake.batch_items if i["url"].startswith("/planner/")) == 6

    plans = await _plans()
    assert set(plans) == {P1, P2, P3}
    p1, p2, p3 = plans[P1], plans[P2], plans[P3]
    assert (p1.group_id, p1.title, p1.bucket_count, p1.task_count, p1.open_task_count) == (
        G[0], "Launch checklist", 3, 3, 2)
    assert p1.last_task_created == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    # Tasks continued on a second page: 2 + 1, one of them without percentComplete (open).
    assert (p2.task_count, p2.open_task_count, p2.bucket_count) == (3, 2, 1)
    assert p2.last_task_created == datetime(2026, 6, 30, 10, tzinfo=timezone.utc)
    assert (p3.task_count, p3.last_task_created) == (0, None)
    async with SessionLocal() as s:
        state = await s.get(CollectorState, COLLECTOR_ID)
    assert state.checkpoint is None and state.last_success_at is not None


async def test_second_run_retires_a_removed_plan():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.plans[G[0]] = "plans_empty"
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert set(await _plans()) == {P3}


async def test_throttled_batch_items_are_retried():
    await _seed()
    fake = FakeGraph()
    fake.throttle_once = {G[0], f"t:{P1}"}
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert (await _plans())[P1].task_count == 3


async def test_a_plan_over_the_page_cap_is_flagged_truncated(monkeypatch):
    await _seed()
    monkeypatch.setattr(groups_planner, "MAX_TASK_PAGES", 1)
    row = await _run(FakeGraph())
    assert row.status == "succeeded", row.error
    p2 = (await _plans())[P2]
    assert p2.tasks_truncated is True and p2.task_count == 2
    assert row.detail["plans_truncated"] == 1


async def test_item_errors_make_the_run_partial_and_keep_stored_plans():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.status[G[2]] = 500
    row = await _run(fake)
    assert row.status == "partial" and "1 item" in row.error
    assert P3 in await _plans()  # nothing swept on a partial run


async def test_all_forbidden_is_a_permission_problem():
    await _seed()
    fake = FakeGraph()
    fake.status = {g: 403 for g in G}
    row = await _run(fake)
    assert row.status == "skipped" and "Tasks.Read.All" in (row.skip_reason or "")


async def test_missing_permission_is_skipped_with_a_reason():
    await _seed()
    row = await _run(FakeGraph(), roles=())
    assert row.status == "skipped" and "Tasks.Read.All" in row.skip_reason


async def test_needs_groups_to_have_run():
    await _seed(groups_succeeded=False)
    row = await _run(FakeGraph())
    assert row.status == "skipped" and "Groups" in row.skip_reason


async def test_resumes_from_a_checkpoint(monkeypatch):
    await _seed()
    monkeypatch.setattr(groups_planner, "PAGE", 2)
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id=COLLECTOR_ID, enabled=True,
                             checkpoint={"run_id": 1, "data": {"after_id": G[1]}}))
        await s.commit()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded"
    asked = sorted(i["id"] for i in fake.batch_items if i["url"].startswith("/groups/"))
    assert asked == [G[2], G[3]]
