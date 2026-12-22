"""Stream a Graph usage report CSV and read it a record at a time (efficiency row A8).

``GraphClient.download_report`` returns the whole file as one string, which at 330,000 users is
100 to 300 MB for the biggest reports, and the parsers then hold it again as a list of dicts. This
module does the same request (the report function answers ``302`` to a pre-authenticated download
URL, retried on 429/503/504 and followed without credentials) but hands the body over in
chunks, and :func:`csv_records` turns the chunks into CSV records without ever holding the file.

It uses the client's report call (:meth:`GraphClient.report_call`: retries, the ``reports``
limit family, the retry counters) and its download retry policy, so it behaves as
``download_report`` does. A download that fails before any of the file has been handed on is tried
again; one that breaks part-way is not, because starting again would repeat what was already read.
"""
from __future__ import annotations

import codecs
import csv
import io
from collections.abc import AsyncIterator
from typing import Any

import httpx

from worker.graph import (
    REPORT_DOWNLOAD_RETRIES,
    GraphError,
    _REDIRECT_STATUSES,
    _json_or_text,
    classify_error,
)


async def stream_report(graph: Any, url: str, *, params: dict[str, Any] | None = None) -> AsyncIterator[str]:
    """Yield a report's text in chunks (BOM removed). Errors are those of ``download_report``."""
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    resp = await graph.report_call(url, params=params)
    if resp.status_code not in _REDIRECT_STATUSES:
        yield decoder.decode(resp.content, final=True)  # a direct 200: already read by the client
        return
    location = resp.headers["Location"]
    for attempt in range(REPORT_DOWNLOAD_RETRIES + 1):
        started = False
        failed: httpx.Response | None = None
        graph._count_call()
        try:
            async with graph._client.stream("GET", location) as dl:
                if dl.status_code >= 400:
                    await dl.aread()
                    failed = dl
                else:
                    async for chunk in dl.aiter_bytes():
                        started = True
                        text = decoder.decode(chunk)
                        if text:
                            yield text
        except httpx.TransportError as exc:
            if not started and await graph.retry_report_download(attempt, error=exc):
                continue
            raise GraphError(f"network error downloading report: {exc}") from exc
        if failed is not None:
            if await graph.retry_report_download(
                attempt, status=failed.status_code, retry_after=failed.headers.get("Retry-After")
            ):
                continue
            raise classify_error(failed.status_code, _json_or_text(failed), url=location)
        tail = decoder.decode(b"", final=True)
        if tail:
            yield tail
        return
    raise GraphError("exhausted retries")  # pragma: no cover


async def csv_records(chunks: AsyncIterator[str]) -> AsyncIterator[list[str]]:
    """Yield each CSV record (a list of cells) from text chunks of any size.

    A record can span lines when a quoted cell holds a newline, so lines are joined until the
    quote count is even (a doubled quote counts twice).
    """
    rest = ""
    pending = ""
    async for chunk in chunks:
        rest += chunk
        *lines, rest = rest.split("\n")
        for line in lines:
            pending += line + "\n"
            if pending.count('"') % 2 == 0:
                for record in csv.reader(io.StringIO(pending)):
                    yield record
                pending = ""
    pending += rest
    if pending.strip():
        for record in csv.reader(io.StringIO(pending)):
            yield record
