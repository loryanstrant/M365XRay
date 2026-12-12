"""Collector ``entra.users``: every user and guest, their licences, manager and sign-in.

Endpoints (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):

* ``GET /v1.0/users/delta?$select=…`` — least privileged application permission
  ``User.Read.All``. ``$select`` is supported and the ``manager`` navigation
  property may be selected, which tracks manager changes; relationships come
  back as ``manager@delta`` annotations. ``$expand``, ``$top`` and ``$orderby``
  are not supported. Deleted users arrive as ``{"id", "@removed": {"reason":
  "changed" | "deleted"}}``. In an incremental round an updated user carries
  *at least* the properties that changed, so the transform only writes the
  columns present in the payload. Changes to ``licenseAssignmentStates`` are
  not tracked by delta (``assignedLicenses`` are), so how a licence was
  assigned is refreshed on full syncs and whenever the user changes for
  another reason. Delta tokens for directory objects last seven days; ``410
  Gone`` or an expired-token code restarts with a full sync.
* ``GET /v1.0/users?$select=id,signInActivity&$top=500`` — sign-in activity.
  The maximum page size when ``signInActivity`` is selected is 500. Needs
  ``AuditLog.Read.All`` beside ``User.Read.All`` and Entra ID P1 or P2. Not
  available through delta, so it is a second pass over every user each run.
  Without the permission or the licence the sign-in columns are left as they
  are and the run says why (``detail["sign_in_activity"]``); the users
  themselves still succeed.

Design for 330,000 users: one full delta round on the first run (thousands of
pages, checkpointed every few pages so a restart resumes from the last
``nextLink``), then incremental rounds from the stored ``deltaLink``. Rows not
seen are soft-deleted only after a *full* round; an incremental round marks
``@removed`` users deleted instead.

Run it on its own::

    python -m worker.run entra.users
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, not_, select, tuple_, update

from shared.permissions import is_granted
from shared.principals import normalise_object_id, rows_from_user, upsert_principals
from shared.user_models import User, UserLicence
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import (
    DELTA_RESYNC_CODES,
    GraphError,
    GraphLicenceError,
    GraphPermissionError,
)

COLLECTOR_ID = "entra.users"
PERMISSION = "User.Read.All"
SIGN_IN_PERMISSION = "AuditLog.Read.All"
DELTA_URL = "/users/delta"
USERS_URL = "/users"
#: Graph's maximum page size when signInActivity is selected.
SIGN_IN_PAGE_SIZE = 500
#: Save the delta position after this many pages (a page is ~100-200 users).
CHECKPOINT_EVERY = 5
#: Directory delta links expire after seven days; the scheduler runs Users at least this often.
DELTA_MAX_INTERVAL_DAYS = 5
_RETIRE_CHUNK = 200

#: Graph property → (column, parser). ``None`` parser keeps the value as is.
_DATE = parse_graph_datetime
FIELDS: dict[str, tuple[str, Any]] = {
    "userPrincipalName": ("user_principal_name", None),
    "mail": ("mail", None),
    "displayName": ("display_name", None),
    "givenName": ("given_name", None),
    "surname": ("surname", None),
    "userType": ("user_type", None),
    "accountEnabled": ("account_enabled", None),
    "jobTitle": ("job_title", None),
    "department": ("department", None),
    "companyName": ("company_name", None),
    "officeLocation": ("office_location", None),
    "city": ("city", None),
    "country": ("country", None),
    "usageLocation": ("usage_location", None),
    "employeeType": ("employee_type", None),
    "createdDateTime": ("created_date_time", _DATE),
    "onPremisesSyncEnabled": ("on_premises_sync_enabled", None),
    "externalUserState": ("external_user_state", None),
    "externalUserStateChangeDateTime": ("external_user_state_change_date_time", _DATE),
    "creationType": ("creation_type", None),
}
#: Selected for the transform but stored elsewhere (licences, principals, manager).
_EXTRA = ("assignedLicenses", "licenseAssignmentStates", "proxyAddresses", "manager")
SELECT_FIELDS: tuple[str, ...] = ("id", *FIELDS, *_EXTRA)
SELECT = ",".join(SELECT_FIELDS)
#: Fallback if Graph refuses licenseAssignmentStates on delta (not documented either way).
SELECT_WITHOUT_STATES = ",".join(f for f in SELECT_FIELDS if f != "licenseAssignmentStates")
SIGN_IN_SELECT = "id,signInActivity"

# Worst first, for one SKU assigned through several paths.
_STATE_RANK = {"Error": 0, "ActiveWithError": 1, "Disabled": 2, "Active": 3}


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def _guid(value: Any) -> str | None:
    return normalise_object_id(value) if isinstance(value, str) else None


def _guids(values: Any) -> list[str]:
    return sorted({g for v in (values or []) if (g := _guid(v))})


def manager_from_delta(value: Any) -> str | None:
    """The manager's object ID from a ``manager@delta`` annotation.

    An entry with ``@removed`` means the manager was removed; an empty list
    means none.
    """
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return None
    for entry in value:
        if isinstance(entry, dict) and "@removed" not in entry:
            if oid := _guid(entry.get("id")):
                return oid
    return None


def licence_rows(user_id: str, item: Mapping[str, Any]) -> list[dict[str, Any]]:
    """``user_licences`` rows for one user, from ``assignedLicenses`` (+ states when sent)."""
    rows: dict[str, dict[str, Any]] = {}
    for lic in item.get("assignedLicenses") or []:
        if not isinstance(lic, dict):
            continue
        sku = _guid(lic.get("skuId"))
        if sku:
            rows[sku] = {"user_id": user_id, "sku_id": sku,
                         "disabled_plans": _guids(lic.get("disabledPlans"))}
    states = item.get("licenseAssignmentStates")
    if isinstance(states, list):
        paths: dict[str, list[dict[str, Any]]] = {}
        for st in states:
            if isinstance(st, dict) and (sku := _guid(st.get("skuId"))):
                paths.setdefault(sku, []).append(st)
        for sku, row in rows.items():
            found = paths.get(sku, [])
            groups = _guids(st.get("assignedByGroup") for st in found)
            direct = any(not st.get("assignedByGroup") for st in found) if found else None
            worst = sorted(
                (st.get("state") for st in found if st.get("state")),
                key=lambda s: _STATE_RANK.get(s, 99),
            )
            errors = [st.get("error") for st in found
                      if st.get("error") and st.get("error") != "None"]
            row.update({
                "assigned_directly": direct,
                "assigned_by_groups": groups,
                "assignment_state": worst[0] if worst else None,
                "assignment_error": errors[0] if errors else None,
            })
    return list(rows.values())


def _raw(item: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items()
            if not k.startswith("@") and "@" not in k and k in SELECT_FIELDS
            and k not in ("assignedLicenses", "licenseAssignmentStates", "manager")}


def transform_user(item: Mapping[str, Any], *, full: bool) -> dict[str, Any] | None:
    """One delta item → a ``users`` row, or None for a removed / id-less item.

    ``full`` (a full sync) writes every column, a missing property as NULL. In
    an incremental round only the properties present are written, so a column
    Graph didn't send keeps its stored value.
    """
    if "@removed" in item:
        return None
    oid = _guid(item.get("id"))
    if not oid:
        return None
    row: dict[str, Any] = {"id": oid}
    for prop, (col, parse) in FIELDS.items():
        if prop in item or full:
            value = item.get(prop)
            row[col] = parse(value) if parse else value
    if "manager@delta" in item or full:
        row["manager_id"] = manager_from_delta(item.get("manager@delta"))
    if "assignedLicenses" in item or full:
        row["assigned_sku_ids"] = sorted({r["sku_id"] for r in licence_rows(oid, item)})
    if full:
        row["raw_json"] = _raw(item)
    return row


def transform_sign_in(item: Mapping[str, Any], *, collected_at: datetime) -> dict[str, Any] | None:
    """One ``users?$select=id,signInActivity`` item → the sign-in columns for that user."""
    oid = _guid(item.get("id"))
    if not oid:
        return None
    act = item.get("signInActivity") or {}
    if not isinstance(act, dict):
        act = {}
    return {
        "id": oid,
        "last_sign_in_date_time": parse_graph_datetime(act.get("lastSignInDateTime")),
        "last_non_interactive_sign_in_date_time": parse_graph_datetime(
            act.get("lastNonInteractiveSignInDateTime")
        ),
        "last_successful_sign_in_date_time": parse_graph_datetime(
            act.get("lastSuccessfulSignInDateTime")
        ),
        "sign_in_collected_at": collected_at,
    }


@dataclass
class PageResult:
    """What one delta page turns into."""

    users: list[dict[str, Any]] = field(default_factory=list)
    #: user ID → that user's full set of licence rows (only users whose
    #: ``assignedLicenses`` were sent this page).
    licences: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    principals: list[dict[str, Any]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    #: Users whose principals rows need the stored userType (partial items).
    untyped: list[str] = field(default_factory=list)


def transform_page(
    items: Iterable[Mapping[str, Any]], *, full: bool, seen: set[str] | None = None,
    resumed: bool = False,
) -> PageResult:
    """A page of delta items → rows for every table the collector writes. Pure.

    Graph splits one user across several delta items, on the same page or on
    later ones, and leaves out null properties: the manager (``manager@delta``)
    typically comes only on the first item and ``jobTitle`` or
    ``assignedLicenses`` may be on one item and not the next. So in a full sync
    only a user's *first* item writes every column (absent → NULL); later items
    only add what they carry. ``seen`` holds the users already written this
    round, across pages, and is updated in place (a fresh set when omitted).
    ``resumed`` (a round restarted from a checkpoint, whose earlier pages are
    unknown) writes only what is present, so nothing written before the
    restart is wiped.
    """
    out = PageResult()
    if seen is None:
        seen = set()
    users: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        if "@removed" in item:
            if oid := _guid(item.get("id")):
                out.removed.append(oid)
            continue
        oid = _guid(item.get("id"))
        first = bool(full and not resumed and oid and oid not in seen)
        row = transform_user(item, full=first)
        if row is None:
            continue
        seen.add(row["id"])
        if row["id"] in users:
            users[row["id"]].update(row)  # merge the chunks of one user on this page
        else:
            users[row["id"]] = row
        if "assignedLicenses" in item or first:
            out.licences[row["id"]] = licence_rows(row["id"], item)
        principals = rows_from_user(item, source=COLLECTOR_ID)
        if principals:
            out.principals.extend(principals)
            if "userType" not in item:
                out.untyped.append(row["id"])
    out.users = list(users.values())
    return out


def group_by_columns(rows: Iterable[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split rows into runs with the same columns (one multi-row INSERT each)."""
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(tuple(sorted(r)), []).append(r)
    return list(groups.values())


def is_delta_expired(exc: GraphError) -> bool:
    """Graph says the delta token can't be used any more (410 Gone, syncStateNotFound,
    resyncRequired …): the collector falls back to a full read."""
    return exc.status == 410 or (exc.code in DELTA_RESYNC_CODES)


def expired_reason(exc: GraphError, *, checkpoint: bool = False) -> str:
    """Plain words for the run detail: why this run read everything again."""
    what = "The saved position of an interrupted run" if checkpoint else "The stored delta link"
    said = exc.code or (f"HTTP {exc.status}" if exc.status else "expired")
    return (f"{what} had expired (Microsoft said {said}; delta links last seven days), "
            "so this run read everything again.")


# ---------------------------------------------------------------------------
# Database steps
# ---------------------------------------------------------------------------
async def _upsert_partial(ctx: CollectorContext, model: Any, rows: list[dict], key: list[str]) -> None:
    for group in group_by_columns(rows):
        compare = [c for c in group[0] if c not in key and c != "raw_json"]
        await ctx.upsert(model, group, key=key, compare=compare)


async def _retire_licences(ctx: CollectorContext, keep: dict[str, list[dict]]) -> int:
    """Soft-delete licence rows of these users whose SKU is no longer assigned."""
    if not keep:
        return 0
    now = datetime.now(timezone.utc)
    t = UserLicence.__table__
    total = 0
    users = list(keep)
    async with ctx.session_factory() as session:
        # One statement per chunk of users, not one per user (a full sync
        # passes 330,000 of them through here).
        for start in range(0, len(users), _RETIRE_CHUNK):
            chunk = users[start:start + _RETIRE_CHUNK]
            pairs = [(u, r["sku_id"]) for u in chunk for r in keep[u]]
            stmt = update(t).where(t.c.user_id.in_(chunk), t.c.deleted_at.is_(None))
            if pairs:
                stmt = stmt.where(not_(tuple_(t.c.user_id, t.c.sku_id).in_(pairs)))
            res = await session.execute(
                stmt.values(deleted_at=now, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            total += int(res.rowcount or 0)
        await session.commit()
    ctx.result.rows_deleted += total
    return total


async def _remove_users(ctx: CollectorContext, ids: list[str]) -> None:
    if not ids:
        return
    await ctx.mark_deleted(User, key="id", ids=ids)
    await _retire_licences(ctx, {i: [] for i in ids})


async def _write_principals(ctx: CollectorContext, page: PageResult) -> int:
    if not page.principals:
        return 0
    rows = page.principals
    async with ctx.session_factory() as session:
        if page.untyped:
            stored = dict((await session.execute(
                select(User.id, User.user_type).where(User.id.in_(page.untyped))
            )).all())
            untyped = set(page.untyped)
            rows = [
                {**r, "principal_type": "guest" if (stored.get(r["object_id"]) or "").lower()
                 == "guest" else "user"} if r["object_id"] in untyped else r
                for r in rows
            ]
        n = await upsert_principals(session, rows, run_id=ctx.run_id)
        await session.commit()
    return n


async def _write_page(ctx: CollectorContext, page: PageResult, stats: dict[str, int]) -> None:
    await _remove_users(ctx, page.removed)
    stats["removed"] += len(page.removed)
    if page.users:
        await _upsert_partial(ctx, User, page.users, ["id"])
    licence_list = [r for rows in page.licences.values() for r in rows]
    if licence_list:
        await _upsert_partial(ctx, UserLicence, licence_list, ["user_id", "sku_id"])
    else:
        ctx.track(UserLicence)
    await _retire_licences(ctx, page.licences)
    stats["licences"] += len(licence_list)
    stats["principals"] += await _write_principals(ctx, page)


_SIGN_IN_UPDATE = (
    update(User.__table__)
    .where(User.__table__.c.id == bindparam("b_id"))
    .values(
        last_sign_in_date_time=bindparam("b_last"),
        last_non_interactive_sign_in_date_time=bindparam("b_non"),
        last_successful_sign_in_date_time=bindparam("b_ok"),
        sign_in_collected_at=bindparam("b_at"),
    )
)


async def _write_sign_ins(ctx: CollectorContext, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    params = [
        {"b_id": r["id"], "b_last": r["last_sign_in_date_time"],
         "b_non": r["last_non_interactive_sign_in_date_time"],
         "b_ok": r["last_successful_sign_in_date_time"], "b_at": r["sign_in_collected_at"]}
        for r in rows
    ]
    async with ctx.session_factory() as session:
        await session.execute(_SIGN_IN_UPDATE, params)
        await session.commit()
    return len(rows)


# ---------------------------------------------------------------------------
# Passes
# ---------------------------------------------------------------------------
async def _delta_pass(ctx: CollectorContext) -> dict[str, Any]:
    cp = ctx.checkpoint or {}
    select_value = cp.get("select") or SELECT
    # Users already written this round (see transform_page). A resumed round
    # doesn't know its earlier pages, so it writes only what each item carries.
    seen: set[str] = set()
    resumed = False
    if cp.get("next_link"):
        url, params, full = cp["next_link"], None, bool(cp.get("full", True))
        resumed = True
    elif ctx.delta_link:
        url, params, full = ctx.delta_link, None, False
    else:
        url, params, full = DELTA_URL, {"$select": select_value}, True
    stats = {"pages": 0, "removed": 0, "licences": 0, "principals": 0}
    resynced = False
    resync_reason: str | None = None
    states_dropped = False

    while url:
        try:
            data = await ctx.graph.request(url, params=params)
        except GraphError as exc:
            if isinstance(exc, (GraphPermissionError, GraphLicenceError)):
                raise
            if is_delta_expired(exc) and not resynced and stats["pages"] == 0:
                # Stored link (or checkpoint) expired: full sync from the start.
                resync_reason = expired_reason(exc, checkpoint=resumed)
                ctx.logger.info("%s", resync_reason)
                resynced, full, seen, resumed = True, True, set(), False
                ctx.sweep_run_id = ctx.run_id
                url, params = DELTA_URL, {"$select": select_value}
                continue
            if (exc.status == 400 and not states_dropped and params is not None
                    and "licenseAssignmentStates" in (params.get("$select") or "")):
                states_dropped = True
                select_value = SELECT_WITHOUT_STATES
                params = {"$select": select_value}
                continue
            raise
        stats["pages"] += 1
        items = data.get("value") or []
        ctx.add_items(len(items))
        await _write_page(ctx, transform_page(items, full=full, seen=seen, resumed=resumed), stats)
        next_link = data.get("@odata.nextLink")
        params = None
        if next_link:
            if stats["pages"] % CHECKPOINT_EVERY == 0:
                await ctx.save_checkpoint(
                    {"next_link": next_link, "full": full, "select": select_value}
                )
            url = next_link
        else:
            ctx.set_delta_link(data.get("@odata.deltaLink"))
            url = None

    if full:
        ctx.track(User)
        ctx.track(UserLicence)
    return {
        "full_sync": full,
        "resynced": resynced,
        "resync_reason": resync_reason,
        "licence_assignment_states": not states_dropped,
        **stats,
    }


async def _sign_in_pass(ctx: CollectorContext) -> dict[str, Any]:
    """Sign-in activity for every user. Never fails the collector: says why it's missing."""
    if not is_granted(SIGN_IN_PERMISSION, ctx.roles):
        return {
            "collected": False,
            "reason": (
                f"The app registration doesn't have {SIGN_IN_PERMISSION}, so last sign-in "
                "dates weren't collected. Grant it (the setup script does this) and run "
                "Users again."
            ),
            "setup_anchor": "permissions",
        }
    collected_at = datetime.now(timezone.utc)
    buffer: list[dict[str, Any]] = []
    written = 0
    try:
        async for item in ctx.graph.paged(
            USERS_URL, params={"$select": SIGN_IN_SELECT, "$top": str(SIGN_IN_PAGE_SIZE)}
        ):
            if row := transform_sign_in(item, collected_at=collected_at):
                buffer.append(row)
            if len(buffer) >= SIGN_IN_PAGE_SIZE:
                written += await _write_sign_ins(ctx, buffer)
                buffer = []
        written += await _write_sign_ins(ctx, buffer)
    except GraphLicenceError as exc:
        return {
            "collected": False, "users": written,
            "reason": (
                "Last sign-in dates need Microsoft Entra ID P1 or P2, which this tenant "
                f"doesn't appear to have. Microsoft said: {exc}"
            ),
            "setup_anchor": "licences",
        }
    except GraphPermissionError as exc:
        return {
            "collected": False, "users": written,
            "reason": (
                f"Microsoft 365 refused the sign-in activity request, so {SIGN_IN_PERMISSION} "
                f"is probably missing or not consented. Microsoft said: {exc}"
            ),
            "setup_anchor": "permissions",
        }
    return {"collected": True, "users": written}


@collector(
    id=COLLECTOR_ID,
    title="Users",
    source="graph",
    depends_on=["tenant.organisation"],
    permissions=[PERMISSION],
    default_schedule="weekly",
    # Delta links last seven days: run at least every five so a slip never forces
    # a full re-read (the scheduler clamps any schedule but off; A6).
    max_interval_days=DELTA_MAX_INTERVAL_DAYS,
    phase=1,
    description=(
        "Every user and guest: profile, account status, manager, assigned licences and, "
        "with Entra ID P1/P2, last sign-in."
    ),
)
async def collect_users(ctx: CollectorContext) -> CollectorResult:
    delta = await _delta_pass(ctx)
    sign_in = await _sign_in_pass(ctx)
    result = ctx.result
    # Only a full round enumerated every user, so only then may the runner sweep.
    result.complete = bool(delta["full_sync"])
    result.detail.update({"delta": delta, "sign_in_activity": sign_in})
    if not sign_in["collected"]:
        result.detail["sign_in_skip_reason"] = sign_in["reason"]
    return result
