"""Collector efficiency changes for Teams, groups and Exchange (rows A3, A4, A5, B4).

* ``teams.user_apps``: nested ``$select`` and a Teams-plan population.
* ``teams.channels``: ``filesFolder`` read only when new, missing, errored or 90 days old; inactive teams monthly.
* ``exchange.calendar_permissions``: an Exchange-plan population and a refresh-days setting.
* ``groups.details``: 28-day rolling settings refresh plus changed groups.
* ``groups.planner``: groups without plans re-checked monthly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_activity_state_models import GroupActivity
from shared.group_details_models import GroupDetail
from shared.group_models import Group
from shared.licence_models import LicenceSku
from shared.models import AppConfig
from shared.team_models import Channel, Team
from shared.teams_app_models import TeamsApp
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.threshold_settings import effective, validate
from shared.user_models import User, UserLicence
from shared.workload_licences import EXCHANGE, TEAMS, person_licensed, plan_map
from worker.collectors import groups_details, teams_teams
from worker.collectors import teams_user_apps as tua
from tests import test_calendar_sharing as cal
from tests import test_group_details_collector as gd
from tests import test_planner_collector as pl
from tests import test_teams_collectors as tc
from tests import test_teams_user_apps_collector as ua

TEAMS_SKU = {"sku_id": "SKU-T", "service_plans": [
    {"service_plan_id": "P-TEAMS", "service_plan_name": "TEAMS1", "provisioning_status": "Success"},
    {"service_plan_id": "P-EXO", "service_plan_name": "EXCHANGE_S_ENTERPRISE", "provisioning_status": "Success"}]}
FOUNDATION_SKU = {"sku_id": "sku-f", "service_plans": [
    {"service_plan_id": "p-found", "service_plan_name": "EXCHANGE_S_FOUNDATION", "provisioning_status": "Success"}]}


def _sku_row(sku_id: str, plans: list[dict]) -> LicenceSku:
    return LicenceSku(sku_id=sku_id, display_name=sku_id, applies_to="User", capability_status="Enabled",
                      service_plans=plans)


# --- The licence helper ---------------------------------------------------------------------
def test_plan_map_and_person_licensed():
    plans = plan_map(TEAMS, [TEAMS_SKU, FOUNDATION_SKU])
    assert plans == {"sku-t": {"p-teams"}}  # the foundation SKU has no Teams plan: not listed
    assert person_licensed(plans, ["SKU-T"])
    assert not person_licensed(plans, ["sku-f"])
    # The plan switched off for this person on this SKU: not licensed for Teams.
    assert not person_licensed(plans, ["sku-t"], {"sku-t": ["P-TEAMS"]})
    assert person_licensed(plans, ["sku-t"], {"sku-t": ["something-else"]})
    # Exchange: foundation does not count, enterprise does.
    ex = plan_map(EXCHANGE, [TEAMS_SKU, FOUNDATION_SKU])
    assert ex == {"sku-t": {"p-exo"}}


def test_unknown_licence_data_never_excludes_anyone():
    assert plan_map(TEAMS, []) is None and person_licensed(None, [])  # nothing collected: fail open
    unknown = plan_map(TEAMS, [{"sku_id": "sku-x", "service_plans": None}])
    assert person_licensed(unknown, ["sku-x"])  # a SKU with no plan list is unknown, so licensed
    off = plan_map(TEAMS, [{"sku_id": "sku-d", "service_plans": [
        {"service_plan_id": "p", "service_plan_name": "TEAMS1", "provisioning_status": "Disabled"}]}])
    assert off == {} and not person_licensed(off, ["sku-d"])


# --- A3 teams.user_apps ------------------------------------------------------------------------
async def _licence_catalogue(disable_for: str | None = None) -> None:
    async with SessionLocal() as s:
        s.add(_sku_row("sku-1", [{"service_plan_id": "p-teams", "service_plan_name": "TEAMS1",
                                  "provisioning_status": "Success"}]))
        if disable_for:
            lic = await s.get(UserLicence, (disable_for, "sku-1"))
            lic.disabled_plans = ["p-teams"]
        await s.commit()


async def test_user_apps_url_selects_only_what_the_transform_reads():
    assert "$expand=teamsAppDefinition($select=id,teamsAppId,displayName,version,publishingState)" in tua.INSTALL_URL
    await ua._seed()
    fake = ua.FakeGraph()
    assert (await ua._run(fake)).status == "succeeded"
    assert fake.batch_urls and all("teamsAppDefinition($select=" in u for u in fake.batch_urls)


async def test_user_apps_reads_only_people_with_an_enabled_teams_plan():
    await ua._seed()
    await _licence_catalogue(disable_for=ua.U[1])  # U[1] has the Teams plan switched off
    fake = ua.FakeGraph()
    row = await ua._run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    asked = {u.split("/")[2] for u in fake.batch_urls}
    assert asked == {ua.U[0], ua.U[5]}  # not U[1] (no Teams plan), not the guest, unlicensed or disabled
    assert row.detail["no_teams_plan"] == 1 and "enabled Teams service plan" in row.detail["licence_check"]
    assert {c.user_id for c in await ua._all(UserTeamsAppCount)} == {ua.U[0]}


async def test_user_apps_everyone_is_read_while_licences_are_not_collected():
    await ua._seed()
    fake = ua.FakeGraph()
    row = await ua._run(fake)
    assert {u.split("/")[2] for u in fake.batch_urls} == {ua.U[0], ua.U[1], ua.U[5]}
    assert "no_teams_plan" in row.detail and row.detail["no_teams_plan"] == 0


async def test_user_apps_person_who_loses_the_teams_plan_is_cleared_deliberately_others_kept():
    await ua._seed()
    fake = ua.FakeGraph()
    await ua._run(fake)
    assert {c.user_id for c in await ua._all(UserTeamsAppCount)} == {ua.U[0], ua.U[1]}
    await _licence_catalogue(disable_for=ua.U[1])
    await ua._run(fake)
    # U[1] cannot have Teams any more, so the run's sweep retires the count; U[0] is untouched.
    assert {c.user_id for c in await ua._all(UserTeamsAppCount)} == {ua.U[0]}
    assert {(a.user_id, a.teams_app_id) for a in await ua._all(UserTeamsApp)} == {(ua.U[0], ua.O1), (ua.U[0], ua.SIDE)}
    assert [a for a in await ua._all(TeamsApp) if a.id == ua.S1][0].user_install_count == 1


# --- A4 teams.channels ----------------------------------------------------------------------------
async def _channels_ready() -> "tc.FakeGraph":
    await tc._seed()
    fake = tc.FakeGraph()
    await tc._run(fake, "teams.teams")
    await tc._run(fake, "teams.channels")
    fake.batch_items.clear()
    return fake


def _folder_urls(fake) -> list[str]:
    return [i["url"] for i in fake.batch_items if i["url"].endswith("/filesFolder")]


async def test_files_folder_is_not_read_again_while_stored_and_recent():
    fake = await _channels_ready()
    before = {c.id: c for c in await tc._all(Channel)}
    row = await tc._run(fake, "teams.channels")
    assert row.status == "succeeded" and _folder_urls(fake) == []
    assert row.detail["files_folders_kept"] == 2 and row.detail["files_folders"] == 0
    after = {c.id: c for c in await tc._all(Channel)}
    for cid, c in after.items():  # nothing wiped or swept
        assert c.deleted_at is None
        assert (c.files_web_url, c.files_status, c.files_collected_at) == (
            before[cid].files_web_url, before[cid].files_status, before[cid].files_collected_at)
    assert sum(1 for c in after.values() if c.files_status == "ok") == 2


async def test_files_folder_is_read_when_errored_old_or_new():
    fake = await _channels_ready()
    old = datetime.now(timezone.utc) - timedelta(days=91)
    async with SessionLocal() as s:
        chans = {c.display_name: c for c in (await s.execute(select(Channel))).scalars()}
        chans["Leadership"].files_collected_at = old  # 91 days: due
        chans["Joint delivery"].files_status = "error"  # errored: due
        await s.commit()
    await tc._run(fake, "teams.channels")
    assert len(_folder_urls(fake)) == 2
    fake.batch_items.clear()
    async with SessionLocal() as s:  # 89 days is not due
        for c in (await s.execute(select(Channel))).scalars():
            if c.files_status == "ok":
                c.files_collected_at = datetime.now(timezone.utc) - timedelta(days=89)
        await s.commit()
    await tc._run(fake, "teams.channels")
    assert _folder_urls(fake) == []
    leadership = [c.id for c in await tc._all(Channel) if c.display_name == "Leadership"][0]
    async with SessionLocal() as s:  # a channel with no stored row is new: due
        await s.delete(await s.get(Channel, (tc.G1, leadership)))
        await s.commit()
    await tc._run(fake, "teams.channels")
    assert len(_folder_urls(fake)) == 1


def test_files_folder_due_rule():
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    from types import SimpleNamespace as NS
    base = {"files_status": "ok", "files_web_url": "https://x", "files_collected_at": now - timedelta(days=10)}
    assert not teams_teams.files_folder_due(NS(**base), now) and teams_teams.files_folder_due(None, now)
    assert teams_teams.files_folder_due(NS(**{**base, "files_status": "error"}), now)
    assert teams_teams.files_folder_due(NS(**{**base, "files_web_url": None}), now)
    assert teams_teams.files_folder_due(NS(**{**base, "files_collected_at": now - timedelta(days=90)}), now)


async def test_inactive_teams_are_refreshed_monthly_and_their_rows_survive():
    fake = await _channels_ready()
    async with SessionLocal() as s:
        s.add(GroupActivity(group_id=tc.G1, activity_state="inactive"))
        await s.commit()
    fake.batch_items.clear()
    teams_row = await tc._run(fake, "teams.teams")
    chan_row = await tc._run(fake, "teams.channels")
    asked = [i["url"] for i in fake.batch_items]
    assert all(tc.G1 not in u for u in asked) and any(tc.G3 in u for u in asked)  # G1 skipped, G3 read
    assert teams_row.detail["inactive_teams_kept_without_reading"] == 1
    assert chan_row.detail["inactive_teams_kept_without_reading"] == 1
    assert all(t.deleted_at is None for t in await tc._all(Team))  # kept, not swept
    assert len([c for c in await tc._all(Channel) if c.deleted_at is None]) == 4
    # 31 days after the last read the team is due again.
    old = datetime.now(timezone.utc) - timedelta(days=31)
    async with SessionLocal() as s:
        t = await s.get(Team, tc.G1)
        t.settings_collected_at = old
        t.channels_collected_at = old
        await s.commit()
    fake.batch_items.clear()
    await tc._run(fake, "teams.teams")
    await tc._run(fake, "teams.channels")
    assert any(tc.G1 in i["url"] for i in fake.batch_items)


async def test_active_teams_are_read_every_run():
    fake = await _channels_ready()
    async with SessionLocal() as s:
        s.add(GroupActivity(group_id=tc.G1, activity_state="active"))
        await s.commit()
    await tc._run(fake, "teams.teams")
    assert any(tc.G1 in i["url"] for i in fake.batch_items)


# --- A5 exchange.calendar_permissions -----------------------------------------------------------------
async def test_calendar_reads_only_people_with_an_exchange_plan():
    await cal._seed_users()
    async with SessionLocal() as s:
        s.add(_sku_row("sku-1", [{"service_plan_id": "p-exo", "service_plan_name": "EXCHANGE_S_ENTERPRISE",
                                  "provisioning_status": "Success"}]))
        s.add(_sku_row("sku-2", [{"service_plan_id": "p-t", "service_plan_name": "TEAMS1",
                                  "provisioning_status": "Success"}]))
        (await s.get(User, cal.U[2])).assigned_sku_ids = ["sku-2"]  # a Teams-only licence: no mailbox
        await s.commit()
    fake = cal.FakeGraph()
    row = await cal._run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert sorted(i["id"] for i in fake.items) == sorted([cal.U[0], cal.U[1], cal.U[3]])
    assert row.detail["exchange_plan_check"] == "enabled Exchange service plan"


async def test_calendar_grants_survive_losing_the_exchange_plan_while_the_mailbox_answers():
    await cal._seed_users()
    fake = cal.FakeGraph()
    await cal._run(fake)
    async with SessionLocal() as s:
        s.add(_sku_row("sku-1", [{"service_plan_id": "p-t", "service_plan_name": "TEAMS1",
                                  "provisioning_status": "Success"}]))
        s.add(_sku_row("sku-2", [{"service_plan_id": "p-exo", "service_plan_name": "EXCHANGE_S_STANDARD",
                                  "provisioning_status": "Success"}]))
        for uid in (cal.U[1], cal.U[2], cal.U[3]):
            (await s.get(User, uid)).assigned_sku_ids = ["sku-2"]
        await s.commit()  # U[0] keeps only a Teams plan
    row = await cal._run(fake)
    # U[0]'s mailbox answered before, so losing the Exchange plan alone doesn't retire its grants:
    # the mailbox outlives the licence, and only a read that finds no mailbox retires them.
    assert row.detail["retired_grants"] == 0
    from shared.calendar_models import CalendarPermission
    async with SessionLocal() as s:
        live = {p.user_id for p in (await s.execute(select(CalendarPermission))).scalars() if p.deleted_at is None}
    assert cal.U[0] in live and cal.U[1] in live


def test_calendar_refresh_days_is_a_setting():
    assert effective().calendar_refresh_days == 7  # today's behaviour
    assert effective({"calendar_refresh_days": 28}).calendar_refresh_days == 28
    assert validate(None, {"calendar_refresh_days": 14}) == {"calendar_refresh_days": 14}
    with pytest.raises(ValueError):
        validate(None, {"calendar_refresh_days": 0})
    with pytest.raises(ValueError):
        validate(None, {"calendar_refresh_days": 91})


async def test_calendar_refresh_setting_is_respected():
    await cal._seed_users()
    async with SessionLocal() as s:
        (await s.get(AppConfig, 1)).thresholds = {"calendar_refresh_days": 14}
        await s.commit()
    fake = cal.FakeGraph()
    await cal._run(fake)
    fake.items.clear()

    async def age(days: int) -> None:
        from shared.calendar_models import CalendarSharingCheck
        async with SessionLocal() as s:
            for c in (await s.execute(select(CalendarSharingCheck))).scalars():
                c.collected_at = datetime.now(timezone.utc) - timedelta(days=days)
            await s.commit()

    await age(10)  # older than the 7-day default but inside the 14-day setting
    row = await cal._run(fake)
    assert fake.items == [] and row.detail["refresh_days"] == 14
    await age(15)
    await cal._run(fake)
    assert len(fake.items) == 4


# --- B4 groups.details ----------------------------------------------------------------------------------
def test_rolling_slots_cover_every_suffix_exactly_once_per_cycle():
    suffixes = [f"{i:02x}" for i in range(256)]
    owner: dict[str, int] = {}
    for slot in range(groups_details.ROLLING_SLOTS):
        low, high = groups_details.slot_bounds(slot)
        for s in suffixes:
            if s >= low and (high is None or s < high):
                assert s not in owner
                owner[s] = slot
    assert set(owner) == set(suffixes)  # a partition: every group falls in exactly one slot
    sizes = [list(owner.values()).count(k) for k in range(groups_details.ROLLING_SLOTS)]
    assert max(sizes) - min(sizes) <= 1


def test_weekly_runs_read_every_group_within_28_days():
    seen: set[int] = set()
    start = datetime(2026, 12, 12).toordinal()
    for week in range(4):  # four weekly runs, each takes the seven slots since the last one
        seen |= set(groups_details.rolling_slots(start + 7 * week, 7))
    assert seen == set(range(28))
    assert groups_details.rolling_slots(start, 0) == []  # a re-run the same day takes none
    assert len(groups_details.rolling_slots(start, 400)) == 28  # a long gap takes the whole cycle


async def test_details_not_due_are_not_read_and_a_changed_group_always_is(monkeypatch):
    await gd._seed()
    fake = gd.FakeGraph()
    await gd._run(fake)
    fake.items.clear()
    monkeypatch.setattr(groups_details, "rolling_slots", lambda *a, **k: [])
    row = await gd._run(fake)
    assert row.status == "succeeded" and fake.items == []
    async with SessionLocal() as s:  # entra.groups saw group 0 change after its details were read
        read_in = (await s.get(GroupDetail, gd.G[0])).last_seen_run_id
        (await s.get(Group, gd.G[0])).last_seen_run_id = read_in + 1
        await s.commit()
    await gd._run(fake)
    assert [i["url"].split("?")[0] for i in fake.items] == [f"/groups/{gd.G[0]}"]
    fake.items.clear()
    await gd._run(fake)  # the read caught the details up with the change
    assert fake.items == []


async def test_details_rolling_slot_and_backstop(monkeypatch):
    await gd._seed()
    fake = gd.FakeGraph()
    await gd._run(fake)
    fake.items.clear()
    # The three groups' IDs end 01, 02, 03: slot 0 holds them, slot 5 does not.
    monkeypatch.setattr(groups_details, "rolling_slots", lambda *a, **k: [5])
    await gd._run(fake)
    assert fake.items == []
    monkeypatch.setattr(groups_details, "rolling_slots", lambda *a, **k: [0])
    await gd._run(fake)
    assert len([i for i in fake.items if "/sites/" not in i["url"]]) == 3
    fake.items.clear()
    monkeypatch.setattr(groups_details, "rolling_slots", lambda *a, **k: [])
    async with SessionLocal() as s:  # 29 days old: past the 28-day backstop whatever the slots say
        (await s.get(GroupDetail, gd.G[1])).collected_at = datetime.now(timezone.utc) - timedelta(days=29)
        await s.commit()
    await gd._run(fake)
    assert [i["url"].split("?")[0] for i in fake.items] == [f"/groups/{gd.G[1]}"]


# --- B4 groups.planner ------------------------------------------------------------------------------------
def _plan_asks(fake) -> list[str]:
    return sorted(i["id"] for i in fake.batch_items if i["url"].startswith("/groups/"))


async def test_planner_rechecks_groups_without_plans_monthly():
    await pl._seed()
    fake = pl.FakeGraph()
    await pl._run(fake)
    assert _plan_asks(fake) == sorted(pl.G[:4])  # first run: everything is new
    async with SessionLocal() as s:
        g = {x.id: x for x in (await s.execute(select(Group))).scalars()}
        assert g[pl.G[1]].planner_had_plans is False and g[pl.G[0]].planner_had_plans is True
        assert g[pl.G[1]].planner_checked_at is not None
    fake.batch_items.clear()
    row = await pl._run(fake)
    # The group with no plans (G[1]) is left alone; groups with plans and the 404 one are asked again.
    assert _plan_asks(fake) == sorted([pl.G[0], pl.G[2], pl.G[3]])
    assert row.detail["groups_skipped_no_plans_recently"] == 1
    assert set(await pl._plans()) == {pl.P1, pl.P2, pl.P3}  # plan rows untouched
    async with SessionLocal() as s:
        (await s.get(Group, pl.G[1])).planner_checked_at = datetime.now(timezone.utc) - timedelta(days=31)
        await s.commit()
    fake.batch_items.clear()
    await pl._run(fake)
    assert pl.G[1] in _plan_asks(fake)


async def test_planner_group_that_gains_a_plan_is_read_every_run_from_then_on():
    await pl._seed()
    fake = pl.FakeGraph()
    await pl._run(fake)
    async with SessionLocal() as s:
        (await s.get(Group, pl.G[1])).planner_checked_at = datetime.now(timezone.utc) - timedelta(days=40)
        await s.commit()
    fake.plans[pl.G[1]] = "plans_one"  # now has a plan
    await pl._run(fake)
    async with SessionLocal() as s:
        assert (await s.get(Group, pl.G[1])).planner_had_plans is True
    fake.batch_items.clear()
    await pl._run(fake)
    assert pl.G[1] in _plan_asks(fake)
