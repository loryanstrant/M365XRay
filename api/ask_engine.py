"""Ask's engine (issue #67): the model call, the bounded tool loop, the prompt and token usage.

* :func:`call_model` is one Responses API round (``POST`` to :func:`shared.ask_config.responses_url`) with ``httpx.AsyncClient``. One
  auth header, chosen by host (:func:`shared.ask_config.auth_headers`). 429 and 5xx are retried with
  ``Retry-After``; a 400 that mentions ``reasoning`` is retried without it. It is a module-level function so tests
  replace it; no test ever calls a real model.
* :func:`run_agent` is the loop: each ``function_call`` runs a tool as the caller (:mod:`api.ask_tools`), its
  output goes back as ``function_call_output``, and each step (tool, arguments, label, milliseconds) is kept.
  At most :data:`MAX_TOOL_ROUNDS` rounds of tools per question.
* Every model call is counted in ``ask_usage`` (UTC day and caller role): calls, failures and tokens. No text.

Only the last :data:`HISTORY_MESSAGES` messages of a conversation are sent with a new question.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.ask_tools import ToolContext, run_tool, scope_sentence, status_label, tool_specs, tools_for
from shared.ask_config import ModelConfig, auth_headers, responses_url
from shared.ask_models import AskMessage, AskSession, AskUsage

logger = logging.getLogger("api.ask")

MAX_TOOL_ROUNDS = 8
HISTORY_MESSAGES = 20
MAX_OUTPUT_TOKENS = 6000
MODEL_TIMEOUT_SECONDS = 120
#: Attempts per model round (the first plus retries on 429 / 5xx).
ATTEMPTS = 4
#: Longest wait honoured from a ``Retry-After`` header.
MAX_RETRY_WAIT = 30.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
TITLE_LENGTH = 60

#: Replaced in tests so retries don't wait.
_sleep = asyncio.sleep


class AskModelError(RuntimeError):
    """The model call failed; the message is safe to show (it never contains the key)."""


# ---------------------------------------------------------------------------
# The model call
# ---------------------------------------------------------------------------
def _retry_after(r: httpx.Response, attempt: int) -> float:
    raw = r.headers.get("retry-after")
    try:
        wait = float(raw) if raw is not None else float(2 ** (attempt + 1))
    except ValueError:
        wait = float(2 ** (attempt + 1))
    return max(0.0, min(MAX_RETRY_WAIT, wait))


async def post_responses(http: httpx.AsyncClient, config: ModelConfig, body: dict[str, Any]) -> dict[str, Any]:
    """POST one Responses API body, with the retries. Raises :class:`AskModelError`."""
    url = responses_url(config.base_url)
    headers = auth_headers(config.base_url, config.api_key)
    r: httpx.Response | None = None
    for attempt in range(ATTEMPTS):
        try:
            r = await http.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            if attempt < ATTEMPTS - 1:
                await _sleep(float(2 ** (attempt + 1)))
                continue
            raise AskModelError(f"Couldn't reach the language model ({type(exc).__name__}).") from exc
        if r.status_code == 400 and "reasoning" in body and "reasoning" in r.text:
            body.pop("reasoning")  # this model doesn't take reasoning effort: go without
            continue
        if r.status_code in RETRY_STATUSES and attempt < ATTEMPTS - 1:
            await _sleep(_retry_after(r, attempt))
            continue
        break
    assert r is not None
    if r.status_code >= 400:
        try:
            detail = (r.json().get("error") or {}).get("message") or r.text
        except ValueError:
            detail = r.text
        raise AskModelError(f"The language model returned HTTP {r.status_code}: {str(detail)[:300]}")
    try:
        return r.json()
    except ValueError as exc:
        raise AskModelError("The language model's reply wasn't JSON.") from exc


async def call_model(items: list[dict[str, Any]], tools: list[dict[str, Any]], *, config: ModelConfig) -> dict[str, Any]:
    """One Responses API round. Replaced in tests."""
    body: dict[str, Any] = {"model": config.model, "input": items, "max_output_tokens": MAX_OUTPUT_TOKENS}
    if tools:
        body["tools"] = tools
    if config.reasoning_effort:
        body["reasoning"] = {"effort": config.reasoning_effort}
    async with httpx.AsyncClient(timeout=MODEL_TIMEOUT_SECONDS) as http:
        return await post_responses(http, config, body)


def output_text(resp: dict[str, Any]) -> str:
    return resp.get("output_text") or "".join(
        c.get("text", "")
        for o in resp.get("output") or []
        if isinstance(o, dict) and o.get("type") == "message"
        for c in o.get("content") or []
        if isinstance(c, dict) and c.get("type") in ("output_text", "text")
    )


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------
def _session_factory() -> async_sessionmaker[AsyncSession]:
    from shared.db import SessionLocal

    return SessionLocal


async def record_usage(role: str, usage: dict[str, Any] | None, *, failed: bool = False,
                       now: datetime | None = None,
                       session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
    """Count one model call for today (UTC) and this role. Never raises: usage must not break an answer."""
    u = usage or {}
    add = {
        "calls": 1,
        "failed": int(bool(failed)),
        "input_tokens": int(u.get("input_tokens") or 0),
        "cached_tokens": int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0),
        "output_tokens": int(u.get("output_tokens") or 0),
    }
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    factory = session_factory or _session_factory()
    try:
        for _attempt in range(2):
            async with factory() as s:
                res = await s.execute(
                    update(AskUsage).where(AskUsage.day == day, AskUsage.role == role)
                    .values({k: getattr(AskUsage, k) + v for k, v in add.items()})
                    .execution_options(synchronize_session=False))
                if res.rowcount == 0:
                    s.add(AskUsage(day=day, role=role, **add))
                try:
                    await s.commit()
                    return
                except IntegrityError:  # another answer created today's row first: add to it
                    await s.rollback()
    except Exception:  # noqa: BLE001
        logger.warning("Couldn't record Ask usage", exc_info=True)


# ---------------------------------------------------------------------------
# Prompt and history
# ---------------------------------------------------------------------------
SYSTEM = """You are the assistant in M365 X-Ray, a read-only inventory and reporting tool for one Microsoft 365 tenant.
Today is {today} (UTC). {scope}

How to answer:
- Answer only from the results of your tools in this conversation. Never guess, and never use outside knowledge about this tenant.
- Use the tools before answering any question about the tenant's people, groups, Teams, sites, apps, licences, activity, Power BI, Power Platform, concerns, changes or data freshness. Use search to turn a name into an id.
- You are read-only. You can't change anything in Microsoft 365 or X-Ray, run a collection or change Settings; say so if asked.
- If data isn't collected, say it isn't collected (and what is missing). If something isn't found, or a tool says it isn't something the user can see, say it wasn't found; don't try to work round it. Never treat missing data as zero.
- Cite the X-Ray pages you used as relative markdown links, using the page values the tools return, for example [Name](/users/<id>). Never invent a link or an id.
- Be concise: lead with the answer, then short bullet points or a small table. Use British spelling and say "Entra ID", never "Azure AD".
- When it matters, say how current the data is (data_freshness)."""


def system_prompt(roles: Any, *, about: str = "", now: datetime | None = None) -> str:
    today = (now or datetime.now(timezone.utc)).strftime("%A %d %B %Y")
    text = SYSTEM.format(today=today, scope=scope_sentence(roles))
    return text + (f"\n\n{about}" if about else "")


async def history_for(session: AsyncSession, session_id: int, *, before_id: int | None = None) -> list[dict[str, str]]:
    """The last :data:`HISTORY_MESSAGES` messages before ``before_id``, oldest first, as Responses API input."""
    q = select(AskMessage).where(AskMessage.session_id == session_id)
    if before_id is not None:
        q = q.where(AskMessage.id < before_id)
    rows = (await session.scalars(q.order_by(AskMessage.id.desc()).limit(HISTORY_MESSAGES))).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)
            if m.content and m.role in ("user", "assistant")]


def title_from(question: str) -> str:
    """A conversation's name from its first question: one line, at most :data:`TITLE_LENGTH` characters."""
    line = " ".join((question or "").split())
    if len(line) <= TITLE_LENGTH:
        return line or "New conversation"
    return line[: TITLE_LENGTH - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------
async def run_agent(
    system: str,
    history: list[dict[str, Any]],
    question: str,
    ctx: ToolContext,
    *,
    config: ModelConfig,
    role: str,
    on_status: Callable[[str], None] = lambda _t: None,
) -> tuple[str, list[dict[str, Any]]]:
    """Answer ``question`` with the caller's tools. Returns ``(answer, steps)``; steps keep their arguments."""
    tools = tools_for(ctx.roles)
    specs = tool_specs(tools)
    offered = {t.name for t in tools}
    items: list[dict[str, Any]] = [{"role": "system", "content": system}, *history,
                                   {"role": "user", "content": question}]
    steps: list[dict[str, Any]] = []
    on_status("Thinking…")
    for round_no in range(MAX_TOOL_ROUNDS + 1):
        try:
            resp = await call_model(items, specs, config=config)
        except Exception:
            await record_usage(role, None, failed=True)
            raise
        await record_usage(role, resp.get("usage"))
        output = [o for o in resp.get("output") or [] if isinstance(o, dict)]
        calls = [o for o in output if o.get("type") == "function_call"]
        if not calls or round_no == MAX_TOOL_ROUNDS:
            text = output_text(resp).strip()
            if not text and calls:
                text = "I ran out of lookups before I could finish. Try a narrower question."
            return text or "I couldn't produce an answer.", steps
        items += [o for o in output if o.get("type") in ("function_call", "reasoning")]
        for c in calls:
            name = str(c.get("name") or "")
            try:
                args = json.loads(c.get("arguments") or "{}")
            except (TypeError, json.JSONDecodeError):
                args = {}
            if not isinstance(args, dict):
                args = {}
            label = status_label(name, args)
            on_status(label)
            started = time.monotonic()
            out = await run_tool(ctx, name, args, offered)
            steps.append({"tool": name, "args": args, "label": label.rstrip("…"),
                          "ms": int((time.monotonic() - started) * 1000)})
            items.append({"type": "function_call_output", "call_id": c.get("call_id"), "output": out})
        on_status("Thinking…")
    return "I couldn't produce an answer.", steps


# ---------------------------------------------------------------------------
# Shapes the API returns (docs: the Ask contract)
# ---------------------------------------------------------------------------
def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def session_out(s: AskSession, message_count: int) -> dict[str, Any]:
    return {
        "id": s.id,
        "title": s.title,
        "title_by": s.title_by or "auto",
        "about_type": s.about_type,
        "about_id": s.about_id,
        "about_label": s.about_label,
        "created_at": iso(s.created_at),
        "updated_at": iso(s.updated_at),
        "message_count": int(message_count),
    }


def public_steps(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Steps as the browser sees them: tool, label and time. The arguments stay on the server."""
    return [{"tool": str(s.get("tool") or ""), "label": str(s.get("label") or ""), "ms": int(s.get("ms") or 0)}
            for s in steps or [] if isinstance(s, dict)]


def message_out(m: AskMessage) -> dict[str, Any]:
    return {"id": m.id, "role": m.role, "content": m.content or "", "steps": public_steps(m.steps),
            "created_at": iso(m.created_at)}


async def message_count(session: AsyncSession, session_id: int) -> int:
    return int(await session.scalar(
        select(func.count()).select_from(AskMessage).where(AskMessage.session_id == session_id)) or 0)


__all__ = [
    "AskModelError", "HISTORY_MESSAGES", "MAX_TOOL_ROUNDS", "call_model", "history_for", "message_count",
    "message_out", "output_text", "post_responses", "public_steps", "record_usage", "run_agent", "session_out",
    "system_prompt", "title_from",
]
