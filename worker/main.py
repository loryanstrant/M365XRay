"""Worker entrypoint.

Phase 0 scaffold: starts the scheduler and keeps the container alive, so the
compose stack has its final shape from the start. There are no collectors yet —
the collector framework (issue #5) registers them and the scheduler (issue #6)
adds the weekly run, per-collector overrides and ``Run now``.
"""
from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from shared.config import settings

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("worker")


async def main() -> None:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.start()
    logger.info(
        "Worker started (env=%s). No collectors are registered yet; nothing is scheduled.",
        settings.app_env,
    )
    stop = asyncio.Event()
    try:
        await stop.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):  # pragma: no cover
        logger.info("Worker shutting down")
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(main())
