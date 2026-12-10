"""Optional beta Forms usage collector ``usage.forms`` (issue #142)."""
from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.usage_reports import FORMS_SPEC, SPECS, parse_report
from tests.payloads.framework.fakes import json_response, make_client
from tests.test_usage_reports import DOWNLOAD, U1, U2, _row, _seed, _stored, text
from worker.collectors import load_collectors, runner

BETA_PATH = "/beta/reports/getFormsUserActivityUserDetail(period='D30')"


class FakeBeta:
    """Graph with the beta Forms report: a CSV, or an error status."""

    def __init__(self, body: str = "", status: int | None = None):
        self.body, self.status = body, status
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if path == "/v1.0/admin/reportSettings":
            return json_response(200, {"displayConcealedNames": False})
        if path == BETA_PATH:
            if self.status:
                return json_response(self.status, {"error": {"code": "BadRequest", "message": "Resource not found"}})
            return httpx.Response(302, headers={"Location": f"{DOWNLOAD}/forms"})
        if str(request.url) == f"{DOWNLOAD}/forms":
            return httpx.Response(200, content=self.body.encode("utf-8"))
        raise AssertionError(f"unexpected {request.method} {request.url}")


async def _run(fake: FakeBeta) -> int:
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=["usage.forms"],
        graph_factory=lambda config: make_client(fake, roles=["Reports.Read.All", "ReportSettings.Read.All"]),
    )


async def _switch(on: bool) -> None:
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.forms_usage_enabled = on
        await s.commit()


# ---------------------------------------------------------------------------
# Spec and registration
# ---------------------------------------------------------------------------
def test_forms_is_beta_optional_and_outside_the_twelve_v1_reports():
    assert FORMS_SPEC.beta and FORMS_SPEC.report_id == "forms"
    assert FORMS_SPEC.url == "https://graph.microsoft.com" + BETA_PATH
    assert all(not s.beta and s.url.startswith("/reports/") for s in SPECS)
    assert FORMS_SPEC not in SPECS and len(SPECS) == 12
    spec = load_collectors().get("usage.forms")
    assert spec.phase == 6 and spec.depends_on == ("entra.users",)
    assert set(spec.permissions) == {"Reports.Read.All", "ReportSettings.Read.All"}
    assert "beta" in spec.description.lower() and "Settings" in spec.description


def test_forms_report_parses_created_responded_and_last_activity():
    rows = parse_report(FORMS_SPEC, text("forms.csv"))
    assert [r.metrics for r in rows][0] == {"forms_created": 4, "forms_responded": 2, "responses_received": 17}
    assert rows[1].metrics["responses_received"] is None  # an empty cell is NULL, not 0
    assert rows[0].last_activity_date.isoformat() == "2026-12-06" and rows[1].last_activity_date is None


def test_renamed_columns_are_read_through_their_aliases_and_missing_ones_are_null():
    only = parse_report(FORMS_SPEC, text("forms_renamed.csv"))[0].metrics
    assert only == {"forms_created": 3, "forms_responded": 1, "responses_received": None}


def test_a_report_without_the_key_column_is_refused_clearly():
    from shared.usage_reports import ReportError

    with pytest.raises(ReportError):
        parse_report(FORMS_SPEC, "Report Refresh Date,Forms Created Count\n2026-12-08,1\n")


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
async def test_off_by_default_skips_without_calling_graph():
    await _seed()
    fake = FakeBeta(text("forms.csv"))
    row = await _row(await _run(fake), "usage.forms")
    assert row.status == "skipped" and "Settings" in row.skip_reason and "beta" in row.skip_reason
    assert not any(c.startswith("/beta/") for c in fake.calls)
    assert await _stored("forms") == {}


async def test_switched_on_collects_resolves_and_flags_the_run_as_beta():
    await _seed()
    await _switch(True)
    fake = FakeBeta(text("forms.csv"))
    row = await _row(await _run(fake), "usage.forms")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["beta"] is True and row.detail["resolved"] == 2 and row.detail["unresolved"] == 1
    assert "Forms Created Count" in row.detail["report_headers"]
    assert sum(c == BETA_PATH for c in fake.calls) == 1  # one call for the tenant
    stored = await _stored("forms")
    assert stored["adele@contoso.test"].object_id == U1 and stored["bob@contoso.test"].object_id == U2
    assert stored["adele@contoso.test"].metrics["forms_created"] == 4
    assert stored["stranger@fabrikam.test"].object_id is None
    async with SessionLocal() as s:
        t = (await s.execute(select(UsageReportTotals).where(UsageReportTotals.report_id == "forms"))).scalar_one()
    assert t.stored_rows == 3 and t.totals["sums"]["forms_created"] == 5


@pytest.mark.parametrize("status", [400, 403, 404])
async def test_a_refused_beta_report_is_skipped_with_a_reason_not_failed(status):
    await _seed()
    await _switch(True)
    row = await _row(await _run(FakeBeta(status=status)), "usage.forms")
    assert row.status == "skipped"
    assert f"HTTP {status}" in row.skip_reason and "beta" in row.skip_reason
    assert await _stored("forms") == {}


async def test_other_failures_still_fail_the_run():
    await _seed()
    await _switch(True)
    row = await _row(await _run(FakeBeta(status=500)), "usage.forms")
    assert row.status == "failed"


async def test_forms_rows_do_not_appear_in_the_v1_listing_counts():
    await _seed()
    await _switch(True)
    await _run(FakeBeta(text("forms.csv")))
    async with SessionLocal() as s:
        stored = (await s.execute(select(UsageReportRow).where(UsageReportRow.report_id == "forms"))).scalars().all()
    assert len(stored) == 3


# ---------------------------------------------------------------------------
# The Settings switch
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def client():
    from api.main import app

    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def _admin(client: httpx.AsyncClient) -> dict[str, str]:
    from shared.models import AppUser
    from shared.security import hash_password

    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    r = await client.post("/auth/login", json={"username": "admin", "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_the_switch_is_off_by_default_and_editable_by_admins_only(client):
    h = await _admin(client)
    assert (await client.get("/admin/config", headers=h)).json()["forms_usage_enabled"] is False
    r = await client.put("/admin/config", json={"forms_usage_enabled": True}, headers=h)
    assert r.status_code == 200 and r.json()["forms_usage_enabled"] is True
    # A save that leaves it out does not reset it.
    r = await client.put("/admin/config", json={"time_zone": "Australia/Sydney"}, headers=h)
    assert r.json()["forms_usage_enabled"] is True
    assert (await client.put("/admin/config", json={"forms_usage_enabled": False})).status_code in (401, 403)
