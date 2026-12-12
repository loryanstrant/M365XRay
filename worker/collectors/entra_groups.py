"""Collector ``entra.groups``: every Entra ID group, its owners and its counts (issue #17).

Endpoints (checked against Microsoft Learn on 2026-12-08 and the lab tenant on
2026-12-12, see ``DECISIONS.md``):

* ``GET /v1.0/groups/delta?$select=…,members,owners`` — "group: delta".
  ``$select`` is supported (``id`` is always returned); the only ``$filter`` is
  ``id eq``; ``$expand`` is ignored. Removals come back as items with
  ``@removed``. Selecting a relationship of type directoryObject collection
  tracks it: changes arrive as ``owners@delta`` / ``members@delta`` lists of
  ``{"@odata.type", "id"}``, a removed owner or member carrying ``@removed``. The
  first round (no stored delta link) is a full enumeration and lists every
  owner and member; later rounds return only what changed. A group may appear
  more than once in a round (its member list split across items); an item with
  only ``id`` and relationship changes carries no properties and doesn't
  overwrite the stored ones. ``assignedLabels`` needs ``$select`` and an Entra ID
  P1 licence.
* ``GET /v1.0/groups/{id}/members?$count=true&$top=1&$select=id`` and
  ``…/members/microsoft.graph.user?$count=true&$filter=userType eq 'Guest'…``
  with ``ConsistencyLevel: eventual`` — "List group members" / advanced queries.
  ``$count=true`` (not the ``/$count`` segment, which answers ``text/plain``)
  keeps every ``$batch`` body JSON; the count is ``@odata.count``.

How it reads 100,000 groups (B2 in the efficiency plan):

1. The delta pass is written page by page and checkpointed after every page
   (the ``nextLink``), so an interrupted run resumes instead of starting over.
   Owner adds and removals are applied to ``group_owners`` as they arrive; there
   is no per-group owners call. Owner names come from stored users and service
   principals.
2. Member and guest counts are re-read (``$batch``, 20 per call) only for groups
   that changed in this delta pass (any property, owner or member change) plus a
   rolling one-seventh of the rest, oldest counts first, so every group is
   recounted at least once every seven runs. ``groups.counts_due`` marks the
   groups still to read; a failed read leaves it set for the next run.

A stored delta link that Graph says has expired (410, ``syncStateNotFound`` …)
falls back to a full round, and the run detail says why. The scheduler runs the
collector at least every five days so that rarely happens (``max_interval_days``).

Permission: ``Group.Read.All`` covers all of it (it is listed for each; the
least-privileged ones differ per endpoint, see ``collectors.md``).

Viva Engage: v1.0 has ``resourceBehaviorOptions`` (``YammerProvisioning`` on
groups created through Viva Engage before April 2019). Newer groups carry it in
``creationOptions``, which only the beta endpoint exposes, so the collector
also asks beta for the IDs of those groups — best effort: if beta refuses the
query the flag falls back to v1.0 data and the run detail says so.

Run on its own::

    python -m worker.run entra.groups
"""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update

from shared.group_models import OWNER_TYPES, Group, GroupOwner
from shared.principals import normalise_object_id, rows_from_group, upsert_principals
from worker.collectors.app_common import name_owner_rows
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.entra_users import expired_reason, is_delta_expired
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import (
    GRAPH_BETA,
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphLicenceError,
    GraphPermissionError,
    is_removed,
    relative_graph_url,
)

COLLECTOR_ID = "entra.groups"
PERMISSION = "Group.Read.All"
DELTA_URL = "/groups/delta"

#: Properties read from ``groups/delta``.
SELECT_FIELDS = (
    "id",
    "displayName",
    "description",
    "mail",
    "mailNickname",
    "mailEnabled",
    "securityEnabled",
    "groupTypes",
    "membershipRule",
    "membershipRuleProcessingState",
    "visibility",
    "resourceProvisioningOptions",
    "resourceBehaviorOptions",
    "classification",
    "isAssignableToRole",
    "onPremisesSyncEnabled",
    "createdDateTime",
    "expirationDateTime",
    "renewedDateTime",
    "proxyAddresses",
    "assignedLabels",
)
#: Relationships tracked through delta (``owners@delta`` / ``members@delta``).
RELATIONSHIPS = ("members", "owners")
SELECT = ",".join(SELECT_FIELDS + RELATIONSHIPS)
#: Without ``assignedLabels``, for tenants without Entra ID P1.
SELECT_NO_LABELS = ",".join(f for f in SELECT_FIELDS + RELATIONSHIPS if f != "assignedLabels")

OWNER_SELECT = "id,displayName,userPrincipalName"
EVENTUAL = {"ConsistencyLevel": "eventual"}
ENGAGE_MARKER = "yammerprovisioning"
#: Groups per detail page (two counts each → two batch items).
DETAIL_PAGE = 100
#: Each run recounts this share of the unchanged groups (1/7), oldest counts first.
ROLLING_SHARE = 7
#: Directory delta links expire after seven days; the scheduler runs Groups at least this often.
DELTA_MAX_INTERVAL_DAYS = 5
_ID_CHUNK = 500
#: Beta query for groups created through Viva Engage (``creationOptions``).
ENGAGE_URL = f"{GRAPH_BETA}/groups"
ENGAGE_PARAMS = {
    "$filter": "creationOptions/any(c:c eq 'YammerProvisioning')",
    "$select": "id",
    "$count": "true",
    "$top": "999",
}

_OWNER_TYPES = {
    "#microsoft.graph.user": "user",
    "#microsoft.graph.servicePrincipal": "service_principal",
    "#microsoft.graph.group": "group",
}


class TransformError(ValueError):
    """A payload doesn't look like what Graph returns."""


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def classify_group(group_types: Any, mail_enabled: Any, security_enabled: Any) -> str:
    """``m365`` | ``security`` | ``mail_security`` | ``distribution``.

    From the group types table in "Overview of groups in Microsoft Graph":
    ``Unified`` in ``groupTypes`` → Microsoft 365; otherwise mail-enabled and
    security-enabled → mail-enabled security; mail-enabled only →
    distribution; anything else → security.
    """
    types = {str(t).lower() for t in group_types or [] if t}
    if "unified" in types:
        return "m365"
    if mail_enabled and security_enabled:
        return "mail_security"
    if mail_enabled:
        return "distribution"
    return "security"


def _strings(value: Any) -> list[str]:
    return [str(v) for v in value if v is not None] if isinstance(value, list) else []


def _labels(value: Any) -> list[dict[str, Any]] | None:
    if not isinstance(value, list):
        return None
    out = []
    for label in value:
        if isinstance(label, dict) and (label.get("labelId") or label.get("displayName")):
            out.append({"label_id": label.get("labelId"), "display_name": label.get("displayName")})
    return out


def transform_group(item: dict[str, Any], *, engage_ids: frozenset[str] = frozenset()) -> dict[str, Any]:
    """One Graph ``group`` → a ``groups`` row (without the counts)."""
    gid = normalise_object_id(item.get("id"))
    if not gid:
        raise TransformError("A group has no valid id.")
    group_types = _strings(item.get("groupTypes"))
    provisioning = _strings(item.get("resourceProvisioningOptions"))
    behaviour = _strings(item.get("resourceBehaviorOptions"))
    creation = _strings(item.get("creationOptions"))  # beta only; harmless if absent
    gtype = classify_group(group_types, item.get("mailEnabled"), item.get("securityEnabled"))
    on_prem = item.get("onPremisesSyncEnabled")
    return {
        "id": gid,
        "display_name": item.get("displayName"),
        "description": item.get("description"),
        "mail": item.get("mail"),
        "mail_nickname": item.get("mailNickname"),
        "mail_enabled": item.get("mailEnabled"),
        "security_enabled": item.get("securityEnabled"),
        "group_types": group_types,
        "group_type": gtype,
        "is_dynamic": any(t.lower() == "dynamicmembership" for t in group_types),
        "membership_rule": item.get("membershipRule"),
        "membership_rule_processing_state": item.get("membershipRuleProcessingState"),
        "visibility": item.get("visibility"),
        "resource_provisioning_options": provisioning,
        "is_team": any(p.lower() == "team" for p in provisioning),
        "is_viva_engage": gid in engage_ids
        or any(o.lower() == ENGAGE_MARKER for o in behaviour + creation),
        "sensitivity_labels": _labels(item.get("assignedLabels")),
        "classification": item.get("classification"),
        "is_assignable_to_role": item.get("isAssignableToRole"),
        "on_premises_sync_enabled": on_prem,
        "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        "expiration_date_time": parse_graph_datetime(item.get("expirationDateTime")),
        "renewed_date_time": parse_graph_datetime(item.get("renewedDateTime")),
        # Graph has no owners for distribution / mail-enabled security groups,
        # nor for groups synchronised from on-premises.
        "owners_supported": gtype in OWNER_TYPES and not on_prem,
        # Annotations (``@odata.type``, ``owners@delta`` …) are not kept.
        "raw_json": {k: v for k, v in item.items() if "@" not in k},
    }


def is_relationship_only(item: dict[str, Any]) -> bool:
    """An item with no properties, only ``id`` and ``…@delta`` changes.

    Graph may split a group's member list across several items in one round;
    only the first carries the properties. Such an item must not overwrite them.
    """
    return not any(k != "id" and "@" not in k for k in item)


def owner_type(item: dict[str, Any]) -> str:
    return _OWNER_TYPES.get(str(item.get("@odata.type") or ""), "other")


def _owner_row(group_id: str, owner_id: str, item: dict[str, Any]) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "principal_id": owner_id,
        "principal_type": owner_type(item),
        "display_name": item.get("displayName"),
        "user_principal_name": item.get("userPrincipalName"),
        "raw_json": {k: v for k, v in item.items() if k in ("id", "@odata.type")},
    }


def transform_owners(group_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Owners of one group → ``group_owners`` rows (by object ID, deduplicated)."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        oid = normalise_object_id(item.get("id"))
        if not oid:
            continue
        out[oid] = _owner_row(group_id, oid, item)
    return list(out.values())


@dataclass
class DeltaPage:
    """What one page of ``groups/delta`` changes (pure, unit-tested)."""

    #: Group rows for items that carry properties (a later item for a group wins).
    rows: list[dict[str, Any]] = field(default_factory=list)
    #: Groups reported deleted (``@removed`` on the group).
    removed: list[str] = field(default_factory=list)
    principals: list[dict[str, Any]] = field(default_factory=list)
    #: Owners added (or confirmed): ``group_owners`` rows.
    owners_added: list[dict[str, Any]] = field(default_factory=list)
    #: Owners removed: ``(group_id, owner_id)``.
    owners_removed: list[tuple[str, str]] = field(default_factory=list)
    #: Every group that changed in any way (properties, owners or members): its
    #: member and guest counts are due for a re-read.
    touched: list[str] = field(default_factory=list)
    #: Groups whose owners changed on this page (their owner count is recounted).
    owner_groups: list[str] = field(default_factory=list)
    members_added: int = 0
    members_removed: int = 0


def transform_delta_page(
    items: list[Any], *, engage_ids: frozenset[str] = frozenset()
) -> DeltaPage:
    """One page of delta items → what to write. Items are applied in order, so a
    later add or remove of the same group, owner or member wins."""
    rows: dict[str, dict[str, Any]] = {}
    removed: dict[str, None] = {}
    touched: dict[str, None] = {}
    added: dict[tuple[str, str], dict[str, Any]] = {}
    dropped: dict[tuple[str, str], None] = {}
    owner_groups: dict[str, None] = {}
    page = DeltaPage()
    for item in items:
        if not isinstance(item, dict):
            continue
        gid = normalise_object_id(item.get("id"))
        if not gid:
            continue
        if is_removed(item):
            rows.pop(gid, None)
            touched.pop(gid, None)
            removed[gid] = None
            # A deleted group's owners all go with it (see the writer).
            for key in [k for k in added if k[0] == gid]:
                added.pop(key)
            continue
        removed.pop(gid, None)
        touched[gid] = None
        if not is_relationship_only(item):
            rows[gid] = transform_group(item, engage_ids=engage_ids)
            page.principals.extend(rows_from_group(item))
        for owner in item.get("owners@delta") or []:
            if not isinstance(owner, dict):
                continue
            oid = normalise_object_id(owner.get("id"))
            if not oid:
                continue
            key = (gid, oid)
            owner_groups[gid] = None
            if is_removed(owner):
                added.pop(key, None)
                dropped[key] = None
            else:
                dropped.pop(key, None)
                added[key] = _owner_row(gid, oid, owner)
        for member in item.get("members@delta") or []:
            if not isinstance(member, dict):
                continue
            if is_removed(member):
                page.members_removed += 1
            else:
                page.members_added += 1
    page.rows = list(rows.values())
    page.removed = list(removed)
    page.touched = list(touched)
    page.owners_added = list(added.values())
    page.owners_removed = list(dropped)
    page.owner_groups = [g for g in owner_groups if g not in removed]
    return page


def transform_delta(
    items: list[dict[str, Any]], *, engage_ids: frozenset[str] = frozenset()
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    """Delta items → (group rows, removed IDs, principal rows).

    A later item for the same group wins (delta may return an object more than
    once in a round). Items without a valid ID are skipped.
    """
    page = transform_delta_page(items, engage_ids=engage_ids)
    return page.rows, page.removed, page.principals


def rolling_quota(rest: int, share: int = ROLLING_SHARE) -> int:
    """How many unchanged groups to recount this run: one ``share``-th, rounded up,
    so every group is recounted at least once every ``share`` runs."""
    return math.ceil(rest / share) if rest > 0 else 0


def odata_count(body: Any) -> int | None:
    """``@odata.count`` from a ``$count=true`` response, or None."""
    if isinstance(body, dict) and isinstance(body.get("@odata.count"), int):
        return body["@odata.count"]
    return None


# ---------------------------------------------------------------------------
# Detail requests (counts)
# ---------------------------------------------------------------------------
def detail_requests(group_id: str, *, owners: bool = False) -> list[BatchRequest]:
    """Member and guest count requests for one group (``owners``: also its owners,
    which the collector no longer needs: they come from delta)."""
    reqs = [
        BatchRequest(
            id=f"{group_id}:members",
            url=f"/groups/{group_id}/members?$count=true&$top=1&$select=id",
            headers=dict(EVENTUAL),
        ),
        BatchRequest(
            id=f"{group_id}:guests",
            url=(
                f"/groups/{group_id}/members/microsoft.graph.user?$count=true&$top=1"
                "&$select=id&$filter=userType eq 'Guest'"
            ),
            headers=dict(EVENTUAL),
        ),
    ]
    if owners:
        reqs.append(BatchRequest(id=f"{group_id}:owners",
                                 url=f"/groups/{group_id}/owners?$select={OWNER_SELECT}"))
    return reqs


class DetailOutcome:
    """What one page of detail requests produced (pure, unit-tested)."""

    def __init__(self) -> None:
        self.counts: dict[str, dict[str, int | None]] = {}
        self.owners: dict[str, list[dict[str, Any]]] = {}
        #: Owners lists that continue on another page: group ID → nextLink.
        self.more_owners: dict[str, str] = {}
        self.gone: set[str] = set()
        self.errors: list[str] = []
        #: Groups whose member count (or owners) couldn't be read: retried next run.
        self.failed: set[str] = set()
        self.guest_errors = 0


def read_detail(
    group_ids: list[str], owner_ids: set[str], responses: dict[str, BatchResponse]
) -> DetailOutcome:
    """Turn the batch responses for a page of groups into counts (and owner rows)."""
    out = DetailOutcome()
    for gid in group_ids:
        members = responses.get(f"{gid}:members")
        if members is not None and members.status == 404:
            out.gone.add(gid)
            continue
        counts: dict[str, int | None] = {"member_count": None, "guest_count": None}
        if members is not None and members.ok:
            counts["member_count"] = odata_count(members.body)
        else:
            out.errors.append(f"{gid}: members {members.status if members else 'no response'}")
            out.failed.add(gid)
        guests = responses.get(f"{gid}:guests")
        if guests is not None and guests.ok:
            counts["guest_count"] = odata_count(guests.body)
        elif guests is None or guests.status != 404:
            out.guest_errors += 1
        if gid in owner_ids:
            owners = responses.get(f"{gid}:owners")
            if owners is not None and owners.ok and isinstance(owners.body, dict):
                out.owners[gid] = transform_owners(gid, owners.body.get("value") or [])
                if owners.body.get("@odata.nextLink"):
                    out.more_owners[gid] = owners.body["@odata.nextLink"]
            elif owners is not None and owners.status == 404:
                out.gone.add(gid)
                continue
            else:
                out.errors.append(f"{gid}: owners {owners.status if owners else 'no response'}")
                out.failed.add(gid)
        out.counts[gid] = counts
    return out


# ---------------------------------------------------------------------------
# Collector: delta pass
# ---------------------------------------------------------------------------
def _compare(rows: list[dict[str, Any]], key: list[str]) -> list[str]:
    return [c for c in rows[0] if c not in key and c != "raw_json"]


def _chunks(ids: list[str]) -> list[list[str]]:
    return [ids[i:i + _ID_CHUNK] for i in range(0, len(ids), _ID_CHUNK)]


async def _engage_ids(ctx: CollectorContext) -> tuple[frozenset[str], str]:
    """IDs of groups created through Viva Engage (beta ``creationOptions``), best effort."""
    ids: set[str] = set()
    try:
        async for item in ctx.graph.paged(ENGAGE_URL, params=ENGAGE_PARAMS, headers=EVENTUAL):
            if gid := normalise_object_id(item.get("id")):
                ids.add(gid)
    except GraphError as exc:
        ctx.logger.info("Viva Engage lookup on beta failed (%s); using v1.0 only", exc)
        return frozenset(), "resourceBehaviorOptions only (beta lookup refused)"
    return frozenset(ids), "creationOptions (beta) + resourceBehaviorOptions"


async def _refresh_owner_counts(ctx: CollectorContext, ids: list[str] | None) -> None:
    """``owner_count`` from ``group_owners`` for ``ids`` (None: every live group)."""
    live_owners = (
        select(func.count()).select_from(GroupOwner)
        .where(GroupOwner.group_id == Group.id, GroupOwner.deleted_at.is_(None))
        .scalar_subquery()
    )
    base = update(Group).where(Group.owners_supported.is_(True), Group.deleted_at.is_(None))
    async with ctx.session_factory() as session:
        if ids is None:
            await session.execute(base.values(owner_count=live_owners)
                                  .execution_options(synchronize_session=False))
        else:
            for chunk in _chunks(ids):
                await session.execute(base.where(Group.id.in_(chunk)).values(owner_count=live_owners)
                                      .execution_options(synchronize_session=False))
        await session.commit()


async def _write_delta_page(
    ctx: CollectorContext, page: DeltaPage, *, full: bool, stats: dict[str, int]
) -> None:
    now = datetime.now(timezone.utc)
    if page.rows:
        await ctx.upsert(Group, page.rows, key=["id"], compare=_compare(page.rows, ["id"]))
    if page.principals:
        async with ctx.session_factory() as session:
            await upsert_principals(session, page.principals, run_id=ctx.run_id)
            await session.commit()
    # Owners: names from stored users and service principals; an owner not stored yet
    # keeps any name it already has.
    named, bare = await name_owner_rows(ctx.session_factory, page.owners_added,
                                        id_key="principal_id", type_key="principal_type")
    key = ["group_id", "principal_id"]
    if named:
        await ctx.upsert(GroupOwner, named, key=key, compare=_compare(named, key), track=False)
    if bare:
        await ctx.upsert(GroupOwner, bare, key=key, compare=["principal_type"], track=False)
    async with ctx.session_factory() as session:
        for gid, oid in page.owners_removed:
            res = await session.execute(
                update(GroupOwner)
                .where(GroupOwner.group_id == gid, GroupOwner.principal_id == oid,
                       GroupOwner.deleted_at.is_(None))
                .values(deleted_at=now, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            ctx.result.rows_deleted += res.rowcount or 0
        # Every group that changed is due for a member and guest recount.
        for chunk in _chunks(page.touched):
            await session.execute(
                update(Group).where(Group.id.in_(chunk)).values(counts_due=True)
                .execution_options(synchronize_session=False)
            )
        await session.commit()
    if page.removed:
        await ctx.mark_deleted(Group, key="id", ids=page.removed)
        # A deleted group has no owners any more.
        await ctx.mark_deleted(GroupOwner, key="group_id", ids=page.removed)
    if not full:
        # Incremental: recount owners where they changed, and for changed groups (a new
        # group with no owners gets 0, not "not collected").
        await _refresh_owner_counts(ctx, list(dict.fromkeys(page.owner_groups + page.touched)))
    stats["changed"] += len(page.rows)
    stats["touched"] += len(page.touched)
    stats["removed"] += len(page.removed)
    stats["owners_added"] += len(page.owners_added)
    stats["owners_removed"] += len(page.owners_removed)
    stats["members_added"] += page.members_added
    stats["members_removed"] += page.members_removed


async def _finish_full_round(ctx: CollectorContext) -> int:
    """After a complete full round every current owner has been listed: retire the
    owners not seen since the round began, then recount every group's owners."""
    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        res = await session.execute(
            update(GroupOwner)
            .where(GroupOwner.deleted_at.is_(None),
                   (GroupOwner.last_seen_run_id.is_(None))
                   | (GroupOwner.last_seen_run_id < ctx.sweep_run_id))
            .values(deleted_at=now, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    retired = res.rowcount or 0
    ctx.result.rows_deleted += retired
    await _refresh_owner_counts(ctx, None)
    return retired


def _zero_stats() -> dict[str, int]:
    return {"pages": 0, "changed": 0, "touched": 0, "removed": 0, "owners_added": 0,
            "owners_removed": 0, "members_added": 0, "members_removed": 0}


async def _delta_pass(
    ctx: CollectorContext, engage: frozenset[str], cp: dict[str, Any]
) -> dict[str, Any]:
    """The delta round, written and checkpointed page by page. Returns what the
    detail stage and the run detail need."""
    labels = bool(cp.get("labels", True))
    resumed = bool(cp.get("next_link"))
    if resumed:
        url, params, full = cp["next_link"], None, bool(cp.get("full", True))
    elif ctx.delta_link:
        url, params, full = ctx.delta_link, None, False
    else:
        url, params, full = DELTA_URL, {"$select": SELECT if labels else SELECT_NO_LABELS}, True
    stats = {**_zero_stats(), **(cp.get("stats") or {})}
    resynced = bool(cp.get("resynced"))
    resync_reason: str | None = cp.get("resync_reason")
    pages_now = 0
    delta_link: str | None = None

    def restart_full() -> None:
        nonlocal url, params, full, resumed, stats
        url, params = DELTA_URL, {"$select": SELECT if labels else SELECT_NO_LABELS}
        full, resumed, stats = True, False, _zero_stats()
        # The full round starts now: only rows seen from this run on survive the sweep.
        ctx.sweep_run_id = ctx.run_id

    while url:
        try:
            data = await ctx.graph.request(url, params=params)
        except GraphLicenceError:
            # assignedLabels needs Entra ID P1: start a full round without it.
            if not labels or pages_now:
                raise
            labels = False
            restart_full()
            continue
        except GraphPermissionError:
            raise
        except GraphError as exc:
            if is_delta_expired(exc) and not resynced and pages_now == 0:
                resync_reason = expired_reason(exc, checkpoint=resumed)
                ctx.logger.info("%s", resync_reason)
                resynced = True
                restart_full()
                continue
            raise
        pages_now += 1
        stats["pages"] += 1
        items = data.get("value") or []
        ctx.add_items(len(items))
        await _write_delta_page(ctx, transform_delta_page(items, engage_ids=engage),
                                full=full, stats=stats)
        next_link = data.get("@odata.nextLink")
        params = None
        if next_link:
            url = next_link
            await ctx.save_checkpoint({
                "stage": "delta", "next_link": next_link, "full": full, "labels": labels,
                "resynced": resynced, "resync_reason": resync_reason, "stats": stats,
            })
        else:
            delta_link = data.get("@odata.deltaLink")
            url = None

    ctx.track(Group)
    owners_retired = await _finish_full_round(ctx) if full else 0
    ctx.set_delta_link(delta_link)
    return {
        "stage": "detail",
        "after_id": "",
        "delta_link": delta_link,
        "full_sync": full,
        "resynced": resynced,
        "resync_reason": resync_reason,
        "labels": labels,
        "changed": stats["changed"],
        "touched": stats["touched"],
        "removed": stats["removed"],
        "delta_pages": stats["pages"],
        "owners_added": stats["owners_added"],
        "owners_removed": stats["owners_removed"] + owners_retired,
        "members_added": stats["members_added"],
        "members_removed": stats["members_removed"],
    }


# ---------------------------------------------------------------------------
# Collector: counts for changed groups plus a rolling one-seventh
# ---------------------------------------------------------------------------
async def _mark_rolling(ctx: CollectorContext) -> int:
    """Mark the oldest-counted one-seventh of the unchanged groups as due."""
    live = Group.deleted_at.is_(None)
    async with ctx.session_factory() as session:
        rest = await session.scalar(
            select(func.count()).select_from(Group).where(live, Group.counts_due.is_(False))
        ) or 0
        quota = rolling_quota(rest)
        if not quota:
            return 0
        ids = (await session.scalars(
            select(Group.id).where(live, Group.counts_due.is_(False))
            .order_by(Group.counts_collected_at.asc().nulls_first(), Group.id)
            .limit(quota)
        )).all()
        for chunk in _chunks(list(ids)):
            await session.execute(
                update(Group).where(Group.id.in_(chunk)).values(counts_due=True)
                .execution_options(synchronize_session=False)
            )
        await session.commit()
    return len(ids)


async def _next_page(ctx: CollectorContext, after_id: str) -> list[str]:
    async with ctx.session_factory() as session:
        return list((await session.scalars(
            select(Group.id)
            .where(Group.deleted_at.is_(None), Group.counts_due.is_(True), Group.id > after_id)
            .order_by(Group.id)
            .limit(DETAIL_PAGE)
        )).all())


async def _write_counts(ctx: CollectorContext, outcome: DetailOutcome) -> None:
    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        for gid, counts in outcome.counts.items():
            if gid in outcome.failed:
                continue  # keep the stored counts; still due, so the next run retries
            await session.execute(
                update(Group).where(Group.id == gid)
                .values(**counts, counts_collected_at=now, counts_due=False)
                .execution_options(synchronize_session=False)
            )
        for chunk in _chunks(sorted(outcome.gone)):
            await session.execute(
                update(Group).where(Group.id.in_(chunk)).values(counts_due=False)
                .execution_options(synchronize_session=False)
            )
        await session.commit()


async def _detail_stage(ctx: CollectorContext, cp: dict[str, Any]) -> dict[str, Any]:
    """Member and guest counts for every group marked due, a page at a time (checkpointed)."""
    after = str(cp.get("after_id") or "")
    stats = {"groups": 0, "errors": 0, "guest_errors": 0, "gone": 0}
    samples: list[str] = []
    while True:
        ids = await _next_page(ctx, after)
        if not ids:
            break
        reqs = [r for gid in ids for r in detail_requests(gid)]
        # Split the page into batches and let the host gate bound concurrency.
        chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
        parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
        responses = {k: v for part in parts for k, v in part.items()}
        outcome = read_detail(ids, set(), responses)
        if outcome.gone:
            await ctx.mark_deleted(GroupOwner, key="group_id", ids=sorted(outcome.gone))
        await _write_counts(ctx, outcome)
        done = len(outcome.counts) - len(outcome.failed)
        ctx.add_items(done)
        stats["groups"] += done
        stats["errors"] += len(outcome.errors)
        stats["guest_errors"] += outcome.guest_errors
        stats["gone"] += len(outcome.gone)
        samples.extend(outcome.errors[: max(0, 10 - len(samples))])
        after = ids[-1]
        await ctx.save_checkpoint({**cp, "after_id": after})
    stats["error_sample"] = samples
    return stats


@collector(
    id=COLLECTOR_ID,
    title="Groups",
    source="graph",
    # No dependencies: owners are stored by object ID and need no other table
    # (the plan listed entra.users; see DECISIONS.md, 2026-12-08).
    permissions=[PERMISSION],
    default_schedule="weekly",
    # Delta links last seven days: run at least every five so a slip never forces
    # a full re-read (the scheduler clamps any schedule but off; A6).
    max_interval_days=DELTA_MAX_INTERVAL_DAYS,
    phase=1,
    description=(
        "Every Entra ID group (Microsoft 365, security, distribution, mail-enabled security) "
        "with type, Team and Viva Engage flags, dynamic rule, visibility, labels, expiry, "
        "owners and owner / member / guest counts."
    ),
)
async def collect_groups(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    engage_source = cp.get("engage_source")
    if cp.get("stage") == "detail":
        # Resuming after a restart: the delta round already ran and wrote groups.
        ctx.set_delta_link(cp.get("delta_link"))
    else:
        engage, engage_source = await _engage_ids(ctx)
        cp = await _delta_pass(ctx, engage, cp if cp.get("stage") == "delta" else {})
        cp["engage_source"] = engage_source
        await ctx.save_checkpoint(cp)
    if cp.get("rolling") is None:
        cp["rolling"] = await _mark_rolling(ctx)
        await ctx.save_checkpoint(cp)

    try:
        stats = await _detail_stage(ctx, cp)
    except GraphPermissionError:
        raise
    except GraphError as exc:
        # The groups and owners are written; only some counts are missing (still due).
        result.status = "partial"
        result.complete = False
        result.error = f"Member and guest counts were not all read: {exc}"
        stats = {"error_sample": [str(exc)]}

    # Only a full enumeration may soft-delete groups that weren't seen.
    result.complete = result.complete and bool(cp.get("full_sync"))
    if stats.get("errors"):
        result.status = "partial"
        result.complete = False
        result.error = result.error or (
            f"Member counts could not be read for {stats['errors']} group(s); "
            "they are read again next run."
        )
    if result.complete and result.status == "succeeded":
        # The runner is about to sweep groups not seen in this full round; their
        # owners go with them.
        async with ctx.session_factory() as session:
            unseen = select(Group.id).where(
                Group.deleted_at.is_(None),
                (Group.last_seen_run_id.is_(None)) | (Group.last_seen_run_id < ctx.sweep_run_id),
            )
            gone = (await session.execute(unseen)).scalars().all()
        if gone:
            await ctx.mark_deleted(GroupOwner, key="group_id", ids=list(gone))
    result.detail.update(
        {
            "sync": "full" if cp.get("full_sync") else "incremental",
            "delta_resynced": bool(cp.get("resynced")),
            "delta_resync_reason": cp.get("resync_reason"),
            "delta_pages": cp.get("delta_pages", 0),
            "groups_changed": cp.get("changed", 0),
            "groups_touched": cp.get("touched", 0),
            "groups_removed": cp.get("removed", 0),
            "owners_added": cp.get("owners_added", 0),
            "owners_removed": cp.get("owners_removed", 0),
            "members_added": cp.get("members_added", 0),
            "members_removed": cp.get("members_removed", 0),
            "counts_rolling": cp.get("rolling", 0),
            "groups_detailed": stats.get("groups", 0),
            "detail_errors": stats.get("errors", 0),
            "guest_count_errors": stats.get("guest_errors", 0),
            "groups_gone": stats.get("gone", 0),
            "error_sample": stats.get("error_sample", []),
            "sensitivity_labels": "collected" if cp.get("labels", True)
            else "not available (needs Entra ID P1)",
            "viva_engage_source": engage_source,
        }
    )
    return result
