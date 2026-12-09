"""Cross-tenant access tables (collector ``entra.cross_tenant``, issue #28).

* :class:`CrossTenantDefault` — the single default policy row (``id = "default"``).
* :class:`CrossTenantPartner` — one row per partner configuration, with the
  partner tenant's name from ``findTenantInformationByTenantId`` (cached).

B2B settings are stored as normalised JSON (``shared.cross_tenant``); a ``NULL``
partner setting means "inherits the default", as in Graph.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class _SettingsMixin:
    b2b_collab_inbound: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    b2b_collab_outbound: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    b2b_direct_inbound: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    b2b_direct_outbound: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    trust_mfa: Mapped[bool | None] = mapped_column(Boolean)
    trust_compliant_device: Mapped[bool | None] = mapped_column(Boolean)
    trust_hybrid_joined: Mapped[bool | None] = mapped_column(Boolean)
    auto_redeem_inbound: Mapped[bool | None] = mapped_column(Boolean)
    auto_redeem_outbound: Mapped[bool | None] = mapped_column(Boolean)


class CrossTenantDefault(_SettingsMixin, ObjectMixin, Base):
    __tablename__ = "cross_tenant_default"
    __object_type__ = "cross_tenant_default"
    __tracked_fields__ = ("trust_mfa", "trust_compliant_device", "trust_hybrid_joined",
                          "auto_redeem_inbound", "auto_redeem_outbound")

    id: Mapped[str] = mapped_column(Text, primary_key=True)


class CrossTenantPartner(_SettingsMixin, ObjectMixin, Base):
    __tablename__ = "cross_tenant_partners"
    __object_type__ = "cross_tenant_partner"
    __tracked_fields__ = ("display_name", "trust_mfa", "trust_compliant_device",
                          "trust_hybrid_joined", "auto_redeem_inbound", "auto_redeem_outbound")

    tenant_id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text, index=True)
    default_domain_name: Mapped[str | None] = mapped_column(Text)
    federation_brand_name: Mapped[str | None] = mapped_column(Text)
    #: ``found``, ``not_found`` (Graph has no such tenant) or ``error``.
    name_status: Mapped[str | None] = mapped_column(Text)
    name_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_in_multi_tenant_organization: Mapped[bool | None] = mapped_column(Boolean)
    is_service_provider: Mapped[bool | None] = mapped_column(Boolean)
