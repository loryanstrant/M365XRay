"""The ``concerns`` table (issue #29): one row per failing object per check.

Derived data: the ``concerns.build`` derive step deletes every row and writes
the current findings after each run (``docs/plan/architecture.md`` → Derive
step), so nothing here is ever updated piecemeal and there is no history
column. The per-check counts per run go to ``run_metrics`` (``concerns.check``)
for the trend. The catalogue of checks lives in :mod:`shared.concerns`.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import BigIdType, JsonType


class Concern(Base):
    __tablename__ = "concerns"
    __table_args__ = (
        UniqueConstraint("check_id", "object_id", name="uq_concerns_check_object"),
        Index("ix_concerns_object", "object_type", "object_id"),
        Index("ix_concerns_check_severity", "check_id", "severity"),
    )

    id: Mapped[int] = mapped_column(BigIdType, primary_key=True, autoincrement=True)
    check_id: Mapped[str] = mapped_column(Text)
    # application | service_principal | user | role_assignment | device | group |
    # licence_sku | bookings_business
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[str] = mapped_column(Text)
    # A display name snapshot, so the Concerns page lists objects without a join per type.
    object_name: Mapped[str | None] = mapped_column(Text)
    # high | medium | low
    severity: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict | None] = mapped_column(JsonType)
    # The collection run whose derive step wrote the row.
    run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
