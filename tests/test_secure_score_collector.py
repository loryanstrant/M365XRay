"""``security.secure_score``: pure transforms, then the runner against a fake Graph."""
from __future__ import annotations

from datetime import date

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun
from shared.secure_score_models import SecureScore, SecureScoreControl
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.security_secure_score import COLLECTOR_ID, transform_control, transform_score

TENANT = "11111111-2222-3333-4444-555555555555"
SCORE = {
    "id": "t_2026-12-09", "azureTenantId": "t", "activeUserCount": 90, "createdDateTime": "2026-12-09T05:21:00Z",
    "currentScore": 187.5, "maxScore": 330.0, "licensedUserCount": 100,
    "enabledServices": ["HasExchange", "HasSharePoint"],
    "averageComparativeScores": [{"basis": "AllTenants", "averageScore": 37.0}],
    "controlScores": [{"controlCategory": "Identity", "controlName": "AdminMFAV2", "score": 10.0,
                       "description": "Require MFA"}],
    "vendorInformation": {"provider": "SecureScore", "vendor": "Microsoft"},
}
CONTROL = {
    "id": "AdminMFAV2", "title": "Require MFA for admins", "service": "AzureAD", "controlCategory": "Identity",
    "actionType": "Config", "actionUrl": "https://example.invalid", "tier": "Core", "maxScore": 10.0, "rank": 3,
    "implementationCost": "Low", "userImpact": "Low", "threats": ["accountBreach"], "deprecated": False,
    "remediation": "Do it", "remediationImpact": "None", "lastModifiedDateTime": None,
    "controlStateUpdates": [{"state": "Default", "updatedDateTime": "2026-01-01T00:00:00Z"},
                            {"state": "Reviewed", "updatedDateTime": "2026-06-01T00:00:00Z"}],
}


def test_score_transform():
    row = transform_score(SCORE)
    assert row["id"] == "t_2026-12-09" and row["score_date"] == date(2026, 12, 9)
    assert row["current_score"] == 187.5 and row["max_score"] == 330.0
    assert row["control_scores"] == [{"control_name": "AdminMFAV2", "control_category": "Identity",
                                      "score": 10.0, "description": "Require MFA"}]
    assert row["average_comparative_scores"][0]["average_score"] == 37.0
    assert row["licensed_user_count"] == 100 and row["enabled_services"] == ["HasExchange", "HasSharePoint"]


def test_score_transform_tolerates_odd_payloads():
    assert transform_score({}) is None
    row = transform_score({"id": "x", "currentScore": "high", "controlScores": None})
    assert row["current_score"] is None and row["control_scores"] == [] and row["score_date"] is None


def test_control_transform_takes_the_latest_state():
    row = transform_control(CONTROL)
    assert row["id"] == "AdminMFAV2" and row["state"] == "Reviewed" and row["max_score"] == 10.0
    assert row["threats"] == ["accountBreach"] and row["deprecated"] is False
    assert transform_control({"title": "no id"}) is None


class Fake:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.scores = [SCORE]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        self.urls.append(f"{url.path}?{url.query.decode()}")
        if url.path.endswith("/security/secureScores"):
            return json_response(200, {"value": self.scores})
        if url.path.endswith("/security/secureScoreControlProfiles"):
            return json_response(200, {"value": [CONTROL]})
        raise AssertionError(url)


async def _run(fake: Fake, roles=("SecurityEvents.Read.All",)) -> CollectorRun:
    async with SessionLocal() as s:
        if await s.get(AppConfig, 1) is None:
            s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                            client_secret_encrypted="encrypted"))
            await s.commit()
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


def test_registered():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.permissions == ("SecurityEvents.Read.All",) and spec.phase == 7


async def test_reads_ninety_days_and_the_control_profiles():
    fake = Fake()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert any("secureScores" in u and "%24top=90" in u.replace("$", "%24") for u in fake.urls)
    async with SessionLocal() as s:
        assert (await s.get(SecureScore, "t_2026-12-09")).current_score == 187.5
        assert (await s.get(SecureScoreControl, "AdminMFAV2")).title == "Require MFA for admins"
    assert row.detail["days_read"] == 1 and row.detail["controls_read"] == 1
    assert row.detail["latest_score"] == 187.5


async def test_history_outlives_the_ninety_day_window():
    fake = Fake()
    await _run(fake)
    fake.scores = [dict(SCORE, id="t_2026-12-10", createdDateTime="2026-12-10T05:21:00Z")]
    await _run(fake)
    async with SessionLocal() as s:
        rows = (await s.execute(select(SecureScore).order_by(SecureScore.score_date))).scalars().all()
    assert [r.id for r in rows] == ["t_2026-12-09", "t_2026-12-10"]
    assert all(r.deleted_at is None for r in rows)


async def test_skipped_without_the_permission():
    row = await _run(Fake(), roles=())
    assert row.status == "skipped" and "SecurityEvents.Read.All" in (row.skip_reason or "")
