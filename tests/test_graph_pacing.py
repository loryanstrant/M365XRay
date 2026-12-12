"""Graph client plumbing: limit-family pacing, no nested batch retries, token timeout.

Same doubles as ``test_graph_client.py`` (``httpx.MockTransport``, recorded
sleeps). Pacing tests use a fake clock that the fake sleep moves forward, so
the token bucket sees time pass without the test waiting.
"""
from __future__ import annotations

import asyncio
import json
import threading

import httpx
import pytest

from tests.payloads.framework.fakes import FakeAuth, Sleeps, json_response, load
from worker import graph as g


class Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class ClockSleeps(Sleeps):
    """Records sleeps and moves the fake clock on by each one."""

    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self.clock = clock

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        self.clock.now += seconds


def _client(handler, *, clock: Clock, sleeps: Sleeps, **kw) -> g.GraphClient:
    return g.GraphClient(
        FakeAuth(), transport=httpx.MockTransport(handler), sleep=sleeps, clock=clock, **kw
    )


def _ok(request: httpx.Request) -> httpx.Response:
    return json_response(200, {"value": []})


def _batch_ok(request: httpx.Request) -> httpx.Response:
    reqs = json.loads(request.content)["requests"]
    return json_response(200, {"responses": [
        {"id": r["id"], "status": 200, "headers": {}, "body": {}} for r in reqs
    ]})


# -- which paths are paced -----------------------------------------------------------
@pytest.mark.parametrize("url", [
    "/teams/abc",
    "/teams/abc/installedApps?$expand=teamsApp",
    "/teams/abc/channels/19:x/filesFolder",
    "/teams",
    "/chats/19:abc/members",
    "/users/u1/teamwork/installedApps?$expand=teamsAppDefinition",
    "/appCatalogs/teamsApps?$select=id",
    f"{g.GRAPH_BASE}/teams/abc",
    f"{g.GRAPH_BETA}/Teams/abc/permissionGrants",
])
def test_teams_paths_are_in_the_teams_family(url):
    family = g.limit_family(url)
    assert family is not None and family.name == "teams"


@pytest.mark.parametrize("url", [
    "/users/u1",
    "/users/u1/memberOf",
    "/groups/g1/owners",
    "/teamwork/workforceIntegrations",
    "/teamsTemplates",
    "/$batch",
    "https://api.powerbi.com/v1.0/myorg/admin/groups",
    "https://example.com/teams/abc",
])
def test_other_paths_are_not_paced(url):
    assert g.limit_family(url) is None


def test_rate_families_are_data_driven():
    custom = (g.RateFamily(name="planner", rate=5.0, burst=1, paths=(r"/planner/",)),)
    assert g.limit_family("/planner/plans/p1", custom).name == "planner"
    assert g.limit_family("/teams/abc", custom) is None


# -- the pacer -------------------------------------------------------------------------
async def test_teams_requests_are_paced_at_the_family_rate():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    sent_at: list[float] = []

    def handler(request):
        sent_at.append(clock.now)
        return _ok(request)

    async with _client(handler, clock=clock, sleeps=sleeps) as client:
        for i in range(100):
            await client.request(f"/teams/t{i}")
    # The first 25 go at once (the burst); the other 75 at 25 a second.
    assert clock.now - 1000.0 == pytest.approx(75 / 25)
    assert sent_at[24] == pytest.approx(1000.0)
    # Never more than burst + rate in any one second.
    for i, t in enumerate(sent_at):
        assert sum(1 for u in sent_at[i:] if u < t + 1.0) <= 25 + 25
    assert client.totals.paced_seconds == pytest.approx(3.0)
    assert client.totals.throttle_waits == 0  # pacing is not throttling


async def test_other_graph_traffic_is_not_slowed_by_teams_pacing():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    async with _client(_ok, clock=clock, sleeps=sleeps) as client:
        for i in range(40):
            await client.request(f"/teams/t{i}")
        paced = len(sleeps.calls)
        assert paced > 0
        for i in range(200):
            await client.request(f"/users/u{i}")
        await client.request("https://api.powerbi.com/v1.0/myorg/admin/groups")
    assert len(sleeps.calls) == paced


async def test_batch_items_count_against_the_family_one_by_one():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    async with _client(_batch_ok, clock=clock, sleeps=sleeps) as client:
        teams = [g.BatchRequest(id=str(i), url=f"/teams/t{i}/installedApps") for i in range(45)]
        out = await client.batch(teams)
        assert len(out) == 45
        # 45 items at 25 a second with a burst of 25: (45 - 25) / 25 seconds of pacing,
        # though only 3 POSTs were sent.
        assert client.totals.api_calls == 3
        assert clock.now - 1000.0 == pytest.approx(0.8)

        # A batch of other requests is not paced at all.
        before = len(sleeps.calls)
        await client.batch([g.BatchRequest(id=str(i), url=f"/users/u{i}") for i in range(45)])
        assert len(sleeps.calls) == before


async def test_mixed_batch_counts_only_its_teams_items():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    async with _client(_batch_ok, clock=clock, sleeps=sleeps) as client:
        reqs = [g.BatchRequest(id=f"u{i}", url=f"/users/u{i}") for i in range(10)]
        reqs += [g.BatchRequest(id=f"t{i}", url=f"/teams/t{i}") for i in range(10)]
        await client.batch(reqs)
        gate = client._family_gate("teams")
    # Ten Teams slots booked: the bucket's next free slot is 10 intervals on.
    assert gate._tat == pytest.approx(1000.0 + 10 / 25)
    assert sleeps.calls == []


async def test_a_teams_429_pauses_the_teams_family_only():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    calls = {"n": 0}

    def handler(request):
        if request.url.path.startswith("/v1.0/teams/") and calls["n"] == 0:
            calls["n"] += 1
            return json_response(429, load("throttled"), {"Retry-After": "10"})
        return _ok(request)

    async with _client(handler, clock=clock, sleeps=sleeps) as client:
        await client.request("/teams/t1")
        family = client._family_gate("teams")
        host = client._gate(g.GRAPH_BASE)
        assert family.resume_at == pytest.approx(1010.0)
        assert host.resume_at == 0.0  # other Graph traffic was never paused
        assert client.totals.throttle_waits == 1 and sleeps.calls[0] == 10.0


async def test_a_throttled_teams_item_in_a_batch_pauses_the_family_not_the_host():
    clock = Clock()
    sleeps = ClockSleeps(clock)
    sent: list[list[str]] = []

    def handler(request):
        reqs = json.loads(request.content)["requests"]
        sent.append([r["id"] for r in reqs])
        first = len(sent) == 1
        return json_response(200, {"responses": [
            {"id": r["id"], "status": 429 if first and r["id"] == "t1" else 200,
             "headers": {"Retry-After": "7"} if first and r["id"] == "t1" else {}, "body": {}}
            for r in reqs
        ]})

    async with _client(handler, clock=clock, sleeps=sleeps) as client:
        out = await client.batch([g.BatchRequest(id="t1", url="/teams/t1"),
                                  g.BatchRequest(id="u1", url="/users/u1")])
        assert out["t1"].ok and out["u1"].ok
        assert sent == [["t1", "u1"], ["t1"]]
        assert client._family_gate("teams").resume_at == pytest.approx(1007.0)
        assert client._gate(g.GRAPH_BASE).resume_at == 0.0


# -- no nested retries -------------------------------------------------------------
async def test_batch_retries_do_not_nest():
    """Whole-batch throttles and item throttles share one attempt budget."""
    posts: list[int] = []

    def handler(request):
        posts.append(1)
        if len(posts) % 2 == 1:  # every other POST: the whole batch is throttled
            return json_response(429, load("throttled"), {"Retry-After": "1"})
        reqs = json.loads(request.content)["requests"]
        return json_response(200, {"responses": [
            {"id": r["id"], "status": 429, "headers": {"Retry-After": "1"}, "body": None}
            for r in reqs
        ]})

    sleeps = Sleeps()
    async with g.GraphClient(FakeAuth(), transport=httpx.MockTransport(handler),
                             sleep=sleeps, max_retries=3) as client:
        out = await client.batch([g.BatchRequest(id="a", url="/users/a")])
    # max_retries + 1 POSTs in all (it was up to (max_retries + 1) squared before).
    assert len(posts) == 4
    assert out["a"].status == 429  # handed back, still throttled, for the caller to judge
    assert client.totals.retries == 3


async def test_a_batch_post_that_stays_throttled_raises_after_the_budget():
    posts: list[int] = []

    def handler(request):
        posts.append(1)
        return json_response(503, {}, {"Retry-After": "1"})

    async with g.GraphClient(FakeAuth(), transport=httpx.MockTransport(handler),
                             sleep=Sleeps(), max_retries=2) as client:
        with pytest.raises(g.GraphThrottledError):
            await client.batch([g.BatchRequest(id="a", url="/users/a")])
    assert len(posts) == 3


async def test_batch_network_errors_share_the_budget():
    posts: list[int] = []

    def handler(request):
        posts.append(1)
        raise httpx.ConnectError("boom", request=request)

    async with g.GraphClient(FakeAuth(), transport=httpx.MockTransport(handler),
                             sleep=Sleeps(), max_retries=2) as client:
        with pytest.raises(g.GraphError):
            await client.batch([g.BatchRequest(id="a", url="/users/a")])
    assert len(posts) == 3


# -- token timeout -----------------------------------------------------------------
async def test_a_hung_token_request_times_out():
    release = threading.Event()

    class HungApp:
        def acquire_token_for_client(self, scopes):
            release.wait(10)
            return {"access_token": "late"}

    auth = g.GraphAuth("tenant", "client", "secret", timeout=0.05, app=HungApp())
    try:
        with pytest.raises(g.GraphAuthError, match="didn't issue a token"):
            await auth.token()
    finally:
        release.set()  # let the worker thread finish
        await asyncio.sleep(0)


async def test_a_prompt_token_is_returned():
    class App:
        def acquire_token_for_client(self, scopes):
            return {"access_token": "tok"}

    assert await g.GraphAuth("t", "c", "s", app=App()).token() == "tok"
