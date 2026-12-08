"""The ``tenant.organisation`` collector end to end: real runner, SQLite, fake Graph.

Graph goes through ``httpx.MockTransport`` (``tests/payloads/framework/fakes.py``);
payloads are fictional Contoso data in ``tests/payloads/tenant/``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import (
    AppConfig,
    CollectionRun,
    CollectorRun,
    CollectorState,
    Organisation,
    VerifiedDomain,
)
from tests.payloads.framework.fakes import Sleeps, json_response, make_client
from tests.payloads.framework.fakes import load as load_framework
from worker.collectors import load_collectors, runner
from worker.collectors.tenant_organisation import COLLECTOR_ID, SELECT

PAYLOADS = Path(__file__).parent / "payloads" / "tenant"
ROOT = Path(__file__).resolve().parent.parent
TENANT = "11111111-2222-3333-4444-555555555555"
ROLES = ["Organization.Read.All"]


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


async def _configure() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        await s.commit()


def _payload_handler(name: str, seen: list[httpx.Request] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return json_response(200, load(name))
    return handler


async def _run(handler, *, roles=ROLES, sleeps=None) -> int:
    return await runner.run_collection(
        SessionLocal,
        trigger="single",
        collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(handler, roles=list(roles), sleeps=sleeps),
    )


async def _collector_row(run_id: int) -> CollectorRun:
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _domains(include_deleted: bool = True) -> dict[str, VerifiedDomain]:
    async with SessionLocal() as s:
        rows = (await s.execute(select(VerifiedDomain))).scalars().all()
    return {d.name: d for d in rows if include_deleted or d.deleted_at is None}


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph"
    assert spec.permissions == ("Organization.Read.All",)
    assert spec.depends_on == ()
    assert spec.phase == 0
    assert spec.default_schedule == "weekly"
    assert spec.title == "Organisation"


async def test_collects_organisation_and_domains():
    await _configure()
    seen: list[httpx.Request] = []
    run_id = await _run(_payload_handler("organization", seen))

    row = await _collector_row(run_id)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.items_read == 5  # one organisation + four domains
    assert (row.rows_inserted, row.rows_updated, row.rows_deleted) == (5, 0, 0)
    assert row.api_calls == 1
    assert row.detail["verified_domains"] == 4
    assert row.detail["complete"] is True

    # One call to v1.0 /organization with $select.
    assert len(seen) == 1
    url = urlsplit(str(seen[0].url))
    assert url.path == "/v1.0/organization"
    assert parse_qs(url.query)["$select"] == [SELECT]

    async with SessionLocal() as s:
        org = await s.get(Organisation, TENANT)
        run = await s.get(CollectionRun, run_id)
        state = await s.get(CollectorState, COLLECTOR_ID)
    assert org.display_name == "Contoso"
    assert org.default_domain == "contoso.com"
    assert org.first_seen_run_id == run_id and org.last_seen_run_id == run_id
    assert org.deleted_at is None and org.updated_at is not None
    assert run.trigger == "single" and run.collector_id == COLLECTOR_ID
    assert run.status == "succeeded"
    assert state.last_success_run_id == run_id
    assert len(await _domains()) == 4


async def test_second_run_updates_and_soft_deletes_removed_domains():
    await _configure()
    first = await _run(_payload_handler("organization"))
    second = await _run(_payload_handler("organization_domain_removed"))

    row = await _collector_row(second)
    assert row.status == "succeeded"
    # Organisation renamed (updated); two domains seen unchanged; two removed.
    assert (row.rows_inserted, row.rows_updated, row.rows_deleted) == (0, 1, 2)

    async with SessionLocal() as s:
        org = await s.get(Organisation, TENANT)
    assert org.display_name == "Contoso Pty Ltd"
    assert org.first_seen_run_id == first and org.last_seen_run_id == second

    domains = await _domains()
    assert {n for n, d in domains.items() if d.deleted_at is None} == {
        "contoso.com", "contoso.onmicrosoft.com"
    }
    gone = domains["fabrikam.contoso.com"]
    assert gone.deleted_at is not None and gone.last_seen_run_id == first

    # A domain that comes back is restored, not duplicated.
    third = await _run(_payload_handler("organization"))
    row = await _collector_row(third)
    assert (row.rows_inserted, row.rows_deleted) == (0, 0)
    assert all(d.deleted_at is None for d in (await _domains()).values())


async def test_follows_next_link():
    await _configure()

    def handler(request: httpx.Request) -> httpx.Response:
        if "skiptoken" in str(request.url):
            return json_response(200, load("organization_paged_2"))
        return json_response(200, load("organization_paged_1"))

    row = await _collector_row(await _run(handler))
    assert row.status == "succeeded"
    assert row.api_calls == 2 and row.items_read == 2


async def test_throttled_then_succeeds():
    await _configure()
    calls = {"n": 0}
    sleeps = Sleeps()

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return json_response(429, load_framework("throttled"), {"Retry-After": "3"})
        return json_response(200, load("organization"))

    row = await _collector_row(await _run(handler, sleeps=sleeps))
    assert row.status == "succeeded"
    assert row.throttle_waits == 1 and row.throttle_seconds == 3.0
    assert sleeps.calls == [3.0]


async def test_missing_domains_is_partial_and_sweeps_nothing():
    await _configure()
    await _run(_payload_handler("organization"))
    run_id = await _run(_payload_handler("organization_no_domains"))
    row = await _collector_row(run_id)
    assert row.status == "partial"
    assert row.rows_deleted == 0
    assert all(d.deleted_at is None for d in (await _domains()).values())


async def test_empty_response_fails_with_a_reason():
    await _configure()
    row = await _collector_row(await _run(_payload_handler("organization_empty")))
    assert row.status == "failed"
    assert "no organisation" in row.error


async def test_skipped_without_the_permission():
    await _configure()
    called = []
    row = await _collector_row(
        await _run(_payload_handler("organization", called), roles=["User.Read.All"])
    )
    assert row.status == "skipped"
    assert "Organization.Read.All" in row.skip_reason
    assert row.detail["setup_link"] == "/setup-guide#permissions"
    assert called == []  # never called Graph


async def test_directory_read_all_also_satisfies_it():
    await _configure()
    row = await _collector_row(
        await _run(_payload_handler("organization"), roles=["Directory.Read.All"])
    )
    assert row.status == "succeeded"


async def test_graph_403_is_skipped_not_failed():
    await _configure()

    def handler(request):
        return json_response(403, load_framework("error_permission"))

    row = await _collector_row(await _run(handler))
    assert row.status == "skipped"
    assert "refused access" in row.skip_reason


async def test_skipped_when_not_connected():
    # No AppConfig: the Microsoft 365 connection isn't set up.
    row = await _collector_row(await _run(_payload_handler("organization")))
    assert row.status == "skipped"
    assert "isn't set up" in row.skip_reason


# -- the CLI ------------------------------------------------------------------
async def test_cli_runs_it_alone(monkeypatch, capsys):
    """``python -m worker.run tenant.organisation`` (in-process, fake Graph)."""
    from worker import run as cli

    await _configure()
    monkeypatch.setattr(
        runner, "_default_graph_factory",
        lambda config: make_client(_payload_handler("organization"), roles=ROLES),
    )
    code = await cli._run([COLLECTOR_ID])
    out = capsys.readouterr().out
    assert code == 0
    assert "succeeded" in out and COLLECTOR_ID in out
    async with SessionLocal() as s:
        run = (await s.execute(select(CollectionRun))).scalar_one()
    assert run.trigger == "single" and run.collector_id == COLLECTOR_ID


def _cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "worker.run", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


def test_cli_lists_it():
    result = _cli("--list")
    assert result.returncode == 0, result.stderr
    assert COLLECTOR_ID in result.stdout
    assert "Organization.Read.All" in result.stdout


def test_cli_process_runs_it_alone():
    """A real ``python -m worker.run tenant.organisation`` process.

    The test database has no Microsoft 365 connection, so the collector is
    skipped with a reason (and no network call is made); the point is that the
    command runs this collector, on its own, and records it.
    """
    result = _cli(COLLECTOR_ID)
    assert result.returncode == 0, result.stderr
    assert "skipped" in result.stdout and COLLECTOR_ID in result.stdout
    assert "isn't set up" in result.stdout
