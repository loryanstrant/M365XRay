"""Ask routes (issue #67): conversations with X-Ray's assistant, answers streamed as Server-Sent Events.

* ``GET /ask/status``: whether Ask is on, for any signed-in user.
* Every other route here returns 404 ``Ask isn't available.`` unless Ask is enabled, configured and consented
  (:func:`shared.ask_config.available`), and works on the caller's own conversations only: another user's
  conversation is 404, administrators included.
* ``POST /ask/sessions/{id}/messages`` stores the question, answers it in a background task as the caller (their
  identity and roles, resolved for this request) and streams ``session``, ``user``, ``status``, ``message``,
  ``error`` and ``done`` events, with a ``: keep-alive`` comment every 15 seconds.

The paths are ``/ask/...`` and never ``/ask`` itself, which is the SPA page.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api import ask_engine
from api.ask_tools import ToolContext, about_context, check_about, role_label, starters
from api.auth import CurrentUser, Roles, get_current_user, get_roles
from shared import ask_config
from shared.ask_models import AskMessage, AskSession
from shared.db import get_session
from shared.models import AppConfig

logger = logging.getLogger("api.ask")

NOT_AVAILABLE = "Ask isn't available."
KEEPALIVE_SECONDS = 15
MAX_SESSIONS = 200
MAX_QUESTION = 4000
DEFAULT_TITLE = "New conversation"

#: Answers still being written. Held so a task isn't garbage-collected when the browser goes away.
_RUNNING: set[asyncio.Task[None]] = set()


async def require_available(session: AsyncSession = Depends(get_session)) -> None:
    if not ask_config.available(await session.get(AppConfig, 1)):
        raise HTTPException(status_code=404, detail=NOT_AVAILABLE)


#: ``/ask/status`` only: signed in.
status_router = APIRouter(prefix="/ask", tags=["ask"], dependencies=[Depends(get_current_user)])
#: Everything else: signed in, then Ask available (404 otherwise).
router = APIRouter(prefix="/ask", tags=["ask"],
                   dependencies=[Depends(get_current_user), Depends(require_available)])


class AboutIn(BaseModel):
    type: Literal["user", "group", "site", "app"]
    id: str = Field(min_length=1, max_length=400)


class SessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    about: AboutIn | None = None


class RenameIn(BaseModel):
    title: str = Field(max_length=200)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_QUESTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _own(session: AsyncSession, session_id: int, user: CurrentUser) -> AskSession:
    """The caller's conversation, or 404: someone else's looks exactly like one that doesn't exist."""
    s = await session.get(AskSession, session_id)
    if s is None or s.owner != ask_config.owner_key(user):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return s


@status_router.get("/status")
async def ask_status(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return ask_config.status_view(await session.get(AppConfig, 1))


@router.get("/starters")
async def ask_starters(roles: Roles = Depends(get_roles)) -> dict[str, Any]:
    return {"questions": starters(roles)}


@router.get("/sessions")
async def list_sessions(
    q: str | None = Query(None, max_length=200, description="Search conversation names"),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """The caller's conversations, most recently updated first."""
    counts = (select(AskMessage.session_id, func.count().label("n"))
              .group_by(AskMessage.session_id).subquery())
    query = (select(AskSession, func.coalesce(counts.c.n, 0))
             .outerjoin(counts, counts.c.session_id == AskSession.id)
             .where(AskSession.owner == ask_config.owner_key(user)))
    if q and q.strip():
        query = query.where(func.lower(AskSession.title).like(f"%{q.strip().lower()}%"))
    rows = (await session.execute(
        query.order_by(AskSession.updated_at.desc(), AskSession.id.desc()).limit(MAX_SESSIONS))).all()
    return [ask_engine.session_out(s, n) for s, n in rows]


@router.post("/sessions")
async def create_session(
    body: SessionIn,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    about_label = None
    if body.about is not None:
        # The same check as the object's own page: 403 or 404 when the caller can't see it.
        about_label = await check_about(ToolContext(user, roles, session), body.about.type, body.about.id)
    title = " ".join((body.title or "").split())
    now = _now()
    s = AskSession(owner=ask_config.owner_key(user), title=title or DEFAULT_TITLE,
                   title_by="user" if title else "auto",
                   about_type=body.about.type if body.about else None,
                   about_id=body.about.id.strip() if body.about else None,
                   about_label=about_label, created_at=now, updated_at=now)
    session.add(s)
    await session.commit()
    return ask_engine.session_out(s, 0)


@router.get("/sessions/{session_id}")
async def get_conversation(
    session_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    s = await _own(session, session_id, user)
    msgs = (await session.scalars(
        select(AskMessage).where(AskMessage.session_id == s.id).order_by(AskMessage.id))).all()
    return {"session": ask_engine.session_out(s, len(msgs)), "messages": [ask_engine.message_out(m) for m in msgs]}


@router.patch("/sessions/{session_id}")
async def rename_session(
    session_id: int,
    body: RenameIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Rename a conversation. A name you give is kept: Ask won't rename it after that."""
    s = await _own(session, session_id, user)
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="Give the conversation a name.")
    s.title, s.title_by = title, "user"
    await session.commit()
    return ask_engine.session_out(s, await ask_engine.message_count(session, s.id))


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    s = await _own(session, session_id, user)
    await session.execute(delete(AskMessage).where(AskMessage.session_id == s.id))
    await session.delete(s)
    await session.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Asking
# ---------------------------------------------------------------------------
def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _answer(
    session_id: int,
    question_id: int,
    question: str,
    first: bool,
    user: CurrentUser,
    roles: Roles,
    config: ask_config.ModelConfig,
    queue: asyncio.Queue[tuple[str, Any] | None],
) -> None:
    """Answer one question in its own database session, as the caller, putting events on ``queue``."""
    from shared.db import SessionLocal

    async with SessionLocal() as db:
        try:
            s = await db.get(AskSession, session_id)
            if s is None:
                raise LookupError
            about = about_context(s.about_type, s.about_id, s.about_label)
            history = await ask_engine.history_for(db, session_id, before_id=question_id)
            answer, steps = await ask_engine.run_agent(
                ask_engine.system_prompt(roles, about=about), history, question,
                ToolContext(user, roles, db), config=config, role=role_label(roles),
                on_status=lambda text: queue.put_nowait(("status", {"text": text})))
            s = await db.get(AskSession, session_id)  # a tool may have rolled back; and it may have been deleted
            if s is None:
                raise LookupError
            msg = AskMessage(session_id=session_id, role="assistant", content=answer, steps=steps,
                             created_at=_now())
            db.add(msg)
            renamed = first and (s.title_by or "auto") == "auto"
            if renamed:
                s.title = ask_engine.title_from(question)
            s.updated_at = _now()
            await db.commit()
            queue.put_nowait(("message", ask_engine.message_out(msg)))
            if renamed:
                queue.put_nowait(("session", ask_engine.session_out(s, await ask_engine.message_count(db, s.id))))
        except LookupError:
            await db.rollback()
            queue.put_nowait(("error", {"message": "This conversation was deleted while the answer was being written."}))
        except ask_engine.AskModelError as exc:
            await db.rollback()
            queue.put_nowait(("error", {"message": str(exc)}))
        except Exception:  # noqa: BLE001 - the stream must always end with an error and done
            logger.exception("Ask answer failed")
            await db.rollback()
            queue.put_nowait(("error", {"message": "Something went wrong while answering. Try again."}))
        finally:
            queue.put_nowait(None)


@router.post("/sessions/{session_id}/messages")
async def post_message(
    session_id: int,
    body: MessageIn,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    s = await _own(session, session_id, user)
    question = body.content.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Type a question.")
    config = ask_config.model_config(await session.get(AppConfig, 1))
    if config is None:
        raise HTTPException(status_code=503,
                            detail="Ask can't read its API key. An administrator needs to enter it again in Settings.")
    before = await ask_engine.message_count(session, s.id)
    first = before == 0
    now = _now()
    msg = AskMessage(session_id=s.id, role="user", content=question, steps=[], created_at=now)
    session.add(msg)
    s.updated_at = now
    await session.commit()
    # Nothing more is read on the request's session: the answer is written by its own session.
    session_payload = ask_engine.session_out(s, before + 1)
    user_payload = ask_engine.message_out(msg)

    queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()
    task = asyncio.create_task(_answer(s.id, msg.id, question, first, user, roles, config, queue))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)

    async def stream() -> AsyncIterator[str]:
        yield _sse("session", session_payload)
        yield _sse("user", user_payload)
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if event is None:
                break
            yield _sse(*event)
        yield _sse("done", {})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


__all__ = ["router", "status_router"]
