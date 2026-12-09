"""Power Platform inventory: environments, apps and cloud flows (issue #50).

Collectors ``powerplatform.environments``, ``powerplatform.apps`` and
``powerplatform.flows`` read the Power Platform API (``api.powerplatform.com``).

Owners are kept twice, as ``docs/plan`` requires of every identity: the value the
service gave (``owner_id``, with ``owner_upn`` / ``owner_name`` where it came with
one) and ``owner_object_id``, the Entra object ID it resolved to through the
``principals`` lookup (NULL when it could not be resolved). Environment, app and
flow IDs are the Power Platform's own and are kept as source IDs for joins.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class PpEnvironment(ObjectMixin, Base):
    """A Power Platform environment."""

    __tablename__ = "pp_environments"
    __object_type__ = "pp_environment"
    __tracked_fields__ = ("display_name", "type", "state", "security_group_id")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    # Production, Sandbox, Developer, Trial, Default, Teams ... (``type``, the SKU).
    type: Mapped[str | None] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    state: Mapped[str | None] = mapped_column(Text)
    azure_region: Mapped[str | None] = mapped_column(Text)
    geo: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[str | None] = mapped_column(Text)
    created_by_type: Mapped[str | None] = mapped_column(Text)
    # Dataverse database. NULL for an environment without one (no flows listing there).
    dataverse_id: Mapped[str | None] = mapped_column(Text)
    dataverse_url: Mapped[str | None] = mapped_column(Text)
    security_group_id: Mapped[str | None] = mapped_column(Text)
    environment_group_id: Mapped[str | None] = mapped_column(Text)
    protection_level: Mapped[str | None] = mapped_column(Text)
    # Capacity consumption as the admin API returns it (database / file / log ...).
    capacity: Mapped[list | dict | None] = mapped_column(JsonType)


class PpApp(ObjectMixin, Base):
    """A Power Apps app as the admin app list returns it."""

    __tablename__ = "pp_apps"
    __object_type__ = "pp_app"
    __tracked_fields__ = ("display_name", "owner_object_id")
    __table_args__ = (
        Index("ix_pp_apps_environment_id", "environment_id"),
        Index("ix_pp_apps_owner_object_id", "owner_object_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    environment_id: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # canvas | model_driven | other (see worker.collectors.powerplatform.app_type).
    app_type: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[str | None] = mapped_column(Text)
    owner_upn: Mapped[str | None] = mapped_column(Text)
    owner_name: Mapped[str | None] = mapped_column(Text)
    owner_object_id: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_by_id: Mapped[str | None] = mapped_column(Text)
    last_modified_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shared_users_count: Mapped[int | None] = mapped_column(Integer)
    shared_groups_count: Mapped[int | None] = mapped_column(Integer)
    # Connectors used: [{"id", "name", "tier"}], and counts for filtering.
    connectors: Mapped[list | None] = mapped_column(JsonType)
    connector_count: Mapped[int | None] = mapped_column(Integer)
    has_premium_connector: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class PpFlow(ObjectMixin, Base):
    """A Power Automate cloud flow."""

    __tablename__ = "pp_flows"
    __object_type__ = "pp_flow"
    __tracked_fields__ = ("display_name", "state", "owner_object_id")
    __table_args__ = (
        Index("ix_pp_flows_environment_id", "environment_id"),
        Index("ix_pp_flows_owner_object_id", "owner_object_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    environment_id: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # started | stopped | suspended | draft ... lower-cased.
    state: Mapped[str | None] = mapped_column(Text)
    trigger_type: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[str | None] = mapped_column(Text)
    owner_object_id: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connectors: Mapped[list | None] = mapped_column(JsonType)
    connector_count: Mapped[int | None] = mapped_column(Integer)


class PpResourceConnector(ObjectMixin, Base):
    """One connector used by one app or flow: answers "which apps and flows use X".

    Rebuilt from the apps and flows collectors (``resource_type`` is ``app`` or
    ``flow``); ``connector_id`` is the connector's API name (``shared_sql``).
    """

    __tablename__ = "pp_resource_connectors"
    __object_type__ = None
    __table_args__ = (
        Index("ix_pp_resource_connectors_connector", "connector_id"),
        Index("ix_pp_resource_connectors_environment", "environment_id"),
    )

    resource_type: Mapped[str] = mapped_column(Text, primary_key=True)
    resource_id: Mapped[str] = mapped_column(Text, primary_key=True)
    connector_id: Mapped[str] = mapped_column(Text, primary_key=True)
    environment_id: Mapped[str] = mapped_column(Text)
    connector_name: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[str | None] = mapped_column(Text)


class PpConnection(ObjectMixin, Base):
    """A connection in an environment. Never holds connection parameters or secrets."""

    __tablename__ = "pp_connections"
    __object_type__ = "pp_connection"
    __tracked_fields__ = ("status",)
    __table_args__ = (
        Index("ix_pp_connections_environment_id", "environment_id"),
        Index("ix_pp_connections_connector_id", "connector_id"),
        Index("ix_pp_connections_created_by_object_id", "created_by_object_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    environment_id: Mapped[str] = mapped_column(Text)
    connector_id: Mapped[str | None] = mapped_column(Text)
    connector_name: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[str | None] = mapped_column(Text)
    created_by_upn: Mapped[str | None] = mapped_column(Text)
    created_by_object_id: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # connected | error | unknown (lower-cased; NULL when the service gives none)
    status: Mapped[str | None] = mapped_column(Text)
