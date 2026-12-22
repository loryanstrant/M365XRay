# Collector: `teams.channel_messages` (Channel message dates)

The date of the newest message (post or reply) in each channel. Message text is never stored or logged.
Source: `worker/collectors/teams_channel_messages.py`.

| | |
|---|---|
| Endpoint | `GET /v1.0/teams/{id}/channels/{id}/messages?$top=10&$expand=replies` through `$batch`; `$top=50` pages when the first 10 threads don't settle it |
| Version | v1.0 |
| Application permissions | **`ChannelMessage.Read.All`** |
| Licence | None |
| Depends on | `teams.channels` |
| Default schedule | Weekly |
| Tables | `channels.last_message_at`, `channels.messages_checked_at` (migration 0059) |
| Change log | None: dates move every run |

## Permission

`ChannelMessage.Read.All` allows message text to be read. The endpoint has no `$select`, so Graph sends whole
messages; the collector looks at `createdDateTime`, `lastModifiedDateTime` and `messageType` and discards the
rest. Microsoft Learn also lists `Group.Read.All`, but a live app-only call holding it was refused on
22 December 2026: "API requires one of 'ChannelMessage.Read.All, ChannelMessage.Read.Group'".
`ChannelMessage.Read.Group` is resource-specific consent, so it can't be used tenant-wide.

## Finding the newest message

Graph lists threads by their last *change*, newest first, and an edit or a reaction is a change. So the first
thread isn't always the one with the newest message. Threads are read until the last one read changed before the
newest message found; nothing after it can be newer. A thread with more replies than one response holds is
followed to its end.

* **System events** (someone joined, a channel was renamed) arrive with a `messageType` other than `message` and
  don't count. They can fill many pages.
* **Deleted messages** count: they were posted on that date.
* **Page limit.** After 60 pages of 50 (`MAX_THREAD_PAGES`) the newest date so far is kept. With none found, the
  channel is left unread rather than called empty. Both are counted as `uncertain` in the run detail.
* `messages_checked_at` with no `last_message_at` means the channel has no messages.

## What isn't read

* Channels another tenant hosts: only the host can list their messages.
* An archived channel, or one in an archived team, once it has been read.
* Channels of a team whose group activity state is `inactive`, if read in the last 30 days.

## Limits and failures

* Channel messages have their own Teams limit, 20 requests a second per app per tenant, with about 83% of it
  sustained. They are paced at 16 a second (`channel_messages` in `worker/graph.py`), so 50,000 channels take
  about an hour. Checkpointed every 100 channels.
* Refused before any channel is read: the run is **skipped** with the reason. A channel that fails after that is
  counted in `errors`, keeps its earlier date and makes the run **partial**. A 404 (deleted since
  `teams.channels` ran) is counted in `not_found`.

## Live check

22 December 2026, 101 channels: 47 with a message, none uncertain, 35 seconds. Every date matched a separate read
of each channel's full history. One channel had over 1,700 threads, almost all system events, with its newest
message well past the first page.

Run it on its own: `python -m worker.run teams.channel_messages`.

## Used by group activity

The Teams surface uses the later of this date and the Teams report's. See
[Group activity](../calculations.md#group-activity).
