"""Collector ``exchange.calendar_permissions``: who each person's calendar is shared with (issue #46).

Endpoint (checked against Microsoft Learn and a live tenant on 2026-12-10, see ``DECISIONS.md``):

* ``GET /v1.0/users/{id}/calendar/calendarPermissions`` — the primary calendar's
  permissions. Items: ``id``, ``emailAddress {name, address}``, ``role``, ``allowedRoles[]``,
  ``isInsideOrganization``, ``isRemovable``. The "My Organization" entry (no address, not
  removable) is the calendar's default role and is kept as a default entry. Application
  permission ``Calendars.Read`` (the one a live token read every mailbox with; ``ReadWrite``
  also works). ``Calendars.ReadBasic`` is delegated only, and ``Calendars.ReadBasic.All`` is
  untried app-only here (#221). Group calendars can't be read with
  app-only access, and published ICS/HTML links are not in Graph, so neither is collected.

Scale (330k users): licensed, enabled member users only; one call per mailbox through
``$batch`` (20 per call, 400 mailboxes a page), keyset-paged on the user ID with a checkpoint
after every page. A mailbox is read again after ``REFRESH_DAYS``; one with no mailbox (404,
``MailboxNotEnabledForRESTAPI``) is re-checked after ``NO_MAILBOX_RECHECK_DAYS``. One run reads
at most ``calendar_mailboxes_per_run`` mailboxes (Settings) and carries on at the next run.
A calendar with more than 200 grants is followed through ``@odata.nextLink`` (at most
``MAX_EXTRA_PAGES`` more pages); when the endpoint returns a full page with no link, or the page
cap stops the read, the check row is marked ``list_truncated`` and the count is shown in the run
detail and the summary. Grants of people who left the scanned population (deleted, disabled,
unlicensed or no longer a member) are soft-deleted every run, with their check row.
A 403 on one mailbox (an Application Access Policy or RBAC scope) marks that mailbox
``out_of_scope``; if every call on the first page is refused the permission is missing and
the collector skips with a reason.

Run on its own::

    python -m worker.run exchange.calendar_permissions
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import aliased

from shared.calendar_models import CalendarPermission, CalendarSharingCheck
from shared.models import VerifiedDomain
from shared.threshold_settings import load_thresholds
from shared.user_models import User
from shared.workload_licences import EXCHANGE, PlanMap, licensed_user_ids, load_plan_map
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, BatchResponse, GraphError, GraphPermissionError

COLLECTOR_ID = "exchange.calendar_permissions"
#: Users per page: 20 batches of 20.
PAGE = 400
REFRESH_DAYS = 7
NO_MAILBOX_RECHECK_DAYS = 30
#: A page that comes back full this often may have more (the endpoint isn't documented to page).
TOP = 200
#: Extra pages followed for one calendar through ``@odata.nextLink``.
MAX_EXTRA_PAGES = 20


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def address_domain(address: str | None) -> str | None:
    if not address or "@" not in address:
        return None
    return address.rsplit("@", 1)[1].strip().lower() or None


def transform_permission(
    user_id: str, item: Any, verified_domains: set[str]
) -> dict[str, Any] | None:
    """One calendarPermission item -> a ``calendar_permissions`` row (``None`` if unusable)."""
    if not isinstance(item, dict) or not item.get("id"):
        return None
    email = item.get("emailAddress") if isinstance(item.get("emailAddress"), dict) else {}
    address = (email.get("address") or "").strip().lower() or None
    inside = item.get("isInsideOrganization")
    removable = item.get("isRemovable")
    default = address is None and removable is False
    domain = address_domain(address)
    external = (
        inside is False and not default
        and not (domain is not None and domain in verified_domains)
    )
    return {
        "user_id": user_id,
        "permission_key": str(item["id"]),
        "shared_with_address": address,
        "shared_with_name": email.get("name") or None,
        "shared_with_user_id": None,
        "shared_with_domain": domain,
        "role": item.get("role") or None,
        "is_inside_organization": inside if isinstance(inside, bool) else None,
        "is_removable": removable if isinstance(removable, bool) else None,
        "is_default_entry": default,
        "is_external": external,
    }


def continuation(response: BatchResponse | None) -> str | None:
    """The ``@odata.nextLink`` of a successful first page, if any."""
    if response is not None and response.ok and isinstance(response.body, dict):
        link = response.body.get("@odata.nextLink")
        return link if isinstance(link, str) and link else None
    return None


def read_mailbox(
    user_id: str, response: BatchResponse | None, verified_domains: set[str], now: datetime,
    extra: list[Any] | None = None, more: bool = False,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool]:
    """One mailbox's batch response -> (check row or None, permission rows, truncated).

    ``extra`` holds the items of any further pages that were followed and ``more`` says the page
    cap stopped that read. Without paging, a full page (``TOP`` items) or a link left over means
    the list may be cut short.

    ``None`` for the check row means "try again next run" (throttled or failed): no row is
    written, so the mailbox stays due.
    """
    if response is None:
        return None, [], False
    base = {"user_id": user_id, "collected_at": now, "permission_count": 0,
            "external_count": 0, "default_role": None, "list_truncated": False}
    if response.ok:
        body = response.body if isinstance(response.body, dict) else {}
        first = body.get("value") or []
        rows = {r["permission_key"]: r for r in (transform_permission(user_id, i, verified_domains)
                                                 for i in [*first, *(extra or [])]) if r}
        rows = list(rows.values())
        if extra is not None:
            truncated = more
        else:
            truncated = bool(body.get("@odata.nextLink")) or len(first) >= TOP
        default = next((r for r in rows if r["is_default_entry"]), None)
        check = {**base, "status": "collected", "permission_count": len(rows),
                 "external_count": sum(1 for r in rows if r["is_external"]),
                 "default_role": default["role"] if default else None, "list_truncated": truncated}
        return check, rows, truncated
    if response.status == 404:  # MailboxNotEnabledForRESTAPI, ResourceNotFound: no mailbox
        return {**base, "status": "no_mailbox"}, [], False
    if response.status == 403:
        return {**base, "status": "out_of_scope"}, [], False
    return None, [], False


def request_for(user_id: str) -> BatchRequest:
    return BatchRequest(id=user_id, url=f"/users/{user_id}/calendar/calendarPermissions?$top={TOP}")


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
async def _next_page(ctx: CollectorContext, after_id: str, now: datetime,
                     refresh_days: int = REFRESH_DAYS, plans: PlanMap | None = None
                     ) -> tuple[list[str], str | None]:
    """The next page of due mailboxes and the last user ID scanned (None: no more users).

    People without an enabled Exchange service plan (``plans``, from the stored licence data) are scanned
    but not returned, so no call is spent on them.
    """
    c = aliased(CalendarSharingCheck)
    week = now - timedelta(days=refresh_days)
    month = now - timedelta(days=NO_MAILBOX_RECHECK_DAYS)
    due = or_(
        c.user_id.is_(None), c.collected_at.is_(None),
        and_(c.status == "no_mailbox", c.collected_at < month),
        and_(c.status != "no_mailbox", c.collected_at < week),
    )
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(User.id, User.assigned_sku_ids, c.status)
            .outerjoin(c, c.user_id == User.id)
            .where(User.deleted_at.is_(None), User.user_type == "Member",
                   User.account_enabled.is_(True), User.assigned_sku_ids.is_not(None),
                   User.id > after_id, due)
            .order_by(User.id).limit(PAGE)
        )).all()
        if not rows:
            return [], None
        with_skus = [r[0] for r in rows if r[1]]
        licensed = set(await licensed_user_ids(session, plans, with_skus, {r[0]: r[1] for r in rows}))
        # A mailbox found before stays in scope without an Exchange plan: it keeps answering (and its
        # grants stay real) for weeks after a licence change, until a read says it has no mailbox.
        had_mailbox = {r[0] for r in rows if r[2] == "collected"}
        ids = [r[0] for r in rows if r[0] in licensed or r[0] in had_mailbox]
    return ids, rows[-1][0]


async def _resolve_people(ctx: CollectorContext, addresses: set[str]) -> dict[str, str]:
    """Address -> user ID for the people in this tenant the calendars are shared with."""
    out: dict[str, str] = {}
    wanted = sorted(addresses)
    async with ctx.session_factory() as session:
        for i in range(0, len(wanted), 500):
            chunk = wanted[i:i + 500]
            for col in (User.mail, User.user_principal_name):
                for uid, value in (await session.execute(
                    select(User.id, col).where(User.deleted_at.is_(None), col.is_not(None),
                                               func.lower(col).in_(chunk)))).all():
                    out.setdefault(value.lower(), uid)
    return out


async def _verified_domains(ctx: CollectorContext) -> set[str]:
    async with ctx.session_factory() as session:
        return {d.lower() for d in (await session.scalars(select(VerifiedDomain.name))).all()}


async def _sweep(ctx: CollectorContext, user_ids: list[str]) -> None:
    """Soft-delete grants of these users that this run did not see (removed since last read)."""
    if not user_ids:
        return
    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        for i in range(0, len(user_ids), 500):
            await session.execute(
                update(CalendarPermission)
                .where(CalendarPermission.user_id.in_(user_ids[i:i + 500]),
                       CalendarPermission.deleted_at.is_(None),
                       or_(CalendarPermission.last_seen_run_id.is_(None),
                           CalendarPermission.last_seen_run_id != ctx.run_id))
                .values(deleted_at=now)
                .execution_options(synchronize_session=False))
        await session.commit()


async def _follow_pages(ctx: CollectorContext, link: str) -> tuple[list[Any], bool]:
    """Further pages of one calendar's grants: (items, the page cap stopped the read)."""
    items: list[Any] = []
    nxt: str | None = link
    pages = 0
    while nxt and pages < MAX_EXTRA_PAGES:
        body = await ctx.graph.request(nxt)
        items += (body.get("value") or []) if isinstance(body, dict) else []
        nxt = body.get("@odata.nextLink") if isinstance(body, dict) else None
        pages += 1
    return items, bool(nxt)


async def retire_out_of_scope(ctx: CollectorContext, plans: PlanMap | None = None) -> int:
    """Soft-delete the grants (and the check row) of people no longer in the scanned population.

    The population is licensed, enabled member users that are not deleted and either hold an enabled
    Exchange service plan or had a mailbox at their last read: someone who was deleted, disabled,
    unlicensed or changed to a guest would otherwise keep showing live grants that are never read again. Their check row is retired with ``collected_at`` cleared, so the
    mailbox is read again at once if the person comes back.
    """
    now = datetime.now(timezone.utc)
    retired = 0
    async with ctx.session_factory() as session:
        owners = (await session.scalars(
            select(CalendarPermission.user_id).where(CalendarPermission.deleted_at.is_(None)).distinct()
        )).all()
        for i in range(0, len(owners), 500):
            chunk = owners[i:i + 500]
            held = {uid: skus for uid, skus in (await session.execute(
                select(User.id, User.assigned_sku_ids).where(
                    User.id.in_(chunk), User.deleted_at.is_(None), User.user_type == "Member",
                    User.account_enabled.is_(True), User.assigned_sku_ids.is_not(None)))).all() if skus}
            eligible = set(await licensed_user_ids(session, plans, list(held), held))
            # Keep anyone whose mailbox answered before: a missing Exchange plan alone doesn't retire
            # their grants (the mailbox outlives the licence); a later 404 read does.
            eligible |= set((await session.scalars(
                select(CalendarSharingCheck.user_id).where(
                    CalendarSharingCheck.user_id.in_(list(held)), CalendarSharingCheck.status == "collected")
            )).all())
            gone = [u for u in chunk if u not in eligible]
            if not gone:
                continue
            res = await session.execute(
                update(CalendarPermission)
                .where(CalendarPermission.user_id.in_(gone), CalendarPermission.deleted_at.is_(None))
                .values(deleted_at=now).execution_options(synchronize_session=False))
            retired += res.rowcount or 0
            await session.execute(
                update(CalendarSharingCheck)
                .where(CalendarSharingCheck.user_id.in_(gone), CalendarSharingCheck.deleted_at.is_(None))
                .values(deleted_at=now, collected_at=None).execution_options(synchronize_session=False))
        await session.commit()
    ctx.result.rows_deleted += retired
    return retired


@collector(
    id=COLLECTOR_ID,
    title="Calendar sharing",
    source="graph",
    depends_on=["entra.users"],
    permissions=["Calendars.Read"],
    default_schedule="weekly",
    phase=4,
    description=(
        "Who each licensed person's primary calendar is shared with and at what level, "
        "including people outside the organisation."
    ),
)
async def collect_calendar_permissions(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    result.complete = False  # incremental: mailboxes not due are left as they are
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        limits = await load_thresholds(session)
        cap = limits.calendar_mailboxes_per_run
        refresh_days = int(getattr(limits, "calendar_refresh_days", REFRESH_DAYS))
        plans = await load_plan_map(session, EXCHANGE)
    domains = await _verified_domains(ctx)
    stats = {"mailboxes": 0, "collected": 0, "no_mailbox": 0, "out_of_scope": 0, "retry": 0,
             "permissions": 0, "external": 0, "truncated": 0}
    finished = False
    first_page = True
    try:
        while stats["mailboxes"] < cap:
            ids, last = await _next_page(ctx, after, now, refresh_days, plans)
            if last is None:
                finished = True
                break
            room = cap - stats["mailboxes"]
            if len(ids) > room:  # the cap ends inside this page: resume after the last one read
                ids = ids[:room]
                last = ids[-1]
            if ids:
                reqs = [request_for(u) for u in ids]
                parts = await asyncio.gather(
                    *(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20)))
                responses = {k: v for part in parts for k, v in part.items()}
                if first_page and all(responses.get(u) is not None and responses[u].status == 403
                                      for u in ids):
                    ctx.skip(
                        "Calendar permissions were refused for every mailbox. Grant the app "
                        "Calendars.Read, and check no Application Access "
                        "Policy or RBAC scope excludes these mailboxes.",
                        setup_anchor="permissions")
                first_page = False
                checks: list[dict[str, Any]] = []
                perms: list[dict[str, Any]] = []
                swept: list[str] = []
                for uid in ids:
                    resp = responses.get(uid)
                    link = continuation(resp)
                    if link:
                        extra, more = await _follow_pages(ctx, link)
                        check, rows, truncated = read_mailbox(uid, resp, domains, now, extra, more)
                    else:
                        check, rows, truncated = read_mailbox(uid, resp, domains, now)
                    if check is None:
                        stats["retry"] += 1
                        continue
                    stats[check["status"]] = stats.get(check["status"], 0) + 1
                    stats["truncated"] += int(truncated)
                    checks.append(check)
                    perms.extend(rows)
                    swept.append(uid)
                people = await _resolve_people(ctx, {r["shared_with_address"] for r in perms
                                                     if r["shared_with_address"]})
                for r in perms:
                    r["shared_with_user_id"] = people.get(r["shared_with_address"] or "")
                if perms:
                    await ctx.upsert(CalendarPermission, perms, key=["user_id", "permission_key"],
                                     compare=[c for c in perms[0] if c not in ("user_id", "permission_key")])
                await _sweep(ctx, swept)
                if checks:
                    await ctx.upsert(CalendarSharingCheck, checks, key=["user_id"],
                                     compare=[c for c in checks[0] if c not in ("user_id", "collected_at")],
                                     track=False)
                stats["mailboxes"] += len(ids)
                stats["permissions"] += len(perms)
                stats["external"] += sum(1 for r in perms if r["is_external"])
                ctx.add_items(len(ids))
            after = last
            await ctx.save_checkpoint({"after_id": after})
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.error = f"Calendar sharing was not all read: {exc}"
    stats["retired"] = await retire_out_of_scope(ctx, plans)
    if finished:
        await ctx.save_checkpoint({"after_id": ""})  # next run starts a fresh pass
    if stats["retry"] and result.status == "succeeded":
        result.status = "partial"
        result.error = f"{stats['retry']} mailbox(es) could not be read (throttled or failed) and will be tried again."
    result.detail.update({
        "mailboxes_read": stats["mailboxes"],
        "mailboxes_collected": stats["collected"],
        "no_mailbox": stats["no_mailbox"],
        "out_of_scope": stats["out_of_scope"],
        "to_retry": stats["retry"],
        "permissions": stats["permissions"],
        "external_grants": stats["external"],
        "calendars_with_more_than_one_page": stats["truncated"],
        "calendars_truncated": stats["truncated"],
        "retired_grants": stats["retired"],
        "per_run_cap": cap,
        "refresh_days": refresh_days,
        "exchange_plan_check": "enabled Exchange service plan" if plans is not None
        else "SKU service plans not collected yet; nobody excluded",
        "pass_complete": finished,
        "note": "Published calendar links and group calendars are not collected (not available "
                "to app-only Graph).",
    })
    return result
