"""Stream a Graph usage report CSV and read it a record at a time (efficiency row A8).

``GraphClient.download_report`` returns the whole file as one string, which at 330,000 users is
100 to 300 MB for the biggest reports, and the parsers then hold it again as a list of dicts. This
module does the same request (the report function answers ``302`` to a pre-authenticated download
URL, retried on 429/503/504 and followed once without credentials) but hands the body over in
chunks, and :func:`csv_records` turns the chunks into CSV records without ever holding the file.

``worker/graph.py`` isn't changed (it belongs to the plumbing work), so this uses the client's
own request path (``_send``, the host gate, the retry counters). If ``GraphClient`` later grows a
streaming download, this module is the one place to switch over.
"""
from __future__ import annotations

import codecs
import csv
import io
from collections.abc import AsyncIterator
from typing import Any

import httpx

from worker.graph import (
    GRAPH_BASE,
    GraphError,
    GraphThrottledError,
    _RETRY_STATUSES,
    _json_or_text,
    _short,
    backoff_delay,
    classify_error,
    parse_retry_after,
)


async def stream_report(graph: Any, url: str, *, params: dict[str, Any] | None = None) -> AsyncIterator[str]:
    """Yield a report's text in chunks (BOM removed). Errors are those of ``download_report``."""
    if not url.startswith("http"):
        url = f"{GRAPH_BASE}{url if url.startswith('/') else '/' + url}"
    gate = graph._gate(url)
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    for attempt in range(graph._max_retries + 1):
        try:
            resp = await graph._send(
                "GET", url, params=params, json_body=None,
                headers={"Accept": "text/csv, application/octet-stream, */*"})
        except httpx.TransportError as exc:
            if attempt >= graph._max_retries:
                raise GraphError(f"network error calling {_short(url)}: {exc}") from exc
            await graph._sleep(backoff_delay(attempt))
            continue
        if resp.status_code in _RETRY_STATUSES:
            if attempt >= graph._max_retries:
                err = classify_error(resp.status_code, _json_or_text(resp), url=url)
                raise GraphThrottledError(str(err), status=resp.status_code, code=err.code)
            delay = parse_retry_after(resp.headers.get("Retry-After"))
            await graph._wait(backoff_delay(attempt) if delay is None else delay, gate=gate)
            continue
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location:
                raise GraphError(f"report redirect without a Location from {_short(url)}")
            graph._count_call()
            try:
                async with graph._client.stream("GET", location) as dl:
                    if dl.status_code >= 400:
                        await dl.aread()
                        raise classify_error(dl.status_code, _json_or_text(dl), url=location)
                    async for chunk in dl.aiter_bytes():
                        text = decoder.decode(chunk)
                        if text:
                            yield text
            except httpx.TransportError as exc:
                raise GraphError(f"network error downloading report: {exc}") from exc
            tail = decoder.decode(b"", final=True)
            if tail:
                yield tail
            return
        if resp.status_code >= 400:
            raise classify_error(resp.status_code, _json_or_text(resp), url=url)
        yield decoder.decode(resp.content, final=True)  # a direct 200: already read by the client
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
