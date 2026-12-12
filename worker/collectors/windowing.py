"""A sliding window of concurrent jobs: as one finishes the next starts.

Replaces "run a chunk with ``asyncio.gather`` and wait for the slowest": a slow job holds
only its own slot, so the window stays full. Used by Power Platform (environments) and
Power BI (scan batches). No imports from the rest of the worker.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any


async def sliding_window(
    items: Iterable[Any],
    work: Callable[[Any], Awaitable[Any]],
    on_result: Callable[[int, Any, Any], Awaitable[None]],
    *,
    limit: int,
) -> None:
    """Run ``work(item)`` for every item with at most ``limit`` in flight.

    ``on_result(index, item, outcome)`` runs in the caller's task as each job finishes
    (so it can safely touch shared state); ``outcome`` is the return value, or the
    exception instance if the job raised one. If ``on_result`` raises, the jobs still
    in flight are cancelled and the error propagates.
    """
    source = iter(enumerate(items))
    pending: dict[asyncio.Future, tuple[int, Any]] = {}

    async def run(item: Any) -> Any:
        try:
            return await work(item)
        except Exception as exc:  # noqa: BLE001 - handed to on_result
            return exc

    def fill() -> None:
        while len(pending) < max(1, limit):
            nxt = next(source, None)
            if nxt is None:
                return
            pending[asyncio.ensure_future(run(nxt[1]))] = nxt

    try:
        fill()
        while pending:
            done, _ = await asyncio.wait(list(pending), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                index, item = pending.pop(task)
                await on_result(index, item, task.result())
            fill()
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
