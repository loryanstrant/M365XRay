"""``sharepoint.sharing_activity``: the beta site usage report's sharing columns (issue #62, phase 1).

The link counts are sharing EVENTS in the last 30 days, not links that exist today. Synthetic payloads
shaped like the live beta JSON (``tests/payloads/sharepoint/``).
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import CollectorRun
from shared.sharing_activity import summarise
from shared.site_models import SiteSharingActivity
from tests.payloads.framework.fakes import json_response, make_client
from tests.test_sharepoint_collectors import _seed
from tests.test_sharepoint_overview_route import ADOPTION, BASE, NOW, _config, client  # noqa: F401
from worker.collectors import load_collectors, runner
from worker.collectors.sharepoint_common import SharingReportError, parse_sharing_report

PAYLOADS = Path(__file__).parent / "payloads" / "sharepoint"
PATH = "/beta/reports/getSharePointSiteUsageDetail(period='D30')"
PATH_URL = "https://graph.microsoft.com/beta/reports/getSharePointSiteUsageDetail(period='D30')?$format=application/json"
A, B, C = (f"aaaaaaaa-0000-0000-0000-00000000000{n}" for n in (1, 2, 3))


def payload(name: str) -> dict:
    return json.loads((PAYLOADS / f"sharing_activity_{name}.json").read_text(encoding="utf-8"))


class FakeBeta:
    """Graph with the beta report: JSON pages, or an error status."""

    def __init__(self, pages: list[dict] | None = None, status: int | None = None):
        self.pages = pages if pages is not None else [payload("page1"), payload("page2")]
        self.status = status
        self.queries: list[dict[str, list[str]]] = []
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        self.calls.append(url.path)
        if url.path != PATH:
            raise AssertionError(f"unexpected {request.method} {request.url}")
        query = parse_qs(url.query)
        self.queries.append(query)
        if self.status:
            return json_response(self.status, {"error": {"code": "x", "message": "refused"}})
        page = int(query.get("$skiptoken", ["page1"])[0].removeprefix("page")) - 1
        return json_response(200, self.pages[page])


async def _run(fake: FakeBeta, roles=("Reports.Read.All",)) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=["sharepoint.sharing_activity"],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _stored() -> dict[str, SiteSharingActivity]:
    async with SessionLocal() as s:
        return {r.site_id: r for r in (await s.execute(select(SiteSharingActivity))).scalars()}


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def test_parse_reads_the_four_counts_and_the_site_columns():
    rows, info = parse_sharing_report(payload("page1")["value"] + payload("page2")["value"])
    assert set(rows) == {A, B, C}  # braces and upper case normalised; the row without a siteId is dropped
    a = rows[A]
    assert (a["anyone_link_events"], a["organisation_link_events"], a["guest_link_events"],
            a["member_link_events"]) == (4, 11, 2, 30)
    assert a["external_sharing"] is True and a["sensitivity_label_id"].endswith("0001")
    assert a["unmanaged_device_policy"] == "0" and a["period"] == "D30" and a["report_date"].isoformat() == "2026-12-09"
    assert rows[B]["external_sharing"] is False and rows[B]["sensitivity_label_id"] is None
    assert info["missing_columns"] == [] and info["rows_read"] == 4


def test_a_missing_count_is_none_not_zero_and_all_missing_is_refused():
    rows, info = parse_sharing_report([{"siteId": A, "anonymousLinkCount": 3, "reportPeriod": "D7"}])
    assert rows[A]["anyone_link_events"] == 3 and rows[A]["guest_link_events"] is None
    assert rows[A]["period"] == "D7"
    assert info["missing_columns"] == ["companyLinkCount", "secureLinkForGuestCount", "secureLinkForMemberCount"]
    with pytest.raises(SharingReportError, match="none of the sharing columns"):
        parse_sharing_report(payload("no_columns")["value"])
    with pytest.raises(SharingReportError, match="no rows"):
        parse_sharing_report([])
    with pytest.raises(SharingReportError, match="siteId"):
        parse_sharing_report([{"anonymousLinkCount": 1}])


def test_column_names_in_the_csv_style_are_read_too():
    rows, _ = parse_sharing_report([{"Site Id": A, "Anonymous Link Count": "5", "Company Link Count": "",
                                     "External Sharing": "True", "Report Refresh Date": "2026-12-09"}])
    assert rows[A]["anyone_link_events"] == 5 and rows[A]["organisation_link_events"] is None
    assert rows[A]["external_sharing"] is True


def test_summary_counts_sites_and_events_per_link_type_and_flags_all_zero():
    s = summarise([{"anyone_link_events": 4, "organisation_link_events": 0, "guest_link_events": 2,
                    "member_link_events": 1},
                   {"anyone_link_events": 0, "organisation_link_events": 3, "guest_link_events": 0,
                    "member_link_events": 0}, None])
    by = {t["slug"]: t for t in s["types"]}
    assert s["available"] and not s["all_zero"] and s["reported_sites"] == 2 and s["sites_with_activity"] == 2
    assert (by["anyone"]["sites"], by["anyone"]["events"]) == (1, 4) and by["organisation"]["events"] == 3
    zero = summarise([{"anyone_link_events": 0, "organisation_link_events": 0, "guest_link_events": 0,
                       "member_link_events": 0}])
    assert zero["available"] and zero["all_zero"] and zero["sites_with_activity"] == 0
    none = summarise([None, {"anyone_link_events": None}])
    assert not none["available"] and not none["all_zero"]
    assert "not links that exist today" in none["note"]


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
def test_registered_as_its_own_beta_collector_needing_only_reports_read():
    spec = load_collectors().get("sharepoint.sharing_activity")
    assert spec.permissions == ("Reports.Read.All",) and spec.depends_on == ()
    assert "beta" in spec.title.lower() and "not links that exist today" in spec.description


async def test_collects_every_page_and_stores_the_events():
    await _seed()
    fake = FakeBeta()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert len(fake.queries) == 2 and fake.queries[0]["$format"] == ["application/json"]
    assert row.detail["beta"] is True and row.detail["pages"] == 2 and row.detail["sites"] == 3
    assert row.detail["sites_with_sharing_activity"] == 2 and row.detail["all_zero"] is False
    stored = await _stored()
    assert set(stored) == {A, B, C}
    assert stored[A].anyone_link_events == 4 and stored[A].member_link_events == 30
    assert stored[C].organisation_link_events == 7 and stored[C].unmanaged_device_policy == "1"
    assert stored[A].first_seen_run_id is not None and stored[A].deleted_at is None


async def test_a_rerun_updates_in_place_and_a_site_that_left_the_report_is_soft_deleted():
    await _seed()
    await _run(FakeBeta())
    changed = payload("page1")
    changed.pop("@odata.nextLink")
    changed["value"][0]["anonymousLinkCount"] = 9
    row = await _run(FakeBeta(pages=[changed]))
    assert row.status == "succeeded"
    stored = await _stored()
    assert stored[A].anyone_link_events == 9 and stored[A].deleted_at is None
    assert stored[C].deleted_at is not None  # not in this complete run: soft-deleted, never wiped


async def test_all_zero_data_is_collected_and_flagged():
    await _seed()
    row = await _run(FakeBeta(pages=[payload("all_zero")]))
    assert row.status == "succeeded" and row.detail["all_zero"] is True
    assert row.detail["sites_with_sharing_activity"] == 0
    assert {r.anyone_link_events for r in (await _stored()).values()} == {0}


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
async def test_a_refused_beta_report_is_skipped_with_a_reason_not_failed(status):
    await _seed()
    row = await _run(FakeBeta(status=status))
    assert row.status == "skipped", row.error
    assert "beta" in row.skip_reason and "sites, storage and page views" in row.skip_reason
    assert await _stored() == {}


async def test_a_report_without_the_sharing_columns_is_skipped_with_a_reason():
    await _seed()
    row = await _run(FakeBeta(pages=[payload("no_columns")]))
    assert row.status == "skipped" and "none of the sharing columns" in row.skip_reason
    assert await _stored() == {}


async def test_a_later_page_failing_keeps_the_pages_read_and_resumes_next_run():
    await _seed()

    class Flaky(FakeBeta):
        def __call__(self, request):
            if "$skiptoken" in str(request.url) or "skiptoken" in request.url.query.decode():
                return json_response(500, {"error": {"code": "x", "message": "boom"}})
            return super().__call__(request)

    row = await _run(Flaky())
    assert row.status == "partial" and "page 2 failed" in row.error
    assert set(await _stored()) == {A, B}  # page 1 was kept
    assert await _checkpoint() == {"next_link": payload("page1")["@odata.nextLink"], "pages_total": 1}
    # The next run starts from page 2 (not from the top) and, reaching the end, finishes the pass.
    healthy = FakeBeta()
    row = await _run(healthy)
    assert row.status == "succeeded" and row.detail["resumed_from_link"] is True
    assert [q.get("$skiptoken") for q in healthy.queries] == [["page2"]]
    assert set(await _stored()) == {A, B, C} and await _checkpoint() is None


# --- efficiency B5: checkpoint, pacing, a page budget per run ---------------------------
async def _checkpoint():
    from shared.models import CollectorState

    async with SessionLocal() as s:
        state = await s.get(CollectorState, "sharepoint.sharing_activity")
        return (state.checkpoint or {}).get("data") if state and state.checkpoint else None


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    from worker.collectors import sharepoint_sharing_activity as mod

    monkeypatch.setattr(mod, "PACE_SECONDS", 0)


async def test_a_run_stops_at_its_page_budget_and_the_next_run_continues_from_the_saved_link(monkeypatch):
    from worker.collectors import sharepoint_sharing_activity as mod

    await _seed()
    monkeypatch.setattr(mod, "PAGES_PER_RUN", 1)
    first = FakeBeta()
    row = await _run(first)
    assert row.status == "partial" and "1 pages were read this run" in row.error and "next run continues" in row.error
    assert row.detail["pages"] == 1 and row.detail["finished"] is False
    assert set(await _stored()) == {A, B}
    assert (await _checkpoint())["next_link"].endswith("$skiptoken=page2")
    second = FakeBeta()
    row = await _run(second)
    assert row.status == "succeeded" and row.detail["finished"] is True and row.detail["pages_total"] == 2
    assert [q.get("$skiptoken") for q in second.queries] == [["page2"]]
    assert "$format" in second.queries[0] and set(await _stored()) == {A, B, C}
    assert await _checkpoint() is None


async def test_a_site_missing_from_the_finished_pass_is_swept_even_when_it_took_several_runs(monkeypatch):
    from worker.collectors import sharepoint_sharing_activity as mod

    await _seed()
    await _run(FakeBeta())  # all three sites known
    monkeypatch.setattr(mod, "PAGES_PER_RUN", 1)
    row = await _run(FakeBeta())  # run 1 of the next pass: page 1 only, nothing may be swept yet
    assert row.status == "partial" and (await _stored())[C].deleted_at is None
    changed = {"value": payload("page1")["value"][:1]}  # page 2 no longer lists C
    row = await _run(FakeBeta(pages=[payload("page1"), changed]))
    assert row.status == "succeeded"
    assert (await _stored())[C].deleted_at is not None  # gone from the report, found out when the pass ended


async def test_requests_are_paced_apart(monkeypatch):
    from worker.collectors import sharepoint_sharing_activity as mod

    await _seed()
    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(mod, "PACE_SECONDS", 6.5)
    monkeypatch.setattr(mod, "_sleep", fake_sleep)
    monkeypatch.setattr(mod, "_clock", lambda: 100.0)  # no time passes between requests
    row = await _run(FakeBeta())
    assert row.status == "succeeded" and sleeps == [6.5]  # two pages: one wait, none before the first


async def test_an_expired_saved_link_restarts_the_report_from_the_first_page(monkeypatch):
    from shared.models import CollectorState

    await _seed()
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="sharepoint.sharing_activity", enabled=True, checkpoint={
            "run_id": 1, "data": {"next_link": PATH_URL + "&$skiptoken=stale", "pages_total": 7},
            "saved_at": "2026-12-01T00:00:00+00:00"}))
        await s.commit()

    class StaleLink(FakeBeta):
        def __call__(self, request):
            if "stale" in request.url.query.decode():
                return json_response(410, {"error": {"code": "gone", "message": "expired"}})
            return super().__call__(request)

    row = await _run(StaleLink())
    assert row.status == "succeeded" and row.detail["resumed_from_link"] is False
    assert row.detail["pages_total"] == 2 and set(await _stored()) == {A, B, C}


def test_the_cap_covers_a_million_sites():
    from worker.collectors import sharepoint_sharing_activity as mod

    assert mod.MAX_PAGES * 200 >= 1_000_000
    assert mod.PAGES_PER_RUN * mod.PACE_SECONDS < 3600  # a run lasts under an hour


# ---------------------------------------------------------------------------
# Read API
# ---------------------------------------------------------------------------
async def test_sites_list_before_collection_has_no_sharing_columns(client):  # noqa: F811
    await _config()
    body = (await client.get(f"{BASE}/sites", headers=ADOPTION)).json()
    assert body["sharing_activity"]["available"] is False
    assert (await client.get(f"{BASE}/sites?sharing_activity=bogus", headers=ADOPTION)).status_code == 422


async def test_overview_chart_and_sites_filter_agree_and_360_shows_the_card(client):  # noqa: F811
    await _config(seed=True)
    chart = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()["charts"]["sharing_activity"]
    assert chart["available"] and not chart["all_zero"] and "not links that exist today" in chart["note"]
    anyone = next(t for t in chart["types"] if t["slug"] == "anyone")
    assert anyone["sites"] > 0 and anyone["events"] >= anyone["sites"]
    # The chart's drill-through: the Sites list (kind=site, as the overview counts sites only).
    for slug in ("anyone", "organisation", "guest", "member", "any"):
        r = (await client.get(f"{BASE}/sites?kind=site&sharing_activity={slug}&page_size=200", headers=ADOPTION)).json()
        if slug != "any":
            assert r["total"] == next(t for t in chart["types"] if t["slug"] == slug)["sites"], slug
        assert all(i["sharing_activity"] for i in r["items"])
    assert r["total"] == chart["sites_with_activity"]
    listing = (await client.get(f"{BASE}/sites?kind=site&sharing_activity=anyone&sort=anyone_events&order=desc",
                                headers=ADOPTION)).json()
    events = [i["sharing_activity"]["anyone_link_events"] for i in listing["items"]]
    assert events == sorted(events, reverse=True) and listing["sharing_activity"]["available"]
    site_id = listing["items"][0]["id"]
    d360 = (await client.get(f"{BASE}/site-360/{site_id}", headers=ADOPTION)).json()["sharing_activity"]
    assert d360["activity"]["anyone_link_events"] == events[0] and "not links that exist today" in d360["note"]


async def test_overview_says_so_when_nothing_is_collected_or_everything_is_zero(client):  # noqa: F811
    await _config(seed=True)
    async with SessionLocal() as s:
        for r in (await s.scalars(select(SiteSharingActivity))).all():
            for col in ("anyone_link_events", "organisation_link_events", "guest_link_events", "member_link_events"):
                setattr(r, col, 0)
        await s.commit()
    chart = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()["charts"]["sharing_activity"]
    assert chart["available"] and chart["all_zero"] and chart["sites_with_activity"] == 0
    async with SessionLocal() as s:
        for r in (await s.scalars(select(SiteSharingActivity))).all():
            await s.delete(r)
        await s.commit()
    chart = (await client.get(f"{BASE}/overview", headers=ADOPTION)).json()["charts"]["sharing_activity"]
    assert not chart["available"] and not chart["all_zero"]
