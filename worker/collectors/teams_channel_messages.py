"""Collector ``teams.channel_messages``: when each channel last had a message.

* ``GET /teams/{id}/channels/{id}/messages?$top=10&$expand=replies`` (v1.0) through
  ``$batch``. Application permission ``ChannelMessage.Read.All``. Learn also lists
  ``Group.Read.All``, but a live app-only call holding it was refused on 22 Dec 2026
  ("API requires one of 'ChannelMessage.Read.All, ChannelMessage.Read.Group'").

The endpoint doesn't support ``$select``, so Graph sends whole messages. Only their dates
and type are looked at; nothing but the newest date is stored or logged.

Threads come newest first by *last change*, and an edit or a reaction is a change. So the
first thread isn't always the one with the newest message: reading goes on until the
remaining threads last changed before the newest message found (:func:`read_newest`).
System events (someone joined, a channel was renamed) are listed too, and can fill many
pages: a live channel had over 1,700 of them around its newest message. A channel still
unsettled at the page limit with no message found is left unread, never "no messages".

Not read: channels another tenant hosts (only the host can list them), an archived channel
already read once, and channels of an inactive team read in the last 30 days.

Run on its own::

    python -m worker.run teams.channel_messages
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update

from shared.dates import parse_iso_datetime
from shared.group_activity_state_models import GroupActivity
from shared.team_models import Channel, Team
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.teams_teams import (
    CHANNELS_ID,
    INACTIVE_REFRESH_DAYS,
    INACTIVE_STATE,
    _gather_batches,
    _raise_if_denied,
    utc_now,
)
from worker.graph import BatchRequest, GraphError, relative_graph_url

COLLECTOR_ID = "teams.channel_messages"
#: Channels per checkpointed page (5 batches of 20).
PAGE = 100
#: Threads asked for first (settles most channels), and per page when that isn't enough
#: (50 is Graph's maximum).
THREADS = 10
MORE_THREADS = 50
#: Pages of ``MORE_THREADS`` read for one channel before stopping.
MAX_THREAD_PAGES = 60


def message_dates(messages: list[Any]) -> tuple[datetime | None, datetime | None]:
    """``(newest message posted, latest change)`` of one thread. System events (someone joined, a
    channel was renamed) aren't messages, but their dates still place the thread in the order."""
    posted: list[datetime] = []
    changed: list[datetime] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        created = parse_iso_datetime(m.get("createdDateTime"))
        modified = parse_iso_datetime(m.get("lastModifiedDateTime")) or created
        if created is not None and m.get("messageType") == "message":
            posted.append(created)
        if modified is not None:
            changed.append(modified)
    return max(posted, default=None), max(changed, default=None)


def messages_url(team_id: str, channel_id: str, top: int) -> str:
    return f"/teams/{team_id}/channels/{channel_id}/messages?$top={top}&$expand=replies"


async def read_newest(graph: Any, body: Any, more_url: str) -> tuple[datetime | None, bool]:
    """``(newest message date, whether it is certain)`` from a channel's first few threads.
    ``more_url`` starts again with bigger pages when those don't settle it."""
    newest: datetime | None = None
    for page in range(MAX_THREAD_PAGES + 1):
        body = body if isinstance(body, dict) else {}
        oldest_change: datetime | None = None
        for thread in body.get("value") or []:
            messages = [thread, *(thread.get("replies") or [])]
            more = thread.get("replies@odata.nextLink")
            if more:
                messages += [r async for r in graph.paged(relative_graph_url(more))]
            posted, oldest_change = message_dates(messages)
            if posted is not None and (newest is None or posted > newest):
                newest = posted
        link = body.get("@odata.nextLink")
        if not link or (newest is not None and oldest_change is not None and oldest_change <= newest):
            return newest, True
        if page < MAX_THREAD_PAGES:
            body = await graph.request(relative_graph_url(link) if page else more_url)
    return newest, False


async def _next_channels(ctx: CollectorContext, after: tuple[str, str], now: datetime
                         ) -> list[tuple[str, str]]:
    """The next page of channels to read, by team and channel ID."""
    recent = Channel.messages_checked_at >= now - timedelta(days=INACTIVE_REFRESH_DAYS)
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Channel.team_id, Channel.id)
            .join(Team, Team.id == Channel.team_id)
            .outerjoin(GroupActivity, GroupActivity.group_id == Channel.team_id)
            .where(Channel.deleted_at.is_(None), Team.deleted_at.is_(None),
                   Channel.is_incoming.is_(False),
                   or_(Channel.messages_checked_at.is_(None),
                       and_(Channel.is_archived.is_not(True), Team.is_archived.is_not(True),
                            or_(GroupActivity.activity_state.is_(None),
                                GroupActivity.activity_state != INACTIVE_STATE, ~recent))),
                   or_(Channel.team_id > after[0],
                       and_(Channel.team_id == after[0], Channel.id > after[1])))
            .order_by(Channel.team_id, Channel.id).limit(PAGE)
        )).all()
    return [(r[0], r[1]) for r in rows]


@collector(
    id=COLLECTOR_ID,
    title="Channel message dates",
    source="graph",
    depends_on=[CHANNELS_ID],
    permissions=["ChannelMessage.Read.All"],
    default_schedule="weekly",
    phase=3,
    description="The date of the newest message in each channel. Message text is never stored.",
)
async def collect_channel_messages(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    saved = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = (str(saved.get("team_id") or ""), str(saved.get("channel_id") or ""))
    stats = {"read": 0, "with_messages": 0, "not_found": 0, "uncertain": 0, "errors": 0}
    samples: list[str] = []
    while page := await _next_channels(ctx, after, now):
        responses = await _gather_batches(ctx, [
            BatchRequest(id=str(i), url=messages_url(t, c, THREADS))
            for i, (t, c) in enumerate(page)])
        found: list[tuple[str, str, datetime | None]] = []
        for i, (team_id, channel_id) in enumerate(page):
            resp = responses.get(str(i))
            if not stats["read"]:
                _raise_if_denied(resp)
            if resp is not None and resp.status == 404:
                stats["not_found"] += 1  # deleted since teams.channels ran
                continue
            try:
                if resp is None or not resp.ok:
                    raise GraphError(str(resp.status if resp else "no response"))
                newest, certain = await read_newest(
                    ctx.graph, resp.body, messages_url(team_id, channel_id, MORE_THREADS))
            except GraphError as exc:
                stats["errors"] += 1
                if len(samples) < 10:
                    samples.append(f"{team_id}/{channel_id}: {exc}")
                continue
            stats["read"] += 1
            stats["with_messages"] += newest is not None
            stats["uncertain"] += not certain
            if certain or newest is not None:
                found.append((team_id, channel_id, newest))
        async with ctx.session_factory() as session:
            for team_id, channel_id, newest in found:
                await session.execute(
                    update(Channel).where(Channel.team_id == team_id, Channel.id == channel_id)
                    .values(last_message_at=newest, messages_checked_at=now, updated_at=Channel.updated_at)
                    .execution_options(synchronize_session=False))
            await session.commit()
        ctx.add_items(len(found))
        after = page[-1]
        await ctx.save_checkpoint({"team_id": after[0], "channel_id": after[1]})
    if stats["errors"]:
        result.status = "partial"
        result.error = f"{stats['errors']} channel(s) could not be read."
    result.detail.update({**stats, "error_sample": samples})
    return result
