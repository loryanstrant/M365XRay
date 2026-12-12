"""Collector ``groups.details``: per-group settings and the group -> site link (issue #32).

Endpoints (checked against Microsoft Learn on 2026-12-09, see ``DECISIONS.md``):

* ``GET /v1.0/groups/{id}?$select=hideFromAddressLists,hideFromOutlookClients,
  allowExternalSenders,autoSubscribeNewMembers`` — "Get group". Learn's group
  resource lists all four as "Requires ``$select`` to retrieve. Supported only
  on the Get group API (``GET /groups/{ID}``)", so they are not on the list or
  delta calls. Application permission: ``Group.Read.All`` (least privileged for
  this call is ``Group-NestingSupport.ReadWrite.All``, a write permission, so
  ``Group.Read.All`` is the one asked for). They are Exchange-backed: live, a
  token with ``Directory.Read.All`` but not ``Group.Read.All`` gets 403
  ``ErrorAccessDenied`` for every one of them, which this collector records as
  ``settings_status = forbidden`` instead of failing.
* ``GET /v1.0/groups/{id}/sites/root?$select=id,webUrl,displayName`` — "Get a
  SharePoint site" (group team site). ``Sites.Read.All`` (least privileged). A
  group without a provisioned site answers 404 → ``site_status = none``.

Scale (330k users, ~100k groups): only Microsoft 365 groups (``Unified``) are
read; both calls go through ``$batch`` (20 per call), a page of groups at a
time, with bounded concurrency from the host gate and a checkpoint after every
page. A group is read again only when it has no row yet, or its settings are
older than ``SETTINGS_REFRESH_DAYS`` (the site link: ``SITE_REFRESH_DAYS``, it
rarely changes), or the last read failed. New groups come from ``entra.groups``
(which runs first and is itself incremental by group delta). If every settings
call on a page is refused, the rest of the run skips them (one page of 403s,
not 100,000) and says so in the run detail.

Run on its own::

    python -m worker.run groups.details
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import aliased

from shared.group_details_models import GroupDetail
from shared.group_models import Group
from shared.models import CollectorState
from shared.permissions import is_granted
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, BatchResponse, GraphError, GraphPermissionError

COLLECTOR_ID = "groups.details"
SETTINGS_FIELDS = (
    "hideFromAddressLists",
    "hideFromOutlookClients",
    "allowExternalSenders",
    "autoSubscribeNewMembers",
)
SETTINGS_SELECT = ",".join(SETTINGS_FIELDS)
SITE_SELECT = "id,webUrl,displayName"
#: Groups per page (two batch items each → at most 10 batch calls per page).
PAGE = 100
#: Settings are re-read on a rolling cycle: 28 slots, one comes due per day since the last run (a weekly run
#: reads about a quarter of the groups). A group older than ``SETTINGS_REFRESH_DAYS`` is always read (backstop).
ROLLING_SLOTS = 28
SETTINGS_REFRESH_DAYS = 28
#: Used for the slot window when the collector has never succeeded (every group is new then anyway).
DEFAULT_RUN_GAP_DAYS = 7
SITE_REFRESH_DAYS = 30
_FLAG_COLUMNS = {
    "hideFromAddressLists": "hide_from_address_lists",
    "hideFromOutlookClients": "hide_from_outlook_clients",
    "allowExternalSenders": "allow_external_senders",
    "autoSubscribeNewMembers": "auto_subscribe_new_members",
}


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def _flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def transform_settings(body: Any) -> dict[str, Any]:
    """The ``GET /groups/{id}?$select=…`` body -> settings columns."""
    body = body if isinstance(body, dict) else {}
    return {col: _flag(body.get(field)) for field, col in _FLAG_COLUMNS.items()}


def transform_site(body: Any) -> dict[str, Any]:
    """The ``groups/{id}/sites/root`` body -> site columns."""
    body = body if isinstance(body, dict) else {}
    site_id = body.get("id")
    return {
        "site_id": str(site_id) if site_id else None,
        "site_web_url": body.get("webUrl") or None,
        "site_display_name": body.get("displayName") or None,
    }


def requests_for(group_id: str, *, settings: bool, site: bool) -> list[BatchRequest]:
    out = []
    if settings:
        out.append(BatchRequest(id=f"{group_id}:settings",
                                url=f"/groups/{group_id}?$select={SETTINGS_SELECT}"))
    if site:
        out.append(BatchRequest(id=f"{group_id}:site",
                                url=f"/groups/{group_id}/sites/root?$select={SITE_SELECT}"))
    return out


class PageOutcome:
    """What one page of requests produced (pure, unit-tested)."""

    def __init__(self) -> None:
        #: Rows by shape, because one upsert needs uniform columns.
        self.settings_rows: list[dict[str, Any]] = []
        self.site_rows: list[dict[str, Any]] = []
        self.gone: set[str] = set()
        self.settings_refused = 0
        self.settings_asked = 0
        self.errors: list[str] = []


def read_page(
    wants: dict[str, tuple[bool, bool]], responses: dict[str, BatchResponse], now: datetime
) -> PageOutcome:
    """Turn the batch responses for a page of groups into rows.

    ``wants`` maps group ID -> (settings asked, site asked).
    """
    out = PageOutcome()
    for gid, (want_settings, want_site) in wants.items():
        settings = responses.get(f"{gid}:settings") if want_settings else None
        site = responses.get(f"{gid}:site") if want_site else None
        if settings is not None and settings.status == 404:  # the group itself is gone
            out.gone.add(gid)
            continue
        if want_settings:
            out.settings_asked += 1
            row: dict[str, Any] = {"group_id": gid, "collected_at": now,
                                   **{c: None for c in _FLAG_COLUMNS.values()}}
            if settings is not None and settings.ok:
                row.update(transform_settings(settings.body))
                row["settings_status"] = "collected"
            elif settings is not None and settings.status == 403:
                out.settings_refused += 1
                row["settings_status"] = "forbidden"
            else:
                row["settings_status"] = "error"
                out.errors.append(f"{gid}: settings {settings.status if settings else 'no response'}")
            out.settings_rows.append(row)
        if want_site:
            srow: dict[str, Any] = {"group_id": gid, "site_collected_at": now,
                                    "site_id": None, "site_web_url": None, "site_display_name": None}
            if site is not None and site.ok:
                srow.update(transform_site(site.body))
                srow["site_status"] = "found" if srow["site_id"] else "none"
            elif site is not None and site.status == 404:
                srow["site_status"] = "none"
            else:
                srow["site_status"] = "error"
                out.errors.append(f"{gid}: site {site.status if site else 'no response'}")
            out.site_rows.append(srow)
    return out


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
def slot_bounds(slot: int) -> tuple[str, str | None]:
    """Group-ID suffix range ``[low, high)`` (two hex digits, 00 to ff) of rolling slot ``slot`` (0 to 27).

    The 256 two-digit suffixes are split into 28 near-equal slots; ``high`` is ``None`` for the last one
    (it runs to the end). Group IDs are random GUIDs, so each slot holds about 1/28 of the groups.
    """
    low = -(-slot * 256 // ROLLING_SLOTS)  # ceil
    high = -(-(slot + 1) * 256 // ROLLING_SLOTS)
    return f"{low:02x}", (f"{high:02x}" if high < 256 else None)


def rolling_slots(today_ordinal: int, days: int) -> list[int]:
    """The slots due this run: one per day since the last run, ending today, capped at a full cycle.

    Every slot comes round once every ``ROLLING_SLOTS`` days whatever the run schedule, so each group is
    read at least that often; a weekly run takes seven slots (a quarter of the groups).
    """
    days = max(0, min(int(days), ROLLING_SLOTS))
    return [(today_ordinal - i) % ROLLING_SLOTS for i in range(days)]


def rolling_condition(slots: list[int]):
    """SQL condition: the group's ID suffix falls in one of ``slots``."""
    lowered = func.lower(Group.id)
    tail = func.substr(lowered, func.length(lowered) - 1, 2)  # portable "last two characters"
    parts = []
    for s in slots:
        low, high = slot_bounds(s)
        parts.append(and_(tail >= low, tail < high) if high else tail >= low)
    return or_(*parts) if parts else false()


async def _days_since_last_run(ctx: CollectorContext, now: datetime) -> int:
    async with ctx.session_factory() as session:
        last = await session.scalar(
            select(CollectorState.last_success_at).where(CollectorState.collector_id == COLLECTOR_ID))
    if last is None:
        return DEFAULT_RUN_GAP_DAYS
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    # Whole days, rounded up unless the last run was only hours ago, so consecutive windows overlap
    # instead of leaving a gap when a weekly run starts a little early.
    return max(0, int((now - last).total_seconds() / 86400 + 0.75))


async def _next_page(
    ctx: CollectorContext, after_id: str, *, now: datetime, settings_blocked: bool,
    site_allowed: bool = True, slots: list[int] | None = None,
) -> tuple[dict[str, tuple[bool, bool]], set[str]]:
    """The next page of groups: what to ask for each, and the groups whose settings are due
    but were not asked because settings calls were refused earlier this run.

    Settings are due for a group with no row or a failed last read, one whose Entra record changed since its
    last details read (``groups.last_seen_run_id`` is newer than the details row's), one in this run's
    rolling slots, and any older than ``SETTINGS_REFRESH_DAYS`` (backstop)."""
    d = aliased(GroupDetail)
    s_cut = now - timedelta(days=SETTINGS_REFRESH_DAYS)
    site_cut = now - timedelta(days=SITE_REFRESH_DAYS)
    changed = and_(Group.last_seen_run_id.is_not(None), d.last_seen_run_id.is_not(None),
                   Group.last_seen_run_id > d.last_seen_run_id)
    need_settings = or_(
        d.group_id.is_(None), d.collected_at.is_(None), d.collected_at < s_cut,
        d.settings_status != "collected", changed, rolling_condition(slots or []),
    )
    need_site = or_(
        d.group_id.is_(None), d.site_collected_at.is_(None), d.site_collected_at < site_cut,
        d.site_status == "error",
    )
    if not site_allowed:  # Sites.Read.All is optional here: the site link is skipped, not asked for
        need_site = false()
    async with ctx.session_factory() as session:
        stmt = (
            select(Group.id, need_settings, need_site)
            .outerjoin(d, d.group_id == Group.id)
            .where(Group.deleted_at.is_(None), Group.group_type == "m365", Group.id > after_id)
            .where(need_site if settings_blocked else or_(need_settings, need_site))
            .order_by(Group.id)
            .limit(PAGE)
        )
        rows = (await session.execute(stmt)).all()
    wants = {r[0]: (bool(r[1]) and not settings_blocked, bool(r[2])) for r in rows}
    skipped = {r[0] for r in rows if settings_blocked and r[1]}
    return wants, skipped


def refused_rows(group_ids: set[str], gone: set[str], now: datetime) -> list[dict[str, Any]]:
    """Settings rows for groups not asked because the permission was refused this run.

    Without these, a group first written by its site row took the column default and looked
    "collected" with no values (found live, 10 Dec 2026)."""
    return [{"group_id": gid, "collected_at": now, **{c: None for c in _FLAG_COLUMNS.values()},
             "settings_status": "forbidden"} for gid in sorted(group_ids - gone)]


async def _write(ctx: CollectorContext, out: PageOutcome) -> None:
    if out.settings_rows:
        await ctx.upsert(GroupDetail, out.settings_rows, key=["group_id"],
                         compare=[c for c in out.settings_rows[0] if c not in ("group_id", "collected_at")],
                         track=False)
    if out.site_rows:
        await ctx.upsert(GroupDetail, out.site_rows, key=["group_id"],
                         compare=[c for c in out.site_rows[0] if c not in ("group_id", "site_collected_at")],
                         track=False)
    if out.gone:
        await ctx.mark_deleted(GroupDetail, key="group_id", ids=sorted(out.gone))


async def _retire_deleted(ctx: CollectorContext) -> None:
    """Soft-delete details of groups that no longer exist."""
    async with ctx.session_factory() as session:
        ids = (
            await session.execute(
                select(GroupDetail.group_id)
                .join(Group, Group.id == GroupDetail.group_id)
                .where(Group.deleted_at.is_not(None), GroupDetail.deleted_at.is_(None))
            )
        ).scalars().all()
    if ids:
        await ctx.mark_deleted(GroupDetail, key="group_id", ids=list(ids))


@collector(
    id=COLLECTOR_ID,
    title="Group details",
    source="graph",
    depends_on=["entra.groups"],
    permissions=["Group.Read.All", "Sites.Read.All"],
    default_schedule="weekly",
    phase=3,
    description=(
        "Per-group settings not returned by the group list (hidden from address lists and "
        "Outlook, external senders, auto-subscribe) and each Microsoft 365 group's SharePoint site."
    ),
)
async def collect_group_details(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    # An incremental collector never sweeps: groups it did not need to read are fine.
    result.complete = False
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    blocked = bool(cp.get("settings_blocked"))
    site_allowed = is_granted("Sites.Read.All", ctx.roles)
    now = datetime.now(timezone.utc)
    if "slots" in cp:  # resuming: keep the window this run started with
        slots = [int(s) for s in cp["slots"]]
    else:
        slots = rolling_slots(now.toordinal(), await _days_since_last_run(ctx, now))
    stats = {"groups": 0, "settings": 0, "settings_refused": 0, "sites": 0, "sites_none": 0,
             "gone": 0, "errors": 0}
    samples: list[str] = []
    try:
        while True:
            wants, skipped = await _next_page(ctx, after, now=now, settings_blocked=blocked,
                                              site_allowed=site_allowed, slots=slots)
            if not wants:
                break
            reqs = [r for gid, (s, t) in wants.items() for r in requests_for(gid, settings=s, site=t)]
            chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
            parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
            responses = {k: v for part in parts for k, v in part.items()}
            out = read_page(wants, responses, now)
            out.settings_rows.extend(refused_rows(skipped, out.gone, now))
            await _write(ctx, out)
            if out.settings_asked and out.settings_refused == out.settings_asked and not blocked:
                blocked = True  # every settings call was refused: stop asking this run
            ctx.add_items(len(wants))
            stats["groups"] += len(wants) - len(out.gone)
            stats["settings"] += sum(1 for r in out.settings_rows if r["settings_status"] == "collected")
            stats["settings_refused"] += out.settings_refused
            stats["sites"] += sum(1 for r in out.site_rows if r["site_status"] == "found")
            stats["sites_none"] += sum(1 for r in out.site_rows if r["site_status"] == "none")
            stats["gone"] += len(out.gone)
            stats["errors"] += len(out.errors)
            samples.extend(out.errors[: max(0, 10 - len(samples))])
            after = max(wants)
            await ctx.save_checkpoint({"after_id": after, "settings_blocked": blocked, "slots": slots})
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.error = f"Group details were not all read: {exc}"
    await _retire_deleted(ctx)
    if stats["errors"] and result.status == "succeeded":
        result.status = "partial"
        result.error = f"Settings or the site could not be read for {stats['errors']} group(s)."
    result.detail.update(
        {
            "groups_read": stats["groups"],
            "rolling_slots_due": len(slots),
            "rolling_cycle_days": ROLLING_SLOTS,
            "settings_collected": stats["settings"],
            "settings_refused": stats["settings_refused"],
            "settings_note": (
                "Refused (403): the app needs Group.Read.All for these Exchange-backed settings; "
                "Directory.Read.All is not enough."
                if blocked or stats["settings_refused"] else "collected"
            ),
            "sites_skipped": None if site_allowed else
            "Sites.Read.All is not granted, so each group's SharePoint site link was not read.",
            "sites_found": stats["sites"],
            "groups_without_site": stats["sites_none"],
            "groups_gone": stats["gone"],
            "errors": stats["errors"],
            "error_sample": samples,
        }
    )
    return result
