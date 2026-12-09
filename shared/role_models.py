"""Entra ID admin roles (collector ``entra.role_assignments``, issue #24).

* :class:`RoleDefinition` — one row per directory role (built in or custom), from
  ``roleManagement/directory/roleDefinitions``. ``is_privileged`` is NULL when
  Graph didn't say (it only returns it on the beta endpoint).
* :class:`RoleAssignment` — one row per assignment, **active** or **eligible**.
  The key is ``<kind>:<Graph id>`` so an active and an eligible schedule can never
  collide. ``source`` records where it came from: ``pim`` (the schedules) or
  ``directory`` (the plain ``roleAssignments`` fallback, always permanent and
  active). Principals are users, groups or service principals.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

KINDS = ("active", "eligible")
SOURCES = ("pim", "directory")
PRINCIPAL_TYPES = ("user", "group", "servicePrincipal", "unknown")


class RoleDefinition(ObjectMixin, Base):
    __tablename__ = "role_definitions"
    __object_type__ = "role_definition"
    __tracked_fields__ = ("display_name", "is_privileged", "is_enabled")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    template_id: Mapped[str | None] = mapped_column(Text)
    is_built_in: Mapped[bool | None] = mapped_column(Boolean)
    is_enabled: Mapped[bool | None] = mapped_column(Boolean)
    is_privileged: Mapped[bool | None] = mapped_column(Boolean)


class RoleAssignment(ObjectMixin, Base):
    __tablename__ = "role_assignments"
    __object_type__ = "role_assignment"
    __tracked_fields__ = ()
    __table_args__ = (
        Index("ix_role_assignments_role_definition_id", "role_definition_id"),
        Index("ix_role_assignments_principal_id", "principal_id"),
        Index("ix_role_assignments_kind", "kind"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # active | eligible
    kind: Mapped[str] = mapped_column(Text)
    # pim | directory
    source: Mapped[str] = mapped_column(Text)
    role_definition_id: Mapped[str] = mapped_column(Text)
    principal_id: Mapped[str] = mapped_column(Text)
    # user | group | servicePrincipal | unknown
    principal_type: Mapped[str] = mapped_column(Text)
    principal_display_name: Mapped[str | None] = mapped_column(Text)
    directory_scope_id: Mapped[str | None] = mapped_column(Text)
    app_scope_id: Mapped[str | None] = mapped_column(Text)
    # Assigned | Activated (active schedules only)
    assignment_type: Mapped[str | None] = mapped_column(Text)
    # Direct | Group | Inherited
    member_type: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # True when it has no end (noExpiration, or a plain directory assignment).
    permanent: Mapped[bool] = mapped_column(Boolean, default=True)
