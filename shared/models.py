"""SQLAlchemy 2.0 ORM models — platform tables.

Phase 0 carries only what the scaffold itself needs: settings, local accounts,
collection runs and the customer branding assets. Collector tables arrive with
their collectors, each in its own Alembic migration (``docs/plan/data-model.md``).
Postgres-specific column types (JSONB, ARRAY) fall back to portable JSON
variants under SQLite so the test-suite can run without a Postgres instance.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base

# Portable column type: JSONB on Postgres, plain JSON on SQLite (tests).
JsonType = JSONB().with_variant(JSON(), "sqlite")


class AppConfig(Base):
    """Single-row admin settings. Client secret stored Fernet-encrypted."""

    __tablename__ = "app_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    tenant_id: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[str | None] = mapped_column(Text)
    client_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    # Optional front door: when set, only its members may sign in with Entra.
    # Blank lets any signed-in user in the tenant in (as a person).
    report_access_group_id: Mapped[str | None] = mapped_column(Text)
    # Members get the organisation-wide adoption and inventory views. Blank
    # admits nobody (docs/plan/access-model.md).
    adoption_group_id: Mapped[str | None] = mapped_column(Text)
    # Membership of this group grants administrator rights (everything), so
    # admin does not have to be a shared username and password. Blank grants
    # admin to nobody; the local admin account remains the break-glass path.
    admin_group_id: Mapped[str | None] = mapped_column(Text)
    # IANA zone used to show and schedule local times. One tenant-wide zone.
    time_zone: Mapped[str] = mapped_column(Text, default="UTC", server_default="UTC")
    # Microsoft Search geography code (shared.permissions.SEARCH_REGIONS), e.g.
    # "AUS". The Search API requires one when called with application
    # permissions; only the phase 4 search collectors use it.
    search_region: Mapped[str | None] = mapped_column(Text)
    # --- customer branding ---
    # Shown beside the product's own marks, never instead of them.
    org_display_name: Mapped[str | None] = mapped_column(Text)
    # One seed colour, normalised "#rrggbb". The eleven-stop light and dark
    # ramps are derived from it on read (shared.branding) and never stored, so
    # there is one place a colour decision lives.
    brand_primary_hex: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(Text)


class CollectionRun(Base):
    """One record per collection run, for Run history.

    The collector framework (issue #5, ``worker.collectors.runner``) writes one
    row per run with its ``trigger`` and, for a one-collector run, the
    ``collector_id``; each collector's own outcome is a ``collector_runs`` row.
    ``job_name`` is the scaffold's run-kind column, kept for Run history.
    """

    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(Text, index=True)
    # schedule | manual | single
    trigger: Mapped[str] = mapped_column(Text, default="manual", server_default="manual")
    # Set for a one-collector run (trigger "single"); NULL for a full run.
    collector_id: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, default="running")
    stats: Mapped[dict | None] = mapped_column(JsonType)


class CollectorRun(Base):
    """One row per collector per collection run: outcome and telemetry."""

    __tablename__ = "collector_runs"
    __table_args__ = (
        Index("ix_collector_runs_collector_started", "collector_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_run_id: Mapped[int] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="CASCADE"), index=True
    )
    collector_id: Mapped[str] = mapped_column(Text)
    # running | succeeded | partial | failed | skipped
    status: Mapped[str] = mapped_column(Text, default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_read: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_inserted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_deleted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    api_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    throttle_waits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    throttle_seconds: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    # Free-form extras: setup-guide anchor, batch items, retries, full/incremental …
    detail: Mapped[dict | None] = mapped_column(JsonType)


class CollectorState(Base):
    """Per-collector settings and resumable state."""

    __tablename__ = "collector_state"

    collector_id: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # e.g. "daily", "weekly", "off" — read by the scheduler (issue #6).
    schedule_override: Mapped[str | None] = mapped_column(Text)
    # Position of a long fan-out, so a restarted worker resumes rather than restarts.
    checkpoint: Mapped[dict | None] = mapped_column(JsonType)
    # Graph @odata.deltaLink for the next incremental round.
    delta_link: Mapped[str | None] = mapped_column(Text)
    last_success_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="SET NULL")
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AppUser(Base):
    """Local login account for the password gate."""

    __tablename__ = "app_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(Text, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, default="viewer")  # admin | viewer
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BrandingAsset(Base):
    """An uploaded customer logo.

    Deliberately NOT columns on ``app_config``. That row is read via
    ``session.get(AppConfig, 1)`` on nearly every request — including the
    public, pre-sign-in ``GET /auth/config`` — and ``session.get()`` loads every
    column, so two 1 MB images there would turn the hottest read in the app into
    a 2 MB one. A separate table also makes "remove the dark logo" a single
    DELETE instead of three column-nullings that have to stay consistent.
    """

    __tablename__ = "branding_asset"

    # "light" | "dark" — the background the logo is meant to sit on.
    variant: Mapped[str] = mapped_column(Text, primary_key=True)
    mime: Mapped[str] = mapped_column(Text)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    # First 16 hex chars of sha256(sanitised bytes). Serves as the ETag and as
    # the ?v= cache-buster, so replacing a logo changes its URL and the browser
    # fetches the new one instead of showing the old one indefinitely.
    etag: Mapped[str] = mapped_column(Text)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    # Admin preference, pre-ticked when the browser measures the logo as dark:
    # render it on a soft white plate when it sits on a dark background.
    needs_light_plate: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(Text)
