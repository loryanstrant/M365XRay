"""``python -m worker.run <collector>`` must rebuild derived data, like the run queue does.

Without it, a one-collector run from the command line left concerns and the other
derived states stale until the next scheduled or UI-triggered run.
"""
from __future__ import annotations

import pytest

from shared.db import SessionLocal
from shared.models import CollectionRun
from worker import run as cli
from worker import scheduler


@pytest.mark.asyncio
async def test_cli_run_calls_the_derive_step(monkeypatch):
    calls: list[int] = []

    async def fake_run_collection(session_factory, *, trigger, collector_ids):
        async with session_factory() as s:
            row = CollectionRun(job_name="collect", trigger=trigger, status="succeeded")
            s.add(row)
            await s.commit()
            return row.id

    async def fake_hook(session_factory, run_id):
        calls.append(run_id)
        return True

    monkeypatch.setattr(cli, "run_collection", fake_run_collection)
    monkeypatch.setattr(scheduler, "run_derive_hook", fake_hook)

    assert await cli._run(["entra.users"]) == 0
    assert len(calls) == 1
    async with SessionLocal() as s:
        assert await s.get(CollectionRun, calls[0]) is not None
