"""Worker entrypoint.

Starts the scheduler (``worker.scheduler``): a daily tick at the configured
time in the tenant time zone that queues whichever collectors are due (a full
run on the weekly day by default), and a loop that runs queued requests — from
the schedule and from the ``Run`` buttons — one collection at a time.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from shared.config import settings
from shared.db import SessionLocal
from worker.scheduler import WorkerScheduler

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("worker")


async def main() -> None:
    worker = WorkerScheduler(SessionLocal)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except (NotImplementedError, RuntimeError):  # pragma: no cover - Windows
            pass
    logger.info("Worker started (env=%s)", settings.app_env)
    await worker.run()
    logger.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
