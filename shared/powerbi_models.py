"""Power BI inventory tables (collectors ``powerbi.inventory`` and ``powerbi.widely_shared``, issues #51, #52).

Everything is joinable on Entra object IDs: access rows carry ``object_id`` (the
``graphId`` Power BI reports, or the principals lookup when it is missing) next to
the original identifier, and items carry the owner's object ID the same way.
Source IDs (workspace ID, item ID, dataset ID, data source ID) are kept as Power BI
gives them. Credentials never reach a table: only the data source type and its
connection details (server, database, URL, path ...) are stored.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class PowerBIWorkspace(ObjectMixin, Base):
    """A Power BI workspace (scanner ``workspaces[]``)."""

    __tablename__ = "powerbi_workspaces"
    __object_type__ = "powerbi_workspace"
    __tracked_fields__ = ("name", "state", "capacity_id")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    workspace_type: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    is_on_dedicated_capacity: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    capacity_id: Mapped[str | None] = mapped_column(Text)
    #: The workspace's Admin user (for a personal workspace, whose it is), as Power BI gives it.
    owner: Mapped[str | None] = mapped_column(Text)
    owner_object_id: Mapped[str | None] = mapped_column(Text, index=True)
    report_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    semantic_model_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    dataflow_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    dashboard_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: Excel workbooks (scanner ``workbooks``, issue #159).
    workbook_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    user_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PowerBIItem(ObjectMixin, Base):
    """A report, semantic model, dataflow, dashboard, datamart, workbook or app."""

    __tablename__ = "powerbi_items"
    __object_type__ = "powerbi_item"
    __tracked_fields__ = ("name", "endorsement", "sensitivity_label_id", "owner")
    __table_args__ = (
        Index("ix_powerbi_items_workspace_id", "workspace_id"),
        Index("ix_powerbi_items_owner_object_id", "owner_object_id"),
        Index("ix_powerbi_items_item_type", "item_type"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    workspace_id: Mapped[str | None] = mapped_column(Text)
    #: report, semantic_model, dataflow, dashboard, datamart or app.
    item_type: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    #: Owner as Power BI gives it (configuredBy / createdBy / publishedBy), kept as it came.
    owner: Mapped[str | None] = mapped_column(Text)
    owner_object_id: Mapped[str | None] = mapped_column(Text)
    modified_by: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    modified_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: For a report: the semantic model it reads. For a semantic model: its own ID is the key.
    dataset_id: Mapped[str | None] = mapped_column(Text)
    report_type: Mapped[str | None] = mapped_column(Text)
    app_id: Mapped[str | None] = mapped_column(Text)
    endorsement: Mapped[str | None] = mapped_column(Text)
    certified_by: Mapped[str | None] = mapped_column(Text)
    sensitivity_label_id: Mapped[str | None] = mapped_column(Text)
    #: Lineage: data source IDs, upstream dataflow IDs and dashboard tile sources.
    datasource_ids: Mapped[list[Any] | None] = mapped_column(JsonType)
    upstream_dataflow_ids: Mapped[list[Any] | None] = mapped_column(JsonType)
    user_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PowerBIItemAccess(ObjectMixin, Base):
    """One principal's access right to a workspace or an item."""

    __tablename__ = "powerbi_item_access"
    __object_type__ = "powerbi_item_access"
    __tracked_fields__ = ("access_right",)
    __table_args__ = (
        Index("ix_powerbi_item_access_workspace_id", "workspace_id"),
        Index("ix_powerbi_item_access_item_id", "item_id"),
        Index("ix_powerbi_item_access_object_id", "object_id"),
    )

    #: ``workspace|item|principal`` (item empty for workspace-level access).
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(Text)
    item_id: Mapped[str | None] = mapped_column(Text)
    #: workspace, report, semantic_model, dataflow, dashboard, datamart or app.
    item_type: Mapped[str] = mapped_column(Text)
    principal_type: Mapped[str | None] = mapped_column(Text)
    #: Entra object ID (``graphId`` from Power BI, else resolved through principals).
    object_id: Mapped[str | None] = mapped_column(Text)
    identifier: Mapped[str | None] = mapped_column(Text)
    email_address: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    access_right: Mapped[str | None] = mapped_column(Text)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class PowerBIDataSource(ObjectMixin, Base):
    """A data source instance seen by the scanner (type and connection details, no credentials)."""

    __tablename__ = "powerbi_data_sources"
    __object_type__ = "powerbi_data_source"
    __tracked_fields__ = ()

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    datasource_type: Mapped[str | None] = mapped_column(Text)
    connection_details: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    gateway_id: Mapped[str | None] = mapped_column(Text)
    misconfigured: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class PowerBIWidelyShared(ObjectMixin, Base):
    """An item published to the web or shared by a link with the whole organisation."""

    __tablename__ = "powerbi_widely_shared"
    __object_type__ = "powerbi_widely_shared"
    __tracked_fields__ = ("access_right",)
    __table_args__ = (
        Index("ix_powerbi_widely_shared_artifact_id", "artifact_id"),
        Index("ix_powerbi_widely_shared_sharer_object_id", "sharer_object_id"),
    )

    #: ``share_type|artifact|sharer``.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    #: ``published_to_web`` or ``org_link``.
    share_kind: Mapped[str] = mapped_column(Text)
    artifact_id: Mapped[str] = mapped_column(Text)
    artifact_type: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    access_right: Mapped[str | None] = mapped_column(Text)
    share_type: Mapped[str | None] = mapped_column(Text)
    sharer_object_id: Mapped[str | None] = mapped_column(Text)
    sharer_identifier: Mapped[str | None] = mapped_column(Text)
    sharer_email: Mapped[str | None] = mapped_column(Text)
    sharer_display_name: Mapped[str | None] = mapped_column(Text)
    sharer_resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
