"""Licence tables: the product name catalogue and the tenant's subscribed SKUs.

* ``reference_products`` / ``reference_service_plans`` — collector
  ``reference.products`` (issue #12): Microsoft's public licensing CSV
  ("Product names and service plan identifiers for licensing"), which maps a
  SKU ID or string ID to the product's friendly name, and a service plan ID to
  its friendly name. Public reference data, not tenant data. Migration 0008.
* ``licence_skus`` — collector ``licences.skus`` (issue #13): the tenant's
  ``subscribedSku`` objects with units, status and service plans. Migration 0009.
* ``licence_sku_ignores`` — SKUs an administrator has chosen to leave out of
  the Licences totals and health (Settings → Licences). Settings, not collected
  data, so it is never swept. Migration 0009.

Imported from ``shared.models`` so Alembic and the app see these tables.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class ReferenceProduct(ObjectMixin, Base):
    """One licensable product (SKU) from the licensing CSV.

    Keyed on the lower-cased SKU GUID (the CSV's ``GUID`` column, Graph's
    ``skuId``). A product Microsoft drops from the CSV is soft-deleted by the
    next complete run but keeps its name, so a retired SKU still in a tenant is
    still named.
    """

    __tablename__ = "reference_products"

    sku_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The CSV's String_Id, Graph's skuPartNumber (e.g. "ENTERPRISEPACK").
    string_id: Mapped[str | None] = mapped_column(Text, index=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    # Service plan IDs the product includes, in CSV order.
    service_plan_ids: Mapped[list | None] = mapped_column(JsonType)


class ReferenceServicePlan(ObjectMixin, Base):
    """One service plan from the licensing CSV, with its friendly name."""

    __tablename__ = "reference_service_plans"

    service_plan_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The CSV's Service_Plan_Name, Graph's servicePlanName (e.g. "EXCHANGE_S_ENTERPRISE").
    service_plan_name: Mapped[str | None] = mapped_column(Text)
    friendly_name: Mapped[str | None] = mapped_column(Text)


class LicenceSku(ObjectMixin, Base):
    """A subscribed SKU of the tenant (Graph ``subscribedSku``).

    Keyed on ``sku_id``, which is unique within a tenant. Units follow Graph:
    ``enabled_units`` … ``locked_out_units`` are ``prepaidUnits``;
    ``consumed_units`` is the number assigned.
    """

    __tablename__ = "licence_skus"
    __object_type__ = "licence_sku"
    # What people ask "when did that change?" about. Consumed units move every
    # run, so they go to run_metrics instead (derive step licences.metrics).
    __tracked_fields__ = (
        "display_name",
        "capability_status",
        "enabled_units",
        "suspended_units",
        "warning_units",
        "locked_out_units",
    )

    sku_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Graph's id ("{tenantId}_{skuId}").
    graph_id: Mapped[str | None] = mapped_column(Text)
    sku_part_number: Mapped[str | None] = mapped_column(Text)
    # Friendly name from reference_products, else the part number.
    display_name: Mapped[str | None] = mapped_column(Text)
    # "catalogue" (from the licensing CSV) or "part_number" (no match).
    name_source: Mapped[str | None] = mapped_column(Text)
    account_id: Mapped[str | None] = mapped_column(Text)
    account_name: Mapped[str | None] = mapped_column(Text)
    # User | Company
    applies_to: Mapped[str | None] = mapped_column(Text)
    # Enabled | Warning | Suspended | Deleted | LockedOut
    capability_status: Mapped[str | None] = mapped_column(Text)
    consumed_units: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    enabled_units: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    suspended_units: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    warning_units: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_out_units: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    subscription_ids: Mapped[list | None] = mapped_column(JsonType)
    # From directory/subscriptions (migration 0049). All null = subscriptions not collected.
    has_trial_subscription: Mapped[bool | None] = mapped_column(Boolean)
    all_subscriptions_trial: Mapped[bool | None] = mapped_column(Boolean)
    # Sum of totalLicenses on trial subscriptions.
    trial_units: Mapped[int | None] = mapped_column(Integer)
    # Earliest nextLifecycleDateTime of an active trial subscription.
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subscription_count: Mapped[int | None] = mapped_column(Integer)
    # [{"service_plan_id", "service_plan_name", "friendly_name",
    #   "provisioning_status", "applies_to"}]
    service_plans: Mapped[list | None] = mapped_column(JsonType)


class LicenceSkuIgnore(Base):
    """A SKU left out of the Licences totals and health (replaces the original's list)."""

    __tablename__ = "licence_sku_ignores"

    sku_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The name when it was ignored, so the list still reads if the SKU goes.
    display_name: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
