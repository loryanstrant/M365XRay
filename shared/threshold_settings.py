"""Effective thresholds: the defaults in :mod:`shared.thresholds` plus the
overrides an administrator saved in Settings (``app_config.thresholds``, issue #29).

Pure helpers (:func:`effective`, :func:`validate`) and one async loader
(:func:`load_thresholds`). The derive step and every page that shows a state
built on an editable threshold read it from here, so the Concerns page and the
destination page never disagree.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.thresholds import EDITABLE, EDITABLE_BY_KEY, ORDERED_PAIRS


@dataclass(frozen=True)
class Thresholds:
    app_credential_warn_days: int
    own_credential_warn_days: int
    run_stale_days: int
    app_unused_days: int
    admin_inactive_days: int
    guest_never_signed_in_grace_days: int
    guest_active_days: int
    guest_stale_days: int
    device_active_days: int
    device_stale_days: int
    bookings_active_days: int
    bookings_dormant_days: int
    bookings_inactive_days: int
    shared_channel_external_members: int
    group_active_days: int
    group_dormant_days: int
    group_inactive_days: int
    calendar_mailboxes_per_run: int
    calendar_refresh_days: int
    powerbi_max_workspaces_per_run: int
    profile_extras_refresh_days: int
    profile_extras_per_run: int
    licence_at_risk_percent: int
    licence_nearly_exhausted_percent: int
    licence_at_risk_seats_left: int
    licence_nearly_exhausted_seats_left: int
    adoption_gap_threshold: int
    site_stale_days: int

    @property
    def licence_at_risk_ratio(self) -> float:
        return self.licence_at_risk_percent / 100

    @property
    def licence_nearly_exhausted_ratio(self) -> float:
        return self.licence_nearly_exhausted_percent / 100

    def as_dict(self) -> dict[str, int]:
        return {s.key: getattr(self, s.key) for s in EDITABLE}


def _clean(overrides: Mapping[str, Any] | None) -> dict[str, int]:
    """Known keys with in-range integer values; anything else is ignored."""
    out: dict[str, int] = {}
    for key, value in (overrides or {}).items():
        spec = EDITABLE_BY_KEY.get(key)
        if spec is None or value is None or isinstance(value, bool):
            continue
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if spec.min <= n <= spec.max:
            out[key] = n
    return out


def effective(overrides: Mapping[str, Any] | None = None) -> Thresholds:
    """Defaults with valid stored overrides applied. A stored set that breaks an
    ordering rule (it can't be saved that way, but a hand edit could) falls back
    to the defaults for that pair."""
    values = {s.key: s.default for s in EDITABLE}
    values.update(_clean(overrides))
    for low, high, _msg in ORDERED_PAIRS:
        if not _ordered(low, values[low], values[high]):
            values[low] = EDITABLE_BY_KEY[low].default
            values[high] = EDITABLE_BY_KEY[high].default
    return Thresholds(**values)


def _ordered(low_key: str, low: int, high: int) -> bool:
    # Seats left: "nearly exhausted" may equal "at risk"; everything else is strict.
    return low <= high if low_key.endswith("_seats_left") else low < high


DEFAULTS = effective()


def validate(current: Mapping[str, Any] | None, changes: Mapping[str, Any]) -> dict[str, int]:
    """Apply ``changes`` (``None`` = back to default) to ``current`` overrides.

    Returns the new overrides to store (only values that differ from the
    default). Raises :class:`ValueError` with a sentence for the user.
    """
    stored = _clean(current)
    for key, value in changes.items():
        spec = EDITABLE_BY_KEY.get(key)
        if spec is None:
            raise ValueError(f"Unknown threshold: {key}.")
        if value is None:
            stored.pop(key, None)
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
            raise ValueError(f"{spec.label} must be a whole number.")
        n = int(value)
        if not spec.min <= n <= spec.max:
            raise ValueError(f"{spec.label} must be between {spec.min} and {spec.max} {spec.unit}.")
        stored[key] = n
    values = {s.key: s.default for s in EDITABLE}
    values.update(stored)
    for low, high, msg in ORDERED_PAIRS:
        if not _ordered(low, values[low], values[high]):
            raise ValueError(msg)
    return {k: v for k, v in stored.items() if v != EDITABLE_BY_KEY[k].default}


def describe(t: Thresholds) -> list[dict[str, Any]]:
    """The Settings view: every editable threshold with its default and value."""
    return [{
        "key": s.key, "label": s.label, "help": s.help, "unit": s.unit, "group": s.group,
        "default": s.default, "value": getattr(t, s.key), "min": s.min, "max": s.max,
    } for s in EDITABLE]


async def load_thresholds(session: AsyncSession) -> Thresholds:
    """The effective thresholds (defaults when nothing is stored or there is no config row)."""
    from shared.models import AppConfig

    stored = await session.scalar(select(AppConfig.thresholds).where(AppConfig.id == 1))
    return effective(stored if isinstance(stored, Mapping) else None)
