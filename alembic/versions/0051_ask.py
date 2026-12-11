"""Ask (issue #67): model settings on ``app_config``, and ``ask_sessions``, ``ask_messages``, ``ask_usage``.

Ask is off by default (``ask_enabled`` false, no consent recorded). The API key is stored Fernet-encrypted
(``shared.crypto``). Conversations are kept ``ask_retention_days`` (default 90) after their last update.

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("app_config", sa.Column("ask_enabled", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("app_config", sa.Column("ask_base_url", sa.Text(), nullable=True))
    op.add_column("app_config", sa.Column("ask_model", sa.Text(), nullable=True))
    op.add_column("app_config", sa.Column("ask_reasoning_effort", sa.Text(), nullable=True))
    op.add_column("app_config", sa.Column("ask_api_key_encrypted", sa.Text(), nullable=True))
    op.add_column("app_config", sa.Column("ask_consented_at", _TS, nullable=True))
    op.add_column("app_config", sa.Column("ask_consented_by", sa.Text(), nullable=True))
    op.add_column("app_config", sa.Column("ask_retention_days", sa.Integer(), server_default="90", nullable=False))

    op.create_table(
        "ask_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), server_default="New conversation", nullable=False),
        sa.Column("title_by", sa.Text(), server_default="auto", nullable=False),
        sa.Column("about_type", sa.Text(), nullable=True),
        sa.Column("about_id", sa.Text(), nullable=True),
        sa.Column("about_label", sa.Text(), nullable=True),
        sa.Column("created_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ask_sessions_owner"), "ask_sessions", ["owner"], unique=False)
    op.create_index(op.f("ix_ask_sessions_updated_at"), "ask_sessions", ["updated_at"], unique=False)

    op.create_table(
        "ask_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["ask_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ask_messages_session_id"), "ask_messages", ["session_id"], unique=False)

    op.create_table(
        "ask_usage",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("calls", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cached_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("day", "role"),
    )


def downgrade() -> None:
    op.drop_table("ask_usage")
    op.drop_index(op.f("ix_ask_messages_session_id"), table_name="ask_messages")
    op.drop_table("ask_messages")
    op.drop_index(op.f("ix_ask_sessions_updated_at"), table_name="ask_sessions")
    op.drop_index(op.f("ix_ask_sessions_owner"), table_name="ask_sessions")
    op.drop_table("ask_sessions")
    for column in ("ask_retention_days", "ask_consented_by", "ask_consented_at", "ask_api_key_encrypted",
                   "ask_reasoning_effort", "ask_model", "ask_base_url", "ask_enabled"):
        op.drop_column("app_config", column)
