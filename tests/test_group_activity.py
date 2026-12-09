"""Group activity state (issue #39): the pure classifier, the derive step, the concern,
the editable thresholds, the API and the demo data."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import concerns as C
from shared.concern_models import Concern
from shared.db import SessionLocal
from shared.group_activity import ACTIVE, DORMANT, INACTIVE, STALE, STATES, UNKNOWN, classify
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.history_models import RunMetric
from shared.models import AppConfig, AppUser, CollectionRun
from shared.planner_models import PlannerPlan
from shared.security import hash_password
from shared.team_models import Channel, Team
from shared.threshold_settings import DEFAULTS, effective, validate
from worker import derive

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


def state(signals, collected=True, **kw):
    return classify(signals, now=NOW, report_collected=collected, **kw)


# ---------------------------------------------------------------------------
# Pure classifier
# ---------------------------------------------------------------------------
def test_state_follows_the_newest_signal_and_the_thresholds():
    assert state({"created": ago(10)})["state"] == ACTIVE
    assert state({"created": ago(89)})["state"] == ACTIVE
    assert state({"created": ago(90)})["state"] == DORMANT
    assert state({"created": ago(179)})["state"] == DORMANT
    assert state({"created": ago(180)})["state"] == INACTIVE
    assert state({"created": ago(364)})["state"] == INACTIVE
    assert state({"created": ago(365)})["state"] == STALE
    assert state({"created": ago(2000)})["state"] == STALE


def test_newest_source_wins_and_is_named():
    r = state({"created": ago(900), "planner": ago(200), "report": date(2026, 11, 20), "teams": ago(500)})
    assert (r["state"], r["last_activity_source"], r["age_days"]) == (ACTIVE, "report", 20)
    r = state({"created": ago(900), "planner": ago(200), "teams": ago(500)})
    assert (r["state"], r["last_activity_source"]) == (INACTIVE, "planner")
    assert "planner task created" in r["reason"] and "200 days ago" in r["reason"]


def test_without_the_report_only_a_recent_date_is_conclusive():
    assert state({"created": ago(10)}, collected=False)["state"] == ACTIVE
    r = state({"created": ago(400)}, collected=False)
    assert r["state"] == UNKNOWN and "report" in r["reason"] and r["last_activity_source"] == "created"


def test_no_dates_at_all_is_unknown_and_a_future_date_is_not_negative():
    assert state({})["state"] == UNKNOWN
    r = state({"report": NOW + timedelta(days=1)})
    assert r["state"] == ACTIVE and r["age_days"] == 0


def test_custom_thresholds_and_ordering_rules():
    assert state({"created": ago(40)}, active_days=30, dormant_days=60, inactive_days=90)["state"] == DORMANT
    assert state({"created": ago(100)}, active_days=30, dormant_days=60, inactive_days=90)["state"] == STALE
    assert (DEFAULTS.group_active_days, DEFAULTS.group_dormant_days, DEFAULTS.group_inactive_days) == (90, 180, 365)
    assert validate(None, {"group_active_days": 60})["group_active_days"] == 60
    with pytest.raises(ValueError):
        validate(None, {"group_active_days": 200})  # not below dormant (180)
    with pytest.raises(ValueError):
        validate(None, {"group_inactive_days": 150})  # not above dormant
    # A hand-edited, mis-ordered set falls back to the defaults.
    t = effective({"group_active_days": 400})
    assert (t.group_active_days, t.group_dormant_days) == (90, 180)


def test_stale_group_concern():
    check = C.CHECKS_BY_ID["group_stale"]
    rows = [
        {"group_id": "g1", "display_name": "Old", "activity_state": "stale", "last_activity_at": ago(500),
         "last_activity_source": "created", "activity_reason": "x"},
        {"group_id": "g2", "display_name": "Fine", "activity_state": "inactive", "last_activity_at": ago(200)},
        {"group_id": "g3", "display_name": "New", "activity_state": "unknown"},
    ]
    found = C.run_check(check, rows, DEFAULTS, NOW)
    assert [f.object_id for f in found] == ["g1"]
    assert found[0].evidence["days_since_activity"] == 500 and found[0].link == "/groups/g1"
    assert check.collectors == ("entra.groups", "groups.mailbox_activity")
    assert "365" in check.rule(DEFAULTS) and check.thresholds == ("group_inactive_days",)


# ---------------------------------------------------------------------------
# Database: derive step, concern and API
# ---------------------------------------------------------------------------
G = [f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in range(1, 8)]
ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}
VIEWER = {"Authorization": f"Bearer {create_access_token('v@contoso.com', 'viewer', oid='v1', upn='v@contoso.com')}"}


@pytest_asyncio.fixture
async def client():
    from api.main import app
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _seen(**kw):
    return {"first_seen_run_id": 1, "last_seen_run_id": 1, **kw}


async def _seed() -> int:
    today = date.today()
    async with SessionLocal() as s:
        s.add(AppConfig(id=1))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        run = CollectionRun(job_name="collection", trigger="manual", status="succeeded",
                            started_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                            finished_at=datetime.now(timezone.utc))
        s.add(run)
        await s.flush()
        now = datetime.now(timezone.utc)
        s.add_all([
            # busy: report activity yesterday
            Group(id=G[0], display_name="Busy", group_type="m365", is_team=True, created_date_time=now - timedelta(days=900), **_seen()),
            # quiet: only an old Planner task
            Group(id=G[1], display_name="Quiet", group_type="m365", created_date_time=now - timedelta(days=900), **_seen()),
            # stale: nothing since creation
            Group(id=G[2], display_name="Stale", group_type="m365", is_viva_engage=True, created_date_time=now - timedelta(days=800), **_seen()),
            # inactive via an old channel
            Group(id=G[3], display_name="Inactive", group_type="m365", is_team=True, created_date_time=now - timedelta(days=900), **_seen()),
            # security groups are not classified; a deleted group is skipped
            Group(id=G[4], display_name="Security", group_type="security", created_date_time=now - timedelta(days=900), **_seen()),
            Group(id=G[5], display_name="Gone", group_type="m365", created_date_time=now - timedelta(days=900), deleted_at=now, **_seen()),
            GroupReportActivity(group_id=G[0], last_activity_date=today - timedelta(days=1), mailbox_active=True,
                                mailbox_received_count=12, sharepoint_active=True, sharepoint_active_file_count=3,
                                engage_active=False, engage_posted_count=0, period_days=180, **_seen()),
            GroupReportActivity(group_id=G[1], last_activity_date=None, mailbox_active=False, period_days=180, **_seen()),
            PlannerPlan(id="p1", group_id=G[1], title="Plan", last_task_created=now - timedelta(days=120), **_seen()),
            Team(id=G[3], display_name="Inactive", created_date_time=now - timedelta(days=900), **_seen()),
            Channel(team_id=G[3], id="c1", display_name="General", membership_type="standard",
                    created_date_time=now - timedelta(days=250), **_seen()),
            Channel(team_id=G[3], id="c2", display_name="Incoming", membership_type="shared", is_incoming=True,
                    created_date_time=now - timedelta(days=2), **_seen()),
        ])
        await s.commit()
        return run.id


async def test_derive_step_classifies_current_m365_groups_and_the_concern_follows(client):
    run_id = await _seed()
    assert "groups.activity" in {st.name for st in derive.steps()}
    await derive.run_derive(SessionLocal, run_id)
    async with SessionLocal() as s:
        rows = {r.group_id: r for r in (await s.scalars(select(GroupActivity))).all()}
        assert set(rows) == {G[0], G[1], G[2], G[3]}
        assert rows[G[0]].activity_state == ACTIVE and rows[G[0]].last_activity_source == "report"
        assert rows[G[1]].activity_state == DORMANT and rows[G[1]].last_activity_source == "planner"
        assert rows[G[2]].activity_state == STALE and rows[G[2]].last_activity_source == "created"
        # The incoming (other tenant's) channel isn't this group's activity.
        assert rows[G[3]].activity_state == INACTIVE and rows[G[3]].last_activity_source == "teams"
        metrics = {m.dimension: m.value for m in (await s.scalars(
            select(RunMetric).where(RunMetric.run_id == run_id, RunMetric.metric == "groups.activity"))).all()}
        assert metrics[ACTIVE] == 1 and metrics[STALE] == 1 and metrics[UNKNOWN] == 0
        concern = (await s.scalars(select(Concern).where(Concern.check_id == "group_stale"))).all()
        assert [c.object_id for c in concern] == [G[2]]
    # Derive twice gives the same rows (wholesale rebuild).
    await derive.run_derive(SessionLocal, run_id)
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(GroupActivity)) == 4


async def test_api_list_filters_sorts_pages_and_roles(client):
    run_id = await _seed()
    await derive.run_derive(SessionLocal, run_id)
    assert (await client.get("/inventory/group-activity")).status_code in (401, 403)
    r = await client.get("/inventory/group-activity", headers=ADMIN)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["display_name"] for i in d["items"]] == ["Busy", "Inactive", "Quiet", "Stale"]  # A-Z
    assert d["total"] == 4 and d["summary"]["total"] == 4
    assert {x["state"]: x["count"] for x in d["summary"]["states"]} == {
        "active": 1, "dormant": 1, "inactive": 1, "stale": 1, "unknown": 0}
    wl = {w["id"]: w["count"] for w in d["summary"]["workloads"]}
    assert wl["mailbox"] == 1 and wl["files"] == 1 and wl["engage"] == 0
    assert d["thresholds"] == {"active_days": 90, "dormant_days": 180, "inactive_days": 365}
    assert {s["id"]: s["collected"] for s in d["sources"]} == {"report": True, "planner": True, "teams": True}
    busy = d["items"][0]
    assert busy["kind"] == "team" and busy["mailbox_received_count"] == 12 and busy["activity_state"] == "active"
    # filters
    assert [i["display_name"] for i in (await client.get("/inventory/group-activity?state=stale", headers=ADMIN)).json()["items"]] == ["Stale"]
    assert [i["display_name"] for i in (await client.get("/inventory/group-activity?kind=engage", headers=ADMIN)).json()["items"]] == ["Stale"]
    assert (await client.get("/inventory/group-activity?kind=team", headers=ADMIN)).json()["total"] == 2
    assert (await client.get("/inventory/group-activity?q=qui", headers=ADMIN)).json()["total"] == 1
    # sort by state worst first, and paging
    r = await client.get("/inventory/group-activity?sort=state&order=desc&page_size=2&page=1", headers=ADMIN)
    assert [i["display_name"] for i in r.json()["items"]] == ["Stale", "Inactive"] and r.json()["total"] == 4
    assert (await client.get("/inventory/group-activity?sort=bogus", headers=ADMIN)).status_code == 422
    # ?concern= is admin only and filters
    r = await client.get("/inventory/group-activity?concern=group_stale", headers=ADMIN)
    assert [i["display_name"] for i in r.json()["items"]] == ["Stale"]


async def test_groups_list_and_group_page_carry_the_state(client):
    await derive.run_derive(SessionLocal, await _seed())
    r = await client.get("/inventory/groups", headers=ADMIN)
    by = {i["display_name"]: i for i in r.json()["items"]}
    assert by["Busy"]["activity_state"] == "active" and by["Busy"]["last_activity_source"] == "report"
    assert by["Stale"]["activity_state"] == "stale" and by["Stale"]["activity_reason"]
    assert by["Security"]["activity_state"] is None
    r = await client.get("/inventory/groups?activity_state=dormant", headers=ADMIN)
    assert [i["display_name"] for i in r.json()["items"]] == ["Quiet"]
    one = (await client.get(f"/inventory/groups/{G[3]}", headers=ADMIN)).json()
    assert one["group"]["activity_state"] == "inactive"
    sig = one["activity_state"]
    assert sig["teams_activity_at"] and sig["created_at"] and sig["report_activity_at"] is None
    sec = (await client.get(f"/inventory/groups/{G[4]}", headers=ADMIN)).json()
    assert sec["group"]["activity_state"] is None and sec["activity_state"] is None


async def test_demo_data_shows_every_state_and_agrees_with_the_concern(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
        await s.commit()
    async with SessionLocal() as s:
        counts = dict((await s.execute(
            select(GroupActivity.activity_state, func.count()).group_by(GroupActivity.activity_state))).all())
        assert {ACTIVE, DORMANT, INACTIVE, STALE} <= set(counts), counts
        stale = counts[STALE]
        in_concerns = await s.scalar(select(func.count()).select_from(Concern).where(Concern.check_id == "group_stale"))
        assert in_concerns == stale
    assert set(counts) <= set(STATES)
