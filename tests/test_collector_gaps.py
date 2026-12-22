"""Collector gaps found writing the collector docs: resumable Power BI scan, getInfo budget, page
caps that mark a run partial, sharepoint.sites keeping group_id, calendar retirement and paging."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from shared.calendar_models import CalendarPermission, CalendarSharingCheck
from shared.db import SessionLocal
from shared.group_details_models import GroupDetail
from shared.models import AppConfig, CollectorState
from shared.powerbi_models import PowerBIWidelyShared
from shared.site_models import Site
from shared.user_models import User
from tests import test_calendar_sharing as cal
from tests import test_powerbi as pbi
from tests import test_powerplatform_collector as ppc
from tests import test_sharepoint_collectors as sp
from tests.payloads.framework.fakes import json_response
from worker import powerplatform_client as ppclient
from worker.collectors import exchange_calendar, powerbi_inventory, powerbi_widely_shared
from worker.collectors import prereq


# --- 1 and 2: Power BI inventory --------------------------------------------------
def _workspace_ids(n: int) -> list[dict]:
    return [{"id": f"00000000-0000-4000-8000-{i:012d}"} for i in range(n)]


async def _cap(n: int) -> None:
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.thresholds = {"powerbi_max_workspaces_per_run": n}
        await s.commit()


async def test_capped_runs_resume_and_only_the_last_advances_the_watermark():
    await pbi._seed()
    await _cap(100)
    fake = pbi.FakePowerBI()
    fake.modified = _workspace_ids(250)
    first = await pbi._run(fake, "powerbi.inventory")
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "powerbi.inventory")
    assert first.status == "partial" and state.checkpoint["data"]["done"] == 100
    assert state.delta_link is None
    second = await pbi._run(fake, "powerbi.inventory")
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "powerbi.inventory")
    assert second.status == "partial" and state.checkpoint["data"]["done"] == 200 and state.delta_link is None
    third = await pbi._run(fake, "powerbi.inventory")
    assert third.status == "succeeded", third.error
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "powerbi.inventory")
    assert state.checkpoint is None and state.delta_link and "|" in state.delta_link
    scanned = [i for b in fake.bodies for i in b["workspaces"]]
    assert [len(b["workspaces"]) for b in fake.bodies] == [100, 100, 50]
    assert sorted(scanned) == sorted(w["id"] for w in fake.modified)  # nothing twice, nothing missed
    assert third.detail["apps"] == 1 and first.detail["apps"] == 0  # apps are read once, at the end


async def test_the_hourly_getinfo_budget_is_never_exceeded(monkeypatch):
    monkeypatch.setattr(powerbi_inventory, "HOURLY_BUDGET", 2)
    await pbi._seed()
    fake = pbi.FakePowerBI()
    fake.modified = _workspace_ids(350)
    first = await pbi._run(fake, "powerbi.inventory")
    assert first.status == "partial" and first.detail["stopped_by"] == "budget"
    assert len(fake.bodies) == 2 and first.detail["getinfo_calls_last_hour"] == 2
    # Still inside the same hour: nothing more is sent, but the position is kept.
    second = await pbi._run(fake, "powerbi.inventory")
    assert second.status == "partial" and len(fake.bodies) == 2
    assert "500 calls an hour" in second.error
    async with SessionLocal() as s:
        state = await s.get(CollectorState, "powerbi.inventory")
    assert state.checkpoint["data"]["done"] == 200


def test_budget_arithmetic_and_window():
    assert powerbi_inventory.HOURLY_BUDGET <= powerbi_inventory.HOURLY_LIMIT * 0.9
    assert powerbi_inventory.batches_allowed(10, 300, 0, 450) == (10, None)
    assert powerbi_inventory.batches_allowed(10, 300, 445, 450) == (5, "budget")
    assert powerbi_inventory.batches_allowed(10, 3, 0, 450) == (3, "cap")
    assert powerbi_inventory.batches_allowed(10, 300, 450, 450) == (0, "budget")
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    stamps = [(now - timedelta(minutes=m)).isoformat() for m in (5, 59, 61, 600)] + ["junk", None]
    assert len(powerbi_inventory.calls_in_window(stamps, now)) == 2


# --- 3: page caps -----------------------------------------------------------------
async def test_widely_shared_page_cap_is_partial_with_a_reason(monkeypatch):
    monkeypatch.setattr(powerbi_widely_shared, "MAX_PAGES", 1)
    await pbi._seed()
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="powerbi.inventory", enabled=True, last_success_at=pbi.NOW))
        await s.commit()
    row = await pbi._run(pbi.FakePowerBI(), "powerbi.widely_shared")
    assert row.status == "partial" and "more than 1 pages" in row.error
    assert sorted(row.detail["truncated"]) == ["org_link", "published_to_web"]
    async with SessionLocal() as s:
        assert (await s.scalars(select(PowerBIWidelyShared))).all()  # what was read is kept


async def test_power_platform_page_cap_is_partial_with_a_reason(monkeypatch):
    monkeypatch.setattr(ppclient, "MAX_PAGES", 1)
    await ppc._seed()
    runs = await ppc._run(ppc.FakePowerPlatform(), ["powerplatform.environments"])
    env = runs["powerplatform.environments"]
    assert env.status == "partial" and "cut off at 1 pages" in env.error and env.detail["truncated"] is True
    monkeypatch.setattr(ppclient, "MAX_PAGES", 200)
    ok = await ppc._run(ppc.FakePowerPlatform(), ["powerplatform.environments", "powerplatform.apps"])
    assert ok["powerplatform.environments"].status == "succeeded"
    monkeypatch.setattr(ppclient, "MAX_PAGES", 1)
    capped = await ppc._run(ppc.FakePowerPlatform(), ["powerplatform.apps"])
    apps = capped["powerplatform.apps"]
    assert apps.status == "partial" and "more than 1 pages of apps" in apps.error
    assert apps.detail["environments_truncated"] == [ppc.E1]


# --- 4: sharepoint.sites group_id ---------------------------------------------------
async def test_sites_keeps_a_known_group_id_when_groups_details_has_nothing():
    await sp._seed()
    assert (await sp._run(sp.FakeGraph(), "sharepoint.sites")).detail["group_link_source"] is True
    async with SessionLocal() as s:
        for g in (await s.scalars(select(GroupDetail))).all():
            await s.delete(g)  # groups.details has no data now
        await s.commit()
    row = await sp._run(sp.FakeGraph(), "sharepoint.sites")
    assert row.status == "succeeded" and row.detail["group_link_source"] is False
    sites = {s.id: s for s in await sp._all(Site)}
    assert sites[sp.sid(2)].group_id == "g-1"
    assert "groups.details" not in load_dependencies("sharepoint.sites")


def load_dependencies(cid: str) -> tuple[str, ...]:
    from worker.collectors import load_collectors
    return load_collectors().get(cid).depends_on


# --- 5: calendar permissions ----------------------------------------------------------
def _grants(n: int) -> list[dict]:
    return [{"id": f"g{i}", "emailAddress": {"name": f"P{i}", "address": f"p{i}@contoso.com"},
             "role": "read", "isInsideOrganization": True, "isRemovable": True} for i in range(n)]


LINK = "https://graph.microsoft.com/v1.0/users/{}/calendar/calendarPermissions?$skiptoken=2"


class PagingGraph(cal.FakeGraph):
    def __init__(self) -> None:
        super().__init__()
        self.followed: list[str] = []
        self.shared[cal.U[1]] = _grants(exchange_calendar.TOP)  # a full page and no link
        self.endless = cal.U[2]

    def _item(self, req: dict) -> dict:
        out = super()._item(req)
        uid = req["url"].split("/")[2]
        if uid == cal.U[0]:
            out["body"]["value"] = [cal.DEFAULT]
            out["body"]["@odata.nextLink"] = LINK.format(uid)
        elif uid == self.endless:
            out["body"]["@odata.nextLink"] = LINK.format(uid)
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/$batch"):
            return super().__call__(request)
        self.followed.append(str(request.url))
        if self.endless in str(request.url):
            return json_response(200, {"value": [cal.INTERNAL], "@odata.nextLink": str(request.url)})
        return json_response(200, {"value": [cal.EXTERNAL]})


async def test_calendar_pages_follow_links_and_flag_lists_that_may_be_cut(monkeypatch):
    monkeypatch.setattr(exchange_calendar, "MAX_EXTRA_PAGES", 3)
    await cal._seed_users()
    fake = PagingGraph()
    row = await cal._run(fake)
    assert row.status == "succeeded", row.error
    async with SessionLocal() as s:
        checks = {c.user_id: c for c in (await s.scalars(select(CalendarSharingCheck))).all()}
        keys = {p.permission_key for p in (await s.scalars(
            select(CalendarPermission).where(CalendarPermission.user_id == cal.U[0]))).all()}
    assert keys == {"d1", "e1"}  # the second page was followed
    assert not checks[cal.U[0]].list_truncated
    assert checks[cal.U[1]].list_truncated and checks[cal.U[1]].permission_count == exchange_calendar.TOP
    assert checks[cal.U[2]].list_truncated  # the page cap stopped an endless list
    assert len([u for u in fake.followed if cal.U[2] in u]) == 3
    assert row.detail["calendars_truncated"] == 2


async def test_grants_of_people_who_left_the_population_are_retired():
    await cal._seed_users()
    fake = cal.FakeGraph()
    await cal._run(fake)
    async with SessionLocal() as s:
        (await s.get(User, cal.U[1])).account_enabled = False  # disabled
        (await s.get(User, cal.U[2])).assigned_sku_ids = []  # unlicensed
        (await s.get(User, cal.U[3])).deleted_at = datetime.now(timezone.utc)  # deleted
        await s.commit()
    row = await cal._run(fake)
    assert row.detail["retired_grants"] >= 2
    async with SessionLocal() as s:
        perms = (await s.scalars(select(CalendarPermission))).all()
        checks = {c.user_id: c for c in (await s.scalars(select(CalendarSharingCheck))).all()}
    live = {p.user_id for p in perms if p.deleted_at is None}
    assert live == {cal.U[0]}
    assert all(p.deleted_at is not None for p in perms if p.user_id in (cal.U[1], cal.U[2]))
    assert checks[cal.U[1]].deleted_at is not None and checks[cal.U[1]].collected_at is None
    assert checks[cal.U[0]].deleted_at is None
    # They come back: the check is due at once and the grants are revived.
    async with SessionLocal() as s:
        (await s.get(User, cal.U[1])).account_enabled = True
        await s.commit()
    await cal._run(fake)
    async with SessionLocal() as s:
        p = await s.get(CalendarPermission, (cal.U[1], "i1"))
    assert p.deleted_at is None


# --- 6: Power BI skip message ---------------------------------------------------------
def test_power_bi_skip_message_points_at_the_tenant_setting():
    spec = type("S", (), {"source": "powerbi"})()
    skip = prereq.source_skip(spec, None)
    assert skip.reason.startswith("Power BI isn't set up")
    assert "optional" not in skip.reason
    assert "Settings" not in skip.reason
    assert "Service principals can access read-only admin APIs" in skip.reason
    assert skip.setup_anchor == prereq.ANCHOR_POWER_BI
