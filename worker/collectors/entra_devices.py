"""Collector ``entra.devices``: Entra ID devices and their registered owners and users.

Endpoints (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):

* ``GET /v1.0/devices`` — "List devices". Supports ``$select``, ``$expand``,
  ``$filter``, ``$top``. Least privileged application permission
  ``Device.Read.All`` (then ``Device.ReadWrite.All``, ``Directory.Read.All``).
* ``GET /v1.0/devices/{id}/registeredOwners`` and ``…/registeredUsers`` —
  same permission. With ``Device.Read.All`` alone a user comes back with its
  ``id`` and ``@odata.type`` only ("limited information returned for
  inaccessible member objects"); names need ``User.Read.All`` (which
  ``entra.users`` holds anyway) — the collector works either way.
* No licence requirement.

How it reads a tenant of any size:

1. One paged enumeration of ``/devices`` with ``$select``, ``$top=999`` and
   both relationships expanded to ``id,displayName,userPrincipalName``. Rows
   are written page by page, so memory stays flat.
2. If Graph refuses expanding two relationships in one request (400), it falls
   back to two enumerations: devices with ``registeredOwners`` expanded, then
   ``$select=id`` with ``registeredUsers`` expanded.
3. ``$expand`` on directory objects returns at most 20 related objects and no
   next link. A device whose expanded list is exactly 20 long is re-read with
   ``$batch`` (``GET /devices/{id}/registeredUsers``, 20 per batch), paged.

``devices/delta`` exists but cannot expand relationships, so every run is a
full enumeration and both tables are swept after a complete run.

Run on its own::

    python -m worker.run entra.devices
"""
from __future__ import annotations

from typing import Any


from shared.device_models import REGISTERED_OWNER, REGISTERED_USER, Device, DeviceOwner
from shared.history_models import Principal
from shared.principals import rows_from_user
from shared.upsert import bulk_upsert
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import BatchRequest, GraphError

COLLECTOR_ID = "entra.devices"
PERMISSION = "Device.Read.All"

SELECT_FIELDS = (
    "id",
    "deviceId",
    "displayName",
    "operatingSystem",
    "operatingSystemVersion",
    "trustType",
    "isManaged",
    "isCompliant",
    "mdmAppId",
    "accountEnabled",
    "approximateLastSignInDateTime",
    "registrationDateTime",
    "manufacturer",
    "model",
    "profileType",
    "deviceOwnership",
    "enrollmentType",
    "managementType",
)
SELECT = ",".join(SELECT_FIELDS)
#: What is read of each owner or user (names need a User.* permission).
RELATED_SELECT = "id,displayName,userPrincipalName"
OWNERS_EXPAND = f"registeredOwners($select={RELATED_SELECT})"
USERS_EXPAND = f"registeredUsers($select={RELATED_SELECT})"
#: ``$expand`` on directory objects returns at most this many related objects.
EXPAND_LIMIT = 20
#: Rows buffered before a write.
WRITE_CHUNK = 2000
#: Devices per page. Learn gives no maximum for devices; 999 was honoured live with
#: ``$expand`` (12 Dec 2026), so a 100,000-device tenant takes ~100 pages, not ~1,000.
PAGE_SIZE = 999

_RELATIONSHIPS = {"registeredOwners": REGISTERED_OWNER, "registeredUsers": REGISTERED_USER}


class TransformError(ValueError):
    """The payload doesn't look like a ``device`` collection."""


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def _guid(value: Any) -> str | None:
    text = str(value or "").strip().strip("{}").lower()
    return text or None


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def principal_type(odata_type: Any) -> str:
    """``#microsoft.graph.user`` → ``user``; service principals and anything else named."""
    t = str(odata_type or "").rsplit(".", 1)[-1].lower()
    if t in ("", "user"):
        return "user"
    if t == "serviceprincipal":
        return "service_principal"
    return t


def transform_device(item: dict[str, Any]) -> dict[str, Any] | None:
    """One Graph ``device`` → a ``devices`` row (None without an ``id``)."""
    oid = _guid(item.get("id"))
    if not oid:
        return None
    return {
        "id": oid,
        "device_id": _guid(item.get("deviceId")),
        "display_name": _text(item.get("displayName")),
        "operating_system": _text(item.get("operatingSystem")),
        "operating_system_version": _text(item.get("operatingSystemVersion")),
        "trust_type": _text(item.get("trustType")),
        "is_managed": _bool(item.get("isManaged")),
        "is_compliant": _bool(item.get("isCompliant")),
        "mdm_app_id": _guid(item.get("mdmAppId")),
        "account_enabled": _bool(item.get("accountEnabled")),
        "approximate_last_sign_in_date_time": parse_graph_datetime(
            item.get("approximateLastSignInDateTime")
        ),
        "registration_date_time": parse_graph_datetime(item.get("registrationDateTime")),
        "manufacturer": _text(item.get("manufacturer")),
        "model": _text(item.get("model")),
        "profile_type": _text(item.get("profileType")),
        "device_ownership": _text(item.get("deviceOwnership")),
        "enrollment_type": _text(item.get("enrollmentType")),
        "management_type": _text(item.get("managementType")),
        "raw_json": {k: v for k, v in item.items() if k in SELECT_FIELDS},
    }


def transform_related(
    device_id: str, relationship: str, items: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Owner or user objects of one device → ``device_owners`` rows."""
    rows: dict[str, dict[str, Any]] = {}
    for obj in items or []:
        if not isinstance(obj, dict):
            continue
        uid = _guid(obj.get("id"))
        if not uid:
            continue
        rows[uid] = {
            "device_id": device_id,
            "user_id": uid,
            "relationship": relationship,
            "principal_type": principal_type(obj.get("@odata.type")),
            "display_name": _text(obj.get("displayName")),
            "user_principal_name": _text(obj.get("userPrincipalName")),
        }
    return list(rows.values())


def transform_page(items: list[dict[str, Any]]) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]
]:
    """A page of devices (with any expanded relationships) →
    (device rows, owner/user rows, relationships to re-read by device id).

    Device rows are empty for a page that only carried ``id`` and a relationship
    (the fallback's second pass): such a page is recognised by having no
    ``displayName`` key at all. A relationship whose expanded list has
    :data:`EXPAND_LIMIT` entries may be truncated, so its device is listed in the
    third value under the Graph relationship name.
    """
    if not isinstance(items, list):
        raise TransformError("Expected a collection of device objects.")
    devices: list[dict[str, Any]] = []
    related: list[dict[str, Any]] = []
    overflow: dict[str, list[str]] = {name: [] for name in _RELATIONSHIPS}
    for item in items:
        if not isinstance(item, dict):
            continue
        oid = _guid(item.get("id"))
        if not oid:
            continue
        if "displayName" in item or "operatingSystem" in item:
            row = transform_device(item)
            if row:
                devices.append(row)
        for name, rel in _RELATIONSHIPS.items():
            if name not in item:
                continue
            objs = item.get(name) or []
            related.extend(transform_related(oid, rel, objs))
            if isinstance(objs, list) and len(objs) >= EXPAND_LIMIT:
                overflow[name].append(oid)
    return devices, related, {k: v for k, v in overflow.items() if v}


def principal_rows(related: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``principals`` rows for the users seen as owners or users (object ID and UPN)."""
    out: list[dict[str, Any]] = []
    for r in related:
        if r["principal_type"] != "user":
            continue
        out.extend(
            rows_from_user(
                {"id": r["user_id"], "userPrincipalName": r["user_principal_name"]},
                source=COLLECTOR_ID,
            )
        )
    return out


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
_DEVICE_COMPARE = [c for c in Device.__table__.c.keys() if c not in (
    "id", "raw_json", "first_seen_run_id", "last_seen_run_id", "deleted_at", "updated_at"
)]
_OWNER_COMPARE = ["principal_type", "display_name", "user_principal_name"]


class _Writer:
    """Buffers rows and writes them in chunks through the context."""

    def __init__(self, ctx: CollectorContext) -> None:
        self.ctx = ctx
        self.devices: list[dict[str, Any]] = []
        self.related: list[dict[str, Any]] = []
        self.device_count = 0
        self.related_count = 0
        self.named = 0

    async def add(self, devices: list[dict[str, Any]], related: list[dict[str, Any]]) -> None:
        self.devices.extend(devices)
        self.related.extend(related)
        self.device_count += len(devices)
        self.related_count += len(related)
        self.named += sum(1 for r in related if r["display_name"])
        self.ctx.add_items(len(devices) + len(related))
        if len(self.devices) >= WRITE_CHUNK or len(self.related) >= WRITE_CHUNK:
            await self.flush()

    async def flush(self) -> None:
        if self.devices:
            await self.ctx.upsert(Device, self.devices, key=["id"], compare=_DEVICE_COMPARE)
            self.devices = []
        if self.related:
            rows = self.related
            await self.ctx.upsert(
                DeviceOwner, rows, key=["device_id", "user_id", "relationship"],
                compare=_OWNER_COMPARE,
            )
            # Fill in identities entra.users hasn't written yet; never overwrite its rows.
            async with self.ctx.session_factory() as session:
                await bulk_upsert(
                    session, Principal,
                    [{**p, "last_seen_run_id": self.ctx.run_id} for p in principal_rows(rows)],
                    index_elements=["identifier", "kind"],
                )
                await session.commit()
            self.related = []


async def _enumerate(
    ctx: CollectorContext, writer: _Writer, params: dict[str, str]
) -> dict[str, list[str]]:
    overflow: dict[str, list[str]] = {}
    page: list[dict[str, Any]] = []

    async def drain() -> None:
        devices, related, over = transform_page(page)
        for k, v in over.items():
            overflow.setdefault(k, []).extend(v)
        await writer.add(devices, related)
        page.clear()

    async for item in ctx.graph.paged("/devices", params=params):
        page.append(item)
        if len(page) >= 500:
            await drain()
    await drain()
    return overflow


async def _reread_overflow(
    ctx: CollectorContext, writer: _Writer, overflow: dict[str, list[str]]
) -> list[str]:
    """Read truncated relationships in full; returns the device ids that failed."""
    failed: list[str] = []
    requests: list[BatchRequest] = []
    for name, ids in overflow.items():
        for oid in ids:
            requests.append(BatchRequest(
                id=f"{name}:{oid}", method="GET",
                url=f"/devices/{oid}/{name}?$select={RELATED_SELECT}",
            ))
    if not requests:
        return failed
    responses = await ctx.graph.batch(requests)
    for req in requests:
        name, oid = req.id.split(":", 1)
        resp = responses.get(req.id)
        if resp is None or not resp.ok:
            failed.append(oid)
            continue
        body = resp.body if isinstance(resp.body, dict) else {}
        objs = list(body.get("value") or [])
        next_link = body.get("@odata.nextLink")
        if next_link:
            objs.extend([o async for o in ctx.graph.paged(next_link)])
        await writer.add([], transform_related(oid, _RELATIONSHIPS[name], objs))
    return failed


@collector(
    id=COLLECTOR_ID,
    title="Devices",
    source="graph",
    permissions=[PERMISSION],
    default_schedule="daily",
    phase=1,
    description=(
        "Entra ID devices: operating system and version, join type, managed and compliant, "
        "MDM, last sign-in, and registered owners and users."
    ),
)
async def collect_devices(ctx: CollectorContext) -> CollectorResult:
    writer = _Writer(ctx)
    ctx.track(Device)
    ctx.track(DeviceOwner)
    mode = "single_pass"
    try:
        overflow = await _enumerate(
            ctx, writer,
            {"$select": SELECT, "$expand": f"{OWNERS_EXPAND},{USERS_EXPAND}",
             "$top": str(PAGE_SIZE)},
        )
    except GraphError as exc:
        if exc.status != 400 or writer.device_count:
            raise
        # Two relationships in one $expand refused: one enumeration per relationship.
        ctx.logger.info("Graph refused a double $expand (%s); using two passes", exc)
        mode = "two_pass"
        overflow = await _enumerate(ctx, writer, {"$select": SELECT, "$expand": OWNERS_EXPAND,
                                                  "$top": str(PAGE_SIZE)})
        more = await _enumerate(ctx, writer, {"$select": "id", "$expand": USERS_EXPAND,
                                              "$top": str(PAGE_SIZE)})
        for k, v in more.items():
            overflow.setdefault(k, []).extend(v)
    await writer.flush()

    reread = sum(len(v) for v in overflow.values())
    failed = await _reread_overflow(ctx, writer, overflow)
    await writer.flush()

    result = ctx.result
    if failed:
        # Some owner lists are incomplete: keep every row, sweep nothing.
        result.status = "partial"
        result.complete = False
        result.error = (
            f"Couldn't read the full owner or user list of {len(failed)} device(s); "
            "the rest were collected. The next run tries again."
        )
    result.detail.update({
        "devices": writer.device_count,
        "owner_and_user_links": writer.related_count,
        "names_returned": writer.named > 0 or writer.related_count == 0,
        "mode": mode,
        "relationships_reread": reread,
        "relationships_failed": len(failed),
    })
    return result
