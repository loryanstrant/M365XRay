"""Shared plumbing for the collectors that use Microsoft Search (issues #44, #45).

``POST /v1.0/search/query`` with an application-only token needs a ``region`` (the
Microsoft 365 geography code, stored as ``app_config.search_region``) and
``Files.Read.All``. Checked on Microsoft Learn and a live tenant, 10 Dec 2026 (see
``DECISIONS.md``):

* ``size`` up to 500 per page (1,000 is refused with 400). Hits are paged with ``from``;
  a live tenant accepted ``from`` past 1,000.
* Hits can be enumerated past 1,000 by keyset paging on the index document ID (issue #134): sort
  by ``[DocId]`` ascending, request the ``indexdocid`` field and add ``AND indexdocid>{last}``
  to the query, 500 at a time (see :class:`Enumeration`). Sorting is sometimes refused or the
  field not returned (the ``list`` entity returns none, but accepts ``from`` past 1,000); the
  ``from`` / ``size`` path is the fallback. With ``fields`` the resource holds only those fields.
* Sorting works on sortable properties (``size``). Aggregations only on refinable ones
  (``fileType`` and ``size`` ranges are used here), and their counts are approximate.
* App-only search sees shared content only unless
  ``sharePointOneDriveOptions.includeContent = "privateContent,sharedContent"``. The first
  such request provisions a private index (days to weeks) that is retired after three
  months unused, so weekly runs keep it alive. The option is tried first; a 400 falls back
  to shared content only.
* One request in flight; ``Retry-After`` is honoured by the Graph client.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from shared.files_search import index_doc_id, initial_domain_host, parse_container, personal_host
from shared.models import CollectorRun
from shared.onedrive_report import upn_key
from shared.user_models import User
from worker.collectors.base import CollectorContext
from worker.graph import GraphError, GraphPermissionError

SEARCH_URL = "/search/query"
#: Hits per page (the API refuses 1,000).
PAGE = 500
#: With ``fields`` a hit's resource holds ONLY those fields (checked live, 10 Dec 2026), so every
#: field a transform reads must be listed here or keyset paging silently loses it.
DRIVE_ITEM_FIELDS = ["id", "name", "size", "webUrl", "createdBy", "createdDateTime",
                     "lastModifiedDateTime", "parentReference", "file", "folder"]
LIST_FIELDS = ["id", "webUrl", "createdBy"]
#: A safety stop for keyset paging (hits per enumeration); reaching it is reported as truncated.
MAX_ENUMERATED = 250_000
DOC_ID_SORT = [{"name": "[DocId]", "isDescending": "false"}]
PRIVATE_OPTIONS = {"includeContent": "privateContent,sharedContent"}
NO_REGION = (
    "The Microsoft Search region is not set. Search with application permissions needs it: "
    "choose your geography in Settings (or the setup wizard), then run this again."
)


#: A full enumeration (the only read that sees deletions) is made at least this often; the
#: runs between are incremental. 28 days so a weekly schedule lands on every fourth run.
FULL_EVERY = timedelta(days=28)
#: An incremental read starts this long before the last successful read (index lag, clock skew).
OVERLAP = timedelta(days=1)
#: How many recent successful runs are looked at to find the last complete read.
_HISTORY = 30


@dataclass
class ReadPlan:
    """Whether this run reads everything (``full``) or only what changed (``incremental``).

    An incremental run adds ``AND LastModifiedTime>=<since>`` to the query, so it upserts new and
    changed files but cannot see deletions: it never sweeps. The full run, at least every
    :data:`FULL_EVERY`, enumerates everything and sweeps (soft-deletes what is gone).
    """

    mode: str
    since: date | None
    last_full_at: datetime | None
    reason: str

    @property
    def incremental(self) -> bool:
        return self.mode == "incremental"

    def narrow(self, kql: str) -> str:
        """The query for this run's reads (unchanged for a full read)."""
        if not self.incremental or self.since is None:
            return kql
        return f"({kql}) AND LastModifiedTime>={self.since.isoformat()}"

    def detail(self) -> dict[str, Any]:
        return {"read_mode": self.mode, "read_since": self.since.isoformat() if self.since else None,
                "last_full_read_at": self.last_full_at.isoformat() if self.last_full_at else None,
                "read_reason": self.reason}


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def plan_read(ctx: CollectorContext, now: datetime | None = None) -> ReadPlan:
    """Decide full or incremental from this collector's run history.

    Incremental needs a complete full read within :data:`FULL_EVERY`; the watermark is the start
    of the latest successful run whose read was complete (``detail.read_complete``), either mode,
    minus :data:`OVERLAP`. Anything else (no history, an old full read, a truncated one) is full.
    """
    now = now or datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        runs = (await session.execute(
            select(CollectorRun.started_at, CollectorRun.detail)
            .where(CollectorRun.collector_id == ctx.collector_id, CollectorRun.status == "succeeded")
            .order_by(CollectorRun.started_at.desc()).limit(_HISTORY))).all()
    last_read: datetime | None = None
    last_full: datetime | None = None
    for started, detail in runs:
        started = _aware(started)
        if started is None or not isinstance(detail, dict) or not detail.get("read_complete"):
            continue
        if last_read is None:
            last_read = started
        if detail.get("read_mode") == "full":
            last_full = started
            break
    if last_full is None:
        return ReadPlan("full", None, None, "no complete full read on record")
    if now - last_full >= FULL_EVERY:
        return ReadPlan("full", None, last_full, "the last full read is more than 28 days old")
    since = ((last_read or last_full) - OVERLAP).date()
    return ReadPlan("incremental", since, last_full, "a full read is due after 28 days")


def require_region(ctx: CollectorContext) -> str:
    region = (ctx.config.search_region if ctx.config else None) or ""
    if not region.strip():
        ctx.skip(NO_REGION)
    return region.strip().upper()


async def search(
    graph: Any,
    *,
    region: str,
    kql: str,
    entity: str = "driveItem",
    start: int = 0,
    size: int = 1,
    sort: list[dict[str, Any]] | None = None,
    aggregations: list[dict[str, Any]] | None = None,
    fields: list[str] | None = None,
    private: bool = True,
) -> dict[str, Any]:
    """One search request; returns the normalised container (see ``parse_container``)."""
    request: dict[str, Any] = {
        "entityTypes": [entity],
        "query": {"queryString": kql},
        "region": region,
        "from": start,
        "size": min(size, PAGE),
    }
    if sort:
        request["sortProperties"] = sort
    if aggregations:
        request["aggregations"] = aggregations
    if fields:
        request["fields"] = fields
    if private and entity == "driveItem":
        request["sharePointOneDriveOptions"] = dict(PRIVATE_OPTIONS)
    body = await graph.request(SEARCH_URL, method="POST", json_body={"requests": [request]})
    return parse_container(body)


class Enumeration:
    """Every hit of one query, a page at a time (issue #134).

    Keyset paging first: sort by ``[DocId]``, ask for ``indexdocid`` and continue with
    ``AND indexdocid>{last}``. If the first request is refused (HTTP 400, sorting not
    supported) or the hits carry no ``indexdocid``, it carries on with ``from`` / ``size``
    paging up to the total (or the safety limit). Attributes, valid once :meth:`pages` has finished:

    * ``total``: the index's total from the first request (approximate);
    * ``method``: ``"keyset"`` or ``"offset"``;
    * ``truncated``: the enumeration stopped short of the total (a cap, or no progress);
    * ``note``: why the fallback or the stop happened.
    """

    def __init__(self, graph: Any, *, region: str, kql: str, entity: str = "driveItem",
                 private: bool = True, fields: list[str] | None = None,
                 max_hits: int = MAX_ENUMERATED) -> None:
        self.graph, self.region, self.kql, self.entity = graph, region, kql, entity
        defaults = DRIVE_ITEM_FIELDS if entity == "driveItem" else LIST_FIELDS
        self.private, self.fields = private, ["indexdocid", *(fields if fields is not None else defaults)]
        self.max_hits = max_hits
        self.total = 0
        self.method = "keyset"
        self.truncated = False
        self.note: str | None = None
        self.hits_read = 0
        self.requests = 0

    async def _keyset_page(self, last: int | None) -> dict[str, Any]:
        self.requests += 1
        kql = self.kql if last is None else f"({self.kql}) AND indexdocid>{last}"
        return await search(self.graph, region=self.region, kql=kql, entity=self.entity, size=PAGE,
                            sort=DOC_ID_SORT, fields=self.fields, private=self.private)

    async def pages(self) -> AsyncIterator[list[dict[str, Any]]]:
        try:
            first = await self._keyset_page(None)
        except GraphPermissionError:
            raise
        except GraphError as exc:
            if exc.status != 400:
                raise
            self.note = f"sorting by index document ID was refused ({exc.status}); paged with from/size"
            async for page in self._offset_pages(None):
                yield page
            return
        self.total = first["total"]
        page = first
        last: int | None = None
        while True:
            hits = page["hits"]
            if not hits:
                return
            ids = [index_doc_id(h) for h in hits]
            if any(i is None for i in ids):
                if last is None:
                    # The first page is already read: carry on by offset from it.
                    self.note = "hits carry no indexdocid; paged with from/size"
                    self.method = "offset"
                    yield hits
                    self.hits_read += len(hits)
                    async for more in self._offset_pages(first, already=len(hits)):
                        yield more
                else:
                    self.truncated = True
                    self.note = "a page carried no indexdocid; enumeration stopped there"
                return
            top = max(ids)  # type: ignore[type-var]
            if last is not None and top <= last:
                self.truncated = True
                self.note = "keyset paging made no progress; enumeration stopped there"
                return
            yield hits
            self.hits_read += len(hits)
            last = top
            if len(hits) < PAGE:
                return
            if self.hits_read >= self.max_hits:
                self.truncated = True
                self.note = f"stopped at the safety limit of {self.max_hits:,} hits"
                return
            page = await self._keyset_page(last)

    async def _offset_pages(self, first: dict[str, Any] | None, already: int = 0
                            ) -> AsyncIterator[list[dict[str, Any]]]:
        self.method = "offset"
        sort = DOC_ID_SORT if first is not None else None  # keep the order the first page had
        start = already
        if first is None:
            self.requests += 1
            first = await search(self.graph, region=self.region, kql=self.kql, entity=self.entity,
                                 size=PAGE, private=self.private)
            self.total = first["total"]
            if first["hits"]:
                yield first["hits"]
                self.hits_read += len(first["hits"])
            start = len(first["hits"])
        limit = min(self.total, self.max_hits)
        while start < limit and start > 0:
            self.requests += 1
            page = await search(self.graph, region=self.region, kql=self.kql, entity=self.entity,
                                start=start, size=min(PAGE, limit - start), sort=sort,
                                private=self.private)
            if not page["hits"]:
                break
            yield page["hits"]
            self.hits_read += len(page["hits"])
            start += len(page["hits"])
        self.truncated = self.total > start
        if self.truncated:
            self.note = (f"{self.note}; " if self.note else "") + f"stopped at {start:,} of {self.total:,} hits"


async def search_probing_private(graph: Any, **kwargs: Any) -> tuple[dict[str, Any], bool]:
    """Search with private content included; fall back to shared only if the API refuses it.

    Returns ``(container, private_included)``. A permission error is not retried.
    """
    try:
        return await search(graph, private=True, **kwargs), True
    except GraphPermissionError:
        raise
    except GraphError as exc:
        if exc.status != 400:
            raise
        return await search(graph, private=False, **kwargs), False


def private_index_seen(combined_total: int, shared_total: int) -> bool:
    """Whether private content shows in the index: more hits with it than without.

    Equal totals mean the private index isn't provisioned yet, or there is no private
    content. Either way nothing private is in the figures, so the page says so.
    """
    return combined_total > shared_total


async def user_index(ctx: CollectorContext) -> dict[str, str]:
    """Personal-site URL segment (``user_contoso_com``) → user object ID."""
    out: dict[str, str] = {}
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(User.id, User.user_principal_name).where(
                User.deleted_at.is_(None), User.user_principal_name.is_not(None))
        )).all()
    for uid, upn in rows:
        key = upn_key(upn)
        if key:
            out.setdefault(key, uid)
    return out


async def root_hostname(graph: Any) -> str | None:
    """The tenant's SharePoint host from ``GET /sites/root`` (``siteCollection.hostname``).

    ``None`` when the call fails, including a refused permission: the Search collectors
    don't otherwise need ``Sites.Read.All``, so this only means the fallback is used.
    """
    try:
        body = await graph.request("/sites/root", params={"$select": "webUrl,siteCollection"})
    except GraphError:
        return None
    sc = body.get("siteCollection") if isinstance(body, dict) else None
    host = (sc or {}).get("hostname") if isinstance(sc, dict) else None
    if not host and isinstance(body, dict) and isinstance(body.get("webUrl"), str):
        host = body["webUrl"].split("//", 1)[-1].split("/", 1)[0]
    return host.strip().lower() if isinstance(host, str) and host.strip() else None


async def root_personal_host(graph: Any, initial_domain: str | None) -> tuple[str | None, str]:
    """``(personal-site host, source)``: built from the root site, else guessed from the
    initial domain (``source`` is ``"root_site"``, ``"initial_domain"`` or ``"none"``)."""
    host = personal_host(await root_hostname(graph))
    if host:
        return host, "root_site"
    host = personal_host(initial_domain_host(initial_domain))
    return (host, "initial_domain") if host else (None, "none")
