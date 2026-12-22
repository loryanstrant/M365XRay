"""``teams.channel_messages``: the newest message date per channel, and nothing else, is kept."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.team_models import Channel, Team
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import runner
from worker.collectors import teams_channel_messages as tcm
from worker.graph import RATE_FAMILIES

T1, T2 = "11111111-0000-0000-0000-0000000000a1", "11111111-0000-0000-0000-0000000000a2"
SECRET = "the quarterly numbers are bad"
NEXT = "https://graph.microsoft.com/v1.0/teams/{t}/channels/{c}/messages?$skiptoken=2"


def msg(created: str, modified: str | None = None, kind: str = "message", **kw):
    return {"id": created, "messageType": kind, "createdDateTime": created,
            "lastModifiedDateTime": modified or created, "body": {"content": SECRET}, **kw}


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class FakeGraph:
    def __init__(self, channels: dict, pages: dict | None = None, status: dict | None = None):
        self.channels, self.pages, self.status = channels, pages or {}, status or {}
        self.asked: list[str] = []
        self.followed: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1.0/$batch":
            out = []
            for r in json.loads(request.content)["requests"]:
                channel = unquote(urlsplit(r["url"]).path).split("/")[4]
                self.asked.append(channel)
                status = self.status.get(channel, 200)
                body = self.channels.get(channel, {"value": []}) if status == 200 else {"error": {"code": "Forbidden"}}
                out.append({"id": r["id"], "status": status, "body": body})
            return json_response(200, {"responses": out})
        key = unquote(str(request.url)).split("/v1.0")[1]
        self.followed.append(key)
        return json_response(200, next(v for k, v in self.pages.items() if k in key))


async def _seed(channels: list[dict]) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="11111111-2222-3333-4444-555555555555",
                        client_id="00000000-0000-0000-0000-00000000c11e", client_secret_encrypted="encrypted"))
        s.add(CollectorState(collector_id="teams.channels", enabled=True,
                             last_success_at=datetime.now(timezone.utc)))
        for tid in (T1, T2):
            s.add(Group(id=tid, display_name=tid[-2:], group_type="m365", is_team=True))
            s.add(Team(id=tid, display_name=tid[-2:]))
        for c in channels:
            s.add(Channel(**{"team_id": T1, "membership_type": "standard", **c}))
        await s.commit()


async def _run(fake: FakeGraph, roles=("ChannelMessage.Read.All",)) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[tcm.COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _stored() -> dict[str, Channel]:
    async with SessionLocal() as s:
        return {c.id: c for c in (await s.scalars(select(Channel))).all()}


async def test_keeps_the_newest_message_or_reply_and_no_text():
    await _seed([{"id": "replied"}, {"id": "events"}, {"id": "empty"}])
    fake = FakeGraph({
        "replied": {"value": [msg("2026-11-01T09:00:00Z", replies=[msg("2026-12-03T10:00:00Z")])]},
        "events": {"value": [msg("2026-12-09T00:00:00Z", kind="systemEventMessage"),
                             msg("2026-10-02T00:00:00Z")]},
    })
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    c = await _stored()
    assert c["replied"].last_message_at.replace(tzinfo=timezone.utc) == at("2026-12-03T10:00:00")
    # Someone joining a channel isn't a message.
    assert c["events"].last_message_at.replace(tzinfo=timezone.utc) == at("2026-10-02T00:00:00")
    assert c["empty"].last_message_at is None and c["empty"].messages_checked_at is not None
    assert (row.detail["read"], row.detail["with_messages"], row.detail["uncertain"]) == (3, 2, 0)
    assert SECRET not in json.dumps(row.detail) and all(SECRET not in str(x.raw_json) for x in c.values())


async def test_reads_on_when_an_old_thread_was_only_edited_or_reacted_to():
    await _seed([{"id": "edited"}, {"id": "plain"}])
    fake = FakeGraph(
        {"edited": {"value": [msg("2026-01-01T00:00:00Z", "2026-12-20T00:00:00Z")],
                    "@odata.nextLink": NEXT.format(t=T1, c="edited")},
         "plain": {"value": [msg("2026-12-01T00:00:00Z")], "@odata.nextLink": NEXT.format(t=T1, c="plain")}},
        {"/channels/edited/": {"value": [msg("2026-12-10T00:00:00Z")]}})
    assert (await _run(fake)).status == "succeeded"
    c = await _stored()
    assert c["edited"].last_message_at.replace(tzinfo=timezone.utc) == at("2026-12-10T00:00:00")
    # The other channel's first page already settles it.
    assert len(fake.followed) == 1


async def test_long_threads_are_followed_and_paging_is_bounded():
    await _seed([{"id": "long"}, {"id": "endless"}])
    edited = msg("2026-01-01T00:00:00Z", "2026-12-20T00:00:00Z")
    fake = FakeGraph(
        {"long": {"value": [msg("2026-01-01T00:00:00Z", **{
            "replies": [msg("2026-01-02T00:00:00Z")],
            "replies@odata.nextLink": "https://graph.microsoft.com/v1.0/teams/t/channels/long/messages/1/replies?p=2"})]},
         "endless": {"value": [edited], "@odata.nextLink": NEXT.format(t=T1, c="endless")}},
        {"/1/replies": {"value": [msg("2026-06-01T00:00:00Z")]},
         "/channels/endless/": {"value": [edited], "@odata.nextLink": NEXT.format(t=T1, c="endless")}})
    row = await _run(fake)
    c = await _stored()
    assert c["long"].last_message_at.replace(tzinfo=timezone.utc) == at("2026-06-01T00:00:00")
    assert row.detail["uncertain"] == 1
    assert sum("endless" in f for f in fake.followed) == tcm.MAX_THREAD_PAGES


async def test_a_channel_full_of_system_events_is_never_called_empty(monkeypatch):
    monkeypatch.setattr(tcm, "MAX_THREAD_PAGES", 2)
    await _seed([{"id": "noisy"}, {"id": "endless"}])
    joined = msg("2026-12-20T00:00:00Z", kind="unknownFutureValue")

    def more(c):
        return {"value": [joined], "@odata.nextLink": NEXT.format(t=T1, c=c)}
    fake = FakeGraph(
        {"noisy": more("noisy"), "endless": more("endless")},
        {"/channels/noisy/messages?$top=50": more("noisy"),
         "/channels/noisy/messages?$skiptoken": {"value": [msg("2026-11-26T00:00:00Z")]},
         "/channels/endless/": more("endless")})
    row = await _run(fake)
    c = await _stored()
    assert c["noisy"].last_message_at.replace(tzinfo=timezone.utc) == at("2026-11-26T00:00:00")
    assert c["endless"].messages_checked_at is None and row.detail["uncertain"] == 1


async def test_skips_what_cannot_have_changed_or_cannot_be_read():
    recently = datetime.now(timezone.utc) - timedelta(days=5)
    await _seed([
        {"id": "incoming", "is_incoming": True},
        {"id": "archived-read", "is_archived": True, "messages_checked_at": recently},
        {"id": "archived-new", "is_archived": True},
        {"id": "active-read", "messages_checked_at": recently},
        {"id": "quiet-read", "team_id": T2, "messages_checked_at": recently},
        {"id": "quiet-old", "team_id": T2, "messages_checked_at": recently - timedelta(days=40)},
        {"id": "gone", "deleted_at": recently},
    ])
    async with SessionLocal() as s:
        s.add(GroupActivity(group_id=T2, activity_state="inactive"))
        await s.commit()
    fake = FakeGraph({})
    await _run(fake)
    assert sorted(fake.asked) == ["active-read", "archived-new", "quiet-old"]


async def test_pages_through_every_channel(monkeypatch):
    monkeypatch.setattr(tcm, "PAGE", 2)
    await _seed([{"id": f"c{i}", "team_id": T1 if i < 3 else T2} for i in range(5)])
    fake = FakeGraph({})
    row = await _run(fake)
    assert sorted(fake.asked) == [f"c{i}" for i in range(5)] and row.detail["read"] == 5


async def test_needs_the_permission_and_one_bad_channel_does_not_stop_the_rest():
    await _seed([{"id": "a"}, {"id": "b"}])
    row = await _run(FakeGraph({}), roles=("Group.Read.All",))
    assert row.status == "skipped" and "ChannelMessage.Read.All" in row.skip_reason
    refused = await _run(FakeGraph({}, status={"a": 403, "b": 403}))
    assert refused.status == "skipped"
    row = await _run(FakeGraph({"a": {"value": [msg("2026-12-01T00:00:00Z")]}}, status={"b": 403}))
    c = await _stored()
    assert row.status == "partial" and row.detail["errors"] == 1
    assert c["a"].last_message_at is not None and c["b"].messages_checked_at is None


def test_channel_messages_are_paced_below_their_own_limit():
    import re
    path = "/teams/t/channels/19:x@thread.tacv2/messages"
    first = next(f for f in RATE_FAMILIES if any(re.match(p, path, re.I) for p in f.paths))
    assert first.name == "channel_messages" and first.rate <= 20 * 0.83
