"""Licences routes: role checks, totals, health, trend and the ignore list."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from scripts.demo.generators.licences import sku_guid
from shared.db import SessionLocal
from shared.models import (
    AppConfig,
    AppUser,
    CollectionRun,
    LicenceSku,
    LicenceSkuIgnore,
    RunMetric,
)
from shared.security import hash_password

ORG_GROUP = "org-group"
ADMIN_GROUP = "admin-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
SKU_A = "aaaaaaaa-0000-4000-8000-000000000001"
SKU_B = "aaaaaaaa-0000-4000-8000-000000000002"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id == "adoption-oid") or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid"
        )

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")
ADMIN = _as("admin-oid")
PERSON = _as("person-oid")
#: Show free and trial SKUs too (the page defaults to paid only).
ALL = {"exclude_free": "false", "exclude_trial": "false"}
SKU_T = "aaaaaaaa-0000-4000-8000-000000000003"


async def _world(*, skus: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        if skus:
            s.add_all([
                LicenceSku(sku_id=SKU_A, sku_part_number="CONTOSO_SUITE_E3",
                           display_name="Contoso Suite E3", name_source="catalogue",
                           applies_to="User", capability_status="Enabled",
                           consumed_units=95, enabled_units=100, last_seen_run_id=1),
                LicenceSku(sku_id=SKU_B, sku_part_number="CONTOSO_FREE",
                           display_name="CONTOSO_FREE", name_source="part_number",
                           applies_to="User", capability_status="Warning",
                           consumed_units=5, enabled_units=10000, warning_units=10000,
                           last_seen_run_id=1),
                LicenceSku(sku_id="aaaaaaaa-0000-4000-8000-0000000000ee",
                           sku_part_number="GONE", display_name="Gone", enabled_units=5,
                           deleted_at=NOW),
            ])
        await s.commit()


async def test_requires_sign_in(client):
    await _world()
    assert (await client.get("/inventory/licences")).status_code == 401


async def test_person_is_refused(client):
    await _world()
    assert (await client.get("/inventory/licences", headers=PERSON)).status_code == 403
    assert (await client.get(f"/inventory/licences/{SKU_A}/trend", headers=PERSON)).status_code == 403


async def test_adoption_sees_skus_health_and_totals(client):
    await _world()
    r = await client.get("/inventory/licences", headers=ADOPTION, params=ALL)
    assert r.status_code == 200, r.text
    data = r.json()
    skus = {s["sku_id"]: s for s in data["skus"]}
    assert set(skus) == {SKU_A, SKU_B}  # soft-deleted SKU left out
    assert skus[SKU_A]["health"] == "nearly_exhausted"
    assert skus[SKU_A]["utilisation"] == 0.95
    assert skus[SKU_A]["available"] == 5
    assert skus[SKU_B]["health"] == "at_risk"
    assert skus[SKU_B]["name_source"] == "part_number"
    # Most severe first: nearly exhausted before at risk.
    assert data["skus"][0]["sku_id"] == SKU_A
    assert data["totals"]["skus"] == 2
    assert data["totals"]["enabled"] == 10100
    assert data["totals"]["health"]["at_risk"] == 1
    assert data["nearly_exhausted_percent"] == 90
    assert data["at_risk_percent"] == 75
    assert data["totals"]["health"]["exhausted"] == 0
    assert data["catalogue"]["products"] == 0


async def test_free_and_trial_are_excluded_by_default_and_filterable(client):
    await _world()
    async with SessionLocal() as s:
        s.add(LicenceSku(sku_id=SKU_T, sku_part_number="CONTOSO_SUITE_E5_TRIAL",
                         display_name="Contoso Suite E5 (Trial)", name_source="catalogue",
                         applies_to="User", capability_status="Enabled",
                         consumed_units=3, enabled_units=25, last_seen_run_id=1))
        await s.commit()
    paid = (await client.get("/inventory/licences", headers=ADOPTION)).json()
    assert [s["sku_id"] for s in paid["skus"]] == [SKU_A]
    assert paid["filters"] == {"exclude_free": True, "exclude_trial": True}
    assert paid["totals"]["hidden_free"] == 1 and paid["totals"]["hidden_trial"] == 1
    assert paid["totals"]["enabled"] == 100
    assert paid["skus"][0]["kind"] == "paid"

    everything = (await client.get("/inventory/licences", headers=ADOPTION, params=ALL)).json()
    kinds = {s["sku_id"]: s["kind"] for s in everything["skus"]}
    assert kinds == {SKU_A: "paid", SKU_B: "free", SKU_T: "trial"}
    assert everything["totals"]["hidden_free"] == 0 and everything["totals"]["free_in_tenant"] == 1

    free_only_hidden = (await client.get(
        "/inventory/licences", headers=ADOPTION,
        params={"exclude_free": "true", "exclude_trial": "false"})).json()
    assert {s["sku_id"] for s in free_only_hidden["skus"]} == {SKU_A, SKU_T}
    trial_only_hidden = (await client.get(
        "/inventory/licences", headers=ADOPTION,
        params={"exclude_free": "false", "exclude_trial": "true"})).json()
    assert {s["sku_id"] for s in trial_only_hidden["skus"]} == {SKU_A, SKU_B}


async def test_trial_fields_and_the_new_classification(client):
    await _world()
    ends = datetime(2027, 1, 2, tzinfo=timezone.utc)
    async with SessionLocal() as s:
        s.add_all([
            # Microsoft says every subscription is a trial (no trial word anywhere).
            LicenceSku(sku_id="aaaaaaaa-0000-4000-8000-0000000000a1", sku_part_number="CONTOSO_STORE",
                       display_name="Contoso Store", applies_to="User", capability_status="Enabled",
                       consumed_units=1, enabled_units=25, last_seen_run_id=1,
                       has_trial_subscription=True, all_subscriptions_trial=True, trial_units=25,
                       trial_ends_at=ends, subscription_count=1),
            # Some trial licences on a paid SKU: stays paid, with the trial units and end date.
            LicenceSku(sku_id="aaaaaaaa-0000-4000-8000-0000000000a2", sku_part_number="CONTOSO_PLAN",
                       display_name="Contoso Plan", applies_to="User", capability_status="Enabled",
                       consumed_units=10, enabled_units=40, last_seen_run_id=1,
                       has_trial_subscription=True, all_subscriptions_trial=False, trial_units=5,
                       trial_ends_at=ends, subscription_count=2),
            # Seed allocation with no free word: free.
            LicenceSku(sku_id="aaaaaaaa-0000-4000-8000-0000000000a3", sku_part_number="CONTOSO_SELF",
                       display_name="Contoso Self-service", applies_to="User", capability_status="Enabled",
                       consumed_units=2, enabled_units=1_000_000, last_seen_run_id=1,
                       all_subscriptions_trial=False, subscription_count=1),
            # A large paid SKU with no signal: paid.
            LicenceSku(sku_id="aaaaaaaa-0000-4000-8000-0000000000a4", sku_part_number="CONTOSO_ENTERPRISE",
                       display_name="Contoso Enterprise", applies_to="User", capability_status="Enabled",
                       consumed_units=250_000, enabled_units=300_000, last_seen_run_id=1),
        ])
        await s.commit()
    data = (await client.get("/inventory/licences", headers=ADOPTION, params=ALL)).json()
    skus = {s["sku_id"]: s for s in data["skus"]}
    store = skus["aaaaaaaa-0000-4000-8000-0000000000a1"]
    assert store["kind"] == "trial" and store["kind_reason"]
    assert store["trial_units"] == 25 and store["has_trial_subscription"] is True
    assert store["trial_ends_at"].startswith("2027-01-02")
    plan = skus["aaaaaaaa-0000-4000-8000-0000000000a2"]
    assert plan["kind"] == "paid" and plan["trial_units"] == 5 and plan["subscription_count"] == 2
    assert plan["trial_ends_at"].startswith("2027-01-02")
    selfservice = skus["aaaaaaaa-0000-4000-8000-0000000000a3"]
    assert selfservice["kind"] == "free" and "seed" in selfservice["kind_reason"]
    assert skus["aaaaaaaa-0000-4000-8000-0000000000a4"]["kind"] == "paid"
    # Subscriptions not collected: the fields are null, the SKU-list fallback applies.
    assert skus[SKU_A]["trial_units"] is None and skus[SKU_A]["trial_ends_at"] is None
    assert skus[SKU_A]["has_trial_subscription"] is None

    paid = (await client.get("/inventory/licences", headers=ADOPTION)).json()
    assert {s["sku_id"] for s in paid["skus"]} == {
        SKU_A, "aaaaaaaa-0000-4000-8000-0000000000a2", "aaaaaaaa-0000-4000-8000-0000000000a4"}


async def test_empty(client):
    await _world(skus=False)
    data = (await client.get("/inventory/licences", headers=ADOPTION)).json()
    assert data["skus"] == []
    assert data["totals"]["utilisation"] is None
    assert data["freshness"]["last_run_status"] is None


async def test_adoption_cannot_change_the_ignore_list(client):
    await _world()
    r = await client.put(f"/admin/licences/ignores/{SKU_B}", json={}, headers=ADOPTION)
    assert r.status_code == 403
    assert (await client.get("/admin/licences/ignores", headers=ADOPTION)).status_code == 403
    r = await client.delete(f"/admin/licences/ignores/{SKU_B}", headers=ADOPTION)
    assert r.status_code == 403


async def test_admin_ignores_a_sku_and_totals_leave_it_out(client):
    await _world()
    r = await client.put(f"/admin/licences/ignores/{SKU_B.upper()}",
                         json={"reason": "  Free sign-up licence  "}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["reason"] == "Free sign-up licence"
    assert r.json()["created_by"] == "admin-oid@contoso.com"
    assert r.json()["display_name"] == "CONTOSO_FREE"

    data = (await client.get("/inventory/licences", headers=ADMIN, params=ALL)).json()
    skus = {s["sku_id"]: s for s in data["skus"]}
    assert skus[SKU_B]["ignored"] is True
    assert data["skus"][-1]["sku_id"] == SKU_B  # ignored last
    assert data["totals"]["skus"] == 1
    assert data["totals"]["ignored"] == 1
    assert data["totals"]["enabled"] == 100
    assert data["totals"]["health"]["at_risk"] == 0

    # Updating keeps one row.
    r = await client.put(f"/admin/licences/ignores/{SKU_B}", json={"reason": "x"}, headers=ADMIN)
    listed = (await client.get("/admin/licences/ignores", headers=ADMIN)).json()["ignores"]
    assert [(i["sku_id"], i["reason"]) for i in listed] == [(SKU_B, "x")]

    assert (await client.delete(f"/admin/licences/ignores/{SKU_B}", headers=ADMIN)).status_code == 204
    assert (await client.get("/admin/licences/ignores", headers=ADMIN)).json()["ignores"] == []
    assert (await client.delete(f"/admin/licences/ignores/{SKU_B}", headers=ADMIN)).status_code == 404


async def test_ignoring_an_unknown_sku_is_not_found(client):
    await _world()
    r = await client.put("/admin/licences/ignores/not-a-sku", json={}, headers=ADMIN)
    assert r.status_code == 404


async def test_reason_is_bounded(client):
    await _world()
    r = await client.put(f"/admin/licences/ignores/{SKU_A}", json={"reason": "x" * 501},
                         headers=ADMIN)
    assert r.status_code == 422


async def test_ignore_of_a_sku_the_tenant_no_longer_has_stays_listed(client):
    await _world()
    async with SessionLocal() as s:
        s.add(LicenceSkuIgnore(sku_id="aaaaaaaa-0000-4000-8000-0000000000ff", display_name="Old"))
        await s.commit()
    listed = (await client.get("/admin/licences/ignores", headers=ADMIN)).json()["ignores"]
    assert [i["display_name"] for i in listed] == ["Old"]


async def test_trend_from_run_metrics(client):
    await _world()
    async with SessionLocal() as s:
        runs = [CollectionRun(job_name="scheduled", status="succeeded",
                              started_at=NOW - timedelta(weeks=w)) for w in (2, 1, 0)]
        s.add_all(runs)
        await s.flush()
        for i, run in enumerate(runs):
            s.add_all([
                RunMetric(run_id=run.id, metric="licences.assigned", dimension=SKU_A,
                          value=90 + i),
                RunMetric(run_id=run.id, metric="licences.enabled", dimension=SKU_A, value=100),
                RunMetric(run_id=run.id, metric="licences.assigned", dimension=SKU_B, value=1),
            ])
        await s.commit()
    r = await client.get(f"/inventory/licences/{SKU_A}/trend", headers=ADOPTION)
    assert r.status_code == 200
    points = r.json()["points"]
    assert [p["assigned"] for p in points] == [90, 91, 92]  # oldest first
    assert all(p["enabled"] == 100 for p in points)
    last_two = (await client.get(f"/inventory/licences/{SKU_A}/trend?limit=2", headers=ADOPTION)).json()
    assert [p["assigned"] for p in last_two["points"]] == [91, 92]
    assert (await client.get("/inventory/licences/nope/trend", headers=ADOPTION)).status_code == 404


async def test_demo_data_fills_the_page(client):
    await _world(skus=False)
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
    data = (await client.get("/inventory/licences", headers=ADOPTION, params=ALL)).json()
    states = {s["health"] for s in data["skus"]}
    assert states == {"healthy", "nearly_exhausted", "exhausted", "at_risk", "inactive"}
    assert any(s["ignored"] for s in data["skus"])
    assert any(s["name_source"] == "part_number" for s in data["skus"])
    assert all(s["demo"] for s in data["skus"])
    trend = (await client.get(f"/inventory/licences/{sku_guid(1)}/trend", headers=ADOPTION)).json()
    assert len(trend["points"]) >= 4
    assert trend["points"][-1]["assigned"] == 112


async def test_the_page_path_is_not_an_api_route(client):
    """``/licences`` is the SPA page; an API route there would answer a refresh with JSON."""
    from api.main import app

    api_paths = set(app.openapi()["paths"])
    assert "/inventory/licences" in api_paths
    assert not any(p == "/licences" or p.startswith("/licences/") for p in api_paths)
