"""Overview (issue #21): pure helpers, the derive step's metrics and ``GET /metrics/overview``."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import overview as ov
from shared.db import SessionLocal
from shared.history import Metric
from shared.models import AppConfig, CollectionRun, ObjectChange, RunMetric, User

ORG_GROUP = "org-group"
ADMIN_GROUP = "admin-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
URL = "/metrics/overview"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_user_kind_counts_null_as_member() -> None:
    assert ov.user_kind("Guest") == "guest"
    assert ov.user_kind("guest ") == "guest"
    assert ov.user_kind("Member") == "member"
    assert ov.user_kind(None) == "member"


def test_assignable_licence_totals_skip_ignored_company_and_inactive() -> None:
    def sku(sku_id, assigned, enabled, applies_to="User", status="Enabled"):
        return SimpleNamespace(sku_id=sku_id, consumed_units=assigned, enabled_units=enabled,
                               applies_to=applies_to, capability_status=status,
                               suspended_units=0, warning_units=0, locked_out_units=0)

    skus = [sku("a", 8, 10), sku("b", 3, 5), sku("c", 1, 1, applies_to="Company"),
            sku("d", 0, 0, status="Suspended"), sku("e", 50, 100)]
    assert ov.assignable_licence_totals(skus, {"e"}) == (11, 15)


def test_build_series_orders_runs_sums_dimensions_and_falls_back() -> None:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        # Run 1: before the overview step existed: only the generic counts.
        (1, "objects.current", "group", 40, t),
        (1, "objects.current", "user", 99, t),
        # Run 3 started before run 2 (ids are not the order).
        (3, ov.USERS, "member", 100, t + timedelta(days=7)),
        (3, ov.USERS, "guest", 5, t + timedelta(days=7)),
        (3, ov.GROUPS, "m365", 30, t + timedelta(days=7)),
        (3, ov.GROUPS, "security", 12, t + timedelta(days=7)),
        (2, ov.USERS, "member", 110, t + timedelta(days=14)),
        (2, ov.GROUPS, "m365", 31, t + timedelta(days=14)),
    ]
    s = ov.build_series(rows)
    assert [p["value"] for p in s["members"]] == [100, 110]
    assert [p["run_id"] for p in s["members"]] == [3, 2]
    # No guests metric in run 2: a gap, not a zero.
    assert [p["value"] for p in s["guests"]] == [5]
    assert [p["value"] for p in s["groups"]] == [40, 42, 31]
    assert s["devices"] == []
    assert s["members"][0]["at"].startswith("2026-01-08")


def test_build_series_keeps_the_latest_runs() -> None:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [(i, ov.DEVICES, "", i * 10, t + timedelta(days=i)) for i in range(1, 21)]
    s = ov.build_series(rows, limit=5)
    assert [p["value"] for p in s["devices"]] == [160, 170, 180, 190, 200]


def test_summarise_changes_uses_each_types_latest_run() -> None:
    at = {4: datetime(2026, 2, 1, tzinfo=timezone.utc), 5: datetime(2026, 2, 8, tzinfo=timezone.utc)}
    counts = [
        ("user", 4, "added", None, 9),  # older run: ignored
        ("user", 5, "added", None, 3),
        ("user", 5, "changed", None, 4),
        ("user", 5, "changed", "department", 2),
        ("user", 5, "changed", "assigned_sku_ids", 3),
        ("device", 4, "removed", None, 1),
        ("mystery_thing", 5, "added", None, 1),
        ("group", 5, "changed", None, 0),
    ]
    out = ov.summarise_changes(counts, at)
    assert [e["object_type"] for e in out] == ["user", "device", "mystery_thing"]
    user = out[0]
    assert (user["added"], user["removed"], user["changed"], user["total"]) == (3, 0, 4, 7)
    assert user["run_id"] == 5 and user["at"].startswith("2026-02-08")
    assert [f["label"] for f in user["fields"]] == ["Licences", "Department"]
    assert out[1]["run_id"] == 4 and out[1]["removed"] == 1
    assert out[2]["label"] == "Mystery thing"


def test_freshness_state() -> None:
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    f = ov.freshness_state
    assert f(collected_at=None, last_run_status=None, schedule="weekly", now=now) == "never"
    assert f(collected_at=now - timedelta(days=3), last_run_status="succeeded",
             schedule="weekly", now=now) == "current"
    assert f(collected_at=now - timedelta(days=12), last_run_status="succeeded",
             schedule="weekly", now=now) == "stale"
    assert f(collected_at=now - timedelta(days=12), last_run_status=None,
             schedule="monthly", now=now) == "current"
    assert f(collected_at=now - timedelta(days=3), last_run_status="succeeded",
             schedule="daily", now=now) == "stale"
    assert f(collected_at=now, last_run_status="failed", schedule="weekly", now=now) == "failed"
    assert f(collected_at=now, last_run_status="skipped", schedule="weekly", now=now) == "skipped"
    assert f(collected_at=now, last_run_status=None, schedule="off", now=now) == "off"
    assert f(collected_at=now, last_run_status=None, schedule="weekly", enabled=False,
             now=now) == "off"
    # Naive datetimes (SQLite) are UTC.
    assert f(collected_at=(now - timedelta(days=1)).replace(tzinfo=None),
             last_run_status=None, schedule="weekly", now=now) == "current"


def test_metric_value_and_dimensions() -> None:
    m = [Metric(ov.USERS, 3, "member"), Metric(ov.USERS, 2, "guest"), Metric(ov.DEVICES, 7)]
    assert ov.metric_value(m, ov.USERS) == 5
    assert ov.metric_value(m, ov.USERS, "guest") == 2
    assert ov.dimensions(m, ov.USERS) == {"member": 3, "guest": 2}


# ---------------------------------------------------------------------------
# Database: counts, derive step, demo history
# ---------------------------------------------------------------------------
async def _seed(session) -> None:
    session.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
    await session.commit()
    await seed_demo(session, now=NOW)
    await session.commit()


async def test_counts_match_the_seeded_tables(session) -> None:
    await _seed(session)
    metrics = await ov.overview_counts(session)
    guests = await session.scalar(
        select(func.count()).select_from(User).where(func.lower(User.user_type) == "guest"))
    total = await session.scalar(select(func.count()).select_from(User))
    assert ov.metric_value(metrics, ov.USERS, "guest") == guests > 0
    assert ov.metric_value(metrics, ov.USERS) == total
    assert ov.metric_value(metrics, ov.GROUPS) > 0
    assert ov.metric_value(metrics, ov.DEVICES) > 0
    assert ov.metric_value(metrics, ov.BOOKINGS) > 0
    assert 0 < ov.metric_value(metrics, ov.LICENCES_ASSIGNED) <= ov.metric_value(
        metrics, ov.LICENCES_ENABLED)


async def test_counts_on_an_empty_tenant(session) -> None:
    metrics = await ov.overview_counts(session)
    assert all(m.value == 0 for m in metrics)
    assert ov.dimensions(metrics, ov.GROUPS) == {}


async def test_derive_step_writes_overview_metrics(session) -> None:
    from shared.db import SessionLocal as factory
    from worker.derive import run_derive, steps

    assert "metrics.overview" in [s.name for s in steps()]
    await _seed(session)
    run = CollectionRun(job_name="manual", status="succeeded", started_at=NOW)
    session.add(run)
    await session.commit()
    await run_derive(factory, run.id)
    rows = (await session.execute(
        select(RunMetric.metric, RunMetric.dimension, RunMetric.value)
        .where(RunMetric.run_id == run.id, RunMetric.metric.like("overview.%"))
    )).all()
    live = await ov.overview_counts(session)
    assert {(m, d): v for m, d, v in rows} == {(m.metric, m.dimension): m.value for m in live}


async def test_demo_trend_ends_at_the_live_figures(session) -> None:
    await _seed(session)
    series = await ov.series(session)
    live = await ov.overview_counts(session)
    assert len(series["members"]) >= 4
    assert series["members"][-1]["value"] == ov.metric_value(live, ov.USERS, "member")
    assert series["devices"][-1]["value"] == ov.metric_value(live, ov.DEVICES)
    values = [p["value"] for p in series["members"]]
    assert values == sorted(values)  # a growing demo organisation


async def test_demo_change_log_points_at_demo_objects(session) -> None:
    await _seed(session)
    changes = (await session.scalars(select(ObjectChange))).all()
    assert changes
    user_ids = set((await session.scalars(select(User.id))).all())
    assert all(c.object_id in user_ids for c in changes if c.object_type == "user")
    rows, runs = await ov.change_counts(session)
    summary = ov.summarise_changes(rows, runs)
    kinds = {e["object_type"] for e in summary}
    assert {"user", "group", "device"} <= kinds
    user = next(e for e in summary if e["object_type"] == "user")
    assert user["added"] == 5 and user["changed"] >= 1


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id in ("adoption-oid", "admin-oid")) or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _config(seed: bool = False) -> None:
    async with SessionLocal() as s:
        if seed:
            await _seed(s)
        else:
            s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
            await s.commit()


async def test_requires_sign_in_and_adoption(client) -> None:
    await _config()
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=_as("person-oid"))).status_code == 403


async def test_empty_before_the_first_run(client) -> None:
    await _config()
    body = (await client.get(URL, headers=_as("adoption-oid"))).json()
    assert body["kpis"]["members"] == {"value": 0, "trend": [], "enabled": 0, "disabled": 0, "unknown": 0}
    assert body["kpis"]["licences"]["utilisation"] is None
    assert body["changes"] == []
    states = {f["collector_id"]: f["state"] for f in body["freshness"]}
    assert states["entra.users"] == "never"
    assert {"entra.users", "entra.groups", "entra.devices", "licences.skus",
            "bookings.businesses", "tenant.organisation"} <= set(states)


async def test_overview_with_demo_data(client) -> None:
    await _config(seed=True)
    body = (await client.get(URL, headers=_as("adoption-oid"))).json()
    k = body["kpis"]
    assert k["members"]["value"] > 0 and k["guests"]["value"] > 0
    assert k["members"]["trend"][-1]["value"] == k["members"]["value"]
    assert sum(t["count"] for t in k["groups"]["by_type"]) == k["groups"]["value"]
    assert [t["group_type"] for t in k["groups"]["by_type"]][:4] == [
        "m365", "security", "mail_security", "distribution"]
    assert k["licences"]["available"] == k["licences"]["enabled"] - k["licences"]["assigned"]
    # Account state split: adds up to the figure, and enabled is at least the licensed, enabled count.
    for kind in ("members", "guests"):
        assert k[kind]["enabled"] + k[kind]["disabled"] + k[kind]["unknown"] == k[kind]["value"]
    assert k["members"]["enabled"] >= k["licensed_enabled_members"]["value"]
    user = next(c for c in body["changes"] if c["object_type"] == "user")
    assert user["examples"] and all(e["link"] == f"/users/{e['object_id']}"
                                    for e in user["examples"])
    assert all(e["name"] for e in user["examples"])
    group = next(c for c in body["changes"] if c["object_type"] == "group")
    assert group["examples"][0]["link"].startswith("/groups/")


async def test_extras_not_collected_are_null_and_concerns_admin_only(client) -> None:
    await _config()
    adoption = (await client.get(URL, headers=_as("adoption-oid"))).json()
    admin = (await client.get(URL, headers=_as("admin-oid"))).json()
    x = adoption["extras"]
    assert x["sharepoint"] == {"sites": None, "storage_bytes": None}
    assert x["apps"] == {"registrations": None, "service_principals": None}
    assert x["power_platform"] == {"environments": None, "apps": None, "flows": None}
    assert x["power_bi"] == {"workspaces": None, "items": None}
    # Concerns are an admin view: adoption users get nothing, admins get "not collected".
    assert x["concerns"] is None
    assert admin["extras"]["concerns"]["collected"] is False
    assert admin["extras"]["concerns"]["high"] is None
    assert adoption["inventory"]["plans"] is None
    assert adoption["inventory"]["reports"] is None
    assert not any(adoption["inventory"]["history"].values())
    for key in ("intune", "loop", "whiteboard"):
        assert key not in adoption["inventory"]
        assert key not in adoption["inventory"]["history"]
    assert admin["inventory"]["intune"] is None


async def test_failure_reason_is_for_admins_only(client) -> None:
    await _config(seed=True)
    # The demo tenant.organisation history includes a skip with a reason; make
    # it the latest run so it shows.
    from shared.models import CollectorRun

    async with SessionLocal() as s:
        run = CollectionRun(job_name="manual", status="skipped", started_at=NOW)
        s.add(run)
        await s.flush()
        s.add(CollectorRun(collection_run_id=run.id, collector_id="entra.devices",
                           status="skipped", started_at=NOW,
                           skip_reason="Device.Read.All hasn't been granted.",
                           detail={"setup_link": "/setup-guide#devices"}))
        await s.commit()
    adoption = (await client.get(URL, headers=_as("adoption-oid"))).json()
    admin = (await client.get(URL, headers=_as("admin-oid"))).json()
    a = next(f for f in adoption["freshness"] if f["collector_id"] == "entra.devices")
    b = next(f for f in admin["freshness"] if f["collector_id"] == "entra.devices")
    assert a["state"] == b["state"] == "skipped"
    assert a["reason"] is None and a["setup_link"] is None
    assert b["reason"] == "Device.Read.All hasn't been granted."
    assert b["setup_link"] == "/setup-guide#devices"
    # Demo data is a few days old: current, not stale.
    users = next(f for f in admin["freshness"] if f["collector_id"] == "entra.users")
    assert users["collected_at"] is not None
