"""Collector ``entra.guests``: guest sponsors, home domain and activity state (issue #16).

Guests themselves — profile, ``externalUserState`` (+ change date),
``creationType`` and sign-in activity — are already read by ``entra.users``
into ``users``, so this collector reads only what that one can't:

* ``GET /v1.0/users/{id}/sponsors?$select=id,displayName,mail,userPrincipalName``
  — "List sponsors" (checked against Microsoft Learn on 2026-12-09). Least
  privileged application permission ``User.Read.All``; ``$select`` and
  ``$expand`` are supported; returns a collection of ``user`` and ``group``
  objects (``@odata.type`` says which). No licence requirement. Sent through
  ``$batch`` (20 per call), a page of guests at a time, checkpointed after
  every page so a restarted run resumes.

It also writes ``guests``: the guest's home domain and the derived activity
state (:func:`activity_state`), recomputed for every guest by the
``guests.activity`` derive step after every run.

Design for 330,000 users: guests are read from the ``users`` table (no Graph
enumeration), in pages of :data:`PAGE` by object ID; five batches per page run
concurrently under the Graph host gate. Sponsors change rarely but aren't
exposed by ``users/delta``, so every run re-reads them for every guest.

Run on its own::

    python -m worker.run entra.guests
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update

from shared.guest_activity import guest_row
from shared.guest_models import Guest, UserSponsor
from shared.principals import normalise_object_id
from shared.thresholds import GUEST_ACTIVE_DAYS, GUEST_STALE_DAYS
from shared.upsert import upsert_objects
from shared.user_models import User
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.derive import DeriveContext, derive_step
from worker.graph import (
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphPermissionError,
    relative_graph_url,
)

COLLECTOR_ID = "entra.guests"
PERMISSION = "User.Read.All"
SPONSOR_SELECT = "id,displayName,mail,userPrincipalName"
#: Guests per checkpointed page (one sponsors request each → five batches).
PAGE = 100
_SPONSOR_TYPES = {"#microsoft.graph.user": "user", "#microsoft.graph.group": "group"}
_DERIVE_CHUNK = 1000


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def sponsor_type(item: Mapping[str, Any]) -> str:
    return _SPONSOR_TYPES.get(str(item.get("@odata.type") or ""), "other")


def transform_sponsors(user_id: str, items: Iterable[Any]) -> list[dict[str, Any]]:
    """One guest's sponsors → ``user_sponsors`` rows (by object ID, deduplicated)."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, Mapping):
            continue
        oid = normalise_object_id(item.get("id")) if isinstance(item.get("id"), str) else None
        if not oid:
            continue
        out[oid] = {
            "user_id": user_id,
            "sponsor_id": oid,
            "sponsor_type": sponsor_type(item),
            "display_name": item.get("displayName"),
            "user_principal_name": item.get("userPrincipalName"),
            "mail": item.get("mail"),
            "raw_json": {k: v for k, v in item.items() if k in ("id", "@odata.type")},
        }
    return list(out.values())


def sponsor_request(user_id: str) -> BatchRequest:
    return BatchRequest(id=user_id, url=f"/users/{user_id}/sponsors?$select={SPONSOR_SELECT}")


@dataclass
class SponsorOutcome:
    """What one page of sponsor responses produced (pure, unit-tested)."""

    sponsors: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Sponsor lists that continue on another page: guest ID → nextLink.
    more: dict[str, str] = field(default_factory=dict)
    #: Guests Graph says no longer exist (404): deleted since Users ran.
    gone: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    #: A 403 on any item: the permission is missing or not consented.
    forbidden: bool = False


def read_sponsors(guest_ids: list[str], responses: Mapping[str, BatchResponse]) -> SponsorOutcome:
    """Batch responses for a page of guests → sponsor rows per guest."""
    out = SponsorOutcome()
    for gid in guest_ids:
        resp = responses.get(gid)
        if resp is None:
            out.errors.append(f"{gid}: no response")
        elif resp.ok and isinstance(resp.body, dict):
            out.sponsors[gid] = transform_sponsors(gid, resp.body.get("value") or [])
            if resp.body.get("@odata.nextLink"):
                out.more[gid] = resp.body["@odata.nextLink"]
        elif resp.status == 404:
            out.gone.add(gid)
        else:
            if resp.status == 403:
                out.forbidden = True
            code = ""
            if isinstance(resp.body, dict) and isinstance(resp.body.get("error"), dict):
                code = f" {resp.body['error'].get('code') or ''}".rstrip()
            out.errors.append(f"{gid}: {resp.status}{code}")
    return out


# ---------------------------------------------------------------------------
# Database steps
# ---------------------------------------------------------------------------
_USER_COLS = (
    User.id, User.mail, User.user_principal_name, User.last_successful_sign_in_date_time,
    User.last_sign_in_date_time, User.last_non_interactive_sign_in_date_time,
    User.sign_in_collected_at,
)


def _current_guests():
    return select(*_USER_COLS).where(
        func.lower(User.user_type) == "guest", User.deleted_at.is_(None)
    )


async def _next_page(ctx: CollectorContext, after_id: str) -> list[dict[str, Any]]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            _current_guests().where(User.id > after_id).order_by(User.id).limit(PAGE)
        )).mappings().all()
    return [dict(r) for r in rows]


async def _rest_of_sponsors(ctx: CollectorContext, gid: str, link: str) -> list[dict[str, Any]]:
    items = [s async for s in ctx.graph.paged(relative_graph_url(link))]
    return transform_sponsors(gid, items)


async def _write_page(
    ctx: CollectorContext, users: list[dict[str, Any]], outcome: SponsorOutcome
) -> None:
    now = datetime.now(timezone.utc)
    by_id = {u["id"]: u for u in users}
    rows: list[dict[str, Any]] = []
    for gid, user in by_id.items():
        if gid in outcome.gone:
            continue
        row = guest_row(user, now=now)
        if gid in outcome.sponsors:
            row["sponsor_count"] = len(outcome.sponsors[gid])
            row["sponsors_collected_at"] = now
        rows.append(row)
    # Guests whose sponsors weren't read keep their stored sponsor columns.
    for cols in {tuple(sorted(r)) for r in rows}:
        group = [r for r in rows if tuple(sorted(r)) == cols]
        await ctx.upsert(Guest, group, key=["id"],
                         compare=[c for c in cols if c not in ("id", "activity_derived_at")])
    sponsor_rows = [r for rows_ in outcome.sponsors.values() for r in rows_]
    if sponsor_rows:
        await ctx.upsert(UserSponsor, sponsor_rows, key=["user_id", "sponsor_id"],
                         compare=["sponsor_type", "display_name", "user_principal_name", "mail"])
    if outcome.gone:
        await ctx.mark_deleted(Guest, key="id", ids=sorted(outcome.gone))
        await ctx.mark_deleted(UserSponsor, key="user_id", ids=sorted(outcome.gone))
    read = list(outcome.sponsors)
    if not read:
        return
    # Sponsors no longer listed for guests whose sponsors were read this page.
    t = UserSponsor.__table__
    async with ctx.session_factory() as session:
        res = await session.execute(
            update(t)
            .where(t.c.user_id.in_(read), t.c.deleted_at.is_(None),
                   (t.c.last_seen_run_id.is_(None)) | (t.c.last_seen_run_id != ctx.run_id))
            .values(deleted_at=now, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    ctx.result.rows_deleted += int(res.rowcount or 0)


async def _sponsor_stage(ctx: CollectorContext, after: str) -> dict[str, Any]:
    stats: dict[str, Any] = {"guests": 0, "sponsors": 0, "without_sponsor": 0,
                             "errors": 0, "gone": 0, "pages": 0}
    samples: list[str] = []
    while True:
        users = await _next_page(ctx, after)
        if not users:
            break
        ids = [u["id"] for u in users]
        reqs = [sponsor_request(gid) for gid in ids]
        chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
        parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
        responses = {k: v for part in parts for k, v in part.items()}
        outcome = read_sponsors(ids, responses)
        if outcome.forbidden and not outcome.sponsors:
            raise GraphPermissionError(
                f"every sponsors request was refused ({outcome.errors[0]}); "
                f"{PERMISSION} is probably missing or not consented.",
                status=403, code="Authorization_RequestDenied",
            )
        for gid, link in outcome.more.items():
            outcome.sponsors[gid] += await _rest_of_sponsors(ctx, gid, link)
        await _write_page(ctx, users, outcome)
        ctx.add_items(len(users))
        stats["pages"] += 1
        stats["guests"] += len(outcome.sponsors)
        stats["sponsors"] += sum(len(s) for s in outcome.sponsors.values())
        stats["without_sponsor"] += sum(1 for s in outcome.sponsors.values() if not s)
        stats["errors"] += len(outcome.errors)
        stats["gone"] += len(outcome.gone)
        samples.extend(outcome.errors[: max(0, 10 - len(samples))])
        after = ids[-1]
        await ctx.save_checkpoint({"after_id": after})
    stats["error_sample"] = samples
    return stats


@collector(
    id=COLLECTOR_ID,
    title="Guests",
    source="graph",
    depends_on=["entra.users"],
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=1,
    description=(
        "Guest sponsors, home domain and activity state (never signed in, active, "
        "inactive, stale), on top of the guests Users reads."
    ),
)
async def collect_guests(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    ctx.track(Guest)
    ctx.track(UserSponsor)
    try:
        stats = await _sponsor_stage(ctx, str(cp.get("after_id") or ""))
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.complete = False
        result.error = f"Sponsors were not all read: {exc}"
        stats = {"error_sample": [str(exc)]}
    if stats.get("errors"):
        result.status = "partial"
        result.complete = False
        result.error = result.error or (
            f"Sponsors could not be read for {stats['errors']} guest(s)."
        )
    if result.complete and result.status == "succeeded":
        # The runner sweeps guests not seen this run; their sponsors go with them.
        async with ctx.session_factory() as session:
            gone = (await session.execute(
                select(Guest.id).where(
                    Guest.deleted_at.is_(None),
                    (Guest.last_seen_run_id.is_(None)) | (Guest.last_seen_run_id < ctx.sweep_run_id),
                )
            )).scalars().all()
        if gone:
            await ctx.mark_deleted(UserSponsor, key="user_id", ids=list(gone))
    result.detail.update({
        "guests": stats.get("guests", 0),
        "sponsors": stats.get("sponsors", 0),
        "guests_without_sponsor": stats.get("without_sponsor", 0),
        "sponsor_errors": stats.get("errors", 0),
        "guests_gone": stats.get("gone", 0),
        "error_sample": stats.get("error_sample", []),
        "thresholds": {"active_days": GUEST_ACTIVE_DAYS, "stale_days": GUEST_STALE_DAYS},
    })
    return result


# ---------------------------------------------------------------------------
# Derive step: activity state for every current guest, after every run
# ---------------------------------------------------------------------------
@derive_step("guests.activity", order=100)
async def derive_guest_activity(session, ctx: DeriveContext) -> None:
    """Rebuild domain and activity state for every current guest, wholesale.

    Runs after every collection run, so states move on with the calendar and
    with each Users run's sign-in dates, even when Guests itself didn't run.
    Adds a ``guests.*`` row to ``run_metrics`` per state for trends.
    """
    now = datetime.now(timezone.utc)
    from shared.threshold_settings import load_thresholds

    t = await load_thresholds(session)
    users = [dict(r) for r in (await session.execute(_current_guests())).mappings().all()]
    rows = [guest_row(u, now=now, active_days=t.guest_active_days, stale_days=t.guest_stale_days)
            for u in users]
    for start in range(0, len(rows), _DERIVE_CHUNK):
        await upsert_objects(session, Guest, rows[start:start + _DERIVE_CHUNK],
                             key=["id"], run_id=ctx.run_id)
    current = select(User.id).where(func.lower(User.user_type) == "guest",
                                    User.deleted_at.is_(None))
    await session.execute(
        update(Guest).where(Guest.deleted_at.is_(None), Guest.id.not_in(current))
        .values(deleted_at=now, updated_at=now).execution_options(synchronize_session=False)
    )
    counts: dict[str, int] = {s: 0 for s in ("never_signed_in", "active", "inactive", "stale",
                                             "unknown")}
    for r in rows:
        counts[r["activity_state"]] = counts.get(r["activity_state"], 0) + 1
    ctx.add_metric("guests.total", len(rows))
    for state, n in counts.items():
        ctx.add_metric("guests.activity", n, state)
    without = await session.scalar(
        select(func.count()).select_from(Guest)
        .where(Guest.deleted_at.is_(None), Guest.sponsor_count == 0)
    )
    ctx.add_metric("guests.without_sponsor", without or 0)
    domains = len({r["domain"] for r in rows if r["domain"]})
    ctx.add_metric("guests.domains", domains)
