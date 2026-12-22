"""Async Microsoft Graph client (app-only / client credentials).

What it does for every collector (checked against Microsoft Learn on
2026-12-08 — see ``DECISIONS.md``):

* **Tokens** via MSAL client credentials (MSAL caches them between calls).
* **Paging**: follows ``@odata.nextLink`` verbatim (the link already carries the
  query string; it is never rebuilt), re-sending custom headers such as
  ``ConsistencyLevel`` on every page because Graph does not carry them over.
* **Throttling**: ``429`` and ``503``/``504`` are retried, honouring
  ``Retry-After`` (seconds or an HTTP date) and falling back to exponential
  backoff with jitter. A throttled response also pauses every other request to
  the same host until the wait is over, because Graph throttles the *app*, so
  firing more requests during the wait only lengthens it.
* **Per-host concurrency**: one semaphore per API host (``HOST_CONCURRENCY``).
* **Limit families** (``RATE_FAMILIES``): Graph paths with their own service
  limit (Teams: about 30 requests a second per app per tenant) are paced
  client-side with a token bucket, counting every item of a ``$batch``
  because Microsoft does. A throttle on a family pauses that family only, so
  other Graph traffic keeps flowing.
* **``$batch``**: at most 20 requests per batch; each item is throttled on its
  own, so throttled items (``429`` inside a ``200`` batch) are retried in a new
  batch after the longest ``Retry-After``. ``dependsOn`` chains stay together.
  Whole-batch retries and item retries share one attempt budget (no nesting).
* **Timeouts**: token acquisition gives up after ``TOKEN_TIMEOUT_SECONDS``;
  HTTP calls after the client's ``timeout``.
* **Delta**: follows ``nextLink`` until ``deltaLink``; ``410 Gone`` or an expired
  token (``syncStateNotFound`` …) restarts with a full sync and says so.
* **Skip detection**: a missing permission or missing licence raises
  :class:`GraphPermissionError` / :class:`GraphLicenceError`, which the
  collector runner records as *skipped with a reason*, not *failed*.
* **Telemetry**: API calls, throttling waits and seconds waited are counted
  into the :class:`GraphStats` of the collector currently running
  (:data:`current_stats`, a context variable set by the runner).
"""
from __future__ import annotations

import asyncio
import contextvars
import email.utils
import logging
import random
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
import msal

from worker import powerplatform_client as _pp

logger = logging.getLogger("worker.graph")

GRAPH_HOST = "graph.microsoft.com"
GRAPH_BASE = "https://graph.microsoft.com/v1.0"
GRAPH_BETA = "https://graph.microsoft.com/beta"
_DEFAULT_SCOPE = ["https://graph.microsoft.com/.default"]
_MAX_RETRIES = 6
_MAX_BACKOFF_SECONDS = 60.0
# Never wait longer than this for one Retry-After, whatever the server says.
_MAX_RETRY_AFTER_SECONDS = 300.0
#: Graph's documented limit on requests in one JSON batch.
BATCH_LIMIT = 20
_RETRY_STATUSES = frozenset({429, 503, 504})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
#: Retries of a usage report's pre-authenticated download URL (#226). Only the
#: download is retried, never the report call, which has a small limit of its own.
#: The URL lasts "a few minutes", so a wait before a retry is capped well inside that.
REPORT_DOWNLOAD_RETRIES = 2
_REPORT_DOWNLOAD_MAX_WAIT_SECONDS = 30.0
#: Hard stop for one token request to Entra ID, so a hung sign-in can't block a
#: collector for ever. MSAL's own HTTP calls time out sooner.
TOKEN_TIMEOUT_SECONDS = 90.0
TOKEN_HTTP_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class RateFamily:
    """Graph paths that share one Microsoft service limit, paced client-side.

    ``paths`` are regular expressions matched (case-insensitively) against the
    path after the version segment, e.g. ``/teams/{id}/installedApps``. ``rate``
    is requests a second; ``burst`` is how many may go at once from idle.
    """

    name: str
    rate: float
    burst: int
    paths: tuple[str, ...]


#: Limit families, first match wins. Microsoft counts every request inside a
#: ``$batch`` against these limits, so batch items are paced one by one. Teams:
#: about 30 requests a second per app per tenant for team, channel, installed-app
#: and permission-grant reads (throttling-limits, Microsoft Teams service limits);
#: 25 leaves headroom. One shared family is the conservative reading; split a row
#: into several when a limit is known to be separate. Reports: usage reports are
#: throttled apart from the rest of Graph, per tenant across every app (#224), so
#: a report 429 pauses report calls only. Its pacing is set so it never binds (a
#: run makes a few dozen report calls; sharing activity paces itself far slower);
#: the family exists for the pause. Other Graph paths are not paced.
RATE_FAMILIES: tuple[RateFamily, ...] = (
    # Channel messages have their own, lower limit: 20 a second per app per tenant, about
    # 83% of it sustained. Listed first, because the Teams paths below match them too.
    RateFamily(
        name="channel_messages", rate=16.0, burst=16,
        paths=(r"/teams/[^/]+/channels/[^/]+/messages(/|$)",),
    ),
    RateFamily(
        name="teams",
        rate=25.0,
        burst=25,
        paths=(
            r"/teams(/|$)",
            r"/chats(/|$)",
            r"/users/[^/]+/teamwork(/|$)",
            r"/appcatalogs/teamsapps(/|$)",
        ),
    ),
    RateFamily(name="reports", rate=5.0, burst=20, paths=(r"/reports(/|$)",)),
)

#: Concurrent requests per API host. Graph's identity limits are resource units
#: per app+tenant per 10 s (8,000 for tenants over 500 users) and a global
#: 130,000 requests per 10 s per app; 15 in flight stays well inside both while
#: Retry-After handling absorbs the rest. Power BI's scanner allows 16
#: concurrent getInfo calls; the Power Platform API publishes no figure, so it
#: starts low. Hosts not listed get ``_DEFAULT_HOST_CONCURRENCY``.
HOST_CONCURRENCY: dict[str, int] = {
    GRAPH_HOST: 15,
    "api.powerbi.com": 8,
    "api.fabric.microsoft.com": 8,
    "api.powerplatform.com": 4,
}
_DEFAULT_HOST_CONCURRENCY = 4

#: Token scope for hosts that are not Graph: the client asks the same app
#: registration for a token for that resource (client credentials). Hosts not
#: listed get the Graph token.
HOST_SCOPES: dict[str, list[str]] = dict(_pp.HOST_SCOPES)

#: Graph error codes that mean the tenant lacks a licence (e.g. sign-in
#: activity without Entra ID P1/P2) rather than the app lacking a permission.
LICENCE_ERROR_CODES = frozenset(
    {
        "Authentication_RequestFromNonPremiumTenantOrB2CTenant",
        "Authentication_RequestFromUnsupportedUserRole",
        "Forbidden_LicenseRequired",
        "LicenseRequired",
        "TenantNotLicensed",
    }
)
_LICENCE_WORDS = ("premium license", "license is required", "licence", "not licensed",
                  "requires a license", "p1 or p2", "valid license")
#: Codes that mean the delta token is no longer usable: start a full sync.
DELTA_RESYNC_CODES = frozenset(
    {"syncStateNotFound", "resyncRequired", "SyncStateInvalid", "badRequest_ExpiredSyncState"}
)


class GraphError(RuntimeError):
    """Raised when Graph returns an unrecoverable error."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class GraphAuthError(GraphError):
    """Raised when a client-credentials token cannot be acquired."""


class GraphPermissionError(GraphError):
    """The app registration lacks a permission for this call (403/401)."""


class GraphLicenceError(GraphError):
    """The tenant lacks the licence this data needs (e.g. Entra ID P1/P2)."""


class GraphThrottledError(GraphError):
    """Still throttled after every retry."""


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------
@dataclass
class GraphStats:
    """Counters for one collector run (or one client, when no run is active)."""

    api_calls: int = 0
    batch_items: int = 0
    throttle_waits: int = 0
    throttle_seconds: float = 0.0
    retries: int = 0
    #: Waits to keep a limit family under its rate (pacing, not throttling).
    paced_waits: int = 0
    paced_seconds: float = 0.0

    def add_wait(self, seconds: float) -> None:
        self.throttle_waits += 1
        self.throttle_seconds += max(0.0, seconds)

    def add_pace(self, seconds: float) -> None:
        self.paced_waits += 1
        self.paced_seconds += max(0.0, seconds)


#: The stats of the collector currently running. The runner sets it per
#: collector; tasks a collector spawns inherit it.
current_stats: contextvars.ContextVar[GraphStats | None] = contextvars.ContextVar(
    "graph_current_stats", default=None
)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class GraphAuth:
    """Acquires app-only Graph tokens using MSAL (with MSAL's token cache)."""

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        *,
        timeout: float = TOKEN_TIMEOUT_SECONDS,
        app: Any = None,
    ) -> None:
        self._timeout = timeout
        self._app = app if app is not None else msal.ConfidentialClientApplication(
            client_id,
            authority=f"https://login.microsoftonline.com/{tenant_id}",
            client_credential=client_secret,
            timeout=TOKEN_HTTP_TIMEOUT_SECONDS,
        )

    async def token(self, scopes: list[str] | None = None) -> str:
        """Return a valid access token (cached by MSAL between calls).

        Gives up after ``timeout`` seconds with :class:`GraphAuthError`. The
        worker thread can't be stopped, but MSAL's HTTP timeout ends it soon after.
        """
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    self._app.acquire_token_for_client, scopes=scopes or _DEFAULT_SCOPE
                ),
                timeout=self._timeout,
            )
        except TimeoutError as exc:
            raise GraphAuthError(
                f"Entra ID didn't issue a token within {self._timeout:g} seconds; "
                "the sign-in service may be unreachable from this host."
            ) from exc
        token = result.get("access_token")
        if not token:
            raise GraphAuthError(
                result.get("error_description")
                or result.get("error")
                or "token acquisition failed"
            )
        return token


# ---------------------------------------------------------------------------
# Helpers (pure, unit-tested)
# ---------------------------------------------------------------------------
def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Seconds to wait from a ``Retry-After`` value (delta-seconds or HTTP date)."""
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - (now or datetime.now(timezone.utc))).total_seconds()
    return min(max(0.0, seconds), _MAX_RETRY_AFTER_SECONDS)


def backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter, for responses without ``Retry-After``."""
    return min(2.0**attempt, _MAX_BACKOFF_SECONDS) + random.random()


def report_download_delay(
    attempt: int, status: int | None, retry_after: str | None = None
) -> float | None:
    """Seconds to wait before downloading a report again, or ``None`` to give up.

    ``status`` is ``None`` for a network error. Network errors, ``429`` and ``5xx``
    are retried, at most :data:`REPORT_DOWNLOAD_RETRIES` times; anything else is final.
    """
    if attempt >= REPORT_DOWNLOAD_RETRIES:
        return None
    if status is not None and status != 429 and status < 500:
        return None
    delay = parse_retry_after(retry_after)
    if delay is None:
        delay = backoff_delay(attempt)
    return min(delay, _REPORT_DOWNLOAD_MAX_WAIT_SECONDS)


def _error_parts(body: Any) -> tuple[str | None, str]:
    """(code, message) from a Graph error body, including the inner error code."""
    if not isinstance(body, dict):
        return None, str(body or "")[:500]
    err = body.get("error")
    if not isinstance(err, dict):
        return None, str(body)[:500]
    code = err.get("code") or None
    inner = err.get("innerError") or err.get("innererror") or {}
    inner_code = inner.get("code") if isinstance(inner, dict) else None
    message = str(err.get("message") or "")
    # Prefer the more specific inner code when the outer one is generic.
    if inner_code and (not code or code in {"Forbidden", "BadRequest", "accessDenied"}):
        if not str(inner_code).isdigit():
            code = inner_code
    return code, message


def classify_error(status: int, body: Any, *, url: str = "") -> GraphError:
    """Turn a Graph error response into the right exception type."""
    code, message = _error_parts(body)
    text = f"Graph {status}{f' {code}' if code else ''}: {message or 'no detail'}"
    if url:
        text += f" ({_short(url)})"
    lowered = message.lower()
    if code in LICENCE_ERROR_CODES or (
        status in (400, 401, 403) and any(w in lowered for w in _LICENCE_WORDS)
    ):
        return GraphLicenceError(text, status=status, code=code)
    if status in (401, 403):
        return GraphPermissionError(text, status=status, code=code)
    return GraphError(text, status=status, code=code)


def _short(url: str) -> str:
    parts = urlsplit(url)
    return parts.path or url


def _json_or_text(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return resp.text[:500]


def relative_graph_url(url: str) -> str:
    """The URL a ``$batch`` item needs: relative to the version segment."""
    for base in (GRAPH_BASE, GRAPH_BETA):
        if url.startswith(base):
            url = url[len(base):]
            break
    return url if url.startswith("/") else f"/{url}"


def graph_path(url: str) -> str | None:
    """The path of a Graph URL after ``/v1.0`` or ``/beta`` (no query).

    Relative URLs (as in ``$batch`` items) are taken as Graph paths. A URL on
    another host gives ``None``.
    """
    parts = urlsplit(url)
    if parts.netloc and (parts.hostname or "").lower() != GRAPH_HOST:
        return None
    path = parts.path or "/"
    if not path.startswith("/"):
        path = f"/{path}"
    lowered = path.lower()
    for prefix in ("/v1.0/", "/beta/"):
        if lowered.startswith(prefix):
            return path[len(prefix) - 1:]
    return path


def limit_family(
    url: str, families: Sequence[RateFamily] = RATE_FAMILIES
) -> RateFamily | None:
    """The limit family a Graph URL belongs to, or ``None`` (not paced)."""
    path = graph_path(url)
    if path is None:
        return None
    for family in families:
        if any(re.match(p, path, re.IGNORECASE) for p in family.paths):
            return family
    return None


# ---------------------------------------------------------------------------
# Batch types
# ---------------------------------------------------------------------------
@dataclass
class BatchRequest:
    """One request inside a JSON batch. ``url`` may be relative or absolute."""

    id: str
    url: str
    method: str = "GET"
    headers: dict[str, str] | None = None
    body: Any = None
    depends_on: list[str] | None = None

    def to_json(self, *, keep_depends_on: set[str] | None = None) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": self.id,
            "method": self.method,
            "url": relative_graph_url(self.url),
        }
        headers = dict(self.headers or {})
        if self.body is not None:
            item["body"] = self.body
            headers.setdefault("Content-Type", "application/json")
        if headers:
            item["headers"] = headers
        deps = [d for d in (self.depends_on or []) if keep_depends_on is None or d in keep_depends_on]
        if deps:
            item["dependsOn"] = deps
        return item


@dataclass
class BatchResponse:
    id: str
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def header(self, name: str) -> str | None:
        lowered = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lowered:
                return value
        return None

    def error(self) -> GraphError:
        return classify_error(self.status, self.body)


def chunk_batch_requests(
    requests: Sequence[BatchRequest], limit: int = BATCH_LIMIT
) -> list[list[BatchRequest]]:
    """Split requests into batches of at most ``limit``.

    Requests linked by ``dependsOn`` must travel in the same batch, so they are
    grouped first (connected components); a group larger than ``limit`` is an
    error. Groups are packed in their original order.
    """
    ids = [r.id for r in requests]
    if len(set(i.lower() for i in ids)) != len(ids):
        raise ValueError("batch request ids must be unique (case-insensitive)")
    by_id = {r.id: r for r in requests}
    parent = {r.id: r.id for r in requests}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in requests:
        for dep in r.depends_on or []:
            if dep not in by_id:
                raise ValueError(f"batch request {r.id!r} depends on unknown id {dep!r}")
            parent[find(r.id)] = find(dep)

    groups: dict[str, list[BatchRequest]] = {}
    for r in requests:
        groups.setdefault(find(r.id), []).append(r)

    batches: list[list[BatchRequest]] = []
    current: list[BatchRequest] = []
    for group in groups.values():
        if len(group) > limit:
            raise ValueError(f"a dependsOn chain of {len(group)} requests exceeds {limit}")
        if len(current) + len(group) > limit:
            batches.append(current)
            current = []
        current.extend(group)
    if current:
        batches.append(current)
    return batches


# ---------------------------------------------------------------------------
# Per-host gate: bounded concurrency + shared pause after a throttle
# ---------------------------------------------------------------------------
class HostGate:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.semaphore = asyncio.Semaphore(limit)
        self.resume_at = 0.0  # time.monotonic() before which nobody sends

    def pause(self, seconds: float) -> None:
        self.resume_at = max(self.resume_at, time.monotonic() + seconds)

    def remaining(self) -> float:
        return max(0.0, self.resume_at - time.monotonic())


class FamilyGate:
    """Pacing for one limit family: a token bucket plus a pause after a throttle.

    The bucket is kept as a "theoretical arrival time" (the generic cell rate
    algorithm): :meth:`reserve` books ``n`` slots and says how long to wait for
    them, so each caller sleeps once, however many are queued. Up to ``burst``
    slots are free from idle; after that, one every ``1 / rate`` seconds.
    """

    def __init__(self, family: RateFamily, clock: Callable[[], float] = time.monotonic) -> None:
        self.family = family
        self._clock = clock
        self._interval = 1.0 / max(family.rate, 1e-9)
        self._tolerance = max(family.burst, 1) * self._interval
        self._tat = 0.0
        self.resume_at = 0.0

    def reserve(self, n: int = 1) -> float:
        """Book ``n`` requests; return the seconds to wait before sending them."""
        now = self._clock()
        self._tat = max(self._tat, now) + n * self._interval
        return max(0.0, self._tat - self._tolerance - now)

    def pause(self, seconds: float) -> None:
        """Hold the family for a ``Retry-After``, then resume at the paced rate (no burst)."""
        self.resume_at = max(self.resume_at, self._clock() + seconds)
        self._tat = max(self._tat, self.resume_at + self._tolerance)

    def remaining(self) -> float:
        return max(0.0, self.resume_at - self._clock())


# ---------------------------------------------------------------------------
# Delta sync
# ---------------------------------------------------------------------------
class DeltaSync:
    """Iterate a delta query: ``async for item in client.delta(...)``.

    After the loop, ``delta_link`` holds the link for the next run and
    ``full_sync`` says whether this was a full enumeration (first run, no stored
    link, or the stored link expired) — only then may a collector soft-delete
    objects it did not see. In an incremental round, removals arrive as items
    with an ``@removed`` annotation instead (see :func:`is_removed`).
    """

    def __init__(
        self,
        client: "GraphClient",
        url: str,
        *,
        params: dict[str, Any] | None,
        headers: dict[str, str] | None,
        delta_link: str | None,
    ) -> None:
        self._client = client
        self._url = url
        self._params = params
        self._headers = headers
        self._start_link = delta_link
        self.delta_link: str | None = None
        self.full_sync = delta_link is None
        self.resynced = False
        self.pages = 0

    def __aiter__(self) -> AsyncIterator[dict[str, Any]]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[dict[str, Any]]:
        next_url: str | None = self._start_link or self._url
        next_params = None if self._start_link else self._params
        while next_url:
            try:
                data = await self._client.request(
                    next_url, params=next_params, headers=self._headers
                )
            except GraphError as exc:
                expired = exc.status == 410 or (exc.code in DELTA_RESYNC_CODES)
                if expired and not self.resynced and self.pages == 0:
                    logger.info("Delta token expired (%s); starting a full sync", exc)
                    self.resynced = True
                    self.full_sync = True
                    next_url, next_params = self._url, self._params
                    continue
                raise
            self.pages += 1
            for item in data.get("value", []):
                yield item
            next_url = data.get("@odata.nextLink")
            next_params = None
            if not next_url:
                self.delta_link = data.get("@odata.deltaLink")


def is_removed(item: dict[str, Any]) -> bool:
    """True for a delta item that reports a deletion (``@removed``)."""
    return "@removed" in item


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
Sleep = Callable[[float], Awaitable[None]]


class GraphClient:
    """Async wrapper over Graph (and, with absolute URLs, other Microsoft APIs)."""

    def __init__(
        self,
        auth: Any,
        *,
        concurrency: int | None = None,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep | None = None,
        host_concurrency: dict[str, int] | None = None,
        max_retries: int = _MAX_RETRIES,
        rate_families: Sequence[RateFamily] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._auth = auth
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)
        self._sleep: Sleep = sleep or asyncio.sleep
        self._clock: Callable[[], float] = clock or time.monotonic
        self._limits = dict(HOST_CONCURRENCY)
        if host_concurrency:
            self._limits.update(host_concurrency)
        if concurrency is not None:
            self._limits[GRAPH_HOST] = max(1, concurrency)
        self._gates: dict[str, HostGate] = {}
        self._rate_families: tuple[RateFamily, ...] = tuple(
            RATE_FAMILIES if rate_families is None else rate_families
        )
        self._family_gates: dict[str, FamilyGate] = {}
        self._max_retries = max_retries
        #: Totals for the life of this client, whatever collector is running.
        self.totals = GraphStats()

    async def __aenter__(self) -> "GraphClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def acquire_token(self) -> str:
        """Acquire an app-only token (used by connection tests and the runner)."""
        return await self._auth.token()

    async def token_for(self, scopes: list[str]) -> str:
        """An app-only token for another resource (for example Power BI), from MSAL's cache."""
        return await self._auth.token(scopes=scopes)

    # -- telemetry -------------------------------------------------------
    def _stats(self) -> list[GraphStats]:
        run = current_stats.get()
        return [self.totals, run] if run is not None else [self.totals]

    def _count_call(self, batch_items: int = 0) -> None:
        for s in self._stats():
            s.api_calls += 1
            s.batch_items += batch_items

    def _count_retry(self) -> None:
        for s in self._stats():
            s.retries += 1

    async def _wait(
        self, seconds: float, *, gates: Sequence[HostGate | FamilyGate] = ()
    ) -> None:
        for s in self._stats():
            s.add_wait(seconds)
        for gate in gates:
            gate.pause(seconds)
        await self._sleep(seconds)

    def _gate(self, url: str) -> HostGate:
        host = (urlsplit(url).hostname or GRAPH_HOST).lower()
        gate = self._gates.get(host)
        if gate is None:
            gate = HostGate(self._limits.get(host, _DEFAULT_HOST_CONCURRENCY))
            self._gates[host] = gate
        return gate

    def _family_gate(self, name: str) -> FamilyGate:
        gate = self._family_gates.get(name)
        if gate is None:
            family = next(f for f in self._rate_families if f.name == name)
            gate = FamilyGate(family, self._clock)
            self._family_gates[name] = gate
        return gate

    def _family_of(self, url: str) -> RateFamily | None:
        return limit_family(url, self._rate_families)

    def _families_for(self, urls: Iterable[str]) -> dict[str, int]:
        """How many of ``urls`` fall in each limit family."""
        counts: dict[str, int] = {}
        for url in urls:
            family = self._family_of(url)
            if family is not None:
                counts[family.name] = counts.get(family.name, 0) + 1
        return counts

    def _pause_gates(self, url: str) -> list[HostGate | FamilyGate]:
        """What a throttle on ``url`` pauses: its limit family, else the whole host."""
        family = self._family_of(url)
        return [self._family_gate(family.name)] if family else [self._gate(url)]

    # -- low-level -------------------------------------------------------
    async def _send(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None,
        json_body: Any,
        headers: dict[str, str] | None,
        honour_pause: bool = True,
        families: dict[str, int] | None = None,
    ) -> httpx.Response:
        """Send once: wait out any shared pause, pace limit families, then
        go through the host gate.

        ``families`` counts the requests per limit family this call carries
        (a ``$batch`` passes its items'); by default it is worked out from ``url``.
        """
        gate = self._gate(url)
        if families is None:
            families = self._families_for([url])
        fgates = [(self._family_gate(name), n) for name, n in families.items()]
        pending = 0.0
        if honour_pause:
            pending = max([gate.remaining(), *(f.remaining() for f, _ in fgates)])
        if pending > 0:
            # Another request to this host (or family) was throttled; don't add to the pile.
            for s in self._stats():
                s.add_wait(pending)
            await self._sleep(pending)
        # Pace before taking a host slot, so requests waiting for their family's
        # turn don't hold up other Graph traffic.
        paced = max((f.reserve(n) for f, n in fgates), default=0.0)
        if paced > 0:
            for s in self._stats():
                s.add_pace(paced)
            await self._sleep(paced)
        scopes = HOST_SCOPES.get((urlsplit(url).hostname or "").lower())
        token = await (self._auth.token(scopes) if scopes else self._auth.token())
        all_headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if headers:
            all_headers.update(headers)
        async with gate.semaphore:
            self._count_call()
            return await self._client.request(
                method, url, params=params, json=json_body, headers=all_headers
            )

    async def request(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        method: str = "GET",
        json_body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Call ``url`` with retry on 429/503/504, honouring ``Retry-After``.

        A throttle pauses the URL's limit family if it has one (Teams), else
        every request to the host.
        """
        if not url.startswith("http"):
            url = f"{GRAPH_BASE}{url if url.startswith('/') else '/' + url}"
        pause_gates = self._pause_gates(url)
        # A request that has just waited out its own Retry-After doesn't also
        # wait for the shared pause it set.
        waited = False
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._send(
                    method, url, params=params, json_body=json_body, headers=headers,
                    honour_pause=not waited,
                )
                waited = False
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise GraphError(f"network error calling {_short(url)}: {exc}") from exc
                self._count_retry()
                await self._sleep(backoff_delay(attempt))
                continue

            if resp.status_code in _RETRY_STATUSES:
                if attempt >= self._max_retries:
                    err = classify_error(resp.status_code, _json_or_text(resp), url=url)
                    raise GraphThrottledError(str(err), status=resp.status_code, code=err.code)
                delay = parse_retry_after(resp.headers.get("Retry-After"))
                if delay is None:
                    delay = backoff_delay(attempt)
                logger.warning(
                    "Graph %s on %s (attempt %d); waiting %.1fs",
                    resp.status_code, _short(url), attempt + 1, delay,
                )
                self._count_retry()
                await self._wait(delay, gates=pause_gates)
                waited = True
                continue

            if resp.status_code >= 400:
                raise classify_error(resp.status_code, _json_or_text(resp), url=url)
            if resp.status_code == 204 or not resp.content:
                return {}
            return resp.json()
        raise GraphError("exhausted retries")  # pragma: no cover

    async def report_call(self, url: str, *, params: dict[str, Any] | None = None) -> httpx.Response:
        """Call a Graph usage report function, with the usual retry on 429/503/504.

        Returns the response: a redirect to the pre-authenticated download URL in
        ``Location``, or a ``200`` carrying the report itself. A throttle pauses the
        ``reports`` limit family, not the rest of Graph (#224); retries are counted
        and logged as :meth:`request` does them (#226).
        """
        if not url.startswith("http"):
            url = f"{GRAPH_BASE}{url if url.startswith('/') else '/' + url}"
        pause_gates = self._pause_gates(url)
        waited = False
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._send(
                    "GET", url, params=params, json_body=None,
                    headers={"Accept": "text/csv, application/octet-stream, */*"},
                    honour_pause=not waited,
                )
                waited = False
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise GraphError(f"network error calling {_short(url)}: {exc}") from exc
                self._count_retry()
                await self._sleep(backoff_delay(attempt))
                continue
            if resp.status_code in _RETRY_STATUSES:
                if attempt >= self._max_retries:
                    err = classify_error(resp.status_code, _json_or_text(resp), url=url)
                    raise GraphThrottledError(str(err), status=resp.status_code, code=err.code)
                delay = parse_retry_after(resp.headers.get("Retry-After"))
                if delay is None:
                    delay = backoff_delay(attempt)
                logger.warning(
                    "Graph %s on %s (attempt %d); waiting %.1fs",
                    resp.status_code, _short(url), attempt + 1, delay,
                )
                self._count_retry()
                await self._wait(delay, gates=pause_gates)
                waited = True
                continue
            if resp.status_code in _REDIRECT_STATUSES:
                if not resp.headers.get("Location"):
                    raise GraphError(f"report redirect without a Location from {_short(url)}")
                return resp
            if resp.status_code >= 400:
                raise classify_error(resp.status_code, _json_or_text(resp), url=url)
            return resp
        raise GraphError("exhausted retries")  # pragma: no cover

    async def retry_report_download(
        self,
        attempt: int,
        *,
        status: int | None = None,
        retry_after: str | None = None,
        error: Exception | None = None,
    ) -> bool:
        """Wait before another try at a report's download URL; ``False`` to give up.

        The URL is never logged: it carries its own credentials.
        """
        delay = report_download_delay(attempt, status, retry_after)
        if delay is None:
            return False
        logger.warning(
            "Report download %s (attempt %d); trying again in %.1fs",
            f"answered {status}" if status is not None else f"network error: {error}",
            attempt + 1, delay,
        )
        self._count_retry()
        if status is None:
            await self._sleep(delay)
        else:
            await self._wait(delay)
        return True

    async def download_report(self, url: str, *, params: dict[str, Any] | None = None) -> str:
        """Fetch a Graph usage report (CSV) and return its text.

        Report functions answer ``302 Found`` with a pre-authenticated download
        URL in ``Location`` (valid for a few minutes, no ``Authorization``
        header wanted). This sends the call through :meth:`report_call`, then
        follows the redirect without credentials, trying the download (not the
        report call) again up to :data:`REPORT_DOWNLOAD_RETRIES` times after a
        network error, ``429`` or ``5xx``. A ``200`` body is returned as it is.
        The byte-order mark Microsoft puts on the file is removed.
        """
        resp = await self.report_call(url, params=params)
        if resp.status_code not in _REDIRECT_STATUSES:
            return resp.content.decode("utf-8-sig")
        location = resp.headers["Location"]
        for attempt in range(REPORT_DOWNLOAD_RETRIES + 1):
            self._count_call()
            try:
                dl = await self._client.get(location)
            except httpx.TransportError as exc:
                if await self.retry_report_download(attempt, error=exc):
                    continue
                raise GraphError(f"network error downloading report: {exc}") from exc
            if dl.status_code >= 400:
                if await self.retry_report_download(
                    attempt, status=dl.status_code, retry_after=dl.headers.get("Retry-After")
                ):
                    continue
                raise classify_error(dl.status_code, _json_or_text(dl), url=location)
            return dl.content.decode("utf-8-sig")
        raise GraphError("exhausted retries")  # pragma: no cover

    # Back-compat name used by the scaffold.
    _request = request

    async def paged(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield items across all pages, following ``@odata.nextLink`` verbatim.

        Custom headers (e.g. ``ConsistencyLevel: eventual``) are re-sent on every
        page: Graph does not carry them into the next-page request.
        """
        next_url: str | None = url
        next_params = params
        while next_url:
            data = await self.request(next_url, params=next_params, headers=headers)
            for item in data.get("value", []):
                yield item
            next_url = data.get("@odata.nextLink")
            next_params = None  # nextLink already carries the query string

    _paged = paged

    def delta(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        delta_link: str | None = None,
    ) -> DeltaSync:
        """A delta round: full when ``delta_link`` is None, incremental otherwise."""
        return DeltaSync(self, url, params=params, headers=headers, delta_link=delta_link)

    async def batch(
        self,
        requests: Sequence[BatchRequest],
        *,
        base: str = GRAPH_BASE,
    ) -> dict[str, BatchResponse]:
        """Run requests through ``$batch`` (≤20 per call) and return them by id.

        Items throttled inside a batch (status 429/503/504 within a ``200``
        batch) are retried in a new batch after the longest ``Retry-After`` among
        them, up to the client's retry limit; items that failed only because a
        throttled dependency failed (``424``) are retried with it. Other item
        errors are returned as they are — the caller decides whether a 403 or
        404 on one object matters (``BatchResponse.error()`` classifies it).
        """
        results: dict[str, BatchResponse] = {}
        for chunk in chunk_batch_requests(requests):
            results.update(await self._run_batch_chunk(chunk, base=base))
        return results

    async def _run_batch_chunk(
        self, chunk: list[BatchRequest], *, base: str
    ) -> dict[str, BatchResponse]:
        """Send one batch (at most 20 items) until every item has an answer.

        A throttled or failed ``$batch`` POST, a network error and throttled
        items all use up the same attempts, so retries never nest: at most
        ``max_retries + 1`` POSTs per batch.
        """
        url = f"{base}/$batch"
        gate = self._gate(url)
        done: dict[str, BatchResponse] = {}
        pending = list(chunk)
        # A batch that has just waited out its own Retry-After doesn't also
        # wait for the shared pause it set.
        waited = False
        for attempt in range(self._max_retries + 1):
            ids = {r.id for r in pending}
            body = {"requests": [r.to_json(keep_depends_on=ids) for r in pending]}
            try:
                resp = await self._send(
                    "POST", url, params=None, json_body=body,
                    headers={"Content-Type": "application/json"},
                    honour_pause=not waited,
                    # Microsoft counts every item against its own service's limit.
                    families=self._families_for(r.url for r in pending),
                )
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise GraphError(f"network error calling {_short(url)}: {exc}") from exc
                self._count_retry()
                await self._sleep(backoff_delay(attempt))
                waited = False
                continue
            waited = False
            if resp.status_code in _RETRY_STATUSES:
                if attempt >= self._max_retries:
                    err = classify_error(resp.status_code, _json_or_text(resp), url=url)
                    raise GraphThrottledError(str(err), status=resp.status_code, code=err.code)
                delay = parse_retry_after(resp.headers.get("Retry-After"))
                if delay is None:
                    delay = backoff_delay(attempt)
                logger.warning(
                    "Graph %s on a batch of %d (attempt %d); waiting %.1fs",
                    resp.status_code, len(pending), attempt + 1, delay,
                )
                self._count_retry()
                await self._wait(delay, gates=[gate])
                waited = True
                continue
            if resp.status_code >= 400:
                raise classify_error(resp.status_code, _json_or_text(resp), url=url)
            data = resp.json() if resp.status_code != 204 and resp.content else {}
            for s in self._stats():
                s.batch_items += len(pending)
            by_id = {r.id.lower(): r.id for r in pending}
            got: dict[str, BatchResponse] = {}
            for item in data.get("responses", []):
                rid = by_id.get(str(item.get("id", "")).lower(), str(item.get("id")))
                got[rid] = BatchResponse(
                    id=rid,
                    status=int(item.get("status", 0)),
                    headers=dict(item.get("headers") or {}),
                    body=item.get("body"),
                )
            throttled = {rid for rid, r in got.items() if r.status in _RETRY_STATUSES}
            # A 424 whose dependency is being retried is retried with it.
            retry_ids = set(throttled)
            changed = True
            while changed:
                changed = False
                for r in pending:
                    if r.id in retry_ids or got.get(r.id, BatchResponse(r.id, 0)).status != 424:
                        continue
                    if any(d in retry_ids for d in r.depends_on or []):
                        retry_ids.add(r.id)
                        changed = True
            # Anything Graph didn't answer at all is retried too.
            retry_ids |= {r.id for r in pending if r.id not in got}
            for rid, resp in got.items():
                if rid not in retry_ids:
                    done[rid] = resp
            if not retry_ids:
                return done
            if attempt >= self._max_retries:
                for rid in retry_ids:
                    done[rid] = got.get(rid) or BatchResponse(rid, 429, {}, None)
                return done
            delays = [parse_retry_after(got[rid].header("Retry-After"))
                      for rid in throttled if rid in got]
            known = [d for d in delays if d is not None]
            delay = max(known) if known else backoff_delay(attempt)
            logger.warning(
                "%d of %d batch items throttled (attempt %d); waiting %.1fs",
                len(retry_ids), len(pending), attempt + 1, delay,
            )
            # Throttled Teams items pause the Teams family only; anything else
            # (or no throttled item at all) pauses the host, as before.
            by_rid = {r.id: r for r in pending}
            families = {self._family_of(by_rid[rid].url) for rid in throttled if rid in by_rid}
            pause: list[HostGate | FamilyGate] = [
                self._family_gate(f.name) for f in families if f is not None
            ]
            if None in families or not pause:
                pause.append(gate)
            self._count_retry()
            await self._wait(delay, gates=pause)
            waited = True
            pending = [r for r in pending if r.id in retry_ids]
        return done  # pragma: no cover

    # -- high-level endpoints -------------------------------------------
    async def check_member_groups(
        self, user_id: str, group_ids: list[str]
    ) -> list[str]:
        """Return which of ``group_ids`` the user is a (transitive) member of.

        Uses the app-only ``checkMemberGroups`` action (needs Directory.Read.All,
        granted by the setup script). Empty ``group_ids`` returns ``[]``.
        """
        if not group_ids:
            return []
        url = f"{GRAPH_BASE}/users/{user_id}/checkMemberGroups"
        token = await self._auth.token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        # Sign-in path: a single attempt, no throttling waits (a user is waiting).
        async with self._gate(url).semaphore:
            resp = await self._client.post(url, headers=headers, json={"groupIds": group_ids})
        if resp.status_code >= 400:
            raise GraphError(f"checkMemberGroups {resp.status_code}: {resp.text[:300]}")
        return list(resp.json().get("value", []))
