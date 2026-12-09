"""Run collectors from the command line (development and live checks).

    python -m worker.run tenant.organisation      # one collector (trigger "single")
    python -m worker.run a.b c.d                  # several (trigger "manual")
    python -m worker.run --all                    # every enabled collector
    python -m worker.run --list                   # what's registered

A one-collector run uses existing data for its dependencies rather than
re-collecting them. Uses the database in ``DATABASE_URL`` and the Microsoft 365
connection saved in Settings. Exit code 0 when nothing failed, 1 when a
collector failed, 2 for a usage error.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from sqlalchemy import select

from shared.config import settings
from shared.db import SessionLocal
from shared.models import CollectionRun, CollectorRun
from worker.collectors import load_collectors
from worker.collectors.runner import UnknownCollectorError, run_collection

_SHAPES = {"succeeded": "●", "partial": "◐", "failed": "○", "skipped": "○", "running": "◐"}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m worker.run", description=__doc__.split("\n\n")[0])
    p.add_argument("collector_ids", nargs="*", metavar="collector-id")
    p.add_argument("--all", action="store_true", help="run every enabled collector")
    p.add_argument("--list", action="store_true", help="list registered collectors")
    return p


def _list() -> int:
    registry = load_collectors()
    if not len(registry):
        print("No collectors are registered yet.")
        return 0
    for spec in registry.all():
        deps = f"  needs {', '.join(spec.depends_on)}" if spec.depends_on else ""
        perms = f"  [{', '.join(spec.permissions)}]" if spec.permissions else ""
        print(f"{spec.id:32} phase {spec.phase}  {spec.source:13} {spec.title}{deps}{perms}")
    return 0


async def _run(ids: list[str] | None) -> int:
    trigger = "single" if ids and len(ids) == 1 else "manual"
    run_id = await run_collection(SessionLocal, trigger=trigger, collector_ids=ids)
    # Same as the run queue: rebuild derived data (concerns, activity states, metrics).
    from worker.scheduler import run_derive_hook

    await run_derive_hook(SessionLocal, run_id)
    async with SessionLocal() as session:
        run = await session.get(CollectionRun, run_id)
        rows = (
            await session.execute(
                select(CollectorRun)
                .where(CollectorRun.collection_run_id == run_id)
                .order_by(CollectorRun.id)
            )
        ).scalars().all()
    print(f"Collection run {run_id}: {run.status}")
    for r in rows:
        print(
            f"  {_SHAPES.get(r.status, '?')} {r.status:9} {r.collector_id:32} "
            f"items {r.items_read}, +{r.rows_inserted} ~{r.rows_updated} -{r.rows_deleted}, "
            f"{r.api_calls} API calls, {r.throttle_waits} throttle waits "
            f"({r.throttle_seconds:.1f}s)"
        )
        if r.skip_reason:
            print(f"      skipped: {r.skip_reason}")
        if r.error:
            print(f"      error: {r.error}")
    return 1 if any(r.status == "failed" for r in rows) or run.status == "failed" else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=settings.log_level)
    if args.list:
        return _list()
    if not args.collector_ids and not args.all:
        _parser().print_usage(sys.stderr)
        print("Name a collector id, or use --all or --list.", file=sys.stderr)
        return 2
    try:
        return asyncio.run(_run(None if args.all else args.collector_ids))
    except UnknownCollectorError as exc:
        print(exc.args[0], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
