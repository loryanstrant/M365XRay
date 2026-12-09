"""Per-group settings and the group -> site link: ``group_details`` (collector ``groups.details``, issue #32).

One row per Microsoft 365 group, keyed on the group ID (no foreign key: the
group row is written by ``entra.groups`` and may be swept independently).

* The four settings come from ``GET /groups/{id}?$select=…``. Microsoft Graph
  documents them as "Supported only on the Get group API", so they are never in
  ``groups`` / ``groups/delta``. They are backed by Exchange Online, and a token
  that carries ``Directory.Read.All`` but not ``Group.Read.All`` is refused
  with 403 (checked live), which ``settings_status`` records as ``forbidden``.
* ``site_*`` come from ``GET /groups/{id}/sites/root``; a group without a
  SharePoint site (a never-provisioned one) answers 404 → ``site_status = none``.

A ``NULL`` flag means "not collected", never "false".
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

#: ``settings_status`` values.
SETTINGS_STATUSES = ("collected", "forbidden", "error")
#: ``site_status`` values.
SITE_STATUSES = ("found", "none", "error")


class GroupDetail(ObjectMixin, Base):
    """Settings and site link of one Microsoft 365 group."""

    __tablename__ = "group_details"
    __object_type__ = "group_details"
    __tracked_fields__ = (
        "hide_from_address_lists",
        "hide_from_outlook_clients",
        "allow_external_senders",
        "site_id",
    )

    group_id: Mapped[str] = mapped_column(Text, primary_key=True)
    hide_from_address_lists: Mapped[bool | None] = mapped_column(Boolean)
    hide_from_outlook_clients: Mapped[bool | None] = mapped_column(Boolean)
    allow_external_senders: Mapped[bool | None] = mapped_column(Boolean)
    auto_subscribe_new_members: Mapped[bool | None] = mapped_column(Boolean)
    # collected | forbidden | error
    settings_status: Mapped[str] = mapped_column(Text, default="collected", server_default="collected")
    site_id: Mapped[str | None] = mapped_column(Text, index=True)
    site_web_url: Mapped[str | None] = mapped_column(Text)
    site_display_name: Mapped[str | None] = mapped_column(Text)
    # found | none | error
    site_status: Mapped[str] = mapped_column(Text, default="found", server_default="found")
    # When the settings / the site link were last read (they refresh on
    # different schedules: the site link rarely changes).
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    site_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
