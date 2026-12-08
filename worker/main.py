"""Worker entrypoint.

Waits until the API has migrated the database to the head revision
(``shared.migrate.wait_for_schema``), then starts the scheduler
(``worker.scheduler``): a daily tick at the configured time in the tenant time zone that queues whichever collectors are due (a full
run on the weekly day by default), and a loop that runs queued requests — from
the schedule and from the ``Run`` buttons — one collection at a time.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from shared.config import settings
from shared.db import SessionLocal
from shared.migrate import wait_for_schema
from worker.scheduler import WorkerScheduler

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("worker")


async def main() -> None:
    worker = WorkerScheduler(SessionLocal)
    stopping = asyncio.Event()

    def _stop() -> None:
        stopping.set()
        worker.stop()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _stop)
        except (NotImplementedError, RuntimeError):  # pragma: no cover - Windows
            pass
    logger.info("Worker started (env=%s)", settings.app_env)
    # The API applies migrations when it starts; don't touch the tables until
    # it has (there is no depends_on in Azure Container Apps).
    if await wait_for_schema(SessionLocal, stop=stopping):
        await worker.run()
    logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
