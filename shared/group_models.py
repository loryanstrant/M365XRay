"""Entra ID groups: ``groups`` and ``group_owners`` (collector ``entra.groups``, issue #17).

Imported from ``shared.models`` so Alembic and the app see these tables. Kept in
its own module so collectors built in parallel don't all edit ``models.py``.

* ``groups`` — one row per group, keyed on the Entra object ID. Properties come
  from ``groups/delta``; ``owner_count`` is counted from ``group_owners``;
  ``member_count`` / ``guest_count`` are filled in by the collector's ``$batch``
  pass for groups that changed plus a rolling one-seventh of the rest
  (``counts_collected_at`` says when, ``counts_due`` marks the ones still to
  read). A count of ``NULL`` means "not collected", never zero.
* ``group_owners`` — one row per (group, owner), maintained from ``owners@delta``
  (adds and ``@removed``). Owners are stored by object ID (the one identity key);
  ``display_name`` / ``user_principal_name`` are a snapshot from stored users and
  service principals. Distribution and mail-enabled security groups have no
  owners in Microsoft Graph, so they never have rows here (``owners_supported``
  on the group says so).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin

#: ``group_type`` values (Microsoft Learn, "Overview of groups", group types table).
GROUP_TYPES = ("m365", "security", "mail_security", "distribution")
GROUP_TYPE_LABELS = {
    "m365": "Microsoft 365",
    "security": "Security",
    "mail_security": "Mail-enabled security",
    "distribution": "Distribution",
}
#: Group types Microsoft Graph returns owners for.
OWNER_TYPES = frozenset({"m365", "security"})


class Group(ObjectMixin, Base):
    """An Entra ID group (Graph ``group``)."""

    __tablename__ = "groups"
    __object_type__ = "group"
    __tracked_fields__ = (
        "display_name",
        "mail",
        "group_type",
        "visibility",
        "is_dynamic",
        "membership_rule",
        "is_team",
        "is_viva_engage",
        "sensitivity_labels",
        "expiration_date_time",
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    mail: Mapped[str | None] = mapped_column(Text)
    mail_nickname: Mapped[str | None] = mapped_column(Text)
    mail_enabled: Mapped[bool | None] = mapped_column(Boolean)
    security_enabled: Mapped[bool | None] = mapped_column(Boolean)
    # ["Unified", "DynamicMembership"]
    group_types: Mapped[list | None] = mapped_column(JsonType)
    # m365 | security | mail_security | distribution (derived from the three above)
    group_type: Mapped[str] = mapped_column(Text, index=True)
    is_dynamic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    membership_rule: Mapped[str | None] = mapped_column(Text)
    # On | Paused
    membership_rule_processing_state: Mapped[str | None] = mapped_column(Text)
    # Public | Private | HiddenMembership (null for non-M365 groups)
    visibility: Mapped[str | None] = mapped_column(Text)
    # ["Team"]
    resource_provisioning_options: Mapped[list | None] = mapped_column(JsonType)
    is_team: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_viva_engage: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # [{"label_id": ..., "display_name": ...}] — needs Entra ID P1; null when not returned
    sensitivity_labels: Mapped[list | None] = mapped_column(JsonType)
    classification: Mapped[str | None] = mapped_column(Text)
    is_assignable_to_role: Mapped[bool | None] = mapped_column(Boolean)
    on_premises_sync_enabled: Mapped[bool | None] = mapped_column(Boolean)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expiration_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    renewed_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Graph returns owners only for Microsoft 365 and security groups.
    owners_supported: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    owner_count: Mapped[int | None] = mapped_column(Integer)
    member_count: Mapped[int | None] = mapped_column(Integer)
    guest_count: Mapped[int | None] = mapped_column(Integer)
    counts_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # groups.planner: when the plan list was last read for this group, and whether it had any plan.
    # A group with no plans is only asked again after a month (migration 0054).
    planner_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    planner_had_plans: Mapped[bool | None] = mapped_column(Boolean)
    # Member and guest counts are due for a re-read: set when the group changes in a delta
    # pass (properties, owners or members) or when it is in the run's rolling one-seventh;
    # cleared once its counts are read. A failed read leaves it set, so the next run retries.
    counts_due: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), index=True
    )


class GroupOwner(ObjectMixin, Base):
    """An owner of a group: a user, a service principal or (rarely) another object."""

    __tablename__ = "group_owners"
    __object_type__ = "group_owner"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_group_owners_principal_id", "principal_id"),)

    group_id: Mapped[str] = mapped_column(Text, primary_key=True)
    principal_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # user | service_principal | group | other
    principal_type: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)
