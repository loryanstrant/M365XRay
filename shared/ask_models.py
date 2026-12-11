"""Ask tables (issue #67, migration 0051): conversations, their messages and token usage.

* ``ask_sessions``: one conversation, private to its owner. ``owner`` is the signed-in identity the app uses
  (:func:`shared.ask_config.owner_key`): the Entra object ID, or ``local:<username>`` for a local account.
* ``ask_messages``: a question (``user``) or an answer (``assistant``). ``steps`` records the tools an answer used,
  with their arguments; the arguments stay on the server and are never sent to the browser.
* ``ask_usage``: calls and tokens per UTC day and caller role, for the Settings usage card. Counts only, no text.

Conversations are pruned by :func:`worker.retention.prune_ask_sessions` after ``app_config.ask_retention_days``
without an update. Deleting a session deletes its messages (``ON DELETE CASCADE``, and explicitly in code so
SQLite, which does not enforce foreign keys by default, behaves the same).
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base

JsonType = JSONB().with_variant(JSON(), "sqlite")


class AskSession(Base):
    __tablename__ = "ask_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner: Mapped[str] = mapped_column(Text, index=True)
    title: Mapped[str] = mapped_column(Text, default="New conversation", server_default="New conversation")
    #: Who named it: "auto" (from its first question) or "user". A name the user gives is kept.
    title_by: Mapped[str] = mapped_column(Text, default="auto", server_default="auto")
    #: "Ask about this": user | group | site | app, the object's ID and its name when the session was started.
    about_type: Mapped[str | None] = mapped_column(Text)
    about_id: Mapped[str | None] = mapped_column(Text)
    about_label: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AskMessage(Base):
    __tablename__ = "ask_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("ask_sessions.id", ondelete="CASCADE"), index=True)
    #: user | assistant
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    #: [{tool, args, label, ms}] for an answer; [] for a question.
    steps: Mapped[list | None] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AskUsage(Base):
    __tablename__ = "ask_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    #: The caller's widest role: admin | adoption | manager | person.
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


__all__ = ["AskMessage", "AskSession", "AskUsage"]
