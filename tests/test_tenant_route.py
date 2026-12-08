"""``GET /tenant/organisation``: role-gated, and what the Overview reads.

Gated by the adoption role (admin implies adoption).
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import DEMO_TENANT_ID, seed_demo
from shared.db import SessionLocal
from shared.models import (
    AppConfig,
    CollectionRun,
    CollectorRun,
    CollectorState,
    Organisation,
    VerifiedDomain,
)

ORG_GROUP = "org-group"
TENANT = "11111111-2222-3333-4444-555555555555"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _config() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()


async def test_requires_sign_in(client):
    await _config()
    r = await client.get("/tenant/organisation")
    assert r.status_code == 401


async def test_refused_without_the_adoption_role(client):
    await _config()
    r = await client.get("/tenant/organisation", headers=_as("person-oid"))
    assert r.status_code == 403


async def test_empty_before_the_first_run(client):
    await _config()
    r = await client.get("/tenant/organisation", headers=ADOPTION)
    assert r.status_code == 200
    body = r.json()
    assert body["organisation"] is None and body["domains"] == []
    assert body["freshness"]["last_run_status"] is None


async def test_returns_collected_organisation_domains_and_freshness(client):
    await _config()
    async with SessionLocal() as s:
        run = CollectionRun(job_name="single", trigger="single", collector_id="tenant.organisation",
                            status="succeeded", started_at=NOW, finished_at=NOW)
        s.add(run)
        await s.flush()
        s.add(CollectorRun(collection_run_id=run.id, collector_id="tenant.organisation",
                           status="succeeded", started_at=NOW, finished_at=NOW))
        s.add(CollectorState(collector_id="tenant.organisation", last_success_run_id=run.id,
                             last_success_at=NOW))
        s.add(Organisation(id=TENANT, display_name="Contoso", country_letter_code="AU",
                           created_date_time=datetime(2018, 6, 1, tzinfo=timezone.utc),
                           default_domain="contoso.com", initial_domain="contoso.onmicrosoft.com",
                           first_seen_run_id=run.id, last_seen_run_id=run.id, updated_at=NOW))
        for name, default, initial in [
            ("fabrikam.contoso.com", False, False),
            ("contoso.onmicrosoft.com", False, True),
            ("contoso.com", True, False),
        ]:
            s.add(VerifiedDomain(name=name, tenant_id=TENANT, is_default=default,
                                 is_initial=initial, domain_type="Managed",
                                 capabilities=["Email"], last_seen_run_id=run.id))
        s.add(VerifiedDomain(name="old.contoso.com", tenant_id=TENANT, last_seen_run_id=run.id,
                             deleted_at=NOW))
        await s.commit()

    body = (await client.get("/tenant/organisation", headers=ADOPTION)).json()
    org = body["organisation"]
    assert org["tenant_id"] == TENANT and org["display_name"] == "Contoso"
    assert org["country_letter_code"] == "AU"
    assert org["created_date_time"].startswith("2018-06-01")
    assert org["demo"] is False
    # Default first, then initial, then by name; soft-deleted domains left out.
    assert [d["name"] for d in body["domains"]] == [
        "contoso.com", "contoso.onmicrosoft.com", "fabrikam.contoso.com"
    ]
    assert body["domains"][0]["is_default"] is True
    assert body["freshness"]["last_run_status"] == "succeeded"
    assert body["freshness"]["last_success_at"] is not None
    assert body["freshness"]["collected_at"] is not None


async def test_last_skip_reason_is_shown(client):
    await _config()
    async with SessionLocal() as s:
        run = CollectionRun(job_name="single", status="skipped", started_at=NOW)
        s.add(run)
        await s.flush()
        s.add(CollectorRun(collection_run_id=run.id, collector_id="tenant.organisation",
                           status="skipped", started_at=NOW, skip_reason="Grant it.",
                           detail={"setup_link": "/setup-guide#permissions"}))
        await s.commit()
    fresh = (await client.get("/tenant/organisation", headers=ADOPTION)).json()["freshness"]
    assert fresh["last_run_status"] == "skipped"
    assert fresh["last_run_reason"] == "Grant it."
    assert fresh["setup_link"] == "/setup-guide#permissions"


async def test_demo_organisation(client):
    await _config()
    async with SessionLocal() as s:
        result = await seed_demo(s, now=NOW)
    assert result.counts["organisation"] == 1
    assert result.counts["verified_domains"] == 4

    body = (await client.get("/tenant/organisation", headers=ADOPTION)).json()
    org = body["organisation"]
    assert org["tenant_id"] == DEMO_TENANT_ID and org["demo"] is True
    assert org["display_name"] == "Contoso (demo)"
    names = [d["name"] for d in body["domains"]]
    assert names[0] == "contoso-demo.example" and body["domains"][0]["is_default"]
    assert body["domains"][1]["is_initial"]
    assert all(n.endswith(".example") for n in names)
    # Seeded as collected by the latest fictional weekly run, three days back.
    assert body["freshness"]["collected_at"].startswith("2026-12-05T02:04")


async def test_real_organisation_wins_over_demo_rows(client):
    await _config()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
    async with SessionLocal() as s:
        s.add(Organisation(id=TENANT, display_name="Contoso", last_seen_run_id=7))
        await s.commit()
    body = (await client.get("/tenant/organisation", headers=ADOPTION)).json()
    assert body["organisation"]["tenant_id"] == TENANT
