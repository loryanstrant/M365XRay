"""SQLAlchemy 2.0 ORM models — platform tables.

Phase 0 carries only what the scaffold itself needs: settings, local accounts,
collection runs and the customer branding assets. Collector tables arrive with
their collectors, each in its own Alembic migration (``docs/plan/data-model.md``).
Postgres-specific column types (JSONB, ARRAY) fall back to portable JSON
variants under SQLite so the test-suite can run without a Postgres instance.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, LargeBinary, Text, func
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
    report_access_group_id: Mapped[str | None] = mapped_column(Text)
    # Membership of this group unlocks the organisation-wide view. Blank admits
    # nobody. Kept separate from report_access_group_id, which decides who may
    # sign in at all. (Issue #4 replaces these with the four-role model.)
    org_view_group_id: Mapped[str | None] = mapped_column(Text)
    # Totals-only pages. Blank admits nobody beyond the organisation-view group.
    exec_view_group_id: Mapped[str | None] = mapped_column(Text)
    # Membership of this group grants administrator rights, so admin does not
    # have to be a shared username and password. Blank grants admin to nobody:
    # unlike the org view, administration fails closed.
    admin_group_id: Mapped[str | None] = mapped_column(Text)
    # IANA zone used to show and schedule local times. One tenant-wide zone.
    time_zone: Mapped[str] = mapped_column(Text, default="UTC", server_default="UTC")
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

    Issue #6 adds the trigger, per-collector rows (``collector_runs``) and the
    queue; this is the scaffold's run log carried over under the planned name.
    """

    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(Text, index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, default="running")
    stats: Mapped[dict | None] = mapped_column(JsonType)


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
