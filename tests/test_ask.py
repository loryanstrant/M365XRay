"""Ask (issue #67): settings, availability, ownership, the SSE flow, tool scoping, retention and usage.

No test calls a real model: :func:`api.ask_engine.call_model` is replaced with a scripted fake, and the HTTP
layer of the real call is tested against ``httpx.MockTransport``.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from fastapi import Depends, HTTPException, Query
from sqlalchemy import select

from api import ask_engine, ask_tools
from api.auth import CurrentUser, Roles, create_access_token
from api.routers.concerns import concern_filter
from shared import ask_config
from shared.ask_models import AskMessage, AskSession, AskUsage
from shared.crypto import decrypt, encrypt
from shared.db import SessionLocal, get_session
from shared.models import AppConfig, AppUser, User
from shared.security import hash_password
from worker import retention

ORG_GROUP = "org-group"
NOW = datetime.now(timezone.utc)
CEO = "aaaaaaaa-0000-4000-8000-000000000001"
MGR = "aaaaaaaa-0000-4000-8000-000000000002"
STAFF = "aaaaaaaa-0000-4000-8000-000000000003"
OTHER = "aaaaaaaa-0000-4000-8000-000000000004"
ADOPTER = "aaaaaaaa-0000-4000-8000-0000000000ad"
BASE = "https://example.openai.azure.com/openai/v1"
NOT_AVAILABLE = {"detail": "Ask isn't available."}


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == ADOPTER

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}


def _user(uid: str, name: str, **kw: Any) -> User:
    base = dict(id=uid, display_name=name, user_principal_name=f"{name.split()[0].lower()}@contoso.com",
                user_type="Member", account_enabled=True, department="Sales",
                first_seen_run_id=1, last_seen_run_id=1)
    base.update(kw)
    return User(**base)


async def _seed(*, ask: bool = True) -> None:
    async with SessionLocal() as s:
        cfg = AppConfig(id=1, adoption_group_id=ORG_GROUP)
        if ask:
            cfg.ask_enabled = True
            cfg.ask_base_url = BASE
            cfg.ask_model = "gpt-test"
            cfg.ask_api_key_encrypted = encrypt("sk-test-key")
            cfg.ask_consented_at = NOW
            cfg.ask_consented_by = "admin"
        s.add(cfg)
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add_all([
            _user(CEO, "Adele Vance"),
            _user(MGR, "Ben Walters", manager_id=CEO),
            _user(STAFF, "Chloe Smith", manager_id=MGR),
            _user(OTHER, "Dan Other", manager_id=CEO, department="Finance"),
        ])
        await s.commit()


def _events(text: str) -> list[tuple[str, Any]]:
    out = []
    for block in text.split("\n\n"):
        lines = [ln for ln in block.splitlines() if ln and not ln.startswith(":")]
        if not lines:
            continue
        event = next(ln[len("event: "):] for ln in lines if ln.startswith("event: "))
        data = json.loads(next(ln[len("data: "):] for ln in lines if ln.startswith("data: ")))
        out.append((event, data))
    return out


def _call(name: str, args: dict[str, Any], call_id: str = "call-1") -> dict[str, Any]:
    return {"output": [{"type": "function_call", "name": name, "arguments": json.dumps(args), "call_id": call_id}],
            "usage": {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 40}}}


def _say(text: str) -> dict[str, Any]:
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
            "usage": {"input_tokens": 200, "output_tokens": 50}}


class FakeModel:
    """Scripted replies; records what it was sent (a copy, as the loop keeps adding to the list)."""

    def __init__(self, *replies: dict[str, Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, items, tools, *, config):
        self.calls.append({"items": [dict(i) for i in items], "tools": [t["name"] for t in tools],
                           "config": config})
        return self.replies.pop(0)


async def _new_session(client, headers, **body) -> int:
    r = await client.post("/ask/sessions", json={"title": None, "about": None, **body}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def test_auth_header_is_chosen_by_host() -> None:
    azure = ask_config.auth_headers("https://x.openai.azure.com/openai/v1", "k")
    assert azure["api-key"] == "k" and "Authorization" not in azure
    cognitive = ask_config.auth_headers("https://x.cognitiveservices.azure.com/openai/v1", "k")
    assert cognitive["api-key"] == "k" and "Authorization" not in cognitive
    openai = ask_config.auth_headers("https://api.openai.com/v1", "k")
    assert openai["Authorization"] == "Bearer k" and "api-key" not in openai


def test_endpoint_is_kept_as_pasted_and_calls_go_to_responses() -> None:
    # Stored whole: path and query kept, only a trailing slash trimmed.
    assert ask_config.validate_base_url(BASE + "/responses/") == BASE + "/responses"
    legacy = "https://x.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview"
    assert ask_config.validate_base_url(legacy) == legacy
    url = ask_config.responses_url
    assert url(BASE + "/responses") == BASE + "/responses"
    assert url(BASE) == BASE + "/responses"
    assert url(legacy) == legacy
    # An Azure host with only /openai (or nothing) goes to the v1 API, not the un-versioned path that 404s.
    assert url("https://x.cognitiveservices.azure.com/openai") == (
        "https://x.cognitiveservices.azure.com/openai/v1/responses")
    assert url("https://x.openai.azure.com/") == "https://x.openai.azure.com/openai/v1/responses"
    assert url("https://api.openai.com/v1") == "https://api.openai.com/v1/responses"
    assert url("http://localhost:8080/v1/") == "http://localhost:8080/v1/responses"


def test_validation_rules() -> None:
    with pytest.raises(ask_config.AskConfigError):
        ask_config.validate_base_url("http://example.com/v1")
    assert ask_config.validate_base_url("http://localhost:8080/v1") == "http://localhost:8080/v1"
    with pytest.raises(ask_config.AskConfigError):
        ask_config.validate_model("gpt 5")
    with pytest.raises(ask_config.AskConfigError):
        ask_config.validate_effort("extreme")
    for bad in (6, 366):
        with pytest.raises(ask_config.AskConfigError):
            ask_config.validate_retention(bad)
    cfg = AppConfig(id=1)
    with pytest.raises(ask_config.AskConfigError, match="API key"):
        ask_config.apply(cfg, enabled=True, base_url=BASE, model="m", reasoning_effort="", api_key=None,
                         retention=90, username="admin")
    # No consent box: turning it on with everything filled in is enough.
    ask_config.apply(cfg, enabled=True, base_url=BASE, model="m", reasoning_effort="", api_key="k",
                     retention=90, username="admin")
    assert cfg.ask_enabled is True and cfg.ask_consented_by == "admin"


async def test_admin_config_encrypts_the_key_and_records_who_turned_it_on(client) -> None:
    await _seed(ask=False)
    assert (await client.get("/admin/ask/config", headers=_as(STAFF))).status_code == 403
    assert (await client.get("/admin/ask/usage", headers=_as(ADOPTER))).status_code == 403

    body = {"enabled": True, "base_url": BASE + "/responses/", "model": "gpt-test", "reasoning_effort": "low",
            "api_key": "sk-secret-value", "retention_days": 90}
    r = await client.put("/admin/ask/config", json=body, headers=ADMIN)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["enabled"] is True and view["has_api_key"] is True and view["base_url"] == BASE + "/responses"
    assert view["consented_by"] == "admin" and view["consented_at"]
    assert view["efforts"] == ["", "none", "minimal", "low", "medium", "high"]
    assert "sk-secret-value" not in r.text
    assert "sk-secret-value" not in (await client.get("/admin/ask/config", headers=ADMIN)).text
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        assert cfg.ask_api_key_encrypted != "sk-secret-value"
        assert decrypt(cfg.ask_api_key_encrypted) == "sk-secret-value"
    status = (await client.get("/ask/status", headers=_as(STAFF))).json()
    assert status["available"] is True and status["reason"] is None and status["model"] == "gpt-test"

    # null keeps the key; turning Ask off clears who turned it on.
    r = await client.put("/admin/ask/config", headers=ADMIN, json={
        **body, "enabled": False, "api_key": None})
    view = r.json()
    assert view["enabled"] is False and view["has_api_key"] is True and view["consented_at"] is None
    assert (await client.get("/ask/status", headers=_as(STAFF))).json()["available"] is False

    # A saved key is never sent to a new host.
    r = await client.put("/admin/ask/config", headers=ADMIN, json={
        **body, "base_url": "https://elsewhere.example.com/v1", "api_key": None})
    assert r.status_code == 422 and "host" in r.json()["detail"]

    # "" clears the key; then it can't be turned on.
    r = await client.put("/admin/ask/config", headers=ADMIN, json={**body, "enabled": False, "api_key": ""})
    assert r.json()["has_api_key"] is False
    r = await client.put("/admin/ask/config", headers=ADMIN, json={**body, "api_key": None})
    assert r.status_code == 422 and "API key" in r.json()["detail"]

    for days in (3, 400):
        r = await client.put("/admin/ask/config", headers=ADMIN, json={**body, "retention_days": days})
        assert r.status_code == 422


async def test_admin_test_uses_the_saved_key_only_on_the_saved_host(client, monkeypatch) -> None:
    await _seed()
    seen: list[tuple[str, str | None]] = []

    async def fake_run_test(base_url, model, effort, api_key, **_kw):
        seen.append((base_url, api_key))
        return {"ok": True, "message": "ok", "seconds": 0.1}

    monkeypatch.setattr(ask_config, "run_test", fake_run_test)
    r = await client.post("/admin/ask/test", headers=ADMIN, json={"base_url": BASE, "model": "gpt-test"})
    assert r.json()["ok"] is True and seen[-1] == (BASE, "sk-test-key")
    await client.post("/admin/ask/test", headers=ADMIN, json={"base_url": "https://evil.example.com/v1",
                                                              "model": "gpt-test"})
    assert seen[-1][1] is None


# ---------------------------------------------------------------------------
# Availability and ownership
# ---------------------------------------------------------------------------
ROUTES = [("GET", "/ask/starters", None), ("GET", "/ask/sessions", None),
          ("POST", "/ask/sessions", {"title": None, "about": None}), ("GET", "/ask/sessions/1", None),
          ("PATCH", "/ask/sessions/1", {"title": "x"}), ("DELETE", "/ask/sessions/1", None),
          ("POST", "/ask/sessions/1/messages", {"content": "hi"})]


async def test_every_ask_route_is_404_until_ask_is_available(client) -> None:
    await _seed(ask=False)
    assert (await client.get("/ask/status")).status_code == 401
    status = (await client.get("/ask/status", headers=_as(STAFF))).json()
    assert status["available"] is False and status["enabled"] is False
    assert status["reason"] == "An administrator hasn't turned on Ask."
    assert status["retention_days"] == 90 and status["provider_note"]
    for method, path, body in ROUTES:
        r = await client.request(method, path, json=body, headers=_as(STAFF))
        assert r.status_code == 404 and r.json() == NOT_AVAILABLE, (method, path)
    # Configured but not turned on: still not available.
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.ask_enabled, cfg.ask_base_url, cfg.ask_model = False, BASE, "gpt-test"
        cfg.ask_api_key_encrypted = encrypt("k")
        await s.commit()
    status = (await client.get("/ask/status", headers=_as(STAFF))).json()
    assert status["configured"] is True and status["available"] is False
    assert (await client.get("/ask/sessions", headers=ADMIN)).json() == NOT_AVAILABLE
    # Turned on (no separate consent needed): available.
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.ask_enabled, cfg.ask_consented_at = True, None
        await s.commit()
    assert (await client.get("/ask/status", headers=_as(STAFF))).json()["available"] is True


async def test_conversations_belong_to_their_owner(client) -> None:
    await _seed()
    mine, theirs = _as(STAFF), _as(OTHER)
    sid = await _new_session(client, mine)
    for method, path, body in ROUTES[3:]:
        path = path.replace("/1", f"/{sid}")
        r = await client.request(method, path, json=body, headers=theirs)
        assert r.status_code == 404, (method, path)
    # Administrators can't read someone else's conversation either.
    assert (await client.get(f"/ask/sessions/{sid}", headers=ADMIN)).status_code == 404
    assert (await client.get("/ask/sessions", headers=theirs)).json() == []
    listed = (await client.get("/ask/sessions", headers=mine)).json()
    assert [s["id"] for s in listed] == [sid] and listed[0]["title"] == "New conversation"
    assert listed[0]["title_by"] == "auto" and listed[0]["message_count"] == 0

    assert (await client.patch(f"/ask/sessions/{sid}", json={"title": "  "}, headers=mine)).status_code == 422
    renamed = (await client.patch(f"/ask/sessions/{sid}", json={"title": "Licences  check"}, headers=mine)).json()
    assert renamed["title"] == "Licences check" and renamed["title_by"] == "user"
    assert [s["id"] for s in (await client.get("/ask/sessions", params={"q": "LICENCE"}, headers=mine)).json()] == [sid]
    assert (await client.get("/ask/sessions", params={"q": "nothing"}, headers=mine)).json() == []
    assert (await client.delete(f"/ask/sessions/{sid}", headers=mine)).json() == {"ok": True}
    assert (await client.get(f"/ask/sessions/{sid}", headers=mine)).status_code == 404


async def test_starters_follow_the_role(client) -> None:
    await _seed()
    person = (await client.get("/ask/starters", headers=_as(STAFF))).json()["questions"]
    adoption = (await client.get("/ask/starters", headers=_as(ADOPTER))).json()["questions"]
    assert 4 <= len(person) <= 6 and 4 <= len(adoption) <= 6 and person != adoption


async def test_about_is_checked_like_its_page(client) -> None:
    await _seed()
    r = await client.post("/ask/sessions", json={"title": None, "about": {"type": "user", "id": OTHER}},
                          headers=_as(STAFF))
    assert r.status_code == 404
    r = await client.post("/ask/sessions", json={"title": None, "about": {"type": "group", "id": "g1"}},
                          headers=_as(STAFF))
    assert r.status_code == 403
    r = await client.post("/ask/sessions", json={"title": None, "about": {"type": "user", "id": STAFF}},
                          headers=_as(STAFF))
    assert r.status_code == 200
    s = r.json()
    assert (s["about_type"], s["about_id"], s["about_label"]) == ("user", STAFF, "Chloe Smith")
    r = await client.post("/ask/sessions", json={"title": None, "about": {"type": "user", "id": OTHER}},
                          headers=_as(ADOPTER))
    assert r.status_code == 200 and r.json()["about_label"] == "Dan Other"
    r = await client.post("/ask/sessions", json={"title": None, "about": {"type": "team", "id": OTHER}},
                          headers=_as(ADOPTER))
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Asking: the SSE flow
# ---------------------------------------------------------------------------
async def test_a_question_streams_status_and_an_answer_with_steps(client, monkeypatch) -> None:
    await _seed()
    fake = FakeModel(_call("get_person", {"id": STAFF}), _say(f"You own no groups. [Chloe Smith](/users/{STAFF})"))
    monkeypatch.setattr(ask_engine, "call_model", fake)
    me = _as(STAFF)
    sid = await _new_session(client, me)

    r = await client.post(f"/ask/sessions/{sid}/messages", json={"content": "Which groups do I own?"}, headers=me)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    events = _events(r.text)
    names = [e for e, _ in events]
    assert names[:2] == ["session", "user"] and names[-1] == "done" and "error" not in names
    assert events[1][1]["role"] == "user" and events[1][1]["content"] == "Which groups do I own?"
    statuses = [d["text"] for e, d in events if e == "status"]
    assert statuses[0] == "Thinking…" and "Looking up a person…" in statuses
    answer = next(d for e, d in events if e == "message")
    assert answer["role"] == "assistant" and answer["content"].startswith("You own no groups.")
    assert len(answer["steps"]) == 1
    step = answer["steps"][0]
    assert set(step) == {"tool", "label", "ms"} and step["tool"] == "get_person"
    assert step["label"] == "Looking up a person"
    renamed = [d for e, d in events if e == "session"][-1]
    assert renamed["title"] == "Which groups do I own?" and renamed["title_by"] == "auto"
    assert renamed["message_count"] == 2

    # Stored with the arguments; the browser never gets them.
    async with SessionLocal() as s:
        msgs = (await s.scalars(select(AskMessage).where(AskMessage.session_id == sid)
                                .order_by(AskMessage.id))).all()
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert msgs[1].steps[0]["tool"] == "get_person" and msgs[1].steps[0]["args"] == {"id": STAFF}
    body = (await client.get(f"/ask/sessions/{sid}", headers=me)).json()
    assert body["session"]["message_count"] == 2
    assert all(set(st) == {"tool", "label", "ms"} for m in body["messages"] for st in m["steps"])

    # The model was offered only the person's tools, grounded in a prompt with today's date and scope,
    # and got the tool's output back against its call id.
    assert set(fake.calls[0]["tools"]) == {"get_person", "data_freshness"}
    system = fake.calls[0]["items"][0]
    assert system["role"] == "system" and "You can see: your own footprint" in system["content"]
    assert NOW.strftime("%Y") in system["content"]
    out = next(i for i in fake.calls[1]["items"] if i.get("type") == "function_call_output")
    assert out["call_id"] == "call-1" and STAFF in out["output"] and "Chloe Smith" in out["output"]
    assert fake.calls[0]["config"].api_key == "sk-test-key"

    # Usage counted for today and the caller's role: two calls.
    async with SessionLocal() as s:
        row = (await s.scalars(select(AskUsage))).one()
    assert (row.role, row.calls, row.failed, row.input_tokens, row.cached_tokens, row.output_tokens) == \
        ("person", 2, 0, 300, 40, 60)

    # A second question carries the history and does not rename the conversation.
    fake2 = FakeModel(_say("Still none."))
    monkeypatch.setattr(ask_engine, "call_model", fake2)
    r = await client.post(f"/ask/sessions/{sid}/messages", json={"content": "And now?"}, headers=me)
    names = [e for e, _ in _events(r.text)]
    assert names.count("session") == 1 and "message" in names
    sent = fake2.calls[0]["items"]
    assert [i["role"] for i in sent] == ["system", "user", "assistant", "user"]
    assert sent[1]["content"] == "Which groups do I own?" and sent[-1]["content"] == "And now?"


async def test_a_model_failure_ends_with_an_error_event(client, monkeypatch) -> None:
    await _seed()

    async def boom(items, tools, *, config):
        raise ask_engine.AskModelError("The language model returned HTTP 401: bad key")

    monkeypatch.setattr(ask_engine, "call_model", boom)
    me = _as(STAFF)
    sid = await _new_session(client, me)
    events = _events((await client.post(f"/ask/sessions/{sid}/messages", json={"content": "Hi"}, headers=me)).text)
    names = [e for e, _ in events]
    assert names[-2:] == ["error", "done"] and "message" not in names
    assert "HTTP 401" in events[-2][1]["message"]
    async with SessionLocal() as s:
        row = (await s.scalars(select(AskUsage))).one()
    assert row.calls == 1 and row.failed == 1


async def test_question_length_is_checked(client) -> None:
    await _seed()
    me = _as(STAFF)
    sid = await _new_session(client, me)
    assert (await client.post(f"/ask/sessions/{sid}/messages", json={"content": ""}, headers=me)).status_code == 422
    assert (await client.post(f"/ask/sessions/{sid}/messages", json={"content": "x" * 4001},
                              headers=me)).status_code == 422


async def test_the_tool_loop_is_bounded(client, monkeypatch) -> None:
    await _seed()
    fake = FakeModel(*[_call("data_freshness", {}, f"c{i}") for i in range(ask_engine.MAX_TOOL_ROUNDS + 1)])
    monkeypatch.setattr(ask_engine, "call_model", fake)
    me = _as(STAFF)
    sid = await _new_session(client, me)
    events = _events((await client.post(f"/ask/sessions/{sid}/messages", json={"content": "Loop"}, headers=me)).text)
    answer = next(d for e, d in events if e == "message")
    assert "ran out of lookups" in answer["content"]
    assert len(answer["steps"]) == ask_engine.MAX_TOOL_ROUNDS
    assert len(fake.calls) == ask_engine.MAX_TOOL_ROUNDS + 1


# ---------------------------------------------------------------------------
# The model call (HTTP layer)
# ---------------------------------------------------------------------------
async def test_model_call_retries_honours_retry_after_and_drops_reasoning(monkeypatch) -> None:
    waits: list[float] = []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(ask_engine, "_sleep", no_sleep)
    replies = [httpx.Response(429, headers={"Retry-After": "3"}),
               httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'reasoning.effort'."}}),
               httpx.Response(200, json=_say("OK"))]
    seen: list[tuple[dict[str, str], dict[str, Any]]] = []

    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((dict(request.headers), json.loads(request.content)))
        urls.append(str(request.url))
        return replies.pop(0)

    config = ask_config.ModelConfig(BASE, "gpt-test", "low", "k")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        resp = await ask_engine.post_responses(http, config, {"model": "gpt-test", "input": [],
                                                              "reasoning": {"effort": "low"}})
    assert ask_engine.output_text(resp) == "OK"
    assert waits == [3.0]
    assert "reasoning" in seen[1][1] and "reasoning" not in seen[2][1]
    assert seen[0][0]["api-key"] == "k" and "authorization" not in seen[0][0]
    assert urls[0] == BASE + "/responses"

    def always_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="busy")

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_500)) as http:
        with pytest.raises(ask_engine.AskModelError, match="HTTP 503"):
            await ask_engine.post_responses(http, ask_config.ModelConfig("https://api.openai.com/v1", "m", "", "k"),
                                            {"model": "m", "input": []})


# ---------------------------------------------------------------------------
# Tools: role scoping
# ---------------------------------------------------------------------------
def _ctx(session, oid: str | None = None, *, admin: bool = False, adoption: bool = False,
         manager: bool = False) -> ask_tools.ToolContext:
    user = CurrentUser(username=f"{oid}@contoso.com" if oid else "admin", role="admin" if admin and not oid else "viewer",
                       oid=oid)
    roles = Roles(is_admin=admin, is_adoption=adoption or admin, is_manager=manager, has_person_view=bool(oid))
    return ask_tools.ToolContext(user, roles, session)


async def _run(ctx: ask_tools.ToolContext, name: str, **args: Any) -> str:
    offered = {t.name for t in ask_tools.tools_for(ctx.roles)}
    return await ask_tools.run_tool(ctx, name, args, offered)


def _names(roles: Roles) -> set[str]:
    return {t.name for t in ask_tools.tools_for(roles)}


async def test_tools_offered_follow_the_roles(session) -> None:
    person = _ctx(session, STAFF).roles
    manager = _ctx(session, MGR, manager=True).roles
    adoption = _ctx(session, ADOPTER, adoption=True).roles
    admin = _ctx(session, admin=True).roles
    assert _names(person) == {"get_person", "data_freshness"}
    assert _names(manager) == {"search", "get_person", "my_team", "data_freshness"}
    assert {"get_app", "list_concerns"}.isdisjoint(_names(adoption))
    assert {"get_group", "get_team", "get_site", "overview_metrics", "licences", "trends", "activity",
            "power_bi", "power_platform", "what_changed"} <= _names(adoption)
    assert _names(admin) == set(ask_tools.TOOLS)
    assert ask_tools.search_kinds(manager) == ["people"]
    assert "apps" not in ask_tools.search_kinds(adoption) and "apps" in ask_tools.search_kinds(admin)


async def test_a_person_sees_only_themselves(session) -> None:
    await _seed()
    ctx = _ctx(session, STAFF)
    for other in (OTHER, MGR, CEO):
        out = json.loads(await _run(ctx, "get_person", id=other))
        assert out == {"error": "Not found, or not something you can see."}
    mine = await _run(ctx, "get_person")
    assert STAFF in mine and "Chloe Smith" in mine and '"is_you": true' in mine
    # Tools not offered to a person are refused, even if named.
    for name in ("my_team", "search", "get_group", "licences"):
        out = json.loads(await _run(ctx, name))
        assert out["error"].startswith("There is no tool called")


async def test_a_manager_sees_only_their_line(session) -> None:
    await _seed()
    ctx = _ctx(session, MGR, manager=True)
    assert "Chloe Smith" in await _run(ctx, "get_person", id=STAFF)
    assert json.loads(await _run(ctx, "get_person", id=OTHER))["error"].startswith("Not found")
    team = json.loads(await _run(ctx, "my_team"))
    assert [p["id"] for p in team["people"]] == [STAFF] and team["is_you"] is True
    assert json.loads(await _run(ctx, "my_team", manager_id=CEO))["error"].startswith("Not found")
    found = json.loads(await _run(ctx, "search", query="dan"))
    assert found["results"]["people"]["total"] == 0
    found = json.loads(await _run(ctx, "search", query="chloe", kinds=["people", "groups"]))
    assert [p["id"] for p in found["results"]["people"]["items"]] == [STAFF]
    assert found["results"]["people"]["items"][0]["page"] == f"/users/{STAFF}"
    assert found["not_available_to_you"] == ["groups"]


async def test_adoption_cannot_use_admin_tools(session) -> None:
    await _seed()
    ctx = _ctx(session, ADOPTER, adoption=True)
    assert "Dan Other" in await _run(ctx, "get_person", id=OTHER)
    for name, args in (("get_app", {"app_id": "00000000-0000-4000-8000-000000000001"}), ("list_concerns", {})):
        out = json.loads(await _run(ctx, name, **args))
        assert out["error"].startswith("There is no tool called")
        # Offered or not, the tool applies the route's own gate.
        out = json.loads(await ask_tools.run_tool(ctx, name, args, {name}))
        assert out["error"].startswith("There is no tool called")
        with pytest.raises(HTTPException) as exc:
            await ask_tools.TOOLS[name].fn(ctx, **args)
        assert exc.value.status_code == 403
    people = json.loads(await _run(ctx, "search", query="contoso", kinds=["people"]))
    assert people["results"]["people"]["total"] == 4
    assert json.loads(await _run(ctx, "licences"))["page"] == "/licences"


async def test_admin_without_a_directory_identity_must_name_the_person(session) -> None:
    await _seed()
    ctx = _ctx(session, admin=True)
    assert "Give the person's id" in await _run(ctx, "get_person")
    assert "Ben Walters" in await _run(ctx, "get_person", id=MGR)
    concerns = json.loads(await _run(ctx, "list_concerns"))
    assert concerns["page"] == "/concerns" and "checks_with_findings" in concerns


async def test_data_freshness_is_for_everyone_with_detail_by_role(session) -> None:
    await _seed()
    person = json.loads(await _run(_ctx(session, STAFF), "data_freshness"))
    assert "last_collection" in person and "collectors" not in person
    adoption = await _run(_ctx(session, ADOPTER, adoption=True), "data_freshness")
    assert '"collectors": [{' in adoption and '"reason"' not in adoption  # reasons are for admins


async def test_call_route_unwraps_query_defaults() -> None:
    async def handler(q: str | None = Query(None), page: int = Query(1, ge=1), items: list[str] = Query(default=[]),
                      flag: bool = False, concern: str | None = Depends(concern_filter),
                      session=Depends(get_session)):
        return dict(q=q, page=page, items=items, flag=flag, concern=concern, session=session)

    out = await ask_tools.call_route(handler, session="S", flag=True)
    assert out == {"q": None, "page": 1, "items": [], "flag": True, "concern": None, "session": "S"}
    with pytest.raises(TypeError):
        await ask_tools.call_route(handler)  # the session dependency must be given
    with pytest.raises(TypeError):
        await ask_tools.call_route(handler, session="S", nope=1)


def test_tool_output_is_capped() -> None:
    out = ask_tools.compact({"rows": ["x" * 100] * 500})
    assert len(out) <= ask_tools.MAX_TOOL_OUTPUT and out.endswith("[output cut to fit]")


# ---------------------------------------------------------------------------
# Retention and usage
# ---------------------------------------------------------------------------
async def test_retention_deletes_old_conversations_and_their_messages() -> None:
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, ask_retention_days=30))
        old = AskSession(owner="x", title="old", created_at=now - timedelta(days=100),
                         updated_at=now - timedelta(days=40))
        recent = AskSession(owner="x", title="recent", created_at=now - timedelta(days=100),
                            updated_at=now - timedelta(days=5))
        s.add_all([old, recent])
        await s.flush()
        s.add_all([AskMessage(session_id=old.id, role="user", content="q", steps=[], created_at=now),
                   AskMessage(session_id=recent.id, role="user", content="q", steps=[], created_at=now)])
        await s.commit()
        recent_id = recent.id
    assert await retention.prune_ask_sessions(SessionLocal, now=now) == 1
    async with SessionLocal() as s:
        assert [a.title for a in (await s.scalars(select(AskSession))).all()] == ["recent"]
        assert [m.session_id for m in (await s.scalars(select(AskMessage))).all()] == [recent_id]
    # The full prune runs it too, and reports it.
    assert (await retention.prune(SessionLocal, 26, now=now + timedelta(days=60)))["ask_sessions"] == 1


async def test_retention_defaults_to_90_days() -> None:
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    async with SessionLocal() as s:
        s.add_all([AskSession(owner="x", title="a", created_at=now, updated_at=now - timedelta(days=91)),
                   AskSession(owner="x", title="b", created_at=now, updated_at=now - timedelta(days=89))])
        await s.commit()
    assert await retention.prune_ask_sessions(SessionLocal, now=now) == 1


async def test_usage_counters_add_up_by_day_and_role(client) -> None:
    await _seed()
    await ask_engine.record_usage("person", {"input_tokens": 100, "output_tokens": 10,
                                             "input_tokens_details": {"cached_tokens": 40}})
    await ask_engine.record_usage("person", {"input_tokens": 50, "output_tokens": 5})
    await ask_engine.record_usage("person", None, failed=True)
    await ask_engine.record_usage("admin", {"input_tokens": 1, "output_tokens": 1})
    await ask_engine.record_usage("admin", {"input_tokens": 7}, now=NOW - timedelta(days=60))
    async with SessionLocal() as s:
        rows = {(r.day, r.role): r for r in (await s.scalars(select(AskUsage))).all()}
    person = rows[(NOW.date(), "person")]
    assert (person.calls, person.failed, person.input_tokens, person.cached_tokens, person.output_tokens) == \
        (3, 1, 150, 40, 15)
    r = await client.get("/admin/ask/usage", params={"days": 30}, headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert body["days"] == [{"day": NOW.date().isoformat(), "calls": 4, "failed": 1, "input_tokens": 151,
                             "cached_tokens": 40, "output_tokens": 16}]
    assert body["totals"] == {"calls": 4, "failed": 1, "input_tokens": 151, "cached_tokens": 40,
                              "output_tokens": 16}
