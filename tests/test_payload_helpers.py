"""The synthetic Graph payload builders and the fake Graph behave like Graph.

These pin the harness itself, so a collector test that fails is failing on the
collector, not on a fixture. The last group drives the existing
``worker.graph.GraphClient`` through the ``graph_client`` fixture to prove the
fake plugs into real client code: paging, ``429``/``503`` with ``Retry-After``.
"""
from __future__ import annotations

import httpx
import pytest

from tests.payloads.graph import (
    GRAPH_BETA,
    GRAPH_V1,
    FakeGraph,
    batch_error_item,
    batch_handler,
    batch_item,
    batch_requests,
    batch_response,
    batch_throttled_item,
    delta_link,
    delta_pages,
    empty_page,
    forbidden,
    next_link,
    page,
    paged,
    removed,
    throttled,
    unavailable,
)

USERS = [{"id": f"00000000-0000-0000-0000-{i:012d}", "displayName": f"Contoso user {i}"} for i in range(5)]


# --- builders ---------------------------------------------------------------


def test_paged_chains_next_links_and_keeps_every_item():
    pages = paged(USERS, f"{GRAPH_V1}/users?$select=id,displayName", page_size=2)

    assert [len(p["value"]) for p in pages] == [2, 2, 1]
    assert [i for p in pages for i in p["value"]] == USERS
    assert next_link(pages[0]) == f"{GRAPH_V1}/users?$select=id,displayName&$skiptoken=page2"
    assert next_link(pages[1]).endswith("$skiptoken=page3")
    assert next_link(pages[-1]) is None


def test_paged_with_no_items_is_one_empty_page():
    assert paged([], f"{GRAPH_V1}/users") == [empty_page()] == [{"value": []}]


def test_page_annotations():
    body = page(USERS[:1], count=1, context=f"{GRAPH_V1}/$metadata#users")
    assert body["@odata.count"] == 1
    assert body["@odata.context"].endswith("#users")
    assert "@odata.nextLink" not in body


def test_delta_pages_end_with_a_delta_link():
    pages = delta_pages(USERS, f"{GRAPH_V1}/users/delta?$select=id", page_size=3, delta_token="t1")

    assert next_link(pages[0]) is not None and delta_link(pages[0]) is None
    assert next_link(pages[-1]) is None
    assert delta_link(pages[-1]) == f"{GRAPH_V1}/users/delta?$deltatoken=t1"


def test_removed_marks_a_delta_deletion():
    assert removed("abc") == {"id": "abc", "@removed": {"reason": "changed"}}
    assert removed("abc", "deleted")["@removed"]["reason"] == "deleted"


def test_throttled_and_unavailable_carry_retry_after_and_a_graph_error():
    r = throttled(retry_after=7)
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "7"
    assert r.json()["error"]["code"] == "TooManyRequests"

    assert "Retry-After" not in throttled(retry_after=None).headers
    assert unavailable().status_code == 503
    assert unavailable(retry_after=2).headers["Retry-After"] == "2"
    assert forbidden().json()["error"]["code"] == "Authorization_RequestDenied"


def test_partial_batch_response_has_per_item_status():
    body = batch_response(
        batch_item("1", 200, {"id": "u1"}),
        batch_throttled_item("2", retry_after=4),
        batch_error_item("3", 404, "Request_ResourceNotFound", "Gone."),
    )

    by_id = {r["id"]: r for r in body["responses"]}
    assert {k: v["status"] for k, v in by_id.items()} == {"1": 200, "2": 429, "3": 404}
    assert by_id["2"]["headers"]["Retry-After"] == "4"
    assert by_id["3"]["body"]["error"]["code"] == "Request_ResourceNotFound"


# --- the fake Graph -----------------------------------------------------------


async def test_fake_serves_queued_responses_in_order_regardless_of_query():
    fake = FakeGraph()
    pages = paged(USERS, f"{GRAPH_V1}/users", page_size=2)
    fake.add("GET", "/v1.0/users", *pages)

    async with fake.client() as http:
        seen = []
        url: str | None = f"{GRAPH_V1}/users?$select=id"
        while url:
            body = (await http.get(url)).json()
            seen.extend(body["value"])
            url = body.get("@odata.nextLink")

    assert seen == USERS
    assert len(fake.calls("GET", "/users")) == 3
    fake.assert_all_consumed()


async def test_fake_routes_by_version_and_host():
    fake = FakeGraph()
    fake.add("GET", f"{GRAPH_BETA}/users", page([{"id": "beta"}]))
    fake.add("GET", "users", page([{"id": "v1"}]))  # bare path means v1.0
    fake.add("GET", "https://api.powerbi.com/v1.0/myorg/admin/groups", page([{"id": "pbi"}]))

    async with fake.client() as http:
        assert (await http.get(f"{GRAPH_V1}/users")).json()["value"][0]["id"] == "v1"
        assert (await http.get(f"{GRAPH_BETA}/users")).json()["value"][0]["id"] == "beta"
        pbi = await http.get("https://api.powerbi.com/v1.0/myorg/admin/groups")
        assert pbi.json()["value"][0]["id"] == "pbi"


async def test_fake_fails_loudly_on_an_unscripted_request():
    fake = FakeGraph()
    fake.add("GET", "/v1.0/users", empty_page())
    async with fake.client() as http:
        await http.get(f"{GRAPH_V1}/users")
        with pytest.raises(AssertionError, match="unscripted request GET"):
            await http.get(f"{GRAPH_V1}/users")  # queue exhausted


async def test_fake_always_serves_a_sticky_response():
    fake = FakeGraph().always("GET", "/v1.0/organization", page([{"id": "org"}]))
    async with fake.client() as http:
        for _ in range(3):
            assert (await http.get(f"{GRAPH_V1}/organization")).status_code == 200


async def test_batch_handler_builds_a_partial_batch_from_the_request():
    fake = FakeGraph()

    def per_item(sub: dict) -> dict:
        if sub["id"] == "2":
            return batch_throttled_item(sub["id"], retry_after=1)
        return batch_item(sub["id"], 200, {"url": sub["url"]})

    fake.batch(batch_handler(per_item))
    requests = [
        {"id": str(i), "method": "GET", "url": f"/groups/g{i}/owners?$select=id"} for i in (1, 2, 3)
    ]
    async with fake.client() as http:
        resp = await http.post(f"{GRAPH_V1}/$batch", json={"requests": requests})

    assert resp.status_code == 200  # the envelope succeeds even when items do not
    statuses = {r["id"]: r["status"] for r in resp.json()["responses"]}
    assert statuses == {"1": 200, "2": 429, "3": 200}
    assert [r["id"] for r in batch_requests(fake.requests[0])] == ["1", "2", "3"]


async def test_callable_response_sees_the_request():
    fake = FakeGraph()
    fake.add("GET", "/v1.0/users", lambda req: httpx.Response(200, json={"q": req.url.params["$top"]}))
    async with fake.client() as http:
        assert (await http.get(f"{GRAPH_V1}/users", params={"$top": "5"})).json() == {"q": "5"}


# --- with the real GraphClient ------------------------------------------------


async def test_graph_client_follows_next_links(graph_client, fake_graph):
    fake_graph.add("GET", "/v1.0/users", *paged(USERS, f"{GRAPH_V1}/users", page_size=2))

    items = [i async for i in graph_client._paged(f"{GRAPH_V1}/users", params={"$select": "id"})]

    assert items == USERS
    first, *rest = fake_graph.requests
    assert first.url.params["$select"] == "id"
    assert first.headers["Authorization"] == "Bearer fake-token"
    assert all("$skiptoken" in str(r.url) for r in rest)
    fake_graph.assert_all_consumed()


async def test_graph_client_honours_retry_after_on_429_and_503(graph_client, fake_graph):
    fake_graph.add(
        "GET",
        "/v1.0/organization",
        throttled(retry_after=7),
        unavailable(retry_after=3),
        page([{"id": "org"}]),
    )

    body = await graph_client._request(f"{GRAPH_V1}/organization")

    assert body["value"] == [{"id": "org"}]
    assert fake_graph.sleeps == [7.0, 3.0]  # waited what Graph asked, not a guess


async def test_graph_client_backs_off_without_retry_after(graph_client, fake_graph):
    fake_graph.add("GET", "/v1.0/organization", unavailable(), page([]))

    await graph_client._request(f"{GRAPH_V1}/organization")

    assert len(fake_graph.sleeps) == 1 and 1.0 <= fake_graph.sleeps[0] < 2.0


async def test_graph_client_empty_collection(graph_client, fake_graph):
    fake_graph.add("GET", "/v1.0/groups", empty_page())
    assert [i async for i in graph_client._paged(f"{GRAPH_V1}/groups")] == []
