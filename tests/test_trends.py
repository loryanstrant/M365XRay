"""Trends (issue #140): the catalogue, the series rules, the derive step and ``/metrics/trends``."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import history, trends as tr
from shared.db import SessionLocal
from shared.files_models import OneDriveAccount
from shared.models import AppConfig, CollectionRun, RunMetric
from shared.site_models import SiteUsage

ORG_GROUP, ADMIN_GROUP = "org-group", "admin-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------
def test_catalogue_is_unique_sorted_and_names_real_object_types() -> None:
    keys = [t.key for t in tr.TREND_TYPES]
    assert len(keys) == len(set(keys))
    listed = tr.catalogue()
    assert [(t["group"].lower(), t["label"].lower()) for t in listed] == sorted(
        (t["group"].lower(), t["label"].lower()) for t in listed)
    real = {history.object_type(m) for m in history.tracked_models()}
    for t in tr.TREND_TYPES:
        if t.spec.metric == "objects.current":
            assert t.spec.dimension in real, t.key
        assert t.unit in (tr.COUNT, tr.BYTES)
    assert {"sites", "onedrive_accounts", "sites_storage", "onedrive_storage", "pp_apps", "pp_flows",
            "powerbi_items", "teams_apps"} <= set(keys)


def test_clamp_weeks_stays_inside_the_retention_bounds() -> None:
    assert tr.clamp_weeks(None) is None
    assert tr.clamp_weeks(1) == history.MIN_RETENTION_WEEKS
    assert tr.clamp_weeks(10_000) == history.MAX_RETENTION_WEEKS
    assert tr.clamp_weeks(104) == 104
    assert tr.clamp_weeks(104, retention_weeks=52) == 52


def test_default_retention_is_two_years() -> None:
    assert history.DEFAULT_RETENTION_WEEKS == 104
    assert history.clamp_retention(None) == 104


# ---------------------------------------------------------------------------
# Series
# ---------------------------------------------------------------------------
def test_series_keep_every_run_not_just_twelve() -> None:
    rows = [(i, "objects.current", "site", i, T0 + timedelta(days=i)) for i in range(1, 41)]
    out = tr.build_trend_series(rows, ["sites"])
    assert [s["key"] for s in out] == ["sites"]
    assert len(out[0]["points"]) == 40
    assert out[0]["points"][0]["value"] == 1 and out[0]["points"][-1]["value"] == 40


def test_a_run_without_the_metric_is_a_gap_and_an_unrecorded_type_is_empty() -> None:
    rows = [
        (1, tr.BYTES_METRIC, tr.SITES_STORAGE, 1000.0, T0),
        (2, "objects.current", "site", 5, T0 + timedelta(days=7)),
        (3, tr.BYTES_METRIC, tr.SITES_STORAGE, 3000.0, T0 + timedelta(days=14)),
    ]
    out = {s["key"]: s for s in tr.build_trend_series(rows, ["sites_storage", "onedrive_storage", "sites"])}
    assert [p["value"] for p in out["sites_storage"]["points"]] == [1000, 3000]
    assert out["onedrive_storage"]["points"] == []
    assert [p["run_id"] for p in out["sites"]["points"]] == [2]
    assert out["sites_storage"]["unit"] == "bytes" and out["sites"]["unit"] == "count"


def test_existing_overview_history_still_plots_through_the_fallback() -> None:
    rows = [(1, "objects.current", "group", 40, T0), (2, "overview.groups", "m365", 30, T0 + timedelta(days=7)),
            (2, "overview.groups", "security", 12, T0 + timedelta(days=7))]
    out = tr.build_trend_series(rows, ["groups"])[0]
    assert [p["value"] for p in out["points"]] == [40, 42]


def test_unknown_keys_are_ignored_and_order_is_a_to_z_within_groups() -> None:
    out = tr.build_trend_series([], ["sites", "nope", "members", "sites"])
    assert [s["key"] for s in out] == ["members", "sites"]
    assert all(s["points"] == [] for s in out)
    assert len(tr.build_trend_series([])) == len(tr.TREND_TYPES)


# ---------------------------------------------------------------------------
# Database: the new metrics and the derive step
# ---------------------------------------------------------------------------
async def test_trend_counts_sum_live_rows_only(session) -> None:
    session.add_all([
        OneDriveAccount(site_id="a", storage_used_bytes=1000, is_deleted=False),
        OneDriveAccount(site_id="b", storage_used_bytes=500, is_deleted=False),
        OneDriveAccount(site_id="c", storage_used_bytes=9999, is_deleted=True),
        OneDriveAccount(site_id="d", storage_used_bytes=9999, is_deleted=False, deleted_at=NOW),
        SiteUsage(site_id="s1", storage_used_bytes=2000),
        SiteUsage(site_id="s2", storage_used_bytes=3000),
        SiteUsage(site_id="s3", storage_used_bytes=7777, is_deleted=True),
    ])
    await session.commit()
    got = {(m.metric, m.dimension): m.value for m in await tr.trend_counts(session)}
    assert got == {
        (tr.COUNT_METRIC, tr.ONEDRIVE_ACCOUNTS): 2,
        (tr.BYTES_METRIC, tr.ONEDRIVE_STORAGE): 1500.0,
        (tr.BYTES_METRIC, tr.SITES_STORAGE): 5000.0,
    }


async def test_nothing_collected_writes_no_figures_not_zeros(session) -> None:
    assert await tr.trend_counts(session) == []


async def test_derive_step_writes_trend_metrics(session) -> None:
    from worker.derive import run_derive, steps

    assert "metrics.trends" in [s.name for s in steps()]
    session.add(OneDriveAccount(site_id="a", storage_used_bytes=42, is_deleted=False))
    run = CollectionRun(job_name="manual", status="succeeded", started_at=NOW)
    session.add(run)
    await session.commit()
    await run_derive(SessionLocal, run.id)
    rows = (await session.execute(
        select(RunMetric.metric, RunMetric.dimension, RunMetric.value)
        .where(RunMetric.run_id == run.id, RunMetric.metric.like("trends.%")))).all()
    assert {(m, d): v for m, d, v in rows} == {
        (tr.COUNT_METRIC, tr.ONEDRIVE_ACCOUNTS): 1, (tr.BYTES_METRIC, tr.ONEDRIVE_STORAGE): 42}


async def test_series_for_filters_by_range(session) -> None:
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    runs = [CollectionRun(job_name="manual", status="succeeded", started_at=now - timedelta(weeks=w))
            for w in (60, 20, 2)]
    session.add_all(runs)
    await session.commit()
    session.add_all([RunMetric(run_id=r.id, metric="objects.current", dimension="site", value=i + 1)
                     for i, r in enumerate(runs)])
    await session.commit()
    everything = (await tr.series_for(session, ["sites"], weeks=None, now=now))[0]["points"]
    last26 = (await tr.series_for(session, ["sites"], weeks=26, now=now))[0]["points"]
    assert [p["value"] for p in everything] == [1, 2, 3]
    assert [p["value"] for p in last26] == [2, 3]


async def test_demo_data_gives_every_collected_inventory_a_line(session) -> None:
    session.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
    await session.commit()
    await seed_demo(session, now=NOW)
    await session.commit()
    out = {s["key"]: s["points"] for s in await tr.series_for(session, [t.key for t in tr.TREND_TYPES], weeks=None)}
    for key in ("members", "sites", "pp_apps", "powerbi_items", "onedrive_accounts", "sites_storage"):
        assert len(out[key]) >= 4, key
    live = await tr.trend_counts(session)
    assert out["onedrive_accounts"][-1]["value"] == next(
        m.value for m in live if (m.metric, m.dimension) == (tr.COUNT_METRIC, tr.ONEDRIVE_ACCOUNTS))


# ---------------------------------------------------------------------------
# Routes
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
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _config(seed: bool = False) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        if seed:
            await seed_demo(s, now=NOW)
            await s.commit()


async def test_routes_need_sign_in_and_adoption(client) -> None:
    await _config()
    for url in ("/metrics/trends", "/metrics/trends/types"):
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=_as("person-oid"))).status_code == 403


async def test_types_lists_the_catalogue_and_the_default_retention(client) -> None:
    await _config()
    body = (await client.get("/metrics/trends/types", headers=_as("adoption-oid"))).json()
    assert [t["key"] for t in body["types"]] == [t["key"] for t in tr.catalogue()]
    assert body["ranges"] == [13, 26, 52, 104]
    assert body["retention_weeks"] == 104 and body["runs_with_history"] == 0


async def test_empty_tenant_returns_empty_series_not_an_error(client) -> None:
    await _config()
    body = (await client.get("/metrics/trends?type=sites&type=pp_apps", headers=_as("adoption-oid"))).json()
    assert [s["key"] for s in body["series"]] == ["pp_apps", "sites"]
    assert all(s["points"] == [] for s in body["series"])


async def test_series_with_demo_data_and_range(client) -> None:
    await _config(seed=True)
    h = _as("adoption-oid")
    full = (await client.get("/metrics/trends?type=sites&type=sites_storage", headers=h)).json()
    assert {s["key"] for s in full["series"]} == {"sites", "sites_storage"}
    sites = next(s for s in full["series"] if s["key"] == "sites")
    assert len(sites["points"]) >= 4
    assert all(p["at"] for p in sites["points"])
    short = (await client.get("/metrics/trends?type=sites&weeks=13", headers=h)).json()
    assert short["weeks"] == 13 and len(short["series"][0]["points"]) <= len(sites["points"])
    everything = (await client.get("/metrics/trends", headers=h)).json()
    assert len(everything["series"]) == len(tr.TREND_TYPES)


@pytest.mark.parametrize("query", ["type=nope", "weeks=1", "weeks=999"])
async def test_bad_requests_are_refused(client, query) -> None:
    await _config()
    assert (await client.get(f"/metrics/trends?{query}", headers=_as("adoption-oid"))).status_code == 422
