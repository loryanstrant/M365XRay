"""Builders for synthetic Microsoft Graph responses, and a fake Graph to serve them.

The shapes follow the Graph documentation:

* collections: ``{"value": [...], "@odata.nextLink": ...}`` (paging);
* delta: the same, with ``@odata.deltaLink`` on the last page and
  ``"@removed": {"reason": ...}`` on deleted objects;
* errors: ``{"error": {"code", "message", "innerError": {...}}}``, with
  ``Retry-After`` (seconds) on ``429`` and, sometimes, ``503``;
* ``$batch``: ``{"responses": [{"id", "status", "headers", "body"}]}`` — the
  envelope is ``200`` even when individual items failed or were throttled.

Use them to unit-test transforms (pure functions over these dicts) and, through
:class:`FakeGraph`, the fetch side of a collector. Everything is fictional.

Example::

    fake = FakeGraph()
    fake.add("GET", "/v1.0/users", *paged(users, f"{GRAPH_V1}/users", page_size=2))
    fake.add("GET", "/v1.0/groups", throttled(retry_after=3), page(groups))
    async with fake.client() as http:
        ...
    fake.assert_all_consumed()
"""
from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from typing import Any, Union

import httpx

GRAPH_HOST = "graph.microsoft.com"
GRAPH_ROOT = f"https://{GRAPH_HOST}"
GRAPH_V1 = f"{GRAPH_ROOT}/v1.0"
GRAPH_BETA = f"{GRAPH_ROOT}/beta"

#: A fixed, fictional request id so error bodies are deterministic.
FAKE_REQUEST_ID = "00000000-0000-0000-0000-00000000c0de"

#: What a scripted response can be: a JSON body (served as 200), a ready-made
#: ``httpx.Response``, or a callable taking the request and returning either.
ResponseSpec = Union[dict, list, httpx.Response, Callable[[httpx.Request], Any]]


# --- collections and paging -------------------------------------------------


def page(
    items: Iterable[dict],
    *,
    next_link: str | None = None,
    delta_link: str | None = None,
    count: int | None = None,
    context: str | None = None,
) -> dict:
    """One collection page, with the optional OData annotations Graph adds."""
    body: dict[str, Any] = {}
    if context is not None:
        body["@odata.context"] = context
    if count is not None:
        body["@odata.count"] = count
    body["value"] = list(items)
    if next_link is not None:
        body["@odata.nextLink"] = next_link
    if delta_link is not None:
        body["@odata.deltaLink"] = delta_link
    return body


def empty_page(**annotations: Any) -> dict:
    """A collection with no items (an empty tenant, or a filter that matched nothing)."""
    return page([], **annotations)


def _with_query(url: str, name: str, value: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}{name}={value}"


def _chunks(items: Sequence[dict], size: int) -> list[list[dict]]:
    if size < 1:
        raise ValueError("page_size must be at least 1")
    return [list(items[i : i + size]) for i in range(0, len(items), size)] or [[]]


def paged(
    items: Sequence[dict],
    url: str,
    *,
    page_size: int = 100,
    token_param: str = "$skiptoken",
) -> list[dict]:
    """Split ``items`` into pages chained by ``@odata.nextLink``.

    ``url`` is the collection URL the client first asked for; each next link is
    that URL plus an opaque ``$skiptoken`` (as Graph does). No items gives one
    empty page.
    """
    chunks = _chunks(items, page_size)
    pages = []
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        pages.append(
            page(chunk, next_link=None if last else _with_query(url, token_param, f"page{i + 2}"))
        )
    return pages


def delta_pages(
    items: Sequence[dict],
    url: str,
    *,
    page_size: int = 100,
    delta_token: str = "delta-token-1",
) -> list[dict]:
    """A delta round: pages chained by ``nextLink``, the last carrying ``deltaLink``.

    Save the ``deltaLink`` and call it next time to get only the changes; serve
    the next round with another ``delta_pages`` (using :func:`removed` items for
    deletions).
    """
    pages = paged(items, url, page_size=page_size)
    base = url.split("?", 1)[0]
    pages[-1]["@odata.deltaLink"] = _with_query(base, "$deltatoken", delta_token)
    return pages


def removed(object_id: str, reason: str = "changed") -> dict:
    """A delta item for an object removed from the collection.

    Graph uses ``"changed"`` (soft-deleted, restorable) and ``"deleted"``
    (permanently gone).
    """
    return {"id": object_id, "@removed": {"reason": reason}}


def next_link(body: dict) -> str | None:
    return body.get("@odata.nextLink")


def delta_link(body: dict) -> str | None:
    return body.get("@odata.deltaLink")


# --- errors, throttling -------------------------------------------------------


def error_body(code: str, message: str) -> dict:
    """The JSON error body Graph returns."""
    return {
        "error": {
            "code": code,
            "message": message,
            "innerError": {
                "date": "2026-01-01T00:00:00",
                "request-id": FAKE_REQUEST_ID,
                "client-request-id": FAKE_REQUEST_ID,
            },
        }
    }


def error(
    status: int,
    code: str,
    message: str,
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """An error response, e.g. ``error(403, "Authorization_RequestDenied", "...")``."""
    return httpx.Response(status, json=error_body(code, message), headers=headers)


def throttled(retry_after: int | None = 1) -> httpx.Response:
    """``429 Too Many Requests`` with ``Retry-After`` in seconds (``None`` omits it)."""
    headers = {} if retry_after is None else {"Retry-After": str(retry_after)}
    return error(
        429,
        "TooManyRequests",
        "Too many requests. Retry after the period in the Retry-After header.",
        headers=headers,
    )


def unavailable(retry_after: int | None = None) -> httpx.Response:
    """``503 Service Unavailable``, optionally with ``Retry-After``."""
    headers = {} if retry_after is None else {"Retry-After": str(retry_after)}
    return error(
        503,
        "serviceNotAvailable",
        "The service is temporarily unavailable.",
        headers=headers,
    )


def not_found(message: str = "Resource not found.") -> httpx.Response:
    return error(404, "Request_ResourceNotFound", message)


def forbidden(message: str = "Insufficient privileges to complete the operation.") -> httpx.Response:
    """What Graph returns when the app lacks a permission (a collector skips on this)."""
    return error(403, "Authorization_RequestDenied", message)


# --- $batch -----------------------------------------------------------------------


def batch_item(
    request_id: str,
    status: int = 200,
    body: Any = None,
    *,
    headers: dict[str, str] | None = None,
) -> dict:
    """One entry of a ``$batch`` response."""
    item: dict[str, Any] = {"id": str(request_id), "status": status}
    item["headers"] = {"Content-Type": "application/json", **(headers or {})}
    if body is not None:
        item["body"] = body
    return item


def batch_throttled_item(request_id: str, retry_after: int = 1) -> dict:
    """A throttled item inside an otherwise successful ``$batch``."""
    return batch_item(
        request_id,
        429,
        error_body("TooManyRequests", "Too many requests."),
        headers={"Retry-After": str(retry_after)},
    )


def batch_error_item(request_id: str, status: int, code: str, message: str) -> dict:
    return batch_item(request_id, status, error_body(code, message))


def batch_response(*items: dict) -> dict:
    """A ``$batch`` envelope. Graph may return items in any order."""
    return {"responses": list(items)}


def batch_requests(request: httpx.Request) -> list[dict]:
    """The sub-requests of a ``$batch`` request sent to the fake."""
    return json.loads(request.content or b"{}").get("requests", [])


def batch_handler(
    per_item: Callable[[dict], dict],
) -> Callable[[httpx.Request], dict]:
    """Build a ``$batch`` responder from a per-sub-request function.

    ``per_item(sub_request)`` returns a :func:`batch_item` (its ``id`` is filled
    in from the sub-request when missing). Use it to make some items succeed
    and others fail or throttle — a *partial* batch.
    """

    def _respond(request: httpx.Request) -> dict:
        out = []
        for sub in batch_requests(request):
            item = dict(per_item(sub))
            item.setdefault("id", sub["id"])
            out.append(item)
        return batch_response(*out)

    return _respond


# --- fake auth and fake Graph ------------------------------------------------------


class StaticAuth:
    """Stand-in for ``worker.graph.GraphAuth``: no MSAL, a fixed fake token."""

    def __init__(self, token: str = "fake-token") -> None:
        self._token = token
        self.calls = 0

    async def token(self, scopes: list[str] | None = None) -> str:
        self.calls += 1
        return self._token


def _key(method: str, url: str) -> tuple[str, str, str]:
    """Route key: (METHOD, host, path). A bare path means Graph, v1.0 by default."""
    parsed = httpx.URL(url)
    host = parsed.host or GRAPH_HOST
    path = parsed.path if parsed.host else url.split("?", 1)[0]
    if not parsed.host and not (path.startswith("/v1.0/") or path.startswith("/beta/")):
        path = "/v1.0/" + path.lstrip("/")
    return method.upper(), host, path


class FakeGraph:
    """A scripted Graph served through ``httpx.MockTransport``.

    Routes match on method, host and path — not the query string — so the first
    request and every ``nextLink`` / ``deltaLink`` follow-up to the same
    collection take the queued responses in order. A request with nothing
    scripted (or nothing left) fails the test with an ``AssertionError``.
    """

    def __init__(self) -> None:
        self._routes: dict[tuple[str, str, str], deque[ResponseSpec]] = {}
        self._sticky: dict[tuple[str, str, str], ResponseSpec] = {}
        #: Every request received, in order.
        self.requests: list[httpx.Request] = []
        #: Delays a patched ``asyncio.sleep`` was asked for (see the
        #: ``graph_client`` fixture in ``tests/conftest.py``).
        self.sleeps: list[float] = []

    # -- scripting ---------------------------------------------------------
    def add(self, method: str, url: str, *responses: ResponseSpec) -> "FakeGraph":
        """Queue ``responses`` for ``method url``; each is served once, in order."""
        if not responses:
            raise ValueError("add() needs at least one response")
        self._routes.setdefault(_key(method, url), deque()).extend(responses)
        return self

    def always(self, method: str, url: str, response: ResponseSpec) -> "FakeGraph":
        """Serve ``response`` for every ``method url`` once its queue is empty."""
        self._sticky[_key(method, url)] = response
        return self

    def batch(self, *responses: ResponseSpec) -> "FakeGraph":
        """Queue responses for ``POST /v1.0/$batch``."""
        return self.add("POST", "/v1.0/$batch", *responses)

    # -- serving -------------------------------------------------------------
    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method.upper(), request.url.host, request.url.path)
        queue = self._routes.get(key)
        if queue:
            spec = queue.popleft()
        elif key in self._sticky:
            spec = self._sticky[key]
        else:
            raise AssertionError(f"FakeGraph: unscripted request {request.method} {request.url}")
        if callable(spec) and not isinstance(spec, httpx.Response):
            spec = spec(request)
        if isinstance(spec, httpx.Response):
            return spec
        return httpx.Response(200, json=spec)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self, **kwargs: Any) -> httpx.AsyncClient:
        """An ``httpx.AsyncClient`` that talks to this fake."""
        return httpx.AsyncClient(transport=self.transport, **kwargs)

    # -- inspection ------------------------------------------------------------
    def calls(self, method: str | None = None, url: str | None = None) -> list[httpx.Request]:
        """Requests received, optionally filtered by method and URL path."""
        if url is None:
            return [r for r in self.requests if method is None or r.method == method.upper()]
        m, host, path = _key(method or "GET", url)
        return [
            r
            for r in self.requests
            if r.url.host == host
            and r.url.path == path
            and (method is None or r.method == m)
        ]

    def pending(self) -> dict[str, int]:
        """Scripted responses not yet served, by ``"METHOD host/path"``."""
        return {f"{m} {h}{p}": len(q) for (m, h, p), q in self._routes.items() if q}

    def assert_all_consumed(self) -> None:
        left = self.pending()
        assert not left, f"FakeGraph: scripted responses never requested: {left}"
