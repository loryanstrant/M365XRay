"""One date parser for everything that feeds a "days since" state.

Graph and the usage reports sometimes return a minimum-date sentinel such as
``0001-01-01T00:00:00Z`` instead of null for "never". Left alone it would read as
decades stale rather than never. Any date before ``SENTINEL_BEFORE_YEAR`` is null.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

SENTINEL_BEFORE_YEAR = 2000


def clean_datetime(value: Any) -> Any:
    """``value`` unchanged, or None when it is a datetime or date before 2000."""
    if isinstance(value, (datetime, date)) and value.year < SENTINEL_BEFORE_YEAR:
        return None
    return value


def parse_iso_datetime(value: Any) -> datetime | None:
    """An ISO 8601 string (``Z`` or offset, up to 7 fractional digits) as an aware datetime."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    if "." in text:
        head, _, rest = text.partition(".")
        i = 0
        while i < len(rest) and rest[i].isdigit():
            i += 1
        digits = rest[:i]
        text = f"{head}.{digits[:6].ljust(6, '0')}{rest[i:]}" if digits else head + rest[i:]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return clean_datetime(dt)


def parse_report_date(value: Any) -> date | None:
    """A ``YYYY-MM-DD`` report cell as a date; blank, malformed or pre-2000 is None."""
    v = (value or "").strip() if isinstance(value, str) or value is None else ""
    if not v:
        return None
    try:
        return clean_datetime(datetime.strptime(v[:10], "%Y-%m-%d").date())
    except ValueError:
        return None
