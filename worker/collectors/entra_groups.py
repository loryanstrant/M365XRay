"""Collector ``entra.groups``: every Entra ID group, its owners and its counts (issue #17).

Endpoints (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):

* ``GET /v1.0/groups/delta?$select=…`` — "group: delta". ``$select`` is
  supported (``id`` is always returned); the only ``$filter`` is ``id eq``;
  removals come back as items with ``@removed``. The first round (no stored
  delta link) is a full enumeration; later rounds return only what changed.
  ``assignedLabels`` needs ``$select`` and an Entra ID P1 licence.
* ``GET /v1.0/groups/{id}/owners?$select=id,displayName,userPrincipalName`` —
  "List group owners". Owners are not available in Graph for distribution
  groups, groups created in Exchange or groups synchronised from on-premises,
  so this collector asks only for Microsoft 365 and (cloud) security groups.
* ``GET /v1.0/groups/{id}/members?$count=true&$top=1&$select=id`` and
  ``…/members/microsoft.graph.user?$count=true&$filter=userType eq 'Guest'…``
  with ``ConsistencyLevel: eventual`` — "List group members" / advanced queries.
  ``$count=true`` (not the ``/$count`` segment, which answers ``text/plain``)
  keeps every ``$batch`` body JSON; the count is ``@odata.count``.

Owner and count requests go through ``$batch`` (20 per call), a page of groups
at a time, with a checkpoint after every page so a restarted run resumes.

Permission: ``Group.Read.All`` covers all three (it is listed for each; the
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
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from shared.group_models import OWNER_TYPES, Group, GroupOwner
from shared.principals import normalise_object_id, rows_from_group, upsert_principals
from worker.collectors.base import CollectorContext, CollectorResult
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
SELECT = ",".join(SELECT_FIELDS)
#: Without ``assignedLabels``, for tenants without Entra ID P1.
SELECT_NO_LABELS = ",".join(f for f in SELECT_FIELDS if f != "assignedLabels")

OWNER_SELECT = "id,displayName,userPrincipalName"
EVENTUAL = {"ConsistencyLevel": "eventual"}
ENGAGE_MARKER = "yammerprovisioning"
#: Groups per detail page (owners + two counts each → three batch items).
DETAIL_PAGE = 100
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
        "raw_json": {k: v for k, v in item.items() if not k.startswith("@")},
    }


def transform_delta(
    items: list[dict[str, Any]], *, engage_ids: frozenset[str] = frozenset()
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    """Delta items → (group rows, removed IDs, principal rows).

    A later item for the same group wins (delta may return an object more than
    once in a round). Items without a valid ID are skipped.
    """
    rows: dict[str, dict[str, Any]] = {}
    removed: dict[str, None] = {}
    principals: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        gid = normalise_object_id(item.get("id"))
        if not gid:
            continue
        if is_removed(item):
            rows.pop(gid, None)
            removed[gid] = None
            continue
        removed.pop(gid, None)
        rows[gid] = transform_group(item, engage_ids=engage_ids)
        principals.extend(rows_from_group(item))
    return list(rows.values()), list(removed), principals


def owner_type(item: dict[str, Any]) -> str:
    return _OWNER_TYPES.get(str(item.get("@odata.type") or ""), "other")


def transform_owners(group_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Owners of one group → ``group_owners`` rows (by object ID, deduplicated)."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        oid = normalise_object_id(item.get("id"))
        if not oid:
            continue
        out[oid] = {
            "group_id": group_id,
            "principal_id": oid,
            "principal_type": owner_type(item),
            "display_name": item.get("displayName"),
            "user_principal_name": item.get("userPrincipalName"),
            "raw_json": {k: v for k, v in item.items() if k in ("id", "@odata.type")},
        }
    return list(out.values())


def odata_count(body: Any) -> int | None:
    """``@odata.count`` from a ``$count=true`` response, or None."""
    if isinstance(body, dict) and isinstance(body.get("@odata.count"), int):
        return body["@odata.count"]
    return None


# ---------------------------------------------------------------------------
# Detail requests (owners and counts)
# ---------------------------------------------------------------------------
def detail_requests(group_id: str, *, owners: bool) -> list[BatchRequest]:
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
        self.guest_errors = 0


def read_detail(
    group_ids: list[str], owner_ids: set[str], responses: dict[str, BatchResponse]
) -> DetailOutcome:
    """Turn the batch responses for a page of groups into counts and owner rows."""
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
        out.counts[gid] = counts
    return out


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
def _compare(rows: list[dict[str, Any]], key: list[str]) -> list[str]:
    return [c for c in rows[0] if c not in key and c != "raw_json"]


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


async def _delta_round(ctx: CollectorContext, engage: frozenset[str]) -> dict[str, Any]:
    """Run the delta round and write groups. Returns what the detail stage needs."""
    labels = True
    while True:
        sync = ctx.graph.delta(
            "/groups/delta",
            params={"$select": SELECT if labels else SELECT_NO_LABELS},
            delta_link=ctx.delta_link if labels else None,
        )
        items: list[dict[str, Any]] = []
        try:
            async for item in sync:
                items.append(item)
        except GraphLicenceError:
            # assignedLabels needs Entra ID P1: try once more without it.
            if not labels:
                raise
            labels = False
            continue
        break

    ctx.add_items(len(items))
    rows, removed, principals = transform_delta(items, engage_ids=engage)
    if rows:
        await ctx.upsert(Group, rows, key=["id"], compare=_compare(rows, ["id"]))
    else:
        ctx.track(Group)
    if removed:
        await ctx.mark_deleted(Group, key="id", ids=removed)
        # A deleted group has no owners any more.
        await ctx.mark_deleted(GroupOwner, key="group_id", ids=removed)
    if principals:
        async with ctx.session_factory() as session:
            await upsert_principals(session, principals, run_id=ctx.run_id)
            await session.commit()
    ctx.set_delta_link(sync.delta_link)
    return {
        "stage": "detail",
        "after_id": "",
        "delta_link": sync.delta_link,
        "full_sync": sync.full_sync,
        "resynced": sync.resynced,
        "labels": labels,
        "changed": len(rows),
        "removed": len(removed),
    }


async def _next_page(ctx: CollectorContext, after_id: str) -> list[tuple[str, bool]]:
    async with ctx.session_factory() as session:
        rows = (
            await session.execute(
                select(Group.id, Group.owners_supported)
                .where(Group.deleted_at.is_(None), Group.id > after_id)
                .order_by(Group.id)
                .limit(DETAIL_PAGE)
            )
        ).all()
    return [(r[0], bool(r[1])) for r in rows]


async def _rest_of_owners(ctx: CollectorContext, gid: str, link: str) -> list[dict[str, Any]]:
    items = [o async for o in ctx.graph.paged(link)]
    return transform_owners(gid, items)


async def _write_detail(ctx: CollectorContext, outcome: DetailOutcome) -> None:
    now = datetime.now(timezone.utc)
    owner_rows = [r for rows in outcome.owners.values() for r in rows]
    if owner_rows:
        await ctx.upsert(GroupOwner, owner_rows, key=["group_id", "principal_id"],
                         compare=_compare(owner_rows, ["group_id", "principal_id"]), track=False)
    async with ctx.session_factory() as session:
        for gid, counts in outcome.counts.items():
            values: dict[str, Any] = {**counts, "counts_collected_at": now}
            if gid in outcome.owners:
                values["owner_count"] = len(outcome.owners[gid])
            await session.execute(
                update(Group).where(Group.id == gid).values(**values)
                .execution_options(synchronize_session=False)
            )
        # Owners no longer listed for groups whose owners were read this page.
        read = list(outcome.owners)
        if read:
            stale = (
                await session.execute(
                    select(GroupOwner.group_id, GroupOwner.principal_id).where(
                        GroupOwner.group_id.in_(read),
                        GroupOwner.deleted_at.is_(None),
                        (GroupOwner.last_seen_run_id.is_(None))
                        | (GroupOwner.last_seen_run_id != ctx.run_id),
                    )
                )
            ).all()
            if stale:
                for gid, pid in stale:
                    await session.execute(
                        update(GroupOwner)
                        .where(GroupOwner.group_id == gid, GroupOwner.principal_id == pid)
                        .values(deleted_at=now, updated_at=now)
                        .execution_options(synchronize_session=False)
                    )
                ctx.result.rows_deleted += len(stale)
        await session.commit()


async def _detail_stage(ctx: CollectorContext, cp: dict[str, Any]) -> dict[str, Any]:
    """Owners and counts for every current group, a page at a time (checkpointed)."""
    after = str(cp.get("after_id") or "")
    stats = {"groups": 0, "owners": 0, "errors": 0, "guest_errors": 0, "gone": 0}
    samples: list[str] = []
    while True:
        page = await _next_page(ctx, after)
        if not page:
            break
        ids = [gid for gid, _ in page]
        owner_ids = {gid for gid, ok in page if ok}
        reqs = [r for gid, ok in page for r in detail_requests(gid, owners=ok)]
        # Split the page into batches and let the host gate bound concurrency.
        chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
        parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
        responses = {k: v for part in parts for k, v in part.items()}
        outcome = read_detail(ids, owner_ids, responses)
        for gid, link in outcome.more_owners.items():
            outcome.owners[gid] += await _rest_of_owners(ctx, gid, relative_graph_url(link))
        if outcome.gone:
            await ctx.mark_deleted(GroupOwner, key="group_id", ids=sorted(outcome.gone))
        await _write_detail(ctx, outcome)
        ctx.add_items(len(outcome.counts) + sum(len(o) for o in outcome.owners.values()))
        stats["groups"] += len(outcome.counts)
        stats["owners"] += sum(len(o) for o in outcome.owners.values())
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
    phase=1,
    description=(
        "Every Entra ID group (Microsoft 365, security, distribution, mail-enabled security) "
        "with type, Team and Viva Engage flags, dynamic rule, visibility, labels, expiry, "
        "owners and owner / member / guest counts."
    ),
)
async def collect_groups(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else None
    engage_source = None
    if cp and cp.get("stage") == "detail":
        # Resuming after a restart: the delta round already ran and wrote groups.
        ctx.set_delta_link(cp.get("delta_link"))
    else:
        engage, engage_source = await _engage_ids(ctx)
        cp = await _delta_round(ctx, engage)
        cp["engage_source"] = engage_source
        await ctx.save_checkpoint(cp)

    try:
        stats = await _detail_stage(ctx, cp)
    except GraphPermissionError:
        raise
    except GraphError as exc:
        # The groups themselves are written; only owners / counts are incomplete.
        result.status = "partial"
        result.complete = False
        result.error = f"Owners and counts were not all read: {exc}"
        stats = {"error_sample": [str(exc)]}

    # Only a full enumeration may soft-delete groups that weren't seen.
    result.complete = result.complete and bool(cp.get("full_sync"))
    if stats.get("errors"):
        result.status = "partial"
        result.complete = False
        result.error = result.error or (
            f"Owners or counts could not be read for {stats['errors']} group(s)."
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
            "groups_changed": cp.get("changed", 0),
            "groups_removed": cp.get("removed", 0),
            "groups_detailed": stats.get("groups", 0),
            "owners": stats.get("owners", 0),
            "detail_errors": stats.get("errors", 0),
            "guest_count_errors": stats.get("guest_errors", 0),
            "groups_gone": stats.get("gone", 0),
            "error_sample": stats.get("error_sample", []),
            "sensitivity_labels": "collected" if cp.get("labels", True)
            else "not available (needs Entra ID P1)",
            "viva_engage_source": cp.get("engage_source") or engage_source,
        }
    )
    return result
