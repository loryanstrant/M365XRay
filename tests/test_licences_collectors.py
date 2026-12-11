"""``reference.products`` and ``licences.skus`` end to end: real runner, SQLite, fakes.

The CSV download goes through ``httpx.MockTransport`` (no network); Graph goes
through the framework fakes. Payloads are fictional (``tests/payloads/licences``).
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import (
    AppConfig,
    CollectorRun,
    LicenceSku,
    LicenceSkuIgnore,
    ObjectChange,
    ReferenceProduct,
    ReferenceServicePlan,
    RunMetric,
)
from tests.payloads.framework.fakes import json_response, make_client
from tests.payloads.licences.catalogue import KNOWN, catalogue_csv
from worker import derive
from worker.collectors import load_collectors, reference_products, runner
from worker.collectors.licences_skus import COLLECTOR_ID as SKUS_ID
from worker.collectors.licences_skus import SELECT, transform
from worker.collectors.reference_products import COLLECTOR_ID as PRODUCTS_ID
from worker.collectors.reference_products import CSV_URL, LEARN_PAGE_URL

PAYLOADS = Path(__file__).parent / "payloads" / "licences"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Organization.Read.All"]
SUITE = KNOWN[0][0]
ANALYTICS = KNOWN[1][0]
UNLISTED = "dddddddd-0000-4000-8000-000000000009"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeDownloads:
    """Scripted responses per URL for the CSV download."""

    def __init__(self) -> None:
        self.routes: dict[str, list[httpx.Response]] = {}
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def add(self, url: str, *responses: httpx.Response) -> None:
        self.routes.setdefault(url, []).extend(responses)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.routes.get(str(request.url))
        if not queue:
            return httpx.Response(599, text=f"unscripted {request.url}")
        return queue.pop(0) if len(queue) > 1 else queue[0]


@pytest.fixture
def downloads(monkeypatch):
    fake = FakeDownloads()

    async def _sleep(seconds: float) -> None:
        fake.sleeps.append(seconds)

    monkeypatch.setattr(reference_products, "transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(reference_products, "sleep", _sleep)
    return fake


def csv_ok(products: int = 60) -> httpx.Response:
    return httpx.Response(200, content=catalogue_csv(products),
                          headers={"Content-Type": "application/octet-stream"})


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


def _graph(payloads: list[str], seen: list[httpx.Request] | None = None):
    queue = list(payloads)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        name = queue.pop(0) if len(queue) > 1 else queue[0]
        return json_response(200, load(name))
    return handler


async def _run(ids: list[str], handler=None, *, roles=ROLES) -> int:
    handler = handler or _graph(["subscribed_skus"])
    run_id = await runner.run_collection(
        SessionLocal,
        trigger="single" if len(ids) == 1 else "manual",
        collector_ids=ids,
        graph_factory=lambda config: make_client(handler, roles=list(roles)),
    )
    await derive.run_derive(SessionLocal, run_id)
    return run_id


async def _rows(run_id: int) -> dict[str, CollectorRun]:
    async with SessionLocal() as s:
        rows = (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalars().all()
    return {r.collector_id: r for r in rows}


async def _all(model):
    async with SessionLocal() as s:
        return (await s.execute(select(model))).scalars().all()


# ---------------------------------------------------------------------------
# Declarations
# ---------------------------------------------------------------------------
def test_declarations():
    reg = load_collectors()
    products = reg.get(PRODUCTS_ID)
    assert (products.source, products.default_schedule, products.phase) == ("reference", "monthly", 1)
    assert products.permissions == ()
    assert products.title == "Licence product names"
    skus = reg.get(SKUS_ID)
    assert skus.source == "graph"
    assert skus.permissions == ("Organization.Read.All",)
    assert skus.depends_on == ("reference.products",)
    assert skus.title == "Licences"
    reg.validate()


# ---------------------------------------------------------------------------
# reference.products
# ---------------------------------------------------------------------------
async def test_products_download_and_store(downloads):
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID])
    row = (await _rows(run_id))[PRODUCTS_ID]
    assert row.status == "succeeded", row.error
    assert row.detail["products"] == 60
    assert row.detail["link_from_learn_page"] is False
    assert row.api_calls == 1
    products = {p.sku_id: p for p in await _all(ReferenceProduct)}
    assert products[SUITE].display_name == "Contoso Suite E3"
    assert len(await _all(ReferenceServicePlan)) == 3
    # The request identifies the app without any tenant detail.
    assert downloads.requests[0].headers["User-Agent"].startswith("M365-X-Ray")


async def test_products_works_without_a_connection(downloads):
    """Public data: no tenant ID, client or secret is needed."""
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID])
    assert (await _rows(run_id))[PRODUCTS_ID].status == "succeeded"


async def test_products_retries_throttling_with_retry_after(downloads):
    downloads.add(
        CSV_URL,
        httpx.Response(503, headers={"Retry-After": "7"}),
        httpx.Response(429, headers={"Retry-After": "3"}),
        csv_ok(),
    )
    run_id = await _run([PRODUCTS_ID])
    row = (await _rows(run_id))[PRODUCTS_ID]
    assert row.status == "succeeded"
    assert downloads.sleeps == [7.0, 3.0]
    assert row.api_calls == 3
    assert row.throttle_waits == 2


async def test_products_follow_the_learn_page_when_the_link_moves(downloads):
    moved = "https://download.microsoft.com/download/9/9/9/moved/licensing.csv"
    downloads.add(CSV_URL, httpx.Response(404, text="Not found"))
    downloads.add(LEARN_PAGE_URL, httpx.Response(200, text=f'<a href="{moved}">CSV</a>'))
    downloads.add(moved, csv_ok())
    run_id = await _run([PRODUCTS_ID])
    row = (await _rows(run_id))[PRODUCTS_ID]
    assert row.status == "succeeded", row.error
    assert row.detail["source_url"] == moved
    assert row.detail["link_from_learn_page"] is True


async def test_products_keep_the_last_good_copy(downloads):
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID])
    before = {p.sku_id: p.display_name for p in await _all(ReferenceProduct)}

    # Next month: the download is a truncated file.
    downloads.routes[CSV_URL] = [httpx.Response(200, content=catalogue_csv(2))]
    run_id = await _run([PRODUCTS_ID])
    row = (await _rows(run_id))[PRODUCTS_ID]
    assert row.status == "partial"
    assert "Kept the copy" in row.error
    assert row.detail["kept_last_good_copy"] is True
    after = await _all(ReferenceProduct)
    assert {p.sku_id: p.display_name for p in after} == before
    assert all(p.deleted_at is None for p in after)  # partial → no sweep


async def test_products_fail_with_no_copy_to_keep(downloads):
    downloads.add(CSV_URL, httpx.Response(500))
    run_id = await _run([PRODUCTS_ID])
    row = (await _rows(run_id))[PRODUCTS_ID]
    assert row.status == "failed"
    assert "download.microsoft.com" in row.error
    assert row.detail["kept_last_good_copy"] is False
    assert len(downloads.sleeps) == reference_products.MAX_ATTEMPTS - 1


async def test_products_network_error_keeps_copy(downloads, monkeypatch):
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID])

    def boom(request):
        raise httpx.ConnectError("no route to host", request=request)

    monkeypatch.setattr(reference_products, "transport", httpx.MockTransport(boom))
    run_id = await _run([PRODUCTS_ID])
    assert (await _rows(run_id))[PRODUCTS_ID].status == "partial"


async def test_products_dropped_from_csv_are_soft_deleted(downloads):
    downloads.add(CSV_URL, csv_ok(61))
    await _run([PRODUCTS_ID])
    downloads.routes[CSV_URL] = [csv_ok(60)]
    await _run([PRODUCTS_ID])
    gone = [p for p in await _all(ReferenceProduct) if p.deleted_at is not None]
    assert [p.string_id for p in gone] == ["CONTOSO_PRODUCT_061"]


# ---------------------------------------------------------------------------
# licences.skus
# ---------------------------------------------------------------------------
def test_sku_transform_names_and_units():
    rows, skipped = transform(
        load("subscribed_skus"),
        names_by_sku={SUITE: "Contoso Suite E3"},
        names_by_part={"CONTOSO_ANALYTICS": "Contoso Analytics Pro"},
        plan_names={"bbbbbbbb-0000-4000-8000-000000000001": "Contoso Mail (Plan 2)"},
    )
    assert skipped == 0
    by_id = {r["sku_id"]: r for r in rows}
    suite = by_id[SUITE]  # upper-case skuId in the payload, lower-cased here
    assert (suite["display_name"], suite["name_source"]) == ("Contoso Suite E3", "catalogue")
    assert (suite["consumed_units"], suite["enabled_units"]) == (95, 100)
    assert suite["service_plans"][0]["friendly_name"] == "Contoso Mail (Plan 2)"
    assert suite["service_plans"][1]["friendly_name"] == "CONTOSO_CHAT"  # falls back
    assert "servicePlans" not in suite["raw_json"] and "prepaidUnits" not in suite["raw_json"]
    analytics = by_id[ANALYTICS]  # named by part number
    assert analytics["display_name"] == "Contoso Analytics Pro"
    assert analytics["warning_units"] == 10
    unlisted = by_id[UNLISTED]
    assert (unlisted["display_name"], unlisted["name_source"]) == ("CONTOSO_UNLISTED", "part_number")
    assert unlisted["subscription_ids"] == []


def test_sku_transform_edge_cases():
    assert transform({"value": []}) == ([], 0)
    rows, skipped = transform(load("subscribed_skus_missing_sku_id"))
    assert (len(rows), skipped) == (1, 1)
    with pytest.raises(ValueError):
        transform({"nope": 1})
    rows, _ = transform([{"skuId": SUITE, "prepaidUnits": None, "consumedUnits": "x"}])
    assert rows[0]["enabled_units"] == 0 and rows[0]["consumed_units"] == 0


async def test_skus_collect_with_names_select_and_metrics(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    seen: list[httpx.Request] = []
    run_id = await _run([PRODUCTS_ID, SKUS_ID], _graph(["subscribed_skus"], seen))
    rows = await _rows(run_id)
    assert rows[SKUS_ID].status == "succeeded", rows[SKUS_ID].error
    assert rows[SKUS_ID].detail["skus"] == 3
    assert rows[SKUS_ID].detail["unnamed_part_numbers"] == ["CONTOSO_UNLISTED"]
    sent = parse_qs(urlsplit(str(seen[0].url)).query)
    assert sent["$select"] == [SELECT]
    assert seen[0].url.path == "/v1.0/subscribedSkus"

    skus = {s.sku_id: s for s in await _all(LicenceSku)}
    assert skus[SUITE].display_name == "Contoso Suite E3"
    assert skus[ANALYTICS].capability_status == "Warning"

    async with SessionLocal() as s:
        metrics = {(m.metric, m.dimension): m.value for m in (await s.execute(
            select(RunMetric).where(RunMetric.run_id == run_id))).scalars()}
    assert metrics[("licences.assigned", SUITE)] == 95
    assert metrics[("licences.enabled", SUITE)] == 100
    assert metrics[("licences.available", SUITE)] == 5
    assert metrics[("licences.health", "nearly_exhausted")] == 1
    assert metrics[("licences.health", "at_risk")] == 1
    assert metrics[("licences.health", "healthy")] == 1


async def test_skus_follow_paging(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID, SKUS_ID],
                        _graph(["subscribed_skus_paged_1", "subscribed_skus_paged_2"]))
    assert (await _rows(run_id))[SKUS_ID].detail["skus"] == 3


async def test_skus_removed_are_swept_and_logged(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID])
    run_id = await _run([SKUS_ID], _graph(["subscribed_skus_one_removed"]))
    assert (await _rows(run_id))[SKUS_ID].status == "succeeded"
    live = [s.sku_id for s in await _all(LicenceSku) if s.deleted_at is None]
    assert live == [SUITE]
    changes = await _all(ObjectChange)
    removed = {c.object_id for c in changes if c.change == "removed" and c.run_id == run_id}
    assert removed == {ANALYTICS, UNLISTED}


async def test_skus_change_log_tracks_units_not_consumption(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID])
    changed = load("subscribed_skus")
    changed["value"][0]["consumedUnits"] = 99
    changed["value"][0]["prepaidUnits"]["enabled"] = 150

    def handler(request):
        return json_response(200, changed)

    run_id = await _run([SKUS_ID], handler)
    fields = {c.field for c in await _all(ObjectChange)
              if c.run_id == run_id and c.change == "changed"}
    assert fields == {"enabled_units"}


async def test_skus_empty_tenant_sweeps_everything(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID])
    await _run([SKUS_ID], _graph(["subscribed_skus_empty"]))
    assert all(s.deleted_at is not None for s in await _all(LicenceSku))


async def test_skus_missing_sku_id_is_partial(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID])
    run_id = await _run([SKUS_ID], _graph(["subscribed_skus_missing_sku_id"]))
    row = (await _rows(run_id))[SKUS_ID]
    assert row.status == "partial"
    # Partial: nothing swept, even though two SKUs are absent.
    assert all(s.deleted_at is None for s in await _all(LicenceSku))


async def test_skus_still_run_when_the_catalogue_kept_its_copy(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID])
    downloads.routes[CSV_URL] = [httpx.Response(500)]
    run_id = await _run([PRODUCTS_ID, SKUS_ID])
    rows = await _rows(run_id)
    assert rows[PRODUCTS_ID].status == "partial"
    assert rows[SKUS_ID].status == "succeeded"


async def test_skus_skipped_when_the_catalogue_never_downloaded(downloads):
    await _configure()
    downloads.add(CSV_URL, httpx.Response(500))
    run_id = await _run([PRODUCTS_ID, SKUS_ID])
    rows = await _rows(run_id)
    assert rows[PRODUCTS_ID].status == "failed"
    assert rows[SKUS_ID].status == "skipped"
    assert "Licence product names" in rows[SKUS_ID].skip_reason


async def test_skus_skipped_without_permission(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID, SKUS_ID], roles=["User.Read.All"])
    row = (await _rows(run_id))[SKUS_ID]
    assert row.status == "skipped"
    assert "Organization.Read.All" in row.skip_reason
    assert row.detail["setup_anchor"] == "permissions"


async def test_skus_accept_directory_read_all(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID, SKUS_ID], roles=["Directory.Read.All"])
    assert (await _rows(run_id))[SKUS_ID].status == "succeeded"


async def test_skus_throttled_then_ok(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return json_response(429, load_framework_throttled(), {"Retry-After": "2"})
        return json_response(200, load("subscribed_skus"))

    run_id = await _run([PRODUCTS_ID, SKUS_ID], handler)
    row = (await _rows(run_id))[SKUS_ID]
    assert row.status == "succeeded"
    # One 429, then subscribedSkus and directory/subscriptions both succeed. Sleeps are faked here, so the host's
    # shared pause is still open when the subscriptions call starts and counts as a second wait.
    assert calls["n"] == 3
    assert row.throttle_waits in (1, 2)


def load_framework_throttled() -> dict:
    from tests.payloads.framework.fakes import load as load_framework

    return load_framework("throttled")


# ---------------------------------------------------------------------------
# licences.skus: directory/subscriptions (trial flags)
# ---------------------------------------------------------------------------
def _sub(sku, *, trial=False, status="Enabled", total=10, ends="2026-12-31T00:00:00Z", sid=None):
    return {"id": sid or f"sub-{sku[-4:]}-{total}-{trial}", "skuId": sku.upper(), "isTrial": trial,
            "status": status, "totalLicenses": total, "nextLifecycleDateTime": ends}


def test_subscription_transform_summarises_per_sku():
    from worker.collectors.licences_skus import transform_subscriptions

    out = transform_subscriptions({"value": [
        _sub(SUITE, trial=False, total=100),
        _sub(SUITE, trial=True, total=25, ends="2027-01-15T00:00:00Z"),
        _sub(SUITE, trial=True, total=5, ends="2027-01-02T00:00:00Z"),
        _sub(SUITE, trial=True, total=99, status="Deleted"),  # ignored
        _sub(ANALYTICS, trial=True, total=30, ends="2027-02-01T00:00:00Z"),
        _sub(UNLISTED, trial=False, total=3),
        {"id": "no-sku", "isTrial": True},
        "junk",
    ]})
    suite = out[SUITE]
    assert suite["has_trial_subscription"] is True and suite["all_subscriptions_trial"] is False
    assert (suite["trial_units"], suite["subscription_count"]) == (30, 3)
    assert suite["trial_ends_at"].isoformat() == "2027-01-02T00:00:00+00:00"  # earliest live trial
    analytics = out[ANALYTICS]
    assert analytics["all_subscriptions_trial"] is True and analytics["trial_units"] == 30
    unlisted = out[UNLISTED]
    assert unlisted["has_trial_subscription"] is False and unlisted["all_subscriptions_trial"] is False
    assert unlisted["trial_units"] == 0 and unlisted["trial_ends_at"] is None
    assert len(out) == 3
    with pytest.raises(ValueError):
        transform_subscriptions({"nope": 1})


def test_subscription_trial_end_ignores_suspended_and_bad_dates():
    from worker.collectors.licences_skus import transform_subscriptions

    out = transform_subscriptions([
        _sub(SUITE, trial=True, status="Suspended", ends="2026-12-20T00:00:00Z"),
        _sub(SUITE, trial=True, ends="not a date"),
    ])
    assert out[SUITE]["trial_ends_at"] is None and out[SUITE]["trial_units"] == 20


def _graph_with_subscriptions(subs, *, refuse=False, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path.endswith("/directory/subscriptions"):
            if refuse:
                return json_response(403, {"error": {"code": "Authorization_RequestDenied",
                                                     "message": "Insufficient privileges."}})
            return json_response(200, {"value": subs})
        return json_response(200, load("subscribed_skus"))
    return handler


async def test_skus_store_the_trial_summary(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    seen: list[httpx.Request] = []
    subs = [_sub(SUITE, total=100), _sub(SUITE, trial=True, total=5, ends="2027-01-02T00:00:00Z"),
            _sub(ANALYTICS, trial=True, total=10)]
    run_id = await _run([PRODUCTS_ID, SKUS_ID], _graph_with_subscriptions(subs, seen=seen))
    row = (await _rows(run_id))[SKUS_ID]
    assert row.status == "succeeded", row.error
    assert row.detail["subscriptions"] == 2
    assert row.detail["skus_without_subscription"] == 1  # the unlisted SKU
    assert row.detail["subscriptions_skipped"] is None
    assert any(r.url.path == "/v1.0/directory/subscriptions" for r in seen)
    skus = {s.sku_id: s for s in await _all(LicenceSku)}
    assert (skus[SUITE].has_trial_subscription, skus[SUITE].all_subscriptions_trial) == (True, False)
    assert (skus[SUITE].trial_units, skus[SUITE].subscription_count) == (5, 2)
    assert skus[SUITE].trial_ends_at is not None
    assert skus[ANALYTICS].all_subscriptions_trial is True
    assert skus[UNLISTED].all_subscriptions_trial is None and skus[UNLISTED].subscription_count is None


async def test_skus_succeed_when_subscriptions_are_refused(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    run_id = await _run([PRODUCTS_ID, SKUS_ID], _graph_with_subscriptions([], refuse=True))
    row = (await _rows(run_id))[SKUS_ID]
    assert row.status == "succeeded", row.error
    assert row.detail["skus"] == 3
    assert "refused" in row.detail["subscriptions_skipped"]
    assert row.detail["subscriptions"] is None
    skus = await _all(LicenceSku)
    assert len(skus) == 3
    assert all(s.all_subscriptions_trial is None and s.trial_units is None for s in skus)


async def test_a_refusal_clears_earlier_trial_flags(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    await _run([PRODUCTS_ID, SKUS_ID], _graph_with_subscriptions([_sub(ANALYTICS, trial=True)]))
    run_id = await _run([SKUS_ID], _graph_with_subscriptions([], refuse=True))
    assert (await _rows(run_id))[SKUS_ID].status == "succeeded"
    assert all(s.all_subscriptions_trial is None for s in await _all(LicenceSku))


async def test_ignored_skus_are_left_out_of_health_metrics(downloads):
    await _configure()
    downloads.add(CSV_URL, csv_ok())
    async with SessionLocal() as s:
        s.add(LicenceSkuIgnore(sku_id=ANALYTICS, display_name="Contoso Analytics Pro"))
        await s.commit()
    run_id = await _run([PRODUCTS_ID, SKUS_ID])
    async with SessionLocal() as s:
        metrics = {(m.metric, m.dimension): m.value for m in (await s.execute(
            select(RunMetric).where(RunMetric.run_id == run_id))).scalars()}
    assert metrics[("licences.health", "at_risk")] == 0
    # Per-SKU figures are still kept, so un-ignoring shows its history.
    assert metrics[("licences.assigned", ANALYTICS)] == 3
