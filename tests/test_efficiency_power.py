"""Collector efficiency: Power Platform (flows URL, no page cap, checkpoint inside an environment,
sliding window) and Power BI (per-workspace sweep, workspace retirement, monthly full scan,
sliding window)."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import CollectorState
from shared.powerbi_models import PowerBIItem, PowerBIItemAccess, PowerBIWorkspace
from shared.powerplatform_models import PpApp
from tests import test_powerbi as pbi
from tests import test_powerplatform_collector as ppc
from tests.payloads.framework.fakes import json_response
from worker import powerplatform_client as ppclient
from worker.collectors import powerbi_inventory
from worker.collectors import powerplatform as pp_collector
from worker.collectors.base import CollectorContext
from worker.collectors.windowing import sliding_window


# --- the sliding window itself ----------------------------------------------------------
async def test_window_never_exceeds_its_limit_and_does_not_wait_for_the_slowest():
    in_flight = peak = 0
    started_while_slow_running: list[int] = []
    slow_done = asyncio.Event()

    async def work(n: int) -> int:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        if n == 0:
            await asyncio.sleep(0.05)
            slow_done.set()
        else:
            if not slow_done.is_set():
                started_while_slow_running.append(n)
            await asyncio.sleep(0.001)
        in_flight -= 1
        if n == 7:
            raise ValueError("boom")
        return n

    outcomes: dict[int, object] = {}

    async def on_result(index: int, item: int, outcome: object) -> None:
        outcomes[index] = outcome

    await sliding_window(range(30), work, on_result, limit=4)
    assert peak == 4 and len(outcomes) == 30
    assert isinstance(outcomes[7], ValueError) and outcomes[3] == 3
    # A chunked gather of 4 would have stopped after item 3 until item 0 finished.
    assert max(started_while_slow_running) > 3


async def test_window_cancels_the_rest_when_the_handler_raises():
    async def work(n: int) -> int:
        await asyncio.sleep(0.01)
        return n

    async def on_result(index: int, item: int, outcome: object) -> None:
        raise RuntimeError("stop")

    try:
        await sliding_window(range(10), work, on_result, limit=3)
    except RuntimeError:
        pass
    else:
        raise AssertionError("the handler's error should propagate")


# --- Power Platform ---------------------------------------------------------------------
def test_flows_url_asks_for_solution_cloud_flows():
    url = ppclient.flows_url("ENV")
    assert url.endswith("/environments/ENV/v2/flows?api-version=2016-11-01&include=includeSolutionCloudFlows")


def test_page_cap_is_a_far_away_safety_stop():
    assert ppclient.MAX_PAGES >= 10_000


class PagedApps(ppc.FakePowerPlatform):
    """Environment 1 has ``pages`` pages of one app each; everything else as the base fake."""

    def __init__(self, pages: int) -> None:
        super().__init__()
        self.pages = pages
        self.app_tokens: list[int] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        parts = url.path.split("/")
        if url.hostname == "api.powerapps.com" and parts[-1] == "apps" and parts[6] == ppc.E1:
            self.requests.append(request)
            n = int(parse_qs(url.query).get("$skiptoken", ["0"])[0])
            self.app_tokens.append(n)
            body: dict = {"value": [{"name": f"app-{n:05d}", "properties": {"displayName": f"App {n}"}}]}
            if n + 1 < self.pages:
                body["nextLink"] = (f"https://api.powerapps.com{url.path}?api-version=2016-11-01"
                                    f"&$skiptoken={n + 1}")
            return json_response(200, body)
        return super().__call__(request)


async def _apps() -> list[PpApp]:
    async with SessionLocal() as s:
        return list((await s.scalars(select(PpApp))).all())


async def test_an_environment_longer_than_the_old_200_page_cap_is_read_in_full():
    await ppc._seed()
    fake = PagedApps(250)
    runs = await ppc._run(fake, ["powerplatform.environments", "powerplatform.apps"])
    apps = runs["powerplatform.apps"]
    assert apps.status == "succeeded", apps.error
    assert len(await _apps()) == 250 and apps.detail["apps"] == 250
    assert apps.detail["environments_truncated"] == []


async def test_the_safety_stop_marks_the_run_partial_with_a_reason(monkeypatch):
    await ppc._seed()
    fake = PagedApps(10)
    await ppc._run(fake, ["powerplatform.environments"])
    monkeypatch.setattr(ppclient, "MAX_PAGES", 3)
    apps = (await ppc._run(fake, ["powerplatform.apps"]))["powerplatform.apps"]
    assert apps.status == "partial" and "safety stop" in apps.error and "more than 3 pages" in apps.error
    assert apps.detail["environments_truncated"] == [ppc.E1]
    assert len(await _apps()) == 3  # what was read is kept


async def test_checkpoints_inside_an_environment_and_resumes_there(monkeypatch):
    await ppc._seed()
    fake = PagedApps(10)
    await ppc._run(fake, ["powerplatform.environments"])

    snapshots: list[dict] = []
    original = CollectorContext.save_checkpoint

    async def spy(self, data):
        if self.spec.id == "powerplatform.apps":
            snapshots.append({k: (dict(v) if isinstance(v, dict) else v) for k, v in data.items()})
        await original(self, data)

    monkeypatch.setattr(CollectorContext, "save_checkpoint", spy)
    await ppc._run(fake, ["powerplatform.apps"])
    in_env = sorted({s["partial"][ppc.E1] for s in snapshots if ppc.E1 in s["partial"]})
    assert len(in_env) == 9 and in_env[0].endswith("skiptoken=1") and in_env[-1].endswith("skiptoken=9")
    assert snapshots[-1]["partial"] == {} and snapshots[-1]["done_through"] == ppc.E2

    # A crashed run left environment 1 at page 7: the next run starts there, not at page 0.
    async with SessionLocal() as s:
        for app in (await s.scalars(select(PpApp))).all():
            await s.delete(app)
        state = await s.get(CollectorState, "powerplatform.apps")
        state.checkpoint = {"run_id": 1, "data": {
            "done_through": None, "done_extra": [],
            "partial": {ppc.E1: ("https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/"
                                 f"environments/{ppc.E1}/apps?api-version=2016-11-01&$skiptoken=7")}}}
        await s.commit()
    monkeypatch.undo()
    fake.app_tokens.clear()
    resumed = (await ppc._run(fake, ["powerplatform.apps"]))["powerplatform.apps"]
    assert resumed.status == "succeeded", resumed.error
    assert fake.app_tokens == [7, 8, 9]
    assert resumed.detail["environments_resumed_mid_list"] == 1
    assert sorted(a.id for a in await _apps()) == ["app-00007", "app-00008", "app-00009"]


async def test_environments_are_read_through_a_window_of_four(monkeypatch):
    await ppc._seed()
    await ppc._run(ppc.FakePowerPlatform(), ["powerplatform.environments"])
    limits: list[int] = []
    original = pp_collector.sliding_window

    async def spy(items, work, on_result, *, limit):
        limits.append(limit)
        await original(items, work, on_result, limit=limit)

    monkeypatch.setattr(pp_collector, "sliding_window", spy)
    runs = await ppc._run(ppc.FakePowerPlatform(), ["powerplatform.flows"])
    assert runs["powerplatform.flows"].status == "succeeded"
    assert limits == [4] == [pp_collector.ENV_WINDOW]


# --- Power BI ---------------------------------------------------------------------------
OTHER = "11111111-aaaa-4aaa-8aaa-000000000001"


async def _stored(model) -> dict[str, bool]:
    """id -> is live."""
    async with SessionLocal() as s:
        return {r.id: r.deleted_at is None for r in (await s.scalars(select(model))).all()}


async def _add_extras() -> None:
    async with SessionLocal() as s:
        s.add_all([
            PowerBIWorkspace(id=OTHER, name="Other"),
            PowerBIItem(id="stale-in-ws1", workspace_id=pbi.WS1, item_type="report"),
            PowerBIItem(id="item-in-other", workspace_id=OTHER, item_type="report"),
            PowerBIItem(id="app-in-ws1", workspace_id=pbi.WS1, item_type="app"),
            PowerBIItemAccess(id=f"{pbi.WS1}|stale|x", workspace_id=pbi.WS1, item_id="stale", item_type="report"),
            PowerBIItemAccess(id=f"{OTHER}||y", workspace_id=OTHER, item_type="workspace"),
        ])
        await s.commit()


async def test_scan_sweeps_only_the_scanned_workspaces_and_retires_missing_workspaces():
    await pbi._seed()
    fake = pbi.FakePowerBI()
    first = await pbi._run(fake, "powerbi.inventory")
    assert first.detail["scan"] == "full"
    await _add_extras()

    # Incremental: WS1 is scanned, OTHER is listed but not scanned (the fake's scan holds WS1 only).
    fake.modified = [{"id": pbi.WS1}, {"id": OTHER}]
    second = await pbi._run(fake, "powerbi.inventory")
    assert second.detail["scan"] == "incremental" and second.status == "succeeded", second.error
    items, access = await _stored(PowerBIItem), await _stored(PowerBIItemAccess)
    assert items["stale-in-ws1"] is False and access[f"{pbi.WS1}|stale|x"] is False
    assert items["item-in-other"] is True and access[f"{OTHER}||y"] is True  # not scanned: untouched
    assert items["app-in-ws1"] is True  # apps are not part of a workspace scan
    assert sum(1 for k, live in items.items() if live and k not in ("item-in-other", "app-in-ws1")) >= 4
    assert second.detail["items_retired"] == 1 and second.detail["workspaces_retired"] == 0
    assert (await _stored(PowerBIWorkspace))[OTHER] is True

    # OTHER is no longer in the tenant-wide list: the workspace and its items are retired.
    fake.modified = [{"id": pbi.WS1}]
    third = await pbi._run(fake, "powerbi.inventory")
    assert third.status == "succeeded" and third.detail["workspaces_retired"] == 1
    assert (await _stored(PowerBIWorkspace))[OTHER] is False
    assert (await _stored(PowerBIItem))["item-in-other"] is False
    assert (await _stored(PowerBIItemAccess))[f"{OTHER}||y"] is False
    assert (await _stored(PowerBIWorkspace))[pbi.WS1] is True
    # The tenant-wide list is one call without modifiedSince, after the incremental one.
    modified = [r for r in fake.requests if r.url.path.endswith("/workspaces/modified")]
    assert "modifiedSince" in str(modified[-2].url) and "modifiedSince" not in str(modified[-1].url)


async def test_an_empty_tenant_list_retires_nothing():
    await pbi._seed()
    fake = pbi.FakePowerBI()
    await pbi._run(fake, "powerbi.inventory")
    fake.modified = []
    row = await pbi._run(fake, "powerbi.inventory")
    assert row.status == "succeeded" and row.detail["workspaces_retired"] == 0
    assert (await _stored(PowerBIWorkspace))[pbi.WS1] is True


def test_full_scan_is_monthly():
    now = pbi.NOW
    assert powerbi_inventory.FULL_EVERY == timedelta(days=30)

    def stored(full_days: int) -> str:
        return f"{(now - timedelta(hours=3)).isoformat()}|{(now - timedelta(days=full_days)).isoformat()}"

    assert powerbi_inventory.plan_scan(stored(29), now)[0] is False
    assert powerbi_inventory.plan_scan(stored(30), now)[0] is True
    assert powerbi_inventory.plan_scan(stored(45), now) == (True, None)


async def test_scans_run_in_a_sliding_window_of_eight(monkeypatch):
    assert powerbi_inventory.PARALLEL == 8
    await pbi._seed()
    in_flight = peak = 0

    async def fake_scan(_pbi, ids):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.005)
        in_flight -= 1
        return pbi.scan_result()

    monkeypatch.setattr(powerbi_inventory, "scan_batch", fake_scan)
    fake = pbi.FakePowerBI()
    fake.modified = [{"id": f"00000000-0000-4000-8000-{i:012d}"} for i in range(2000)]  # 20 batches
    row = await pbi._run(fake, "powerbi.inventory")
    assert row.status == "succeeded", row.error
    assert row.detail["batches"] == 20 and peak == 8
    # The hourly budget logic is unchanged: every batch is one counted getInfo call.
    assert row.detail["getinfo_calls_last_hour"] == 20
