"""SharePoint media files, OneDrive accounts, Loop / Whiteboard files and OneDrive lists (issues #44, #45).

* ``media_files`` / ``media_file_summary`` — collector ``sharepoint.media_files``: the
  largest video files the Microsoft Search index returns (a capped list, newest sample
  each run) and the index's own distribution of video files by type and size band
  (aggregations, approximate).
* ``onedrive_accounts`` — collector ``onedrive.accounts``: one row per OneDrive from the
  OneDrive usage account report, joined to ``users`` by user principal name or by the
  personal-site URL.
* ``onedrive_file_counts`` / ``onedrive_files`` — collector ``onedrive.files``: how many
  Loop, Fluid, Whiteboard files (and OneDrive Lists) the search index holds, and up to
  1,000 enumerated hits per kind. Everything from search is approximate.

The summary and count tables are written once per run (``run_id``); the pages read the
latest run. The row tables are current-state object tables (soft-deleted when a complete
run no longer sees them), so ``first_seen_run_id`` / ``last_seen_run_id`` / ``deleted_at``
are the lifecycle columns.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import BigIdType, ObjectMixin

_TS = DateTime(timezone=True)


class MediaFile(ObjectMixin, Base):
    __tablename__ = "media_files"
    __object_type__ = None
    __table_args__ = (
        Index("ix_media_files_name", "name"),
        Index("ix_media_files_size_bytes", "size_bytes"),
        Index("ix_media_files_owner_user_id", "owner_user_id"),
    )

    # "<driveId>:<itemId>": a driveItem ID is only unique within its drive.
    drive_item_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    extension: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # The site collection GUID (middle part of the composite site ID).
    site_id: Mapped[str | None] = mapped_column(Text)
    drive_id: Mapped[str | None] = mapped_column(Text)
    owner_user_id: Mapped[str | None] = mapped_column(Text)
    # site_url | none (search hits carry no owner ID, only the personal-site URL)
    owner_resolved_by: Mapped[str] = mapped_column(Text, default="none", server_default="none")
    created_by_display_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(_TS)
    modified_at: Mapped[datetime | None] = mapped_column(_TS)
    web_url: Mapped[str | None] = mapped_column(Text)
    # site | onedrive
    location_kind: Mapped[str] = mapped_column(Text, default="site", server_default="site")


class MediaFileSummary(Base):
    """One search-aggregation bucket from one run: a file type or a size band."""

    __tablename__ = "media_file_summary"
    __table_args__ = (Index("ix_media_file_summary_run_id", "run_id"),)

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer)
    region: Mapped[str] = mapped_column(Text)
    # Exactly one of these is set.
    extension: Mapped[str | None] = mapped_column(Text)
    size_band: Mapped[str | None] = mapped_column(Text)
    file_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    collected_at: Mapped[datetime] = mapped_column(_TS)


class MediaCreatorTotal(Base):
    """Totals of every media file the index holds, per run (issue #134).

    One ``scope = "total"`` row (all files: count and bytes) and up to a few hundred
    ``scope = "creator"`` rows: the creators with the most files and the most bytes.
    ``creator_email`` is the index's ``createdBy.user.email``; ``creator_user_id`` is the Entra
    object ID it resolves to through ``users`` (NULL when it doesn't).
    """

    __tablename__ = "media_creator_totals"
    __table_args__ = (Index("ix_media_creator_totals_run_id", "run_id"),)

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer)
    region: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, default="creator", server_default="creator")
    creator_email: Mapped[str | None] = mapped_column(Text)
    creator_user_id: Mapped[str | None] = mapped_column(Text)
    creator_display_name: Mapped[str | None] = mapped_column(Text)
    file_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    collected_at: Mapped[datetime] = mapped_column(_TS)


class OneDriveUserList(ObjectMixin, Base):
    """Lists in one personal OneDrive, system-created lists excluded (issue #138).

    Keyed on the lower-cased personal-site URL. ``user_id`` is the Entra object ID from the
    OneDrive accounts data (by site URL), else from the UPN in the URL; NULL when neither
    matches (``owner_resolved_by = "none"``).
    """

    __tablename__ = "onedrive_user_lists"
    __table_args__ = (Index("ix_onedrive_user_lists_user_id", "user_id"),)

    site_url: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(Text)
    owner_resolved_by: Mapped[str] = mapped_column(Text, default="none", server_default="none")
    list_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    collected_at: Mapped[datetime | None] = mapped_column(_TS)


class OneDriveAccount(ObjectMixin, Base):
    __tablename__ = "onedrive_accounts"
    __object_type__ = None
    __table_args__ = (
        Index("ix_onedrive_accounts_user_id", "user_id"),
        Index("ix_onedrive_accounts_owner_upn", "owner_upn"),
        Index("ix_onedrive_accounts_site_id", "site_id"),
    )

    # The key: the site collection GUID from the report's "Site Id" column (joins to
    # sites.site_collection_id), or the site URL when the report row has no Site Id.
    site_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Blank in usage reports; filled from ``sites`` when the GUID matches there.
    site_url: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[str | None] = mapped_column(Text)
    owner_upn: Mapped[str | None] = mapped_column(Text)
    owner_display_name: Mapped[str | None] = mapped_column(Text)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    last_activity_date: Mapped[date | None] = mapped_column(Date)
    file_count: Mapped[int | None] = mapped_column(BigInteger)
    active_file_count: Mapped[int | None] = mapped_column(BigInteger)
    storage_used_bytes: Mapped[int | None] = mapped_column(BigInteger)
    storage_allocated_bytes: Mapped[int | None] = mapped_column(BigInteger)
    report_refresh_date: Mapped[date | None] = mapped_column(Date)
    report_period: Mapped[int | None] = mapped_column(Integer)
    # upn | site_url | none
    resolved_by: Mapped[str] = mapped_column(Text, default="none", server_default="none")


class OneDriveFileCount(Base):
    """Search hit count for one kind of file in one run (approximate)."""

    __tablename__ = "onedrive_file_counts"
    __table_args__ = (Index("ix_onedrive_file_counts_run_id", "run_id"),)

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer)
    region: Mapped[str] = mapped_column(Text)
    # loop | fluid | whiteboard | list
    kind: Mapped[str] = mapped_column(Text)
    hit_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Private content seen in the index (None: not checked).
    private_index_ready: Mapped[bool | None] = mapped_column(Boolean)
    # More hits than were enumerated into onedrive_files.
    truncated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    collected_at: Mapped[datetime] = mapped_column(_TS)


class OneDriveFile(ObjectMixin, Base):
    __tablename__ = "onedrive_files"
    __object_type__ = None
    __table_args__ = (
        Index("ix_onedrive_files_kind", "kind"),
        Index("ix_onedrive_files_name", "name"),
        Index("ix_onedrive_files_owner_user_id", "owner_user_id"),
    )

    # "<driveId>:<itemId>"
    drive_item_id: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    owner_user_id: Mapped[str | None] = mapped_column(Text)
    owner_resolved_by: Mapped[str] = mapped_column(Text, default="none", server_default="none")
    site_url: Mapped[str | None] = mapped_column(Text)
    drive_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(_TS)
    modified_at: Mapped[datetime | None] = mapped_column(_TS)
    web_url: Mapped[str | None] = mapped_column(Text)
    # site | onedrive
    location_kind: Mapped[str] = mapped_column(Text, default="site", server_default="site")
