"""Ask's tools (issue #67): what the model may look up, and nothing else.

**Security is the point of this module.** Every tool reaches data only by calling an existing route handler (or
the exact query function that route uses) with the caller's own :class:`~api.auth.CurrentUser` and
:class:`~api.auth.Roles`, so the server's checks apply exactly as they do on the pages:

* a router-level gate (``require_adoption``, ``require_manager``, ``require_admin``) is applied by calling that
  same dependency function before the handler;
* object scope (a person, a manager's line) is checked inside the handler itself
  (:func:`api.auth.require_person_in_scope`, ``managers._resolve_manager``), so out of scope is "not found";
* no tool has a query of its own: tools only reshape what a route returned, to keep it short.

A tool the caller's roles can't use is never offered to the model (:func:`tools_for`), and :func:`run_tool`
refuses a tool that was not offered. Concealed usage-report names stay concealed because the routes already
leave them out.

Each tool returns compact JSON with IDs and the X-Ray page path of each object (``page``), so answers can link
to pages. Lists are capped at :data:`ROWS` and say when they were cut (``truncated``); the whole output is cut
at :data:`MAX_TOOL_OUTPUT` characters.
"""
from __future__ import annotations

import inspect
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException
from fastapi import params as fastapi_params
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import CurrentUser, Roles, require_admin, require_adoption, require_manager

logger = logging.getLogger("api.ask_tools")

#: Rows any one list returns to the model.
ROWS = 25
#: Characters of one tool's output sent to the model.
MAX_TOOL_OUTPUT = 6000
#: Items kept in a nested list once a result is slimmed.
NESTED_ROWS = 10


@dataclass
class ToolContext:
    """Who is asking: every tool call runs as this user, with these roles, on this session."""

    user: CurrentUser
    roles: Roles
    session: AsyncSession


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    #: Status line shown while it runs ("Looking up groups…").
    label: Callable[[dict[str, Any]], str]
    fn: Callable[..., Awaitable[dict[str, Any]]]
    #: Whether the caller's roles may use it. Mirrors the gate of the route(s) it calls.
    allowed: Callable[[Roles], bool]


# ---------------------------------------------------------------------------
# Calling route handlers directly
# ---------------------------------------------------------------------------
async def call_route(fn: Callable[..., Awaitable[Any]], **given: Any) -> Any:
    """Call a FastAPI route handler as a plain function.

    Parameters not given take their declared default (a ``Query(...)`` default is unwrapped), so a filter added
    to a route later can't receive a ``Query`` object by mistake. A dependency must be given explicitly, except
    the admin-only ``?concern=`` filter, which is always off here. Anything else unfilled is an error.
    """
    sig = inspect.signature(fn)
    unknown = set(given) - set(sig.parameters)
    if unknown:
        raise TypeError(f"{fn.__name__} has no parameter(s) {sorted(unknown)}")
    kwargs: dict[str, Any] = {}
    for name, p in sig.parameters.items():
        if name in given:
            kwargs[name] = given[name]
            continue
        default = p.default
        if isinstance(default, fastapi_params.Depends):
            if getattr(default.dependency, "__name__", "") == "concern_filter":
                kwargs[name] = None
                continue
            raise TypeError(f"{fn.__name__}: dependency {name!r} must be given")
        if isinstance(default, FieldInfo):
            value = default.get_default(call_default_factory=True)
            if value is PydanticUndefined:
                raise TypeError(f"{fn.__name__}: {name!r} is required")
            kwargs[name] = value
        elif default is inspect.Parameter.empty:
            raise TypeError(f"{fn.__name__}: {name!r} is required")
        else:
            kwargs[name] = default
    return await fn(**kwargs)


async def _gate(ctx: ToolContext, dependency: Callable[..., Awaitable[Any]]) -> None:
    """Apply a router's own gate (``require_adoption`` etc.) to this caller; raises 403 like the route."""
    await dependency(user=ctx.user, roles=ctx.roles)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def user_page(uid: str) -> str:
    return f"/users/{uid}"


def group_page(gid: str) -> str:
    return f"/groups/{gid}"


def site_page(sid: str) -> str:
    return f"/sharepoint-sites/{quote(sid, safe='')}"


def app_page(app_id: str) -> str:
    return f"/apps/{app_id}"


def _str(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def _int(value: Any, default: int | None, lo: int, hi: int) -> int | None:
    if value is None or value == "":
        return default
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return default if value is None else bool(value)


def _when(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _cap(items: list[Any], n: int = ROWS) -> tuple[list[Any], bool]:
    return items[:n], len(items) > n


_DROP_KEYS = {"demo", "first_seen_run_id", "last_seen_run_id", "raw_json", "setup_link", "updated_at",
              "internal_id", "member_settings", "guest_settings", "messaging_settings", "fun_settings",
              "discovery_settings"}


def slim(value: Any, depth: int = 0) -> Any:
    """Drop empty and bookkeeping fields, cut long text and nested lists, so a result fits the budget."""
    if isinstance(value, dict):
        if depth > 4:
            return "…"
        return {k: slim(v, depth + 1) for k, v in value.items()
                if k not in _DROP_KEYS and v is not None and v != "" and v != [] and v != {}}
    if isinstance(value, (list, tuple)):
        out = [slim(v, depth + 1) for v in list(value)[:NESTED_ROWS]]
        if len(value) > NESTED_ROWS:
            out.append(f"… and {len(value) - NESTED_ROWS} more")
        return out
    if isinstance(value, str) and len(value) > 300:
        return value[:299] + "…"
    return value


def compact(result: Any) -> str:
    out = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    return out if len(out) <= MAX_TOOL_OUTPUT else out[: MAX_TOOL_OUTPUT - 40] + "… [output cut to fit]"


def _person_row(u: dict[str, Any]) -> dict[str, Any]:
    return slim({"id": u.get("id"), "name": u.get("display_name"), "upn": u.get("user_principal_name"),
                 "job_title": u.get("job_title"), "department": u.get("department"),
                 "user_type": u.get("user_type"), "account_enabled": u.get("account_enabled"),
                 "last_sign_in": u.get("last_sign_in"), "page": user_page(u["id"]) if u.get("id") else None})


# ---------------------------------------------------------------------------
# Role predicates (the same rules as the routes' gates)
# ---------------------------------------------------------------------------
def _everyone(_r: Roles) -> bool:
    return True


def _adoption(r: Roles) -> bool:
    return r.is_adoption


def _admin(r: Roles) -> bool:
    return r.is_admin


def _manager_or_adoption(r: Roles) -> bool:
    # require_manager: managers see their own line, adoption and admin any.
    return r.is_manager or r.is_adoption


def _someone(r: Roles) -> bool:
    # User 360 / footprint: yourself (a directory identity), your line, or anyone for adoption.
    return r.has_person_view or r.is_manager or r.is_adoption


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------
SEARCH_KINDS: dict[str, Callable[[Roles], bool]] = {
    "people": _manager_or_adoption,
    "groups": _adoption,
    "sites": _adoption,
    "apps": _admin,
    "power_bi_workspaces": _adoption,
    "power_platform_environments": _adoption,
}


def search_kinds(roles: Roles) -> list[str]:
    return [k for k, ok in SEARCH_KINDS.items() if ok(roles)]


async def _search_people(ctx: ToolContext, q: str) -> dict[str, Any]:
    if ctx.roles.is_adoption:
        from api.routers import users

        await _gate(ctx, require_adoption)
        r = await call_route(users.list_users, q=q, page_size=ROWS, session=ctx.session)
        return {"total": r["total"], "items": [_person_row(u) for u in r["items"]],
                "truncated": r["total"] > len(r["items"])}
    # A manager searches their own reporting line (the My team route).
    from api.routers import managers

    await _gate(ctx, require_manager)
    r = await call_route(managers.get_team, manager_id="me", q=q, page_size=ROWS,
                         user=ctx.user, roles=ctx.roles, session=ctx.session)
    return {"total": r["total"], "scope": "your reporting line",
            "items": [_person_row(u) for u in r["items"]], "truncated": r["total"] > len(r["items"])}


async def _search_groups(ctx: ToolContext, q: str) -> dict[str, Any]:
    from api.routers import groups

    await _gate(ctx, require_adoption)
    r = await call_route(groups.list_groups, q=q, page_size=ROWS, session=ctx.session)
    items = [slim({"id": g["id"], "name": g["display_name"], "type": g["group_type"], "is_team": g["is_team"],
                   "members": g.get("member_count"), "guests": g.get("guest_count"),
                   "owners": g.get("owner_count"), "page": group_page(g["id"])}) for g in r["items"]]
    return {"total": r["total"], "items": items, "truncated": r["total"] > len(items)}


async def _search_sites(ctx: ToolContext, q: str) -> dict[str, Any]:
    from api.routers import sharepoint

    await _gate(ctx, require_adoption)
    r = await call_route(sharepoint.list_sites, q=q, page_size=ROWS, session=ctx.session)
    items = [slim({"id": s["id"], "name": s["name"], "web_url": s.get("web_url"),
                   "personal": s.get("is_personal_site"), "activity_state": s.get("activity_state"),
                   "page": site_page(s["id"])}) for s in r["items"]]
    return {"total": r["total"], "items": items, "truncated": r["total"] > len(items)}


async def _search_apps(ctx: ToolContext, q: str) -> dict[str, Any]:
    from api.routers import apps

    await _gate(ctx, require_admin)
    r = await call_route(apps.list_registrations, q=q, page_size=ROWS, session=ctx.session)
    items = [slim({"app_id": a["app_id"], "name": a["display_name"], "credential_state": a.get("credential_state"),
                   "owners": a.get("owner_count"), "page": app_page(a["app_id"]) if a.get("app_id") else None})
             for a in r["items"]]
    return {"total": r["total"], "items": items, "truncated": r["total"] > len(items)}


async def _search_pbi(ctx: ToolContext, q: str) -> dict[str, Any]:
    from api.routers import powerbi

    await _gate(ctx, require_adoption)
    r = await call_route(powerbi.list_workspaces, q=q, page_size=ROWS, session=ctx.session)
    items = [slim({"id": w["id"], "name": w["name"], "type": w.get("type"), "state": w.get("state"),
                   "owner": w.get("owner"), "page": f"/power-bi/workspaces/{w['id']}"}) for w in r["items"]]
    return {"total": r["total"], "items": items, "truncated": r["total"] > len(items)}


async def _search_pp(ctx: ToolContext, q: str) -> dict[str, Any]:
    from api.routers import powerplatform

    await _gate(ctx, require_adoption)
    r = await call_route(powerplatform.list_environments, q=q, page_size=ROWS, session=ctx.session)
    items = [slim({"id": e["id"], "name": e["display_name"], "type": e.get("type"), "region": e.get("azure_region"),
                   "apps": e.get("app_count"), "flows": e.get("flow_count"),
                   "page": f"/power-platform/environments/{e['id']}"}) for e in r["items"]]
    return {"total": r["total"], "items": items, "truncated": r["total"] > len(items)}


_SEARCHERS: dict[str, Callable[[ToolContext, str], Awaitable[dict[str, Any]]]] = {
    "people": _search_people,
    "groups": _search_groups,
    "sites": _search_sites,
    "apps": _search_apps,
    "power_bi_workspaces": _search_pbi,
    "power_platform_environments": _search_pp,
}


async def search(ctx: ToolContext, query: str = "", kinds: list[str] | None = None) -> dict[str, Any]:
    q = _str(query)
    if not q:
        return {"error": "Give a name, or part of one, to search for."}
    offered = search_kinds(ctx.roles)
    asked = [k for k in (kinds or []) if isinstance(k, str)]
    wanted = [k for k in asked if k in offered] or offered
    results: dict[str, Any] = {}
    for kind in wanted:
        results[kind] = await _SEARCHERS[kind](ctx, q)
    out: dict[str, Any] = {"query": q, "results": results}
    refused = sorted({k for k in asked if k not in offered})
    if refused:
        out["not_available_to_you"] = refused
    return out


# ---------------------------------------------------------------------------
# One object
# ---------------------------------------------------------------------------
async def get_person(ctx: ToolContext, id: str = "") -> dict[str, Any]:  # noqa: A002 - the model's argument name
    from api.routers import footprint, users

    uid = _str(id, 80).lower() or (ctx.user.oid or "").lower()
    if not uid:
        return {"error": "Give the person's id (use search to find it)."}
    # Both handlers check scope: yourself, your reporting line, or anyone for adoption; else 404.
    u = await call_route(users.get_user, user_id=uid, user=ctx.user, roles=ctx.roles, session=ctx.session)
    fp = await call_route(footprint.user_footprint, user_id=uid, user=ctx.user, roles=ctx.roles, session=ctx.session)
    p = u["user"]
    groups_owned, groups_cut = _cap(u.get("owned_groups") or [])
    labels = {c["key"]: c for c in fp.get("columns") or []}
    figures: dict[str, Any] = {}
    figures_not_collected: list[str] = []
    for key, value in (fp.get("footprint") or {}).items():
        col = labels.get(key, {})
        name = col.get("label") or key
        if value is not None:
            figures[name] = f"{value} {col.get('unit') or ''}".strip()
        elif not col.get("available"):
            figures_not_collected.append(name)
        else:
            figures[name] = "not read for this person"
    sections: dict[str, Any] = {}
    sections_not_collected: dict[str, str] = {}
    for key, sec in (fp.get("sections") or {}).items():
        if sec.get("available"):
            sections[key] = slim({"total": sec.get("total"), "items": sec.get("items") or []})
        else:
            sections_not_collected[key] = _str(sec.get("reason"), 160) or "not collected"
    out: dict[str, Any] = {
        "person": slim({**_person_row(p), "mail": p.get("mail"), "company": p.get("company_name"),
                        "office": p.get("office_location"), "country": p.get("country"),
                        "created": p.get("created_date_time"), "deleted": p.get("deleted")}),
        "is_you": bool(ctx.user.oid) and uid == ctx.user.oid.lower(),
        "licences": [lic.get("name") or lic.get("sku_id") for lic in u.get("licences") or []],
        "manager": _person_row(u["manager"]) if u.get("manager") else None,
        "direct_report_count": u.get("direct_report_count"),
        "groups_owned": [slim({"id": g["id"], "name": g.get("display_name"), "is_team": g.get("is_team"),
                               "page": group_page(g["id"])}) for g in groups_owned],
        "groups_owned_truncated": groups_cut,
        "recent_changes": slim((u.get("changes") or [])[:NESTED_ROWS]),
        "sign_in_activity": slim(u.get("sign_in_activity")),
        "footprint": figures,
        "footprint_not_collected": figures_not_collected,
        "footprint_state": slim(fp.get("footprint_state")),
        "sections": sections,
        "sections_not_collected": sections_not_collected,
    }
    if fp.get("admin"):  # added by the route for admins only
        out["admin_detail"] = slim(fp["admin"])
    return out


async def get_group(ctx: ToolContext, id: str = "") -> dict[str, Any]:  # noqa: A002
    from api.routers import groups

    await _gate(ctx, require_adoption)
    gid = _str(id, 80)
    if not gid:
        return {"error": "Give the group's id (use search to find it)."}
    r = await call_route(groups.get_group, group_id=gid, session=ctx.session)
    g = r["group"]
    owners, cut = _cap(r.get("owners") or [])
    details = r.get("details") or {}
    return {
        "group": slim({**g, "page": group_page(g["id"])}),
        "activity_state": slim(r.get("activity_state")),
        "owners": [slim({"id": o["id"], "name": o.get("display_name"), "type": o.get("principal_type"),
                         "page": user_page(o["id"]) if o.get("principal_type") in (None, "user") else None})
                   for o in owners],
        "owners_truncated": cut,
        "settings": slim({k: v for k, v in details.items() if not k.startswith("site_")}),
        "site": slim({"id": details.get("site_id"), "name": details.get("site_display_name"),
                      "web_url": details.get("site_web_url"),
                      "page": site_page(details["site_id"]) if details.get("site_id") else None}),
        "hub": slim(r.get("hub")),
        "activity": slim(r.get("activity")),
        "freshness": slim(r.get("freshness")),
        "note": "This group is a team: get_team has its channels." if g.get("is_team") else None,
    }


async def get_team(ctx: ToolContext, id: str = "") -> dict[str, Any]:  # noqa: A002
    from api.routers import teams

    await _gate(ctx, require_adoption)
    tid = _str(id, 80)
    if not tid:
        return {"error": "Give the team's id (the same as its group's id)."}
    r = await call_route(teams.get_team, team_id=tid, session=ctx.session)
    t = r["team"]
    channels, cut = _cap(r.get("channels") or [])
    return {
        "team": slim({**t, "page": group_page(t["id"])}),
        "channels": [slim(c) for c in channels],
        "channels_truncated": cut,
        "shared_with": slim(r.get("shared_with") or []),
        "hub": slim(r.get("hub")),
        "freshness": slim(r.get("freshness")),
    }


async def get_site(ctx: ToolContext, id: str = "") -> dict[str, Any]:  # noqa: A002
    from api.routers import sharepoint_overview

    await _gate(ctx, require_adoption)
    sid = _str(id, 400)
    if not sid:
        return {"error": "Give the site's id (use search to find it)."}
    r = await call_route(sharepoint_overview.site_360, site_id=sid, session=ctx.session)
    s = r["site"]
    group = r.get("group")
    lists = r.get("lists") or []
    return {
        "site": slim({**s, "page": site_page(s["id"])}),
        "state": r.get("state"),
        "template": r.get("template"),
        "group": slim({**group, "page": group_page(group["id"])}) if group else None,
        "channel": slim(r.get("channel")),
        "hub": slim(r.get("hub")),
        "storage": slim(r.get("storage")),
        "lists": {"total": len(lists), "names": [li.get("name") or li.get("display_name") for li in lists[:NESTED_ROWS]]},
        "media_files": {"count": (r.get("media") or {}).get("count"), "total_bytes": (r.get("media") or {}).get("total_bytes")},
        "onedrive": slim(r.get("onedrive")),
        "sharing": slim(r.get("sharing")),
        "sharing_activity": slim((r.get("sharing_activity") or {}).get("activity")),
        "concerns": slim(r.get("concerns") or []),
    }


async def get_app(ctx: ToolContext, app_id: str = "") -> dict[str, Any]:
    from api.routers import apps

    await _gate(ctx, require_admin)
    aid = _str(app_id, 80)
    if not aid:
        return {"error": "Give the app's client ID (app_id; use search to find it)."}
    r = await call_route(apps.app_360, app_id=aid, session=ctx.session)
    perms, cut = _cap(r.get("permissions") or [])
    return {
        "app_id": r["app_id"],
        "name": r.get("display_name"),
        "page": app_page(r["app_id"]),
        "risk": r.get("risk"),
        "registration": slim(r.get("registration")),
        "service_principal": slim(r.get("service_principal")),
        "credentials": slim(r.get("credentials") or []),
        "owners": slim(r.get("owners")),
        "permissions": [slim({k: p.get(k) for k in ("resource", "name", "kind", "requested", "granted",
                                                     "is_all", "is_write")}) for p in perms],
        "permissions_truncated": cut,
        "grants": slim(r.get("grants") or []),
        "sign_in": slim(r.get("sign_in")),
    }


# ---------------------------------------------------------------------------
# Lists and figures
# ---------------------------------------------------------------------------
async def list_concerns(ctx: ToolContext, severity: str = "", category: str = "", check: str = "") -> dict[str, Any]:
    from api.routers import concerns

    await _gate(ctx, require_admin)
    check = _str(check, 80)
    if check:
        r = await call_route(concerns.concern_objects, check_id=check, page_size=ROWS, session=ctx.session)
        view = r["check"]
        dest = (view.get("destination") or {}).get("path")
        return {
            "check": slim({k: view.get(k) for k in ("id", "title", "severity", "category_label", "rule",
                                                    "suggestion", "count", "collected", "not_collected_reason")}),
            "list_page": f"{dest}?concern={view['id']}" if dest else "/concerns",
            "objects": [slim({"id": o["object_id"], "name": o.get("object_name"), "type": o.get("object_type"),
                              "severity": o.get("severity"), "evidence": o.get("evidence"),
                              "page": o.get("link")}) for o in r["items"]],
            "total": r["total"],
            "truncated": r["total"] > len(r["items"]),
        }
    r = await call_route(concerns.list_concerns, session=ctx.session)
    sev, cat = _str(severity, 10).lower(), _str(category, 40).lower()
    checks = [c for c in r["checks"]
              if (not sev or c["severity"] == sev) and (not cat or cat in (c["category"], c["category_label"].lower()))]
    failing = sorted((c for c in checks if c["count"]),
                     key=lambda c: ({"high": 0, "medium": 1, "low": 2}.get(c["severity"], 9), -c["count"], c["title"]))
    shown, cut = _cap(failing)
    return {
        "totals": r["totals"],
        "derived_at": r.get("derived_at"),
        "page": "/concerns",
        "checks_with_findings": [
            {"check": c["id"], "title": c["title"], "severity": c["severity"], "category": c["category_label"],
             "count": c["count"],
             "list_page": f"{c['destination']['path']}?concern={c['id']}" if c.get("destination", {}).get("path")
             else "/concerns"} for c in shown],
        "truncated": cut,
        "not_collected": sorted(c["title"] for c in checks if not c["collected"]),
        "categories": [c["id"] for c in r.get("categories") or []],
    }


async def overview_metrics(ctx: ToolContext) -> dict[str, Any]:
    from api.routers import overview

    await _gate(ctx, require_adoption)
    r = await overview.overview_view(ctx.session, ctx.roles)

    def kpi(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: kpi(x) for k, x in v.items() if k != "trend"}
        return v

    return {
        "kpis": slim(kpi(r["kpis"])),
        "other_counts": slim(r.get("extras")),
        "changes_since_last_run": [slim({k: e.get(k) for k in ("label", "at", "added", "removed", "changed")})
                                   for e in r.get("changes") or []],
        "page": "/overview",
        "note": "A figure that is missing was not collected.",
    }


async def my_team(ctx: ToolContext, manager_id: str = "", query: str = "", direct_only: bool = False) -> dict[str, Any]:
    from api.routers import managers

    await _gate(ctx, require_manager)
    mid = _str(manager_id, 80) or "me"
    r = await call_route(managers.get_team, manager_id=mid, direct_only=_bool(direct_only), q=_str(query) or None,
                         page_size=ROWS, user=ctx.user, roles=ctx.roles, session=ctx.session)
    m = r["manager"]
    items = [slim({**_person_row(p), "level": p.get("level"), "sign_in_state": p.get("sign_in_state"),
                   "licences": [lic.get("name") or lic.get("sku_id") for lic in p.get("licences") or []],
                   "devices": p.get("device_count"), "direct_reports": p.get("direct_report_count")})
             for p in r["items"]]
    return {
        "manager": _person_row(m),
        "is_you": r.get("is_self"),
        "totals": r.get("totals"),
        "people": items,
        "total": r["total"],
        "truncated": r["total"] > len(items),
        "page": "/my-team" if r.get("is_self") else f"/managers?manager={m['id']}",
    }


async def licences(ctx: ToolContext, include_free: bool = False, include_trial: bool = False) -> dict[str, Any]:
    from api.routers import licences as licence_routes

    await _gate(ctx, require_adoption)
    r = await call_route(licence_routes.get_licences, exclude_free=not _bool(include_free),
                         exclude_trial=not _bool(include_trial), session=ctx.session)
    skus, cut = _cap(r["skus"])
    return {
        "totals": slim(r["totals"]),
        "skus": [slim({"name": s.get("display_name") or s.get("sku_part_number"), "sku_id": s["sku_id"],
                       "kind": s.get("kind"), "assigned": s.get("assigned"), "enabled": s.get("enabled"),
                       "available": s.get("available"), "utilisation": s.get("utilisation"),
                       "health": s.get("health"), "ignored": s.get("ignored") or None}) for s in skus],
        "truncated": cut,
        "filters": r.get("filters"),
        "collected_at": (r.get("freshness") or {}).get("collected_at"),
        "page": "/licences",
    }


async def trends(ctx: ToolContext, types: list[str] | None = None, weeks: int | None = None) -> dict[str, Any]:
    from api.routers import trends as trend_routes
    from shared import trends as tr
    from shared.history import MAX_RETENTION_WEEKS, MIN_RETENTION_WEEKS

    await _gate(ctx, require_adoption)
    keys = [k for k in (types or []) if isinstance(k, str)]
    unknown = [k for k in keys if k not in tr.TYPE_BY_KEY]
    if unknown:
        return {"error": f"Unknown trend type(s): {', '.join(unknown)}.",
                "types": [t["key"] for t in tr.catalogue()]}
    w = _int(weeks, None, MIN_RETENTION_WEEKS, MAX_RETENTION_WEEKS)
    r = await call_route(trend_routes.trends, type=keys, weeks=w, session=ctx.session)
    series = []
    for s in r["series"]:
        pts = s.get("points") or []
        series.append(slim({"key": s["key"], "label": s["label"], "unit": s.get("unit"), "points": len(pts),
                            "first": pts[0] if pts else None, "last": pts[-1] if pts else None,
                            "recent": [{"at": p.get("at"), "value": p.get("value")} for p in pts[-6:]]
                            if keys else None}))
    return {"weeks": w, "retention_weeks": r.get("retention_weeks"), "series": series, "page": "/trends",
            "note": "A type with 0 points has no recorded history in the range."}


async def activity(ctx: ToolContext, population: str = "licensed_enabled") -> dict[str, Any]:
    from api.routers import activity as activity_routes

    await _gate(ctx, require_adoption)
    pop = population if population in ("licensed_enabled", "members", "all") else "licensed_enabled"
    s = await call_route(activity_routes.summary, population=pop, session=ctx.session)
    g = await call_route(activity_routes.gaps_view, population=pop, session=ctx.session)
    return {
        "population": slim(s["population"]),
        "reports": [slim(x) for x in s["reports"]],
        "workloads": [slim({k: w.get(k) for k in ("label", "value", "base", "available", "reason")})
                      for w in s["workloads"]],
        "adoption_gaps": [slim({k: c.get(k) for k in ("key", "label", "count", "value", "available", "reason",
                                                       "description")}) for c in g["cards"]],
        "gap_threshold": g.get("threshold"),
        "page": "/activity",
        "note": "Per-person names are not available for reports that are concealed in the Microsoft 365 admin centre.",
    }


async def power_bi(ctx: ToolContext, query: str = "") -> dict[str, Any]:
    from api.routers import powerbi

    await _gate(ctx, require_adoption)
    out: dict[str, Any] = {"summary": slim(await call_route(powerbi.summary, session=ctx.session)),
                           "page": "/power-bi"}
    if _str(query):
        out["workspaces"] = await _search_pbi(ctx, _str(query))
    return out


async def power_platform(ctx: ToolContext, query: str = "") -> dict[str, Any]:
    from api.routers import powerplatform

    await _gate(ctx, require_adoption)
    out: dict[str, Any] = {"summary": slim(await call_route(powerplatform.summary, session=ctx.session)),
                           "page": "/power-platform"}
    if _str(query):
        out["environments"] = await _search_pp(ctx, _str(query))
    return out


async def what_changed(ctx: ToolContext, object_type: str = "", days: int | None = None) -> dict[str, Any]:
    """The Overview's "Changed since last run": the same functions the overview route uses."""
    from api.routers import overview as overview_routes
    from shared import overview as ov

    await _gate(ctx, require_adoption)
    counts, run_times = await ov.change_counts(ctx.session)
    entries = ov.summarise_changes(counts, run_times)
    want = _str(object_type, 60).lower()
    if want:
        entries = [e for e in entries if want in (e["object_type"].lower(), e["label"].lower(),
                                                  e["label_one"].lower())]
    d = _int(days, None, 1, 3650)
    if d is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=d)
        entries = [e for e in entries if (at := _when(e.get("at"))) is not None and at >= cutoff]
    out = []
    for e in entries[:ROWS]:
        examples = await overview_routes._examples(ctx.session, e)
        out.append(slim({"type": e["label"], "at": e.get("at"), "added": e["added"], "removed": e["removed"],
                         "changed": e["changed"], "fields": [{"field": f["label"], "count": f["count"]}
                                                             for f in e["fields"][:8]],
                         "examples": [{"name": x.get("name"), "change": x.get("change"), "page": x.get("link")}
                                      for x in examples]}))
    return {"changes": out, "page": "/data-freshness",
            "note": "Each kind of object shows what its latest collection run changed. A person's own change "
                    "history is in get_person."}


async def data_freshness(ctx: ToolContext, collector: str = "") -> dict[str, Any]:
    from api.routers import metrics
    from api.routers import overview as overview_routes

    out: dict[str, Any] = {"last_collection": await call_route(metrics.get_freshness, session=ctx.session)}
    if not ctx.roles.is_adoption:
        return out
    # The Data freshness page's per-collector list (adoption); reasons are filled in for admins only.
    rows = await overview_routes._freshness(ctx.session, ctx.roles, datetime.now(timezone.utc))
    want = _str(collector, 80).lower()
    if want:
        rows = [r for r in rows if want in r["collector_id"].lower() or want in (r["title"] or "").lower()]
    rows.sort(key=lambda r: (r.get("state") == "fresh", (r.get("title") or "").lower()))
    shown, cut = _cap(rows, 40)
    out["collectors"] = [slim({"id": r["collector_id"], "title": r["title"], "state": r.get("state"),
                               "collected_at": r.get("collected_at"), "last_run_status": r.get("last_run_status"),
                               "reason": r.get("reason")}) for r in shown]
    out["truncated"] = cut
    out["page"] = "/run-history" if ctx.roles.is_admin else "/data-freshness"
    return out


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


_ID = {"type": "string"}

TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("search",
         "Find people, groups and Teams, SharePoint sites, app registrations, Power BI workspaces or Power Platform "
         "environments by name. Returns ids and page links. Use it before the get_ tools when you only have a name.",
         _obj({"query": {"type": "string", "description": "A name or part of one"},
               "kinds": {"type": "array", "items": {"type": "string", "enum": list(SEARCH_KINDS)},
                         "description": "What to search; omit for everything you can see"}}, ["query"]),
         lambda a: f"Searching for “{_str(a.get('query'), 60)}”…", search, _manager_or_adoption),
    Tool("get_person",
         "One person (User 360): profile, licences, manager, groups owned, recent changes and their Microsoft 365 "
         "footprint (OneDrive, Power BI, Power Platform, devices, Bookings, apps and more). Omit id for yourself.",
         _obj({"id": {"type": "string", "description": "The person's id; empty for yourself"}}),
         lambda a: "Looking up a person…" if a.get("id") else "Looking at your footprint…", get_person, _someone),
    Tool("get_group", "One group (Group 360): type, owners, members and guests, settings, site and activity.",
         _obj({"id": _ID}, ["id"]), lambda a: "Looking up a group…", get_group, _adoption),
    Tool("get_team", "One team (Team 360): settings, channels and shared channels. The id is the group's id.",
         _obj({"id": _ID}, ["id"]), lambda a: "Looking up a team…", get_team, _adoption),
    Tool("get_site", "One SharePoint or OneDrive site (Site 360): owner, activity, storage, lists, sharing, concerns.",
         _obj({"id": _ID}, ["id"]), lambda a: "Looking up a site…", get_site, _adoption),
    Tool("get_app", "One app registration and its service principal: owners, credentials, permissions, grants, "
         "sign-ins and risk. Takes the client ID (app_id).",
         _obj({"app_id": _ID}, ["app_id"]), lambda a: "Looking up an app…", get_app, _admin),
    Tool("list_concerns", "Governance concerns: the checks with findings (by severity and category), or the "
         "objects failing one check.",
         _obj({"severity": {"type": "string", "enum": ["high", "medium", "low"]},
               "category": {"type": "string", "description": "e.g. apps, guests, groups, teams, sharepoint"},
               "check": {"type": "string", "description": "A check id, to list its objects"}}),
         lambda a: "Checking concerns…", list_concerns, _admin),
    Tool("overview_metrics", "Tenant headline figures: members and guests (each with enabled, disabled and unknown account counts), groups, Teams, devices, licences, Bookings, "
         "SharePoint, OneDrive, apps, Power Platform, Power BI, and what the last run changed.",
         _obj({}), lambda a: "Reading the overview…", overview_metrics, _adoption),
    Tool("my_team", "A manager's reporting line (Users by manager / My team): people, levels, sign-in state, "
         "licences and devices. Omit manager_id for your own line.",
         _obj({"manager_id": {"type": "string", "description": "A manager's id; empty for your own line"},
               "query": {"type": "string", "description": "Part of a name, to narrow the line"},
               "direct_only": {"type": "boolean"}}),
         lambda a: "Looking at the team…", my_team, _manager_or_adoption),
    Tool("licences", "Licences (SKUs): assigned, enabled, available, utilisation and health. Paid only unless asked.",
         _obj({"include_free": {"type": "boolean"}, "include_trial": {"type": "boolean"}}),
         lambda a: "Checking licences…", licences, _adoption),
    Tool("trends", "Growth over time per kind of object (Trends). Omit types for every series' first and last "
         "values; give types for recent points.",
         _obj({"types": {"type": "array", "items": {"type": "string"}, "description": "Trend type keys"},
               "weeks": {"type": "integer", "description": "How many weeks back; omit for all history kept"}}),
         lambda a: "Reading trends…", trends, _adoption),
    Tool("activity", "Microsoft 365 activity and adoption gaps: active people per workload and the gap cards, "
         "for licensed enabled members (default), all members or all users.",
         _obj({"population": {"type": "string", "enum": ["licensed_enabled", "members", "all"]}}),
         lambda a: "Checking activity…", activity, _adoption),
    Tool("power_bi", "Power BI: workspaces, items, data sources, widely shared content, duplicates and top owners; "
         "optionally workspaces matching a name.",
         _obj({"query": {"type": "string"}}), lambda a: "Looking at Power BI…", power_bi, _adoption),
    Tool("power_platform", "Power Platform: environments, apps, flows, connections, makers, custom connectors and "
         "DLP policies; optionally environments matching a name.",
         _obj({"query": {"type": "string"}}), lambda a: "Looking at Power Platform…", power_platform, _adoption),
    Tool("what_changed", "What the latest collection runs changed, per kind of object (added, removed, changed "
         "fields) with examples.",
         _obj({"object_type": {"type": "string", "description": "e.g. user, group, device; omit for all"},
               "days": {"type": "integer", "description": "Only changes recorded in the last N days"}}),
         lambda a: "Checking what changed…", what_changed, _adoption),
    Tool("data_freshness", "When data was last collected, and (for organisation-wide roles) each collector's "
         "state. Use it to say how current an answer is, or why something isn't collected.",
         _obj({"collector": {"type": "string", "description": "Part of a collector's name, to narrow it"}}),
         lambda a: "Checking data freshness…", data_freshness, _everyone),
)}


def tools_for(roles: Roles) -> list[Tool]:
    """The tools this caller may use: the only ones offered to the model."""
    return [t for t in TOOLS.values() if t.allowed(roles)]


def tool_specs(tools: list[Tool]) -> list[dict[str, Any]]:
    """Responses API function tools."""
    return [{"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
            for t in tools]


def status_label(name: str, args: dict[str, Any]) -> str:
    t = TOOLS.get(name)
    try:
        return t.label(args) if t else "Looking something up…"
    except Exception:  # noqa: BLE001 - a label must never break an answer
        return "Looking something up…"


async def run_tool(ctx: ToolContext, name: str, args: dict[str, Any], offered: set[str]) -> str:
    """Run one tool call from the model as the caller. Returns the (capped) JSON text the model sees."""
    t = TOOLS.get(name)
    if t is None or name not in offered or not t.allowed(ctx.roles):
        return compact({"error": f"There is no tool called {name} available to you."})
    if not isinstance(args, dict):
        args = {}
    params = set(inspect.signature(t.fn).parameters) - {"ctx"}
    clean = {k: v for k, v in args.items() if k in params}
    try:
        return compact(await t.fn(ctx, **clean))
    except HTTPException as exc:
        await ctx.session.rollback()
        if exc.status_code == 404:
            return compact({"error": "Not found, or not something you can see."})
        if exc.status_code == 403:
            return compact({"error": f"Not available to you: {exc.detail}"})
        return compact({"error": str(exc.detail)[:300]})
    except Exception as exc:  # noqa: BLE001 - one failed lookup shouldn't end the answer
        logger.exception("Ask tool %s failed", name)
        await ctx.session.rollback()
        return compact({"error": f"{name} failed ({type(exc).__name__})."})


# ---------------------------------------------------------------------------
# Prompt helpers: scope, starters, "Ask about this"
# ---------------------------------------------------------------------------
def role_label(roles: Roles) -> str:
    """The caller's widest role, for usage counts."""
    if roles.is_admin:
        return "admin"
    if roles.is_adoption:
        return "adoption"
    if roles.is_manager:
        return "manager"
    return "person"


def scope_sentence(roles: Roles) -> str:
    if roles.is_admin:
        return ("You can see: everything in X-Ray, organisation-wide, including administration views "
                "(concerns, apps, admin detail on people).")
    if roles.is_adoption:
        return ("You can see: organisation-wide adoption and inventory views (people, groups, Teams, sites, "
                "licences, activity, Power BI, Power Platform), but not administration views such as concerns or apps.")
    if roles.is_manager:
        return ("You can see: your own footprint and the people in your reporting line, and when data was "
                "collected; nothing organisation-wide.")
    if roles.has_person_view:
        return "You can see: your own footprint and when data was collected; nobody else's data."
    return "You can see: only when data was collected (this account has no directory identity)."


STARTERS: dict[str, list[str]] = {
    "admin": [
        "Which high-severity concerns have the most findings?",
        "Which app registrations have credentials that have expired or are expiring?",
        "Which groups have guests but no owners?",
        "What changed in the last collection run?",
        "How close are we to running out of any paid licence?",
    ],
    "adoption": [
        "How many people were active in Teams in the last report period?",
        "Which adoption gaps are the biggest?",
        "How has the number of groups changed over time?",
        "Which licences are nearly exhausted?",
        "What changed in Power BI recently?",
    ],
    "manager": [
        "Who in my team hasn't signed in for a while?",
        "Which of my direct reports own groups?",
        "What does my own Microsoft 365 footprint look like?",
        "How many devices does my team have?",
    ],
    "person": [
        "What does my Microsoft 365 footprint look like?",
        "Which groups do I own?",
        "How much OneDrive storage am I using?",
        "When was my data last collected?",
    ],
}


def starters(roles: Roles) -> list[str]:
    return list(STARTERS[role_label(roles)])


async def check_about(ctx: ToolContext, about_type: str, about_id: str) -> str:
    """Check the caller may see the object an "Ask about this" conversation is for, exactly as its page does.

    Returns its name. Raises the route's own 403/404 when they can't (or 422 for an unknown type).
    """
    oid = (about_id or "").strip()
    if not oid:
        raise HTTPException(status_code=422, detail="Give the id of the object to ask about.")
    if about_type == "user":
        from api.routers import users

        r = await call_route(users.get_user, user_id=oid, user=ctx.user, roles=ctx.roles, session=ctx.session)
        return r["user"].get("display_name") or r["user"].get("user_principal_name") or oid
    if about_type == "group":
        from api.routers import groups

        await _gate(ctx, require_adoption)
        r = await call_route(groups.get_group, group_id=oid, session=ctx.session)
        return r["group"].get("display_name") or oid
    if about_type == "site":
        from api.routers import sharepoint_overview

        await _gate(ctx, require_adoption)
        r = await call_route(sharepoint_overview.site_360, site_id=oid, session=ctx.session)
        return r["site"].get("name") or oid
    if about_type == "app":
        from api.routers import apps

        await _gate(ctx, require_admin)
        r = await call_route(apps.app_360, app_id=oid, session=ctx.session)
        return r.get("display_name") or oid
    raise HTTPException(status_code=422, detail="About must be a user, group, site or app.")


_ABOUT_TOOL = {"user": ("person", "get_person", "id", user_page), "group": ("group or team", "get_group", "id", group_page),
               "site": ("site", "get_site", "id", site_page), "app": ("app", "get_app", "app_id", app_page)}


def about_context(about_type: str | None, about_id: str | None, about_label: str | None) -> str:
    """The system-prompt lines for an "Ask about this" conversation. The tool still checks access each time."""
    if not about_type or not about_id or about_type not in _ABOUT_TOOL:
        return ""
    noun, tool, arg, page = _ABOUT_TOOL[about_type]
    return (f"This conversation is about the {noun} \"{about_label or about_id}\" (id {about_id}, page "
            f"{page(about_id)}). Unless asked otherwise, questions are about it: start with "
            f"{tool}({arg}={json.dumps(about_id)}).")


__all__ = [
    "MAX_TOOL_OUTPUT", "ROWS", "TOOLS", "Tool", "ToolContext", "about_context", "call_route", "check_about",
    "compact", "role_label", "run_tool", "scope_sentence", "search_kinds", "slim", "starters", "status_label",
    "tool_specs", "tools_for",
]
