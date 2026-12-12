"""Collector ``entra.role_assignments``: Entra ID admin roles and who holds them (issue #24).

Endpoints (checked against Microsoft Learn on 2026-12-09, see ``DECISIONS.md``):

* ``GET /v1.0/roleManagement/directory/roleDefinitions`` — least privileged
  application permission ``RoleManagement.Read.Directory`` (``Directory.Read.All``
  is also accepted). v1.0 does **not** return ``isPrivileged``; the beta endpoint
  does (``$select=…,isPrivileged``), so definitions are read from beta first and
  from v1.0 (``is_privileged`` left NULL) if beta refuses.
* ``GET /v1.0/roleManagement/directory/roleAssignmentSchedules`` (active) and
  ``…/roleEligibilitySchedules`` (eligible) with ``$expand=principal`` — the PIM
  schedules. Least privileged ``RoleAssignmentSchedule.Read.Directory`` /
  ``RoleEligibilitySchedule.Read.Directory`` (``RoleManagement.Read.Directory``
  covers both). Eligible assignments need Entra ID P2 or Governance.
* Fallback when the schedules aren't permitted or licensed:
  ``GET /v1.0/roleManagement/directory/roleAssignments?$expand=principal`` — active,
  permanent assignments only (``RoleManagement.Read.Directory`` or
  ``Directory.Read.All``). Eligible assignments are then skipped, with a reason.

Principals are users, groups or service principals; ``$expand=principal`` names
the type. Active and eligible assignments are tracked separately, so an
eligible read that is skipped never sweeps the eligible rows already stored.

Run on its own::

    python -m worker.run entra.role_assignments
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from shared.group_models import Group
from shared.permissions import is_granted
from shared.principals import normalise_object_id
from shared.role_models import RoleAssignment, RoleDefinition
from shared.user_models import User
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import GraphError, GraphLicenceError, GraphPermissionError

COLLECTOR_ID = "entra.role_assignments"
PERMISSION = "RoleManagement.Read.Directory"
ACTIVE_PERMISSION = "RoleAssignmentSchedule.Read.Directory"
ELIGIBLE_PERMISSION = "RoleEligibilitySchedule.Read.Directory"
BASE = "https://graph.microsoft.com"
DEFINITIONS_SELECT = "id,displayName,description,templateId,isBuiltIn,isEnabled,isPrivileged"
DEFINITIONS_V1_SELECT = "id,displayName,description,templateId,isBuiltIn,isEnabled"
EXPAND = {"$expand": "principal"}
#: Principal IDs per ``IN (...)`` lookup in Users / Groups.
_LOOKUP_CHUNK = 500
_PRINCIPAL_TYPES = {
    "#microsoft.graph.user": "user",
    "#microsoft.graph.group": "group",
    "#microsoft.graph.servicePrincipal": "servicePrincipal",
}
_DURATION = re.compile(
    r"^P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?$"
)


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def _guid(value: Any) -> str | None:
    return normalise_object_id(value) if isinstance(value, str) else None


def transform_role_definition(item: Mapping[str, Any]) -> dict[str, Any] | None:
    rid = _guid(item.get("id"))
    if not rid:
        return None
    priv = item.get("isPrivileged")
    return {
        "id": rid,
        "display_name": item.get("displayName"),
        "description": item.get("description"),
        "template_id": _guid(item.get("templateId")),
        "is_built_in": item.get("isBuiltIn"),
        "is_enabled": item.get("isEnabled"),
        "is_privileged": priv if isinstance(priv, bool) else None,
        "raw_json": {"id": rid, "templateId": item.get("templateId")},
    }


def principal_type(principal: Any) -> str | None:
    """``user`` / ``group`` / ``servicePrincipal`` from an expanded principal, else None."""
    if isinstance(principal, Mapping):
        return _PRINCIPAL_TYPES.get(str(principal.get("@odata.type") or ""))
    return None


def parse_duration(value: Any) -> timedelta | None:
    """An ISO 8601 day/time duration (``P30D``, ``PT8H``). Years and months aren't used by PIM."""
    if not isinstance(value, str):
        return None
    m = _DURATION.match(value.strip().upper())
    if not m or not any(m.groupdict().values()):
        return None
    return timedelta(
        days=int(m["d"] or 0), hours=int(m["h"] or 0), minutes=int(m["m"] or 0),
        seconds=float(m["s"] or 0),
    )


def schedule_window(info: Any) -> tuple[datetime | None, datetime | None, bool]:
    """``(start, end, permanent)`` from a ``scheduleInfo``."""
    info = info if isinstance(info, Mapping) else {}
    start = parse_graph_datetime(info.get("startDateTime"))
    exp = info.get("expiration") if isinstance(info.get("expiration"), Mapping) else {}
    kind = str(exp.get("type") or "noExpiration")
    if kind == "noExpiration":
        return start, None, True
    end = parse_graph_datetime(exp.get("endDateTime"))
    if end is None and kind == "afterDuration" and start:
        delta = parse_duration(exp.get("duration"))
        end = start + delta if delta else None
    return start, end, False


def transform_assignment(
    item: Mapping[str, Any],
    *,
    kind: str,
    source: str,
    known_users: Collection[str] = (),
    known_groups: Collection[str] = (),
) -> dict[str, Any] | None:
    """One schedule (or plain role assignment) → a ``role_assignments`` row.

    A principal whose type Graph didn't say is looked up in ``known_users`` and
    ``known_groups`` (object IDs Users and Groups hold); otherwise ``unknown``.
    Pass sets: they are only tested for membership, never copied.
    """
    gid = item.get("id")
    pid = _guid(item.get("principalId"))
    rid = _guid(item.get("roleDefinitionId"))
    if not (isinstance(gid, str) and gid and pid and rid):
        return None
    principal = item.get("principal")
    ptype = principal_type(principal)
    if ptype is None:
        ptype = ("user" if pid in known_users else
                 "group" if pid in known_groups else "unknown")
    if source == "pim":
        start, end, permanent = schedule_window(item.get("scheduleInfo"))
    else:
        start, end, permanent = None, None, True
    atype = item.get("assignmentType") if kind == "active" else None
    name = principal.get("displayName") if isinstance(principal, Mapping) else None
    return {
        "id": f"{kind}:{gid}",
        "kind": kind,
        "source": source,
        "role_definition_id": rid,
        "principal_id": pid,
        "principal_type": ptype,
        "principal_display_name": name,
        "directory_scope_id": item.get("directoryScopeId"),
        "app_scope_id": item.get("appScopeId"),
        "assignment_type": atype,
        "member_type": item.get("memberType"),
        "status": item.get("status"),
        "start_at": start,
        "end_at": end,
        "permanent": permanent,
        "raw_json": {"id": gid, "principalId": pid, "roleDefinitionId": rid},
    }


def transform_assignments(
    items: Iterable[Any], *, kind: str, source: str,
    known_users: Iterable[str] = (), known_groups: Iterable[str] = (),
) -> list[dict[str, Any]]:
    # One set per call (not per assignment): the per-item lookup is then O(1).
    users = known_users if isinstance(known_users, (set, frozenset)) else set(known_users)
    groups = known_groups if isinstance(known_groups, (set, frozenset)) else set(known_groups)
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if isinstance(item, Mapping) and (
            row := transform_assignment(item, kind=kind, source=source,
                                        known_users=users, known_groups=groups)
        ):
            out[row["id"]] = row
    return list(out.values())


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
async def _read_definitions(ctx: CollectorContext) -> tuple[list[dict[str, Any]], bool]:
    """Role definitions, and whether ``isPrivileged`` came back (beta only)."""
    try:
        items = [i async for i in ctx.graph.paged(
            f"{BASE}/beta/roleManagement/directory/roleDefinitions",
            params={"$select": DEFINITIONS_SELECT})]
        flagged = True
    except GraphError:
        # Beta is a preview surface: any refusal falls back to v1.0 (which raises on its own).
        items = [i async for i in ctx.graph.paged(
            f"{BASE}/v1.0/roleManagement/directory/roleDefinitions",
            params={"$select": DEFINITIONS_V1_SELECT})]
        flagged = False
    rows = [r for i in items if (r := transform_role_definition(i))]
    return rows, flagged


async def _read_schedules(ctx: CollectorContext, path: str) -> list[dict[str, Any]]:
    url = f"/roleManagement/directory/{path}"
    try:
        return [i async for i in ctx.graph.paged(url, params=EXPAND)]
    except (GraphPermissionError, GraphLicenceError):
        raise
    except GraphError as exc:
        if exc.status != 400:
            raise
        # $expand=principal refused: read without it; types come from Users / Groups.
        return [i async for i in ctx.graph.paged(url)]


def untyped_principal_ids(*batches: Iterable[Any]) -> set[str]:
    """Principal IDs whose type Graph didn't name (no expanded ``principal``).

    Only these need a lookup in Users and Groups; with ``$expand=principal``
    honoured the set is empty and no lookup runs at all.
    """
    out: set[str] = set()
    for items in batches:
        for item in items or []:
            if not isinstance(item, Mapping) or principal_type(item.get("principal")):
                continue
            if pid := _guid(item.get("principalId")):
                out.add(pid)
    return out


async def _known_principals(
    ctx: CollectorContext, ids: Iterable[str]
) -> tuple[set[str], set[str]]:
    """Which of ``ids`` are stored users and which are stored groups.

    One shared lookup for just the principals that need it, in chunks, instead
    of loading every user and group ID in the tenant.
    """
    wanted = sorted(set(ids))
    users: set[str] = set()
    groups: set[str] = set()
    if not wanted:
        return users, groups
    async with ctx.session_factory() as session:
        for start in range(0, len(wanted), _LOOKUP_CHUNK):
            chunk = wanted[start:start + _LOOKUP_CHUNK]
            users.update((await session.scalars(
                select(User.id).where(User.deleted_at.is_(None), User.id.in_(chunk)))).all())
            groups.update((await session.scalars(
                select(Group.id).where(Group.deleted_at.is_(None), Group.id.in_(chunk)))).all())
    return users, groups


def _reason_active(why: str) -> str:
    return (f"{why} Active assignments were read from roleAssignments instead (permanent ones "
            "only, no start or end dates), and eligible assignments were skipped.")


@collector(
    id=COLLECTOR_ID,
    title="Admin roles",
    source="graph",
    depends_on=["entra.users", "entra.groups"],
    permissions=[PERMISSION],
    default_schedule="daily",
    phase=2,
    description=(
        "Entra ID admin roles and who holds them: active and eligible (PIM) assignments for "
        "users, groups and service principals, and which roles are privileged."
    ),
)
async def collect_role_assignments(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    notes: list[str] = []
    definitions, flagged = await _read_definitions(ctx)
    if not flagged:
        notes.append("Role definitions came from v1.0, which doesn't say which roles are "
                     "privileged, so that flag is blank.")

    raw_active: list[dict[str, Any]] | None = None
    raw_eligible: list[dict[str, Any]] | None = None
    active_source = "pim"
    pim = False
    eligible_reason: str | None = None
    if not is_granted(ACTIVE_PERMISSION, ctx.roles):
        eligible_reason = _reason_active(
            f"The app registration doesn't have {ACTIVE_PERMISSION} or "
            f"{ELIGIBLE_PERMISSION} (or RoleManagement.Read.Directory), so PIM schedules "
            "weren't read.")
    else:
        try:
            raw_active = await _read_schedules(ctx, "roleAssignmentSchedules")
            pim = True
        except GraphLicenceError as exc:
            eligible_reason = _reason_active(
                f"PIM schedules need Microsoft Entra ID P2 or Governance. Microsoft said: {exc}")
        except GraphPermissionError as exc:
            eligible_reason = _reason_active(
                f"Microsoft 365 refused the PIM schedules request. Microsoft said: {exc}")
    if pim:
        if not is_granted(ELIGIBLE_PERMISSION, ctx.roles):
            eligible_reason = (f"The app registration doesn't have {ELIGIBLE_PERMISSION}, so "
                               "eligible assignments were skipped.")
        else:
            try:
                raw_eligible = await _read_schedules(ctx, "roleEligibilitySchedules")
            except (GraphLicenceError, GraphPermissionError) as exc:
                eligible_reason = (f"Eligible assignments were skipped: Microsoft said: {exc}")
    if raw_active is None:
        raw_active = [i async for i in ctx.graph.paged(
            "/roleManagement/directory/roleAssignments", params=EXPAND)]
        active_source = "directory"
    if eligible_reason:
        notes.append(eligible_reason)

    # Types Graph didn't name are looked up once, for just those principals.
    untyped = untyped_principal_ids(raw_active, raw_eligible or [])
    known_users, known_groups = await _known_principals(ctx, untyped)
    active = transform_assignments(raw_active, kind="active", source=active_source,
                                   known_users=known_users, known_groups=known_groups)
    eligible = (transform_assignments(raw_eligible, kind="eligible", source="pim",
                                      known_users=known_users, known_groups=known_groups)
                if raw_eligible is not None else None)

    ctx.add_items(len(definitions) + len(active) + len(eligible or []))
    await ctx.upsert(RoleDefinition, definitions, key=["id"],
                     compare=["display_name", "description", "template_id", "is_built_in",
                              "is_enabled", "is_privileged"])
    cols = ["kind", "source", "role_definition_id", "principal_id", "principal_type",
            "principal_display_name", "directory_scope_id", "app_scope_id", "assignment_type",
            "member_type", "status", "start_at", "end_at", "permanent"]
    await ctx.upsert(RoleAssignment, active, key=["id"], scope={"kind": "active"}, compare=cols)
    if eligible is not None:
        await ctx.upsert(RoleAssignment, eligible, key=["id"], scope={"kind": "eligible"},
                         compare=cols)
    result.detail.update({
        "definitions": len(definitions),
        "privileged_roles": sum(1 for d in definitions if d["is_privileged"]),
        "is_privileged_available": flagged,
        "pim": pim,
        "active": len(active),
        "eligible": len(eligible) if eligible is not None else None,
        "eligible_skipped_reason": eligible_reason,
        "principals_looked_up": len(untyped),
        "setup_anchor": "permissions" if eligible_reason else None,
        "notes": notes,
    })
    return result
