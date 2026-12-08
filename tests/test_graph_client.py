"""Graph client: paging, throttling, $batch, delta and skip detection.

Everything runs against ``httpx.MockTransport`` with synthetic payloads from
``tests/payloads/framework/``; sleeps are recorded, not slept.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from tests.payloads.framework.fakes import Sleeps, json_response, load, make_client
from worker import graph as g


# -- paging -----------------------------------------------------------------
async def test_paged_follows_next_link_verbatim_and_resends_headers():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "skiptoken" in str(request.url):
            return json_response(200, load("users_page2"))
        return json_response(200, load("users_page1"))

    async with make_client(handler) as client:
        items = [
            i async for i in client.paged(
                f"{g.GRAPH_BASE}/users",
                params={"$select": "id,displayName", "$top": 2},
                headers={"ConsistencyLevel": "eventual"},
            )
        ]
    assert [i["displayName"] for i in items] == ["Adele Vance", "Alex Wilber", "Megan Bowen"]
    assert len(seen) == 2
    # The second request is exactly the nextLink: query not rebuilt or duplicated.
    assert str(seen[1].url) == str(httpx.URL(load("users_page1")["@odata.nextLink"]))
    # Custom headers aren't carried over by Graph, so the client re-sends them.
    assert all(r.headers.get("ConsistencyLevel") == "eventual" for r in seen)
    assert all(r.headers["Authorization"].startswith("Bearer ") for r in seen)
    assert client.totals.api_calls == 2


async def test_paged_empty_collection():
    async with make_client(lambda r: json_response(200, load("empty_page"))) as client:
        assert [i async for i in client.paged("/users")] == []


# -- throttling -------------------------------------------------------------
async def test_retry_after_is_honoured_and_counted():
    sleeps = Sleeps()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return json_response(429, load("throttled"), {"Retry-After": "7"})
        return json_response(200, load("empty_page"))

    stats = g.GraphStats()
    token = g.current_stats.set(stats)
    try:
        async with make_client(handler, sleeps=sleeps) as client:
            await client.request("/users")
    finally:
        g.current_stats.reset(token)
    assert sleeps.calls == [7.0, 7.0]
    assert stats.api_calls == 3
    assert stats.throttle_waits == 2
    assert stats.throttle_seconds == 14.0


async def test_503_without_retry_after_uses_exponential_backoff(monkeypatch):
    monkeypatch.setattr(g.random, "random", lambda: 0.0)
    sleeps = Sleeps()
    responses = iter([json_response(503), json_response(503), json_response(200, {"ok": 1})])
    async with make_client(lambda r: next(responses), sleeps=sleeps) as client:
        assert await client.request("/organization") == {"ok": 1}
    assert sleeps.calls == [1.0, 2.0]


async def test_gives_up_after_max_retries():
    sleeps = Sleeps()
    async with make_client(
        lambda r: json_response(429, load("throttled"), {"Retry-After": "1"}),
        sleeps=sleeps, max_retries=2,
    ) as client:
        with pytest.raises(g.GraphThrottledError):
            await client.request("/users")
    assert len(sleeps.calls) == 2


def test_parse_retry_after_seconds_and_http_date():
    assert g.parse_retry_after("10") == 10.0
    assert g.parse_retry_after(None) is None
    assert g.parse_retry_after("soon") is None
    now = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    later = format_datetime(now + timedelta(seconds=30), usegmt=True)
    assert g.parse_retry_after(later, now=now) == 30.0
    assert g.parse_retry_after("-5") == 0.0
    assert g.parse_retry_after("99999") == 300.0  # capped


async def test_a_throttle_pauses_other_requests_to_the_same_host():
    sleeps = Sleeps()
    async with make_client(lambda r: json_response(200, {}), sleeps=sleeps) as client:
        client._gate(g.GRAPH_BASE).pause(5)
        await client.request("/users")
    assert sleeps.calls and 4.0 < sleeps.calls[0] <= 5.0


def test_per_host_concurrency_limits():
    client = make_client(lambda r: json_response(200, {}), concurrency=3)
    assert client._gate("https://graph.microsoft.com/v1.0/users").limit == 3
    assert client._gate("https://api.powerbi.com/v1.0/myorg/admin/groups").limit == 8
    assert client._gate("https://unknown.example.com/x").limit == 4


# -- error classification -----------------------------------------------------
async def test_permission_error_is_detected():
    async with make_client(lambda r: json_response(403, load("error_permission"))) as client:
        with pytest.raises(g.GraphPermissionError) as info:
            await client.request("/users")
    assert info.value.code == "Authorization_RequestDenied"


async def test_licence_error_is_detected():
    async with make_client(lambda r: json_response(403, load("error_licence"))) as client:
        with pytest.raises(g.GraphLicenceError):
            await client.request("/users", params={"$select": "id,signInActivity"})


async def test_other_errors_are_plain_graph_errors():
    async with make_client(lambda r: json_response(404, {"error": {"code": "Request_ResourceNotFound", "message": "nope"}})) as client:
        with pytest.raises(g.GraphError) as info:
            await client.request("/users/x")
    assert not isinstance(info.value, (g.GraphPermissionError, g.GraphLicenceError))
    assert info.value.status == 404


# -- $batch -------------------------------------------------------------------
def _batch_ok(request: httpx.Request, status_for=lambda rid, attempt: 200, attempt=0):
    body = json.loads(request.content)
    return json_response(200, {"responses": [
        {"id": r["id"], "status": status_for(r["id"], attempt),
         "headers": {"Retry-After": "3"} if status_for(r["id"], attempt) == 429 else {},
         "body": {"id": r["id"], "url": r["url"]}}
        for r in body["requests"]
    ]})


async def test_batch_splits_into_twenties_with_relative_urls():
    batches: list[list[dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1.0/$batch"
        batches.append(json.loads(request.content)["requests"])
        return _batch_ok(request)

    reqs = [g.BatchRequest(id=str(i), url=f"{g.GRAPH_BASE}/groups/{i}/owners?$select=id")
            for i in range(45)]
    async with make_client(handler) as client:
        out = await client.batch(reqs)
    assert [len(b) for b in batches] == [20, 20, 5]
    assert batches[0][0]["url"] == "/groups/0/owners?$select=id"
    assert set(out) == {str(i) for i in range(45)}
    assert all(r.ok for r in out.values())
    assert client.totals.api_calls == 3
    assert client.totals.batch_items == 45


async def test_batch_retries_only_throttled_items_after_longest_retry_after():
    sleeps = Sleeps()
    sent: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ids = [r["id"] for r in json.loads(request.content)["requests"]]
        sent.append(ids)
        attempt = len(sent) - 1
        responses = []
        for rid in ids:
            if attempt == 0 and rid in {"b", "c"}:
                responses.append({"id": rid, "status": 429,
                                  "headers": {"Retry-After": "4" if rid == "b" else "9"},
                                  "body": load("throttled")})
            elif rid == "d":
                responses.append({"id": rid, "status": 404, "headers": {},
                                  "body": {"error": {"code": "Request_ResourceNotFound", "message": "gone"}}})
            else:
                responses.append({"id": rid, "status": 200, "headers": {}, "body": {"value": rid}})
        return json_response(200, {"responses": responses})

    reqs = [g.BatchRequest(id=i, url=f"/users/{i}/sponsors") for i in "abcd"]
    async with make_client(handler, sleeps=sleeps) as client:
        out = await client.batch(reqs)
    assert sent == [["a", "b", "c", "d"], ["b", "c"]]
    assert sleeps.calls == [9.0]  # the longest Retry-After among the throttled items
    assert out["b"].ok and out["c"].ok and out["a"].ok
    # A non-throttling error is handed back for the caller to judge, not retried.
    assert out["d"].status == 404
    assert isinstance(out["d"].error(), g.GraphError)


async def test_batch_depends_on_chains_stay_together_and_424_is_retried():
    sent: list[list[dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        reqs = json.loads(request.content)["requests"]
        sent.append(reqs)
        # Throttle the chain the first time it is sent (the second batch).
        first = len(sent) == 2
        out = []
        for r in reqs:
            if first and r["id"] == "x1":
                out.append({"id": "x1", "status": 429, "headers": {"retry-after": "1"}, "body": None})
            elif first and r["id"] == "x2":
                out.append({"id": "x2", "status": 424, "headers": {}, "body": None})
            else:
                out.append({"id": r["id"], "status": 200, "headers": {}, "body": {}})
        return json_response(200, {"responses": out})

    reqs = [g.BatchRequest(id=f"f{i}", url=f"/users/{i}") for i in range(19)]
    reqs += [g.BatchRequest(id="x1", url="/groups/1"),
             g.BatchRequest(id="x2", url="/groups/1/owners", depends_on=["x1"])]
    async with make_client(handler) as client:
        out = await client.batch(reqs)
    # 19 + a chain of 2 can't share a batch of 20, so the chain moves whole.
    assert [len(b) for b in sent[:2]] == [19, 2]
    assert next(r for r in sent[1] if r["id"] == "x2")["dependsOn"] == ["x1"]
    # x1 throttled, x2 failed 424 because of it: both retried together.
    assert [r["id"] for r in sent[2]] == ["x1", "x2"]
    assert out["x1"].ok and out["x2"].ok


def test_chunking_rejects_bad_input():
    with pytest.raises(ValueError):
        g.chunk_batch_requests([g.BatchRequest(id="a", url="/x"), g.BatchRequest(id="A", url="/y")])
    with pytest.raises(ValueError):
        g.chunk_batch_requests([g.BatchRequest(id="a", url="/x", depends_on=["zz"])])
    chain = [g.BatchRequest(id="0", url="/x")] + [
        g.BatchRequest(id=str(i), url="/x", depends_on=[str(i - 1)]) for i in range(1, 21)
    ]
    with pytest.raises(ValueError):
        g.chunk_batch_requests(chain)


# -- delta ------------------------------------------------------------------
async def test_delta_full_sync_follows_next_link_to_delta_link():
    def handler(request: httpx.Request) -> httpx.Response:
        if "skiptoken" in str(request.url):
            return json_response(200, load("delta_page2"))
        return json_response(200, load("delta_page1"))

    async with make_client(handler) as client:
        sync = client.delta(f"{g.GRAPH_BASE}/groups/delta", params={"$select": "id,displayName"})
        items = [i async for i in sync]
    assert [i["displayName"] for i in items] == ["Contoso Marketing", "Contoso Sales"]
    assert sync.full_sync is True
    assert sync.delta_link == load("delta_page2")["@odata.deltaLink"]


async def test_delta_incremental_round_reports_removed_items():
    stored = load("delta_page2")["@odata.deltaLink"]
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return json_response(200, load("delta_incremental"))

    async with make_client(handler) as client:
        sync = client.delta(f"{g.GRAPH_BASE}/groups/delta", params={"$select": "id"}, delta_link=stored)
        items = [i async for i in sync]
    assert urls == [str(httpx.URL(stored))]  # params not re-applied to a delta link
    assert sync.full_sync is False
    assert [g.is_removed(i) for i in items] == [False, True]
    assert sync.delta_link.endswith("next-round-token")


@pytest.mark.parametrize("status,payload", [(410, None), (400, "delta_expired")])
async def test_expired_delta_link_restarts_a_full_sync(status, payload):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "deltatoken=old" in str(request.url):
            return json_response(status, load(payload) if payload else {})
        if "skiptoken" in str(request.url):
            return json_response(200, load("delta_page2"))
        return json_response(200, load("delta_page1"))

    async with make_client(handler) as client:
        sync = client.delta(
            f"{g.GRAPH_BASE}/groups/delta",
            delta_link=f"{g.GRAPH_BASE}/groups/delta?$deltatoken=old",
        )
        items = [i async for i in sync]
    assert sync.resynced and sync.full_sync
    assert len(items) == 2 and len(calls) == 3
