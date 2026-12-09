"""``entra.cross_tenant`` end to end: real runner, SQLite, fake Graph (issue #28)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import select

from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner
from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import entra_cross_tenant as ct
from worker.collectors import load_collectors, runner

P = Path(__file__).parent / "payloads" / "cross_tenant"
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Policy.Read.All", "CrossTenantInformation.ReadBasic.All"]
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
NAMES = {
    "aaaaaaaa-0000-0000-0000-000000000001": ("Fabrikam", "fabrikam.example"),
    "aaaaaaaa-0000-0000-0000-000000000002": ("Northwind", "northwind.example"),
}


def load(name):
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setattr(ct, "utc_now", lambda: NOW)


async def _configure():
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


class FakeGraph:
    def __init__(self):
        self.lookups: list[str] = []
        self.status: dict[str, int] = {}

    def _item(self, item):
        url = unquote(item["url"])
        tid = url.split("tenantId='")[1].rstrip("')")
        self.lookups.append(tid)
        st = self.status.get(tid, 200 if tid in NAMES else 404)
        if st != 200:
            return {"id": item["id"], "status": st, "body": {"error": {"code": "x", "message": "m"}}}
        name, dom = NAMES[tid]
        return {"id": item["id"], "status": 200,
                "body": {"tenantId": tid, "displayName": name, "defaultDomainName": dom,
                         "federationBrandName": None}}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        if path == "/v1.0/policies/crossTenantAccessPolicy/default":
            return json_response(200, load("default"))
        if path == "/v1.0/policies/crossTenantAccessPolicy/partners":
            return json_response(200, load("partners"))
        if request.method == "POST" and path == "/v1.0/$batch":
            body = json.loads(request.content)
            return json_response(200, {"responses": [self._item(i) for i in body["requests"]]})
        raise AssertionError(f"unexpected {request.method} {request.url}")


async def _run(fake, roles=ROLES):
    return await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[ct.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )


async def _row(run_id):
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _partners():
    async with SessionLocal() as s:
        return {p.tenant_id: p for p in (await s.execute(select(CrossTenantPartner))).scalars()}


def test_registered():
    spec = load_collectors().get(ct.COLLECTOR_ID)
    assert spec.source == "graph" and spec.phase == 2
    assert set(spec.permissions) == {"Policy.Read.All", "CrossTenantInformation.ReadBasic.All"}


def test_needs_lookup():
    fresh = {"name_status": "found", "name_resolved_at": NOW - timedelta(days=1)}
    assert not ct.needs_lookup(fresh, NOW)
    assert ct.needs_lookup(None, NOW)
    assert ct.needs_lookup({**fresh, "name_status": "error"}, NOW)
    assert ct.needs_lookup({**fresh, "name_resolved_at": NOW - timedelta(days=31)}, NOW)


async def test_collects_default_partners_and_names_then_caches():
    await _configure()
    fake = FakeGraph()
    row = await _row(await _run(fake))
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["partners"] == 3 and row.detail["name_lookups"] == 3
    partners = await _partners()
    a = partners["aaaaaaaa-0000-0000-0000-000000000001"]
    assert a.display_name == "Fabrikam" and a.name_status == "found"
    assert a.trust_mfa is True and a.b2b_collab_inbound is None
    assert partners["aaaaaaaa-0000-0000-0000-000000000003"].name_status == "not_found"
    async with SessionLocal() as s:
        d = await s.get(CrossTenantDefault, "default")
    assert d.b2b_direct_inbound["users"]["access"] == "blocked"

    # Second run: names are cached, so only the unresolvable tenant... also cached (not_found).
    fake2 = FakeGraph()
    row2 = await _row(await _run(fake2))
    assert row2.status == "succeeded"
    assert fake2.lookups == [] and row2.detail["name_lookups"] == 0
    assert (await _partners())["aaaaaaaa-0000-0000-0000-000000000001"].display_name == "Fabrikam"


async def test_failed_lookup_is_partial_and_keeps_the_cached_name():
    await _configure()
    await _run(FakeGraph())
    async with SessionLocal() as s:
        for p in (await s.execute(select(CrossTenantPartner))).scalars():
            p.name_resolved_at = NOW - timedelta(days=40)
        await s.commit()
    fake = FakeGraph()
    fake.status["aaaaaaaa-0000-0000-0000-000000000001"] = 500
    row = await _row(await _run(fake))
    assert row.status == "partial"
    a = (await _partners())["aaaaaaaa-0000-0000-0000-000000000001"]
    assert a.display_name == "Fabrikam" and a.name_status == "error"


async def test_missing_permission_is_skipped():
    await _configure()
    row = await _row(await _run(FakeGraph(), roles=["Policy.Read.All"]))
    assert row.status == "skipped"
    assert "CrossTenantInformation.ReadBasic.All" in (row.skip_reason or "")
