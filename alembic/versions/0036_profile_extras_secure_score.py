"""Profile extras and Secure Score: ``user_profile_extras``, ``secure_scores``, ``secure_score_controls``.

Tables for the ``users.profile_extras`` (issue #59) and ``security.secure_score`` (issue #61)
collectors. Carry the object-table columns (``shared.history_models.ObjectMixin``). Self-contained so
the integrator can re-chain it.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSON = postgresql.JSONB(astext_type=sa.Text())


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", _JSON, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.create_table(
        "user_profile_extras",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("photo_status", sa.Text(), server_default="skipped", nullable=False),
        sa.Column("photo_width", sa.Integer(), nullable=True),
        sa.Column("photo_height", sa.Integer(), nullable=True),
        sa.Column("todo_status", sa.Text(), server_default="collected", nullable=False),
        sa.Column("todo_list_count", sa.Integer(), nullable=True),
        sa.Column("todo_task_count", sa.Integer(), nullable=True),
        sa.Column("todo_open_task_count", sa.Integer(), nullable=True),
        sa.Column("todo_tasks_capped", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index("ix_user_profile_extras_collected_at", "user_profile_extras", ["collected_at"])
    _object_indexes("user_profile_extras")

    op.create_table(
        "secure_scores",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("score_date", sa.Date(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("azure_tenant_id", sa.Text(), nullable=True),
        sa.Column("current_score", sa.Float(), nullable=True),
        sa.Column("max_score", sa.Float(), nullable=True),
        sa.Column("active_user_count", sa.Integer(), nullable=True),
        sa.Column("licensed_user_count", sa.Integer(), nullable=True),
        sa.Column("enabled_services", _JSON, nullable=True),
        sa.Column("average_comparative_scores", _JSON, nullable=True),
        sa.Column("control_scores", _JSON, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_secure_scores_score_date", "secure_scores", ["score_date"])
    _object_indexes("secure_scores")

    op.create_table(
        "secure_score_controls",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("service", sa.Text(), nullable=True),
        sa.Column("control_category", sa.Text(), nullable=True),
        sa.Column("action_type", sa.Text(), nullable=True),
        sa.Column("action_url", sa.Text(), nullable=True),
        sa.Column("tier", sa.Text(), nullable=True),
        sa.Column("max_score", sa.Float(), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("implementation_cost", sa.Text(), nullable=True),
        sa.Column("user_impact", sa.Text(), nullable=True),
        sa.Column("threats", _JSON, nullable=True),
        sa.Column("deprecated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("remediation", sa.Text(), nullable=True),
        sa.Column("remediation_impact", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("last_modified_date_time", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_secure_score_controls_service", "secure_score_controls", ["service"])
    op.create_index("ix_secure_score_controls_control_category", "secure_score_controls", ["control_category"])
    _object_indexes("secure_score_controls")


def downgrade() -> None:
    _drop_object_indexes("secure_score_controls")
    op.drop_index("ix_secure_score_controls_control_category", table_name="secure_score_controls")
    op.drop_index("ix_secure_score_controls_service", table_name="secure_score_controls")
    op.drop_table("secure_score_controls")
    _drop_object_indexes("secure_scores")
    op.drop_index("ix_secure_scores_score_date", table_name="secure_scores")
    op.drop_table("secure_scores")
    _drop_object_indexes("user_profile_extras")
    op.drop_index("ix_user_profile_extras_collected_at", table_name="user_profile_extras")
    op.drop_table("user_profile_extras")
