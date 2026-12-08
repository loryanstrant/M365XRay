"""Collector ``bookings.businesses``: Bookings calendars, their staff and appointment figures.

Endpoints (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``),
all Microsoft Graph v1.0, all accepting the application permission
``Bookings.Read.All``:

* ``GET /solutions/bookingBusinesses`` — "List bookingBusinesses". Returns
  ``id`` and ``displayName`` only, **at most 500 businesses and no paging**.
  Its ``query`` parameter limits the result to businesses that match a string,
  so a list that comes back full is split into ``query=a`` … ``query=9`` (and
  again, one level deeper, for any of those that come back full too).
* ``GET /solutions/bookingBusinesses/{id}`` — the details (no ``$select``).
  Learn lists ``BookingsAppointment.ReadWrite.All`` as least privileged and
  ``Bookings.Read.All`` as higher privileged: both work, so no write permission.
* ``GET …/{id}/staffMembers`` — at most 100 per calendar. ``scheduler`` and
  ``teamMember`` roles are only returned with
  ``Prefer: include-unknown-enum-members``, so the collector sends it.
* ``GET …/{id}/calendarView?start=&end=`` — appointments in a window
  (``start``/``end`` are ISO 8601 with an offset). Counts and the last and
  next appointment are kept; the appointments themselves are not stored
  (they carry customer contact details).

No licence check: a tenant without Bookings simply has no calendars. Microsoft
allows four concurrent requests to the Bookings API, so per-business calls go
through a semaphore of four and details and staff are fetched with ``$batch``.

Run on its own::

    python -m worker.run bookings.businesses
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.principals import Resolver
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import BatchRequest, GraphError, GraphLicenceError, GraphPermissionError

COLLECTOR_ID = "bookings.businesses"
PERMISSION = "Bookings.Read.All"
LIST_URL = "/solutions/bookingBusinesses"

#: The list call returns at most this many businesses and can't be paged.
LIST_LIMIT = 500
#: Characters appended to a query that came back full.
QUERY_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
#: How many characters a split query may grow to (36 + 1,296 calls at most).
MAX_QUERY_DEPTH = 2
#: Concurrent requests to the Bookings API (Microsoft's published limit).
BOOKINGS_CONCURRENCY = 4
#: Businesses per ``$batch`` (two requests each: details and staff).
BUSINESSES_PER_BATCH = 10
#: How far back appointments are read for counts and the last appointment.
WINDOW_DAYS = 365
#: How far ahead appointments are read for the upcoming count.
UPCOMING_DAYS = 90
PREFER_ALL_ENUMS = {"Prefer": "include-unknown-enum-members"}

BUSINESS_FIELDS = (
    "id", "displayName", "email", "businessType", "phone", "webSiteUrl", "publicUrl",
    "isPublished", "defaultCurrencyIso", "languageTag", "createdDateTime",
    "lastUpdatedDateTime",
)
STAFF_FIELDS = (
    "id", "displayName", "emailAddress", "role", "membershipStatus",
    "availabilityIsAffectedByPersonalCalendar", "useBusinessHours",
    "isEmailNotificationEnabled", "timeZone", "createdDateTime", "lastUpdatedDateTime",
)


class TransformError(ValueError):
    """A payload doesn't look like what Graph documents."""


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def list_items(payload: dict[str, Any] | list[Any]) -> dict[str, str | None]:
    """A list response → ``{id: displayName}`` (ids as Graph gives them)."""
    items = payload.get("value") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise TransformError("Expected a collection of bookingBusiness objects.")
    out: dict[str, str | None] = {}
    for item in items:
        if isinstance(item, dict) and str(item.get("id") or "").strip():
            out[str(item["id"]).strip()] = item.get("displayName")
    return out


def is_full(count: int) -> bool:
    """A list that returned the maximum may have left businesses out."""
    return count >= LIST_LIMIT


def child_queries(query: str) -> list[str]:
    """The narrower queries to run when ``query`` came back full."""
    return [f"{query}{c}" for c in QUERY_ALPHABET]


def business_path(business_id: str) -> str:
    """``/solutions/bookingBusinesses/{id}`` with the id (an SMTP address) escaped."""
    return f"{LIST_URL}/{quote(business_id, safe='@')}"


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def transform_business(body: dict[str, Any]) -> dict[str, Any]:
    """One ``bookingBusiness`` → the descriptive columns of ``bookings_businesses``."""
    business_id = str(body.get("id") or "").strip()
    if not business_id:
        raise TransformError("The Bookings business has no id.")
    email = (body.get("email") or "").strip() or None
    return {
        "id": business_id,
        "display_name": body.get("displayName"),
        "email": email.lower() if email else None,
        "business_type": body.get("businessType") or None,
        "phone": body.get("phone") or None,
        "web_site_url": body.get("webSiteUrl") or None,
        "public_url": body.get("publicUrl") or None,
        "is_published": _bool(body.get("isPublished")),
        "default_currency_iso": body.get("defaultCurrencyIso") or None,
        "language_tag": body.get("languageTag") or None,
        "created_date_time": parse_graph_datetime(body.get("createdDateTime")),
        "last_updated_date_time": parse_graph_datetime(body.get("lastUpdatedDateTime")),
        "raw_json": {k: body[k] for k in BUSINESS_FIELDS if k in body},
    }


def transform_staff(
    business_id: str, items: Iterable[dict[str, Any]], resolved: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """``staffMembers`` → ``bookings_staff`` rows (one per staff id)."""
    resolved = resolved or {}
    rows: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        staff_id = str(item.get("id") or "").strip()
        if not staff_id:
            continue
        email = (item.get("emailAddress") or "").strip() or None
        rows[staff_id] = {
            "business_id": business_id,
            "id": staff_id,
            "display_name": item.get("displayName"),
            "email_address": email.lower() if email else None,
            "user_id": resolved.get(email) if email else None,
            "role": item.get("role") or None,
            "membership_status": item.get("membershipStatus") or None,
            "availability_is_affected_by_personal_calendar": _bool(
                item.get("availabilityIsAffectedByPersonalCalendar")
            ),
            "use_business_hours": _bool(item.get("useBusinessHours")),
            "is_email_notification_enabled": _bool(item.get("isEmailNotificationEnabled")),
            "time_zone": item.get("timeZone") or None,
            "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
            "last_updated_date_time": parse_graph_datetime(item.get("lastUpdatedDateTime")),
            "raw_json": {k: item[k] for k in STAFF_FIELDS if k in item},
        }
    return list(rows.values())


def staff_summary(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "staff_count": len(rows),
        "administrator_count": sum(1 for r in rows if r.get("role") == "administrator"),
    }


def parse_date_time_time_zone(value: Any) -> datetime | None:
    """A Graph ``dateTimeTimeZone`` (``{"dateTime", "timeZone"}``) as an aware UTC datetime.

    Bookings returns UTC unless told otherwise. An IANA zone is honoured; an
    unknown zone name (Windows names such as "Pacific Standard Time") is read
    as UTC, which is at most a day out for "days since".
    """
    if isinstance(value, str):
        return parse_graph_datetime(value)
    if not isinstance(value, dict):
        return None
    dt = parse_graph_datetime(value.get("dateTime"))
    if dt is None:
        return None
    zone = str(value.get("timeZone") or "UTC").strip()
    if zone.upper() not in {"UTC", "Z", "ETC/UTC"} and "+" not in str(value.get("dateTime")):
        try:
            dt = dt.replace(tzinfo=ZoneInfo(zone))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return dt.astimezone(timezone.utc)


def appointment_window(now: datetime) -> tuple[str, str]:
    """``start`` and ``end`` for calendarView, ISO 8601 in UTC with ``Z``."""
    start = (now - timedelta(days=WINDOW_DAYS)).astimezone(timezone.utc)
    end = (now + timedelta(days=UPCOMING_DAYS)).astimezone(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start.strftime(fmt), end.strftime(fmt)


def appointment_summary(items: Iterable[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Counts and the last and next appointment from a ``calendarView`` response.

    An appointment counts as past once it has started. Appointments are
    de-duplicated by id (a page boundary can repeat one).
    """
    seen: set[str] = set()
    past: list[datetime] = []
    upcoming: list[datetime] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        appt_id = str(item.get("id") or "")
        if appt_id:
            if appt_id in seen:
                continue
            seen.add(appt_id)
        start = parse_date_time_time_zone(item.get("startDateTime") or item.get("start"))
        if start is None:
            continue
        (past if start <= now else upcoming).append(start)
    return {
        "appointment_window_days": WINDOW_DAYS,
        "appointments_past_30_days": sum(1 for s in past if s >= now - timedelta(days=30)),
        "appointments_past_90_days": sum(1 for s in past if s >= now - timedelta(days=90)),
        "appointments_in_window": len(past),
        "appointments_upcoming": len(upcoming),
        "last_appointment_at": max(past) if past else None,
        "next_appointment_at": min(upcoming) if upcoming else None,
        "appointments_counted_at": now,
    }


#: Appointment columns left empty when calendarView could not be read.
NO_APPOINTMENTS = {
    "appointment_window_days": None,
    "appointments_past_30_days": None,
    "appointments_past_90_days": None,
    "appointments_in_window": None,
    "appointments_upcoming": None,
    "last_appointment_at": None,
    "next_appointment_at": None,
    "appointments_counted_at": None,
}


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------
async def enumerate_businesses(graph: Any, *, semaphore: asyncio.Semaphore) -> tuple[
    dict[str, str | None], bool, int
]:
    """Every business id the list endpoint will give: (ids → name, complete, queries run).

    ``complete`` is False when a query at the deepest level still came back
    full, so some calendars may be missing and nothing may be swept.
    """
    found: dict[str, str | None] = {}
    complete = True
    queries = 0

    async def run(query: str | None) -> dict[str, str | None]:
        nonlocal queries
        async with semaphore:
            queries += 1
            params = {"query": query} if query else None
            return list_items(await graph.request(LIST_URL, params=params))

    level: list[str | None] = [None]
    depth = 0
    while level:
        results = await asyncio.gather(*(run(q) for q in level))
        next_level: list[str | None] = []
        for query, items in zip(level, results):
            found.update(items)
            if is_full(len(items)):
                if depth >= MAX_QUERY_DEPTH:
                    complete = False
                else:
                    next_level.extend(child_queries(query or ""))
        level = next_level
        depth += 1
    return found, complete, queries


async def _staff_items(graph: Any, body: dict[str, Any]) -> list[dict[str, Any]]:
    items = list(body.get("value") or [])
    next_link = body.get("@odata.nextLink")
    if next_link:
        items.extend([i async for i in graph.paged(next_link, headers=PREFER_ALL_ENUMS)])
    return items


async def _appointments(graph: Any, business_id: str, now: datetime,
                        semaphore: asyncio.Semaphore) -> dict[str, Any]:
    start, end = appointment_window(now)
    async with semaphore:
        items = [
            i async for i in graph.paged(
                f"{business_path(business_id)}/calendarView",
                params={"start": start, "end": end},
            )
        ]
    return appointment_summary(items, now)


def utc_now() -> datetime:
    """The run's "now" (patched in tests)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
@collector(
    id=COLLECTOR_ID,
    title="Bookings",
    source="graph",
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=1,
    description="Bookings calendars, their staff and roles, appointment counts and the "
    "last appointment.",
)
async def collect_bookings(ctx: CollectorContext) -> CollectorResult:
    graph = ctx.graph
    result = ctx.result
    semaphore = asyncio.Semaphore(BOOKINGS_CONCURRENCY)
    now = utc_now()

    listed, list_complete, queries = await enumerate_businesses(graph, semaphore=semaphore)
    ctx.add_items(len(listed))
    # Both tables are enumerated in full, so track them even when empty.
    ctx.track(BookingBusiness)
    ctx.track(BookingStaffMember)

    ids = sorted(listed)
    done_through = (ctx.checkpoint or {}).get("done_through") if ctx.resumed else None
    if done_through:
        ids = [i for i in ids if i > done_through]

    resolver = Resolver()
    failures: list[str] = []
    written = staff_written = 0
    for start in range(0, len(ids), BUSINESSES_PER_BATCH):
        chunk = ids[start:start + BUSINESSES_PER_BATCH]
        requests: list[BatchRequest] = []
        for n, business_id in enumerate(chunk):
            path = business_path(business_id)
            requests.append(BatchRequest(id=f"b{n}", url=path))
            requests.append(BatchRequest(id=f"s{n}", url=f"{path}/staffMembers",
                                         headers=dict(PREFER_ALL_ENUMS)))
        async with semaphore:
            responses = await graph.batch(requests)

        details: list[tuple[str, dict[str, Any], list[dict[str, Any]] | None]] = []
        for n, business_id in enumerate(chunk):
            b, s = responses.get(f"b{n}"), responses.get(f"s{n}")
            if b is None or not b.ok:
                if b is not None and b.status == 404:
                    continue  # deleted between the list and the get
                err = b.error() if b is not None else GraphError("no response")
                if isinstance(err, (GraphPermissionError, GraphLicenceError)):
                    raise err
                failures.append(f"{business_id}: {err}")
                continue
            staff: list[dict[str, Any]] | None = None
            if s is not None and s.ok and isinstance(s.body, dict):
                staff = await _staff_items(graph, s.body)
            else:
                err = s.error() if s is not None else GraphError("no response")
                failures.append(f"{business_id} staff: {err}")
            details.append((business_id, b.body if isinstance(b.body, dict) else {}, staff))

        appointments = await asyncio.gather(
            *(_appointments(graph, bid, now, semaphore) for bid, _, _ in details),
            return_exceptions=True,
        )

        emails = [(body.get("email") or bid) for bid, body, _ in details]
        emails += [m.get("emailAddress") for _, _, staff in details for m in staff or []]
        async with ctx.session_factory() as session:
            resolved = await resolver.resolve(session, emails)

        business_rows: list[dict[str, Any]] = []
        staff_rows: list[dict[str, Any]] = []
        for (business_id, body, staff), appts in zip(details, appointments):
            try:
                row = transform_business({**body, "id": body.get("id") or business_id})
            except TransformError as exc:
                failures.append(f"{business_id}: {exc}")
                continue
            # Key on the id the list gave, so the row matches what was listed.
            row["id"] = business_id
            row["mailbox_user_id"] = resolved.get(body.get("email") or business_id)
            if staff is not None:
                members = transform_staff(business_id, staff, resolved)
                staff_rows.extend(members)
                row.update(staff_summary(members))
            else:
                row.update({"staff_count": None, "administrator_count": None})
            if isinstance(appts, BaseException):
                if isinstance(appts, (GraphPermissionError, GraphLicenceError)):
                    raise appts
                failures.append(f"{business_id} appointments: {appts}")
                row.update(NO_APPOINTMENTS)
            else:
                row.update(appts)
            business_rows.append(row)

        ctx.add_items(len(staff_rows))
        if business_rows:
            await ctx.upsert(BookingBusiness, business_rows, key=["id"], compare=_compare(business_rows))
            written += len(business_rows)
        if staff_rows:
            await ctx.upsert(BookingStaffMember, staff_rows, key=["business_id", "id"],
                             compare=_compare(staff_rows))
            staff_written += len(staff_rows)
        await ctx.save_checkpoint({"done_through": chunk[-1]})

    complete = list_complete and not failures
    result.complete = complete
    if failures or not list_complete:
        result.status = "partial"
    result.detail.update({
        "businesses_listed": len(listed),
        "businesses_written": written,
        "staff_written": staff_written,
        "list_queries": queries,
        "list_complete": list_complete,
        "failures": len(failures),
        "failure_sample": failures[:10],
        "appointment_window_days": WINDOW_DAYS,
        "principals": resolver.telemetry(),
    })
    if not list_complete:
        result.detail["list_note"] = (
            "Some Bookings list queries still returned the 500-calendar maximum, so some "
            "calendars may be missing. Nothing was removed this run."
        )
    return result


def _compare(rows: list[dict[str, Any]]) -> list[str]:
    """Count a row as changed when a modelled column changes (not ``raw_json``,
    and not the counted-at stamp, which moves every run)."""
    skip = {"raw_json", "appointments_counted_at"}
    return [c for c in rows[0] if c not in skip]
