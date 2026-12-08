"""Device tables (collector ``entra.devices``, issue #19).

* :class:`Device` — every Entra ID device object (Graph ``device``).
* :class:`DeviceOwner` — the device's registered owners and registered users,
  one row per (device, user, relationship). Owners are stored by Entra
  object ID only; names come from ``users`` / ``principals`` at read time. The
  name and UPN Graph returned with the relationship are kept as a fallback for
  before ``entra.users`` has run.

Imported from ``shared.models`` so Alembic and the app see these tables.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

#: ``device_owners.relationship`` values.
REGISTERED_OWNER = "owner"
REGISTERED_USER = "user"


class Device(ObjectMixin, Base):
    """An Entra ID device. ``id`` is the directory object ID (not ``deviceId``)."""

    __tablename__ = "devices"
    __object_type__ = "device"
    __tracked_fields__ = (
        "display_name",
        "operating_system",
        "operating_system_version",
        "trust_type",
        "is_managed",
        "is_compliant",
        "mdm_app_id",
        "account_enabled",
    )
    __table_args__ = (
        Index("ix_devices_operating_system", "operating_system"),
        Index("ix_devices_last_sign_in", "approximate_last_sign_in_date_time"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The device's own identifier (set at registration), distinct from the object ID.
    device_id: Mapped[str | None] = mapped_column(Text, index=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    operating_system: Mapped[str | None] = mapped_column(Text)
    operating_system_version: Mapped[str | None] = mapped_column(Text)
    # Workplace (registered) | AzureAd (joined) | ServerAd (hybrid joined)
    trust_type: Mapped[str | None] = mapped_column(Text)
    is_managed: Mapped[bool | None] = mapped_column(Boolean)
    is_compliant: Mapped[bool | None] = mapped_column(Boolean)
    mdm_app_id: Mapped[str | None] = mapped_column(Text)
    account_enabled: Mapped[bool | None] = mapped_column(Boolean)
    approximate_last_sign_in_date_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    registration_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    manufacturer: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    # RegisteredDevice | SecureVM | Printer | Shared | IoT
    profile_type: Mapped[str | None] = mapped_column(Text)
    # unknown | company | personal (set by Intune)
    device_ownership: Mapped[str | None] = mapped_column(Text)
    enrollment_type: Mapped[str | None] = mapped_column(Text)
    management_type: Mapped[str | None] = mapped_column(Text)


class DeviceOwner(ObjectMixin, Base):
    """A registered owner or registered user of a device."""

    __tablename__ = "device_owners"
    __object_type__ = "device_owner"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_device_owners_user", "user_id"),)

    device_id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # "owner" (registeredOwners) | "user" (registeredUsers)
    relationship: Mapped[str] = mapped_column(Text, primary_key=True)
    # user | service_principal | other — from the relationship's @odata.type
    principal_type: Mapped[str] = mapped_column(Text, default="user", server_default="user")
    # As Graph returned them with the relationship (null without a User.* permission).
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)
