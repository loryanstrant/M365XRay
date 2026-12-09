"""Shared plumbing for the collectors that use Microsoft Search (issues #44, #45).

``POST /v1.0/search/query`` with an application-only token needs a ``region`` (the
Microsoft 365 geography code, stored as ``app_config.search_region``) and
``Files.Read.All``. Checked on Microsoft Learn and a live tenant, 10 Dec 2026 (see
``DECISIONS.md``):

* ``size`` up to 500 per page (1,000 is refused with 400). Hits are paged with ``from``;
  a live tenant accepted ``from`` past 1,000, but every collector here caps its hits.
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

from typing import Any

from sqlalchemy import select

from shared.files_search import parse_container
from shared.onedrive_report import upn_key
from shared.user_models import User
from worker.collectors.base import CollectorContext
from worker.graph import GraphError, GraphPermissionError

SEARCH_URL = "/search/query"
#: Hits per page (the API refuses 1,000).
PAGE = 500
PRIVATE_OPTIONS = {"includeContent": "privateContent,sharedContent"}
NO_REGION = (
    "The Microsoft Search region is not set. Search with application permissions needs it: "
    "choose your geography in Settings (or the setup wizard), then run this again."
)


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
    if private and entity == "driveItem":
        request["sharePointOneDriveOptions"] = dict(PRIVATE_OPTIONS)
    body = await graph.request(SEARCH_URL, method="POST", json_body={"requests": [request]})
    return parse_container(body)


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
