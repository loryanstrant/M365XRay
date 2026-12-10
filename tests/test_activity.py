"""The Activity page (issue #56) and the licensed, enabled members population (#144, #166)."""
from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.adoption_gaps import in_gap
from api.auth import create_access_token
from shared import activity_tabs as at
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.user_models import User, UserLicence

ADOPTION_GROUP = "adoption-group"
TODAY = date.today()
A, B, C, D, G = (f"aaaaaaaa-0000-4000-8000-00000000001{i}" for i in range(5))
ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}
BASE = "/inventory/activity"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ADOPTION_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


def _row(report: str, uid: str, **metrics) -> UsageReportRow:
    return UsageReportRow(report_id=report, object_key=uid, object_id=uid, resolved_by="object_id",
                          metrics=metrics, last_seen_run_id=1)


async def _world() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add_all([
            User(id=A, display_name="Adele Vance", user_type="Member", account_enabled=True, country="AU",
                 company_name="Contoso", department="Sales"),
            User(id=B, display_name="Bob Test", user_type="Member", account_enabled=True, country="NZ",
                 company_name="Fabrikam", department="Ops"),
            User(id=C, display_name="Cy Unlicensed", user_type="Member", account_enabled=True),
            User(id=D, display_name="Di Disabled", user_type="Member", account_enabled=False),
            User(id=G, display_name="Gus Guest", user_type="Guest", account_enabled=True),
        ])
        await s.flush()
        s.add_all([UserLicence(user_id=u, sku_id="sku-1") for u in (A, B, D, G)])
        s.add_all([
            _row("engage_user", A, posted=3, read=40, liked=0),
            _row("sharepoint_activity", A, viewed_or_edited_files=50, synced_files=5),
            _row("onedrive_activity", A, viewed_or_edited_files=10, synced_files=1),
            _row("mailbox", A, storage_bytes=50, prohibit_send_receive_quota_bytes=100),
            _row("m365_active_users", A, exchange_last_activity=(TODAY - timedelta(days=3)).isoformat(),
                 teams_last_activity=(TODAY - timedelta(days=90)).isoformat()),
            UsageReportTotals(report_id="m365_active_users", report_refresh_date=TODAY, period_days=30,
                              totals={"rows": 1, "with_activity": 1}),
        ])
        await s.commit()


# --- pure ---------------------------------------------------------------------
def test_in_gap_counts_absent_as_zero():
    assert in_gap(None, "none", 30) and in_gap(0, "none", 30) and not in_gap(1, "none", 30)
    assert in_gap(None, "low", 30) and in_gap(29, "low", 30) and not in_gap(30, "low", 30)


def test_quota_percent_uses_the_mailboxes_own_quota():
    assert at.quota_percent({"storage_bytes": 50, "prohibit_send_receive_quota_bytes": 200}) == 25.0
    assert at.quota_percent({"storage_bytes": 50, "prohibit_send_quota_bytes": 100}) == 50.0
    assert at.quota_percent({"storage_bytes": 50, "warning_quota_bytes": 400}) == 12.5
    assert at.quota_percent({"storage_bytes": 50}) is None and at.quota_percent(None) is None


def test_recent_means_inside_the_report_period():
    ref = "2026-12-01"
    assert at.is_recent("2026-11-20", ref, 30) and at.is_recent("2026-11-01", ref, 30)
    assert not at.is_recent("2026-10-01", ref, 30) and not at.is_recent(None, ref, 30)
    assert not at.is_recent("garbage", ref, 30)


def test_absent_row_reads_zero_in_a_collected_report_and_none_when_not_collected():
    col = at.Col("posted", "Posted", "engage_user", "posted")
    assert at.column_value(None, col, collected=True) == 0
    assert at.column_value(None, col, collected=False) is None
    flag = at.Col("web", "Web", "m365_apps", "web", at.BOOL)
    assert at.column_value(None, flag, collected=True) is False


def test_every_tab_column_and_count_names_a_known_report():
    from shared.usage_reports import SPECS

    ids = {s.report_id: {c.key for c in s.columns} for s in SPECS}
    for tab in at.TABS:
        for c in tab.columns:
            assert c.report in tab.reports and c.metric in ids[c.report], (tab.id, c.key)
        for c in tab.counts:
            assert c.report in ids and all(m in ids[c.report] for m in c.metrics), (tab.id, c.key)
        for t in tab.tops:
            assert t.metric in ids[t.report]


# --- API ----------------------------------------------------------------------
async def test_activity_needs_the_adoption_role(client):
    await _world()
    for path in ("/summary", "/tab/engage", "/gaps"):
        assert (await client.get(BASE + path)).status_code == 401
        assert (await client.get(BASE + path, headers=_as("person-oid"))).status_code == 403


async def test_licensed_enabled_members_figure_is_one_definition(client):
    await _world()
    adoption = _as("adoption-oid")
    facets = (await client.get("/inventory/users/facets", headers=adoption)).json()
    # Enabled, licensed members only: not the disabled one, the unlicensed one or the guest.
    assert facets["totals"]["licensed_enabled_members"] == 2
    tenant = (await client.get("/api/classic/overview-people/tenant", headers=adoption)).json()
    assert tenant["users"]["licensed_enabled"] == 2
    overview = (await client.get("/metrics/overview", headers=adoption)).json()
    assert overview["kpis"]["licensed_enabled_members"] == {"value": 2}
    summary = (await client.get(BASE + "/summary", headers=adoption)).json()["population"]
    assert (summary["count"], summary["licensed_enabled"], summary["members"], summary["all_users"]) == (2, 2, 4, 5)
    gaps = (await client.get(BASE + "/gaps", headers=adoption)).json()
    assert gaps["population"]["count"] == 2 and all(c["base"] == 2 for c in gaps["cards"])


async def test_population_switch_and_filters(client):
    await _world()
    adoption = _as("adoption-oid")
    assert (await client.get(BASE + "/summary?population=all", headers=adoption)).json()["population"]["count"] == 5
    assert (await client.get(BASE + "/summary?population=members", headers=adoption)).json()["population"]["count"] == 4
    one = (await client.get(BASE + "/summary?country=AU", headers=adoption)).json()["population"]
    assert one["count"] == 1
    assert (await client.get(BASE + "/summary?population=bogus", headers=adoption)).status_code == 422


async def test_summary_counts_active_people_per_workload(client):
    await _world()
    body = (await client.get(BASE + "/summary", headers=_as("adoption-oid"))).json()
    w = {x["key"]: x for x in body["workloads"]}
    assert w["exchange_active"]["value"] == 1 and w["exchange_active"]["base"] == 2
    assert w["teams_active"]["value"] == 0  # last active 90 days ago: outside the 30-day period
    assert {r["report_id"]: r["collected"] for r in body["reports"]}["m365_active_users"] is True
    assert {t["id"] for t in body["tabs"]} == {"workload", "teams", "email", "files", "engage", "apps", "gaps"}


async def test_tab_rows_are_a_to_z_and_absent_people_read_zero(client):
    await _world()
    body = (await client.get(BASE + "/tab/engage", headers=_as("adoption-oid"))).json()
    assert [r["display_name"] for r in body["rows"]] == ["Adele Vance", "Bob Test"]
    adele, bob = body["rows"]
    assert adele["values"]["posted"] == 3 and bob["values"]["posted"] == 0
    assert adele["in_report"] == {"engage_user": True} and bob["in_report"] == {"engage_user": False}
    counts = {c["key"]: c for c in body["counts"]}
    assert counts["has_posted"]["value"] == 1 and counts["has_posted"]["base"] == 2
    assert counts["has_liked"]["value"] == 0
    assert body["tops"][0]["items"] == [{"id": A, "name": "Adele Vance", "value": 3}]
    assert body["truncated"] is False and body["total"] == 2


async def test_tab_mailbox_percent_and_uncollected_reports(client):
    await _world()
    adoption = _as("adoption-oid")
    email = (await client.get(BASE + "/tab/email", headers=adoption)).json()
    assert email["rows"][0]["values"]["quota_percent"] == 50.0 and email["rows"][1]["values"]["quota_percent"] is None
    # The email activity report was never collected: its figures are "not collected", not zero.
    counts = {c["key"]: c for c in email["counts"]}
    assert counts["sent"]["available"] is False and counts["sent"]["value"] is None and counts["sent"]["reason"]
    assert email["rows"][0]["values"]["sent"] is None
    teams = (await client.get(BASE + "/tab/teams", headers=adoption)).json()
    assert all(not c["available"] for c in teams["counts"])
    files = (await client.get(BASE + "/tab/files", headers=adoption)).json()
    assert files["rows"][0]["values"]["viewed_difference"] == 40
    assert (await client.get(BASE + "/tab/nope", headers=adoption)).status_code == 404


async def test_gaps_cards_rows_and_the_editable_threshold(client):
    await _world()
    adoption = _as("adoption-oid")
    body = (await client.get(BASE + "/gaps", headers=adoption)).json()
    cards = {c["key"]: c for c in body["cards"]}
    assert body["threshold"] == 30 and body["default_threshold"] == 30
    assert cards["engage_not_posted"]["count"] == 1 and cards["engage_not_liked"]["count"] == 2
    assert cards["engage_read_low"]["count"] == 1 and cards["sharepoint_viewed_low"]["count"] == 1
    assert cards["sharepoint_synced_low"]["count"] == 2  # A synced 5 < 30, B absent = 0
    # Never collected: unavailable with a reason, not zero.
    assert cards["no_power_apps"]["available"] is False and cards["no_power_apps"]["reason"]
    assert cards["no_photo"]["available"] is False
    rows = {r["display_name"]: r for r in body["rows"]}
    assert rows["Bob Test"]["gaps"]["engage_not_posted"] is True and rows["Adele Vance"]["gaps"]["engage_not_posted"] is False
    assert rows["Bob Test"]["gaps"]["no_power_apps"] is None
    # N is one setting for all three cards.
    five = (await client.get(BASE + "/gaps?n=5", headers=adoption)).json()
    low = {c["key"]: c["count"] for c in five["cards"]}
    assert five["threshold"] == 5 and low["sharepoint_synced_low"] == 1 and low["engage_read_low"] == 1
    big = (await client.get(BASE + "/gaps?n=60", headers=adoption)).json()
    low = {c["key"]: c["count"] for c in big["cards"]}
    assert low["sharepoint_viewed_low"] == 2 and low["engage_read_low"] == 2 and low["sharepoint_synced_low"] == 2
    # Drill through: only the people in one gap.
    only = (await client.get(BASE + "/gaps?gap=engage_not_posted", headers=adoption)).json()
    assert [r["display_name"] for r in only["rows"]] == ["Bob Test"] and only["total"] == 1
    assert (await client.get(BASE + "/gaps?gap=nope", headers=adoption)).status_code == 404
    # The saved Settings value is the default.
    saved = await client.put("/admin/thresholds", json={"values": {"adoption_gap_threshold": 60}}, headers=ADMIN)
    assert saved.status_code == 200
    again = (await client.get(BASE + "/gaps", headers=adoption)).json()
    assert again["threshold"] == 60 and again["default_threshold"] == 60
    assert {c["key"]: c["count"] for c in again["cards"]}["engage_read_low"] == 2
    bad = await client.put("/admin/thresholds", json={"values": {"adoption_gap_threshold": 0}}, headers=ADMIN)
    assert bad.status_code == 422 or bad.status_code == 400


async def test_concealed_report_shows_totals_only(client):
    await _world()
    async with SessionLocal() as s:
        s.add(UsageReportTotals(report_id="teams_user", report_refresh_date=TODAY, period_days=30,
                                names_concealed=True, report_rows=10, totals={"rows": 10}))
        await s.commit()
    body = (await client.get(BASE + "/tab/teams", headers=_as("adoption-oid"))).json()
    teams = next(r for r in body["reports"] if r["report_id"] == "teams_user")
    assert teams["concealed"] and not teams["collected"] and "concealed" in teams["reason"]
    assert body["concealed_note"]
