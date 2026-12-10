"""Secure Score history and control profiles (collector ``security.secure_score``, issue #61).

* :class:`SecureScore` — one row per day of scoring data (``GET /security/secureScores``; Microsoft
  holds 90 days). Keyed on the provider's id (``<tenantId>_<date>``). History is kept beyond the 90
  days Graph returns: the collector never sweeps this table. ``control_scores`` is the day's
  per-control scores as stored by Graph (``controlName``, ``controlCategory``, ``score``,
  ``description``).
* :class:`SecureScoreControl` — one row per control profile
  (``GET /security/secureScoreControlProfiles``): title, service, category, max score, tier, rank,
  cost, user impact, remediation text. Swept like any current-state table.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class SecureScore(ObjectMixin, Base):
    """One day of the tenant's Secure Score."""

    __tablename__ = "secure_scores"
    __object_type__ = "secure_score"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    score_date: Mapped[date | None] = mapped_column(Date, index=True)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    azure_tenant_id: Mapped[str | None] = mapped_column(Text)
    current_score: Mapped[float | None] = mapped_column(Float)
    max_score: Mapped[float | None] = mapped_column(Float)
    active_user_count: Mapped[int | None] = mapped_column(Integer)
    licensed_user_count: Mapped[int | None] = mapped_column(Integer)
    enabled_services: Mapped[list | None] = mapped_column(JsonType)
    #: ``[{"basis": "AllTenants", "average_score": 37.0, "category": ...}]``
    average_comparative_scores: Mapped[list | None] = mapped_column(JsonType)
    #: ``[{"control_name", "control_category", "score", "description"}]``
    control_scores: Mapped[list | None] = mapped_column(JsonType)


class SecureScoreControl(ObjectMixin, Base):
    """A Secure Score control profile (an improvement action)."""

    __tablename__ = "secure_score_controls"
    __object_type__ = "secure_score_control"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str | None] = mapped_column(Text)
    service: Mapped[str | None] = mapped_column(Text, index=True)
    control_category: Mapped[str | None] = mapped_column(Text, index=True)
    action_type: Mapped[str | None] = mapped_column(Text)
    action_url: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[str | None] = mapped_column(Text)
    max_score: Mapped[float | None] = mapped_column(Float)
    rank: Mapped[int | None] = mapped_column(Integer)
    implementation_cost: Mapped[str | None] = mapped_column(Text)
    user_impact: Mapped[str | None] = mapped_column(Text)
    threats: Mapped[list | None] = mapped_column(JsonType)
    deprecated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    remediation: Mapped[str | None] = mapped_column(Text)
    remediation_impact: Mapped[str | None] = mapped_column(Text)
    #: The tenant's own state for the control (Default / Ignored / ThirdParty / Reviewed), latest update.
    state: Mapped[str | None] = mapped_column(Text)
    last_modified_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
