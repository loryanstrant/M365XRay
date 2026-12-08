"""History and identity tables, and the base mixin every object table uses.

Issue #7 (``docs/plan/architecture.md`` → History, Identity resolution):

* :class:`ObjectMixin` — the columns every current-state object table carries
  (``raw_json``, ``first_seen_run_id``, ``last_seen_run_id``, ``deleted_at``,
  ``updated_at``) plus the per-type *tracked-field declaration* that decides
  which columns go to the change log. ``shared.upsert`` (issue #5) addresses
  these columns by name.
* :class:`RunMetric` — per-run aggregate figures, written by the derive step.
* :class:`ObjectChange` — the object change log.
* :class:`Principal` — identifier → Entra object ID resolution.

Imported from ``shared.models`` so Alembic and the app see these tables.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base

JsonType = JSONB().with_variant(JSON(), "sqlite")
# BIGINT identity on Postgres (the change log can reach tens of millions of rows
# at 330,000 users); SQLite only auto-increments an INTEGER PRIMARY KEY.
BigIdType = BigInteger().with_variant(Integer(), "sqlite")
# Change-log values: Python None is stored as SQL NULL (not the JSON literal
# null), so "no old value" means one thing whichever way the row was written.
ChangeValueType = JSONB(none_as_null=True).with_variant(JSON(none_as_null=True), "sqlite")


class ObjectMixin:
    """Columns and history declaration shared by every current-state object table.

    Subclasses set:

    * ``__object_type__`` — the change-log name of the type (``"user"``,
      ``"group"``, ``"site"`` …). A model without it is not change-tracked.
    * ``__tracked_fields__`` — the columns whose changes are written to
      ``object_changes``. Keep it to fields people ask "when did that change?"
      about (display name, enabled, owner, licence, sharing …), not counters
      that move every run (those belong in ``run_metrics``).

    ``first_seen_run_id`` / ``last_seen_run_id`` are plain integers, not foreign
    keys: run rows may be pruned by retention, and an object's first sighting
    must survive that.
    """

    __object_type__: ClassVar[str | None] = None
    __tracked_fields__: ClassVar[tuple[str, ...]] = ()

    raw_json: Mapped[dict | None] = mapped_column(JsonType)
    first_seen_run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RunMetric(Base):
    """One aggregate figure for one run: ``(run_id, metric, dimension) → value``.

    ``dimension`` is ``""`` (not NULL) when a metric has none, so the unique
    constraint holds on Postgres, where NULLs never collide.
    """

    __tablename__ = "run_metrics"
    __table_args__ = (
        UniqueConstraint("run_id", "metric", "dimension", name="uq_run_metrics_run_metric_dim"),
        Index("ix_run_metrics_metric_recorded", "metric", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="CASCADE"), index=True
    )
    metric: Mapped[str] = mapped_column(Text)
    dimension: Mapped[str] = mapped_column(Text, default="", server_default="")
    value: Mapped[float] = mapped_column(Float)
    # Pruned on this, so retention needs no join to collection_runs.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ObjectChange(Base):
    """One change-log entry: an object added, removed, or a tracked field changed."""

    __tablename__ = "object_changes"
    __table_args__ = (
        Index("ix_object_changes_object", "object_type", "object_id"),
        Index("ix_object_changes_run_type", "run_id", "object_type"),
    )

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("collection_runs.id", ondelete="CASCADE"))
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[str] = mapped_column(Text)
    # added | removed | changed
    change: Mapped[str] = mapped_column(Text)
    # NULL for added / removed.
    field: Mapped[str | None] = mapped_column(Text)
    old: Mapped[Any] = mapped_column(ChangeValueType, nullable=True)
    new: Mapped[Any] = mapped_column(ChangeValueType, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Principal(Base):
    """A known identifier and the Entra object ID it belongs to.

    ``identifier`` is normalised (``shared.principals``): UPNs and SMTP
    addresses lower-cased, OneDrive URLs reduced to the personal site root,
    object IDs lower-case GUIDs. One identifier can appear under more than one
    ``kind`` (a UPN is usually also the primary SMTP address).
    """

    __tablename__ = "principals"

    identifier: Mapped[str] = mapped_column(Text, primary_key=True)
    # object_id | upn | smtp | proxy | onedrive_url
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    object_id: Mapped[str] = mapped_column(Text, index=True)
    # user | guest | group | service_principal
    principal_type: Mapped[str] = mapped_column(Text, default="user", server_default="user")
    # The collector that last wrote it, e.g. "entra.users".
    source: Mapped[str | None] = mapped_column(Text)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
