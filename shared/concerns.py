"""The concerns catalogue and its checks (issue #29, ``docs/plan/insights.md`` → Concerns).

One check = one pure function over one current-state row (plus a small context
where a check needs one), returning a :class:`Finding` for a failing object or
``None``. The ``concerns.build`` derive step (``worker/concerns.py``) streams the
rows from the database, runs every check whose source has been collected and
rewrites ``concerns`` wholesale; the demo data feeds the same functions.

Every check names the collectors it needs (``collectors``): a check whose
source has never been collected is **not collected**, not passing. Thresholds
come from :class:`shared.threshold_settings.Thresholds` (defaults in
``shared/thresholds.py``, editable in Settings).

Nothing here touches the database or the network.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from shared.app_risk import credential_status, soonest_expiry
from shared.bookings_naming import check_name
from shared.concerns_external_users import eval_user_in_external_channels
from shared.dates import SENTINEL_BEFORE_YEAR
from shared.guest_activity import activity_basis
from shared.powerbi_names import duplicate_models
from shared.licence_health import AT_RISK, EXHAUSTED, INACTIVE, NEARLY_EXHAUSTED, sku_health
from shared.role_activity import admin_activity, is_inactive
from shared.threshold_settings import Thresholds

HIGH, MEDIUM, LOW = "high", "medium", "low"
SEVERITIES = (HIGH, MEDIUM, LOW)
SEVERITY_RANK = {HIGH: 0, MEDIUM: 1, LOW: 2}

#: Display order of the Concerns page sections.
CATEGORIES: tuple[tuple[str, str], ...] = (
    ("apps", "Apps & access"),
    ("admin_roles", "Admin roles"),
    ("guests", "Guests"),
    ("groups", "Groups"),
    ("teams", "Teams"),
    ("devices", "Devices"),
    ("licences", "Licences"),
    ("bookings", "Bookings"),
    ("sharepoint", "SharePoint"),
    ("exchange", "Exchange"),
    ("power_bi", "Power BI"),
    ("collection", "Collection"),
)
#: A list with this many items or more is large (item counts stop at 100,000: "100,000+").
LARGE_LIST_ITEMS = 100_000
CATEGORY_LABELS = dict(CATEGORIES)
#: A collector that fails this many runs in a row is a concern.
FAILING_RUNS = 2

#: Run metric names (``run_metrics``), dimension = check ID / severity.
METRIC_CHECK = "concerns.check"
METRIC_SEVERITY = "concerns.severity"
METRIC_TOTAL = "concerns.total"


@dataclass(frozen=True)
class Finding:
    object_id: str
    object_name: str | None
    evidence: dict[str, Any] = field(default_factory=dict)
    #: Overrides the check's severity for this object.
    severity: str | None = None
    #: The object's own page in the app, when it has one.
    link: str | None = None


Evaluate = Callable[[Mapping[str, Any], Thresholds, datetime, Mapping[str, Any]], "Finding | None"]


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    category: str
    severity: str
    #: The ``concerns.object_type`` of its findings.
    object_type: str
    #: Plural noun for counts: "3 app registrations".
    object_label: str
    #: Which rows it reads (``worker/concerns.py`` has one loader per source).
    source: str
    #: Collectors that must have succeeded at least once.
    collectors: tuple[str, ...]
    #: SPA path of the list it filters (``?concern=<id>``) and that page's name.
    destination: str
    destination_label: str
    rule: Callable[[Thresholds], str]
    suggestion: str
    evaluate: Evaluate
    #: Editable threshold keys the rule uses.
    thresholds: tuple[str, ...] = ()
    phase: int = 2
    #: Set when no collected field can answer the check yet: it is registered so it shows as "Not collected"
    #: with this reason, and never raises findings.
    unavailable_reason: str | None = None


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def aware(value: Any) -> datetime | None:
    if not isinstance(value, datetime) or value.year < SENTINEL_BEFORE_YEAR:
        return None  # a minimum-date sentinel is "never", not decades stale
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def iso(value: Any) -> str | None:
    d = aware(value)
    return d.isoformat() if d else None


def days_since(value: Any, now: datetime) -> int | None:
    d = aware(value)
    return None if d is None else int((aware(now) - d).total_seconds() // 86400)


def _older_than(value: Any, now: datetime, days: int) -> bool:
    """At least ``days`` days ago (the boundary is inclusive, like the derive-step states)."""
    d = aware(value)
    return d is not None and d <= aware(now) - timedelta(days=days)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------------------
# Apps & access
# ---------------------------------------------------------------------------
def _app_link(row: Mapping[str, Any]) -> str | None:
    return f"/apps/{row['app_id']}" if row.get("app_id") else None


def _cred(row, t: Thresholds, now: datetime, want: str) -> Finding | None:
    latest = aware(row.get("credentials_latest_expiry"))
    nxt = aware(row.get("credentials_next_expiry"))
    if credential_status(latest, now=now, warn_days=t.app_credential_warn_days, next_end=nxt) != want:
        return None
    soonest = soonest_expiry(latest, nxt, now=now) if want == "expiring" else None
    n = days_since(soonest if want == "expiring" else latest, now)
    ev = {"newest_credential_end": iso(latest),
          "soonest_credential_end": iso(soonest),
          "credentials": int(row.get("password_credential_count") or 0)
          + int(row.get("key_credential_count") or 0)}
    if want == "expired":
        ev["days_since_end"] = n
    else:
        ev["days_left"] = -n if n is not None else None
    return Finding(row["id"], row.get("display_name"), ev, link=_app_link(row))


def eval_app_credential_expired(row, t, now, ctx):
    return _cred(row, t, now, "expired")


def eval_app_credential_expiring(row, t, now, ctx):
    return _cred(row, t, now, "expiring")


def eval_app_without_owners(row, t, now, ctx):
    if row.get("owner_count") != 0:  # None = owners not read: no evidence either way
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"sign_in_audience": row.get("sign_in_audience")}, link=_app_link(row))


def _third_party(row) -> bool:
    return row.get("publisher_kind") != "microsoft"


def _names(perms: Iterable[str], limit: int = 10) -> list[str]:
    return sorted(set(perms), key=str.lower)[:limit]


def eval_sp_tenant_wide(row, t, now, ctx):
    if not _third_party(row):
        return None
    perms = [p for p, is_all, _w in row.get("app_roles") or () if is_all]
    # Admin-consented delegated grants (AllPrincipals) with a .All scope reach every object
    # on behalf of any user: "delegated, all users".
    delegated = list(row.get("delegated_all") or ())
    if not perms and not delegated:
        return None
    evidence = {"permissions": _names(perms + delegated), "count": len(set(perms + delegated)),
                "publisher": row.get("publisher_kind")}
    if delegated:
        evidence["delegated_all_users"] = _names(delegated)
        evidence["access"] = "delegated, all users" if not perms else "application and delegated, all users"
    return Finding(row["id"], row.get("display_name"), evidence, link=_app_link(row))


def eval_sp_write(row, t, now, ctx):
    if not _third_party(row):
        return None
    perms = [p for p, _a, is_write in row.get("app_roles") or () if is_write]
    perms += [p for p in row.get("delegated_write") or ()]
    if not perms:
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"permissions": _names(perms), "count": len(set(perms)),
                    "publisher": row.get("publisher_kind")}, link=_app_link(row))


def eval_sp_unused(row, t, now, ctx):
    if not _third_party(row) or not ctx.get("sign_in_available"):
        return None
    if (row.get("service_principal_type") or "Application") != "Application":
        return None
    if row.get("account_enabled") is False:
        return None
    last = aware(row.get("last_sign_in_date_time"))
    days = t.app_unused_days
    if last is not None:
        if not _older_than(last, now, days):
            return None
    elif not _older_than(row.get("created_date_time"), now, days):
        return None  # never signed in, but too new to judge (or created date unknown)
    return Finding(row["id"], row.get("display_name"),
                   {"last_sign_in": iso(last), "days_since_sign_in": days_since(last, now),
                    "created": iso(row.get("created_date_time"))}, link=_app_link(row))


# ---------------------------------------------------------------------------
# Teams (issue #35)
# ---------------------------------------------------------------------------
def eval_teams_app_rsc_write(row, t, now, ctx):
    names = row.get("write_permissions") or []
    if not names:
        return None
    method = row.get("publisher") or "store"
    return Finding(
        row["id"], row.get("display_name"),
        {"permissions": _names(names), "count": len(set(names)), "teams": row.get("team_count") or 0,
         "publisher": method},
        # An app your organisation wrote or sideloaded hasn't been through Microsoft's store review.
        severity=HIGH if method != "store" else None,
        link=_app_link(row) or "/teams-apps")


# ---------------------------------------------------------------------------
# Admin roles
# ---------------------------------------------------------------------------
def _privileged(flag: Any) -> bool:
    # None: Graph didn't say (v1.0 fallback). A role whose privilege is unknown
    # counts, because missing a privileged admin is worse than one extra row.
    return flag is not False


def eval_inactive_admin(row, t, now, ctx):
    """``row``: a user with ``roles`` = [(role name, kind, privileged)] they hold."""
    roles = [r for r in row.get("roles") or () if _privileged(r[2])]
    if not roles:
        return None
    state, basis = admin_activity(row, now=now, inactive_days=t.admin_inactive_days)
    if not is_inactive(state):
        return None
    names = sorted({r[0] or "Unnamed role" for r in roles}, key=str.lower)
    return Finding(row["id"], row.get("display_name") or row.get("user_principal_name"),
                   {"state": state, "last_sign_in": iso(basis),
                    "days_since_sign_in": days_since(basis, now), "roles": names[:10],
                    "eligible_only": all(r[1] == "eligible" for r in roles)},
                   link=f"/users/{row['id']}")


def eval_permanent_privileged(row, t, now, ctx):
    if row.get("kind") != "active" or not row.get("permanent"):
        return None
    if not _privileged(row.get("is_privileged")):
        return None
    who = row.get("principal_display_name") or row.get("principal_id")
    role = row.get("role_name") or "Unnamed role"
    link = f"/users/{row['principal_id']}" if row.get("principal_type") == "user" else None
    return Finding(row["id"], f"{who} — {role}",
                   {"role": role, "principal_type": row.get("principal_type"),
                    "privileged": row.get("is_privileged"), "since": iso(row.get("start_at"))},
                   link=link)


# ---------------------------------------------------------------------------
# Guests
# ---------------------------------------------------------------------------
def _guest_basis(row) -> datetime | None:
    return activity_basis(row.get("last_successful_sign_in_date_time"),
                          row.get("last_sign_in_date_time"),
                          row.get("last_non_interactive_sign_in_date_time"))


def _guest_name(row) -> str | None:
    return row.get("display_name") or row.get("mail") or row.get("user_principal_name")


def eval_guest_never_signed_in(row, t, now, ctx):
    if row.get("sign_in_collected_at") is None or _guest_basis(row) is not None:
        return None
    invited = row.get("created_date_time")
    if not _older_than(invited, now, t.guest_never_signed_in_grace_days):
        return None
    return Finding(row["id"], _guest_name(row),
                   {"invited": iso(invited), "days_since_invited": days_since(invited, now),
                    "external_user_state": row.get("external_user_state"),
                    "domain": row.get("domain")}, link=f"/users/{row['id']}")


def eval_guest_inactive(row, t, now, ctx):
    if row.get("sign_in_collected_at") is None:
        return None
    basis = _guest_basis(row)
    if basis is None or (aware(now) - basis).total_seconds() / 86400 < t.guest_stale_days:
        return None
    return Finding(row["id"], _guest_name(row),
                   {"last_sign_in": iso(basis), "days_since_sign_in": days_since(basis, now),
                    "domain": row.get("domain")}, link=f"/users/{row['id']}")


def eval_guest_without_sponsor(row, t, now, ctx):
    if row.get("sponsor_count") != 0:  # None = sponsors not read
        return None
    return Finding(row["id"], _guest_name(row),
                   {"invited": iso(row.get("created_date_time")), "domain": row.get("domain")},
                   link=f"/users/{row['id']}")


# ---------------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------------
def eval_device_stale(row, t, now, ctx):
    last = aware(row.get("approximate_last_sign_in_date_time"))
    days = t.device_active_days
    if last is not None:
        if not _older_than(last, now, days):  # age >= days: the same line device_state draws
            return None
    elif not _older_than(row.get("registration_date_time"), now, days):
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"last_sign_in": iso(last), "days_since_sign_in": days_since(last, now),
                    "operating_system": row.get("operating_system"),
                    "account_enabled": row.get("account_enabled")})


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------
_OWNED_TYPES = ("m365", "security")


def _owner_check(row, want: int) -> Finding | None:
    if row.get("group_type") not in _OWNED_TYPES or row.get("owners_supported") is False:
        return None
    if row.get("owner_count") != want:
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"group_type": row.get("group_type"), "members": row.get("member_count"),
                    "is_team": bool(row.get("is_team"))}, link=f"/groups/{row['id']}")


def eval_group_without_owners(row, t, now, ctx):
    return _owner_check(row, 0)


def eval_group_single_owner(row, t, now, ctx):
    return _owner_check(row, 1)


def eval_group_with_guests(row, t, now, ctx):
    n = row.get("guest_count")
    if not n or n <= 0:
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"guests": n, "members": row.get("member_count"),
                    "group_type": row.get("group_type"), "visibility": row.get("visibility")},
                   link=f"/groups/{row['id']}")


# ---------------------------------------------------------------------------
# Licences
# ---------------------------------------------------------------------------
def sku_state(row, t: Thresholds):
    """Licence health with the effective thresholds (shared with the Licences page)."""
    return sku_health(row, thresholds=t)


def _licence(row, t, ctx, want: str) -> Finding | None:
    if row["sku_id"] in (ctx.get("ignored_skus") or ()):
        return None
    h = sku_state(row, t)
    if h.state != want or h.state == INACTIVE:
        return None
    return Finding(row["sku_id"], row.get("display_name") or row.get("sku_part_number"),
                   {"assigned": int(row.get("consumed_units") or 0),
                    "enabled": int(row.get("enabled_units") or 0), "available": h.available,
                    "utilisation": round(h.utilisation, 4) if h.utilisation is not None else None,
                    "reasons": list(h.reasons)})


def eval_licence_exhausted(row, t, now, ctx):
    return _licence(row, t, ctx, EXHAUSTED)


def eval_licence_nearly_exhausted(row, t, now, ctx):
    return _licence(row, t, ctx, NEARLY_EXHAUSTED)


def eval_licence_at_risk(row, t, now, ctx):
    return _licence(row, t, ctx, AT_RISK)


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------
def list_key(site_id: str, list_id: str) -> str:
    return f"{site_id}|{list_id}"


def eval_large_list(row, t, now, ctx):
    count = row.get("item_count")
    capped = bool(row.get("item_count_capped"))
    if not capped and (count is None or count < LARGE_LIST_ITEMS):
        return None
    return Finding(list_key(row["site_id"], row["id"]), row.get("display_name"),
                   {"item_count": count, "capped": capped, "site": row.get("site_name"),
                    "site_id": row["site_id"]})


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def site_link(site_id: str) -> str:
    return f"/sharepoint-sites/{quote(site_id, safe='')}"


def eval_site_stale(row, t, now, ctx):
    """A site with no activity for ``site_stale_days`` days or more (issue #47).

    OneDrive personal sites and archived sites are left out. A site that the usage report lists with no activity
    date ("Never active") or does not list at all is not judged: there is no date to age.
    """
    if row.get("is_personal_site") or row.get("archive_status"):
        return None
    last = _as_date(row.get("last_activity_date"))
    if last is None:
        return None
    days = (aware(now).date() - last).days
    if days < t.site_stale_days:
        return None
    return Finding(row["id"], row.get("display_name") or row.get("name") or row.get("web_url"),
                   {"last_activity_date": last.isoformat(), "days_since_activity": days,
                    "template": row.get("template"), "url": row.get("web_url")},
                   link=site_link(row["id"]))


#: Why "Site allows anyone links" cannot be judged yet. ``sites.sharing_capability`` holds only "On" or "Off"
#: (the admin list's ExternalSharing flag), which does not say whether anyone links are allowed.
ANYONE_LINKS_UNAVAILABLE = (
    "No collected field gives a site's precise sharing level. The admin list only says whether external sharing "
    "is on or off, which cannot tell anyone links from guest-only sharing. The check will start once a source "
    "with the level (for example SharePoint REST, which needs certificate sign-in) is collected."
)


def eval_site_anyone_links(row, t, now, ctx):
    """Never raises a finding while the sharing level is not collected (see :data:`ANYONE_LINKS_UNAVAILABLE`)."""
    return None


def eval_bookings_named_after_org(row, t, now, ctx):
    result = check_name(row.get("display_name"), ctx.get("organisation_name"),
                        ctx.get("acronyms") or ())
    if not result.named_after_organisation:
        return None
    return Finding(row["id"], row.get("display_name"),
                   {"matched": result.matched, "is_published": row.get("is_published")})


def eval_group_stale(row, t, now, ctx):
    """A Microsoft 365 group whose derived activity state is Stale (issue #39)."""
    if row.get("activity_state") != "stale":
        return None
    return Finding(
        row["group_id"], row.get("display_name"),
        {"last_activity_at": iso(row.get("last_activity_at")),
         "last_activity_source": row.get("last_activity_source"),
         "days_since_activity": days_since(row.get("last_activity_at"), now),
         "reason": row.get("activity_reason")},
        link=f"/groups/{row['group_id']}")


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------
def shared_channel_key(team_id: str, channel_id: str) -> str:
    """The concern object ID of a shared channel (channel IDs are only unique per tenant)."""
    return f"{team_id}/{channel_id}"


def eval_shared_channel_external_members(row, t, now, ctx):
    n = int(row.get("external_member_count") or 0)
    if n < t.shared_channel_external_members:
        return None
    return Finding(
        shared_channel_key(row["team_id"], row["id"]), row.get("display_name"),
        {"external_members": n, "internal_members": int(row.get("internal_member_count") or 0),
         "external_tenants": int(row.get("external_tenant_count") or 0),
         "team": row.get("team_name")},
        link="/shared-channels")


def shared_channel_rows(
    channels: Iterable[Mapping[str, Any]], members: Iterable[Mapping[str, Any]],
    teams: Mapping[str, str | None] | None = None,
) -> list[dict[str, Any]]:
    """Shared channels hosted here, each with its member split.

    ``members`` rows carry ``team_id``, ``channel_id``, ``tenant_id`` and ``is_external``.
    """
    per: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for m in members:
        if m.get("deleted_at") is None:
            per.setdefault((m["team_id"], m["channel_id"]), []).append(m)
    out = []
    for c in channels:
        if (c.get("deleted_at") is not None or c.get("membership_type") != "shared"
                or c.get("is_incoming")):
            continue
        ms = per.get((c["team_id"], c["id"]), [])
        ext = [m for m in ms if m.get("is_external")]
        out.append({**c, "external_member_count": len(ext),
                    "internal_member_count": len(ms) - len(ext),
                    "external_tenant_count": len({m.get("tenant_id") for m in ext if m.get("tenant_id")}),
                    "team_name": (teams or {}).get(c["team_id"])})
    return out


# ---------------------------------------------------------------------------
# Exchange
# ---------------------------------------------------------------------------
#: calendarPermission roles by how much they let the other person see or do.
CALENDAR_ROLE_SEVERITY = {
    "freeBusyRead": LOW,
    "limitedRead": MEDIUM,
    "read": MEDIUM,
    "write": HIGH,
    "delegateWithoutPrivateEventAccess": HIGH,
    "delegateWithPrivateEventAccess": HIGH,
    "custom": MEDIUM,
}
CALENDAR_ROLE_LABELS = {
    "none": "No access",
    "freeBusyRead": "Free/busy only",
    "limitedRead": "Free/busy, subject and location",
    "read": "Read",
    "write": "Edit",
    "delegateWithoutPrivateEventAccess": "Delegate (no private items)",
    "delegateWithPrivateEventAccess": "Delegate (with private items)",
    "custom": "Custom",
}


def calendar_permission_key(user_id: str, permission_key: str) -> str:
    """The concern object ID of a calendar grant (permission IDs repeat across calendars)."""
    return f"{user_id}/{permission_key}"


def eval_calendar_shared_externally(row, t, now, ctx):
    if not row.get("is_external") or row.get("is_default_entry"):
        return None
    role = row.get("role")
    if not role or role == "none":
        return None
    return Finding(
        calendar_permission_key(row["user_id"], row["permission_key"]),
        row.get("user_name") or row.get("user_principal_name"),
        {"shared_with": row.get("shared_with_address"), "shared_with_name": row.get("shared_with_name"),
         "domain": row.get("shared_with_domain"), "role": role,
         "role_label": CALENDAR_ROLE_LABELS.get(role, role),
         "calendar_owner": row.get("user_principal_name")},
        severity=CALENDAR_ROLE_SEVERITY.get(role, MEDIUM), link="/calendar-sharing")



# ---------------------------------------------------------------------------
# Power BI (issues #52, #162)
# ---------------------------------------------------------------------------
def eval_powerbi_published_to_web(row, t, now, ctx):
    if row.get("share_kind") != "published_to_web":
        return None
    return Finding(row["artifact_id"], row.get("display_name"),
                   {"artifact_type": row.get("artifact_type"), "shared_by": row.get("sharer_display_name"),
                    "shared_by_email": row.get("sharer_email")}, link="/power-bi?tab=shared&kind=published_to_web")


def eval_powerbi_workspace_without_admin(row, t, now, ctx):
    kind = (row.get("workspace_type") or "").lower()
    if kind.startswith("personal") or (row.get("state") or "").lower() in ("deleted", "removing"):
        return None
    if row.get("admin_users"):
        return None
    return Finding(row["id"], row.get("name"),
                   {"workspace_type": row.get("workspace_type"), "users": row.get("user_count")},
                   link=f"/power-bi/workspaces/{row['id']}")


def semantic_model_rows(models: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Only the semantic models that share a normalised full name with another (issue #162)."""
    return duplicate_models(models)


def eval_powerbi_duplicate_model(row, t, now, ctx):
    if (row.get("group_size") or 0) < 2:
        return None
    return Finding(row["id"], row.get("name"),
                   {"normalised_name": row.get("normalised_name"), "copies": row["group_size"],
                    "workspace": row.get("workspace_name"), "workspace_id": row.get("workspace_id"),
                    "owner": row.get("owner"), "created": iso(row.get("created_date_time"))},
                   link="/power-bi?tab=duplicates")


# ---------------------------------------------------------------------------
# X-Ray itself (issue #132): its own app credential and its own runs
# ---------------------------------------------------------------------------
def own_credential_state(latest: Any, *, now: datetime, warn_days: int) -> str:
    """State of X-Ray's own app registration: ``unknown`` (no end date read), ``expired``,
    ``expiring`` (ends in under ``warn_days`` days) or ``ok``."""
    end = aware(latest)
    if end is None:
        return "unknown"
    if end <= aware(now):
        return "expired"
    return "expiring" if end < aware(now) + timedelta(days=warn_days) else "ok"


def eval_own_app_credential(row, t, now, ctx):
    state = own_credential_state(row.get("credentials_latest_expiry"), now=now,
                                 warn_days=t.own_credential_warn_days)
    if state not in ("expired", "expiring"):
        return None
    end = aware(row.get("credentials_latest_expiry"))
    n = days_since(end, now)
    ev = {"state": state, "latest_credential_end": iso(end), "warn_days": t.own_credential_warn_days,
          "client_id": row.get("app_id")}
    ev["days_since_end" if state == "expired" else "days_left"] = n if state == "expired" else -n
    return Finding(row["id"], row.get("display_name"), ev, link=_app_link(row))


def eval_collector_failing(row, t, now, ctx):
    """The collector's last two finished runs both failed (skipped runs do not count)."""
    recent = list(row.get("recent_statuses") or [])[:FAILING_RUNS]
    if len(recent) < FAILING_RUNS or any(s != "failed" for s in recent):
        return None
    return Finding(row["id"], row.get("title") or row["id"],
                   {"consecutive_failures": FAILING_RUNS, "last_error": row.get("last_error"),
                    "last_started_at": iso(row.get("last_started_at"))})


def eval_collection_stale(row, t, now, ctx):
    """Runs exist, but none succeeded for ``run_stale_days`` days."""
    last = aware(row.get("last_success_at"))
    if last is not None and last > aware(now) - timedelta(days=t.run_stale_days):
        return None
    return Finding("collection", "Collection",
                   {"last_success_at": iso(last), "days_since_success": days_since(last, now),
                    "stale_days": t.run_stale_days})

# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------
APPS, SPS = "entra.applications", "entra.service_principals"
ROLES, USERS, GUESTS = "entra.role_assignments", "entra.users", "entra.guests"

CHECKS: tuple[Check, ...] = (
    Check("app_credential_expired", "App credential expired", "apps", HIGH, "application",
          "app registrations", "applications", (APPS,), "/apps", "App registrations",
          lambda t: "Every secret and certificate of the registration has ended.",
          "Add a new secret or certificate and update the app, or delete the registration if nothing uses it.",
          eval_app_credential_expired),
    Check("app_credential_expiring", "App credential expiring", "apps", MEDIUM, "application",
          "app registrations", "applications", (APPS,), "/apps", "App registrations",
          lambda t: f"The soonest-expiring secret or certificate still valid ends in under {t.app_credential_warn_days} days.",
          "Rotate the credential before it ends, then remove the old one.",
          eval_app_credential_expiring, ("app_credential_warn_days",)),
    Check("app_without_owners", "App without owners", "apps", MEDIUM, "application",
          "app registrations", "applications", (APPS,), "/apps", "App registrations",
          lambda t: "The app registration has no owners.",
          "Add at least two owners who are accountable for the app.",
          eval_app_without_owners),
    Check("sp_tenant_wide_permission", "Service principal with tenant-wide permission", "apps", HIGH,
          "service_principal", "service principals", "service_principals", (SPS,),
          "/service-principals", "Service principals",
          lambda t: "A non-Microsoft service principal holds an application permission, or an admin-consented "
                    "delegated grant for all users, ending in .All.",
          "Check the app needs access to every object; prefer a narrower permission or resource-specific consent.",
          eval_sp_tenant_wide),
    Check("sp_write_permission", "Service principal with write permission", "apps", MEDIUM,
          "service_principal", "service principals", "service_principals", (SPS,),
          "/service-principals", "Service principals",
          lambda t: "A non-Microsoft service principal holds a Write, ReadWrite or FullControl permission "
                    "(application permission, or delegated, whoever consented).",
          "Confirm the app needs to change data; remove write permissions it doesn't use.",
          eval_sp_write),
    Check("sp_unused", "Unused service principal", "apps", LOW, "service_principal",
          "service principals", "service_principals", (SPS,), "/service-principals",
          "Service principals",
          lambda t: f"A non-Microsoft application has not signed in for {t.app_unused_days} days or more.",
          "Disable it, check nobody misses it, then delete it.",
          eval_sp_unused, ("app_unused_days",)),
    Check("inactive_admin", "Inactive admin", "admin_roles", HIGH, "user", "admins",
          "admins", (ROLES, USERS), "/admin-roles", "Admin roles",
          lambda t: f"A user holding a privileged role (active or eligible) has not signed in for "
                    f"{t.admin_inactive_days} days or more, or never has.",
          "Remove the role, or make it eligible through Privileged Identity Management.",
          eval_inactive_admin, ("admin_inactive_days",)),
    Check("permanent_privileged_assignment", "Permanent privileged assignment", "admin_roles", MEDIUM,
          "role_assignment", "role assignments", "role_assignments", (ROLES,), "/admin-roles",
          "Admin roles",
          lambda t: "An active assignment to a privileged role has no end date.",
          "Make the assignment eligible (just-in-time) or give it an end date.",
          eval_permanent_privileged),
    Check("guest_never_signed_in", "Guest never signed in", "guests", LOW, "user", "guests",
          "guests", (USERS, GUESTS), "/guests", "Guests",
          lambda t: f"A guest invited {t.guest_never_signed_in_grace_days} days ago or more has never "
                    "signed in successfully.",
          "Resend the invitation if they still need access; otherwise remove the guest.",
          eval_guest_never_signed_in, ("guest_never_signed_in_grace_days",)),
    Check("guest_inactive", "Inactive guest", "guests", MEDIUM, "user", "guests", "guests",
          (USERS, GUESTS), "/guests", "Guests",
          lambda t: f"A guest's last successful sign-in was {t.guest_stale_days} days ago or more.",
          "Ask the sponsor whether access is still needed, or remove the guest (an access review can do this).",
          eval_guest_inactive, ("guest_stale_days",)),
    Check("guest_without_sponsor", "Guest without sponsor", "guests", LOW, "user", "guests",
          "guests", (GUESTS,), "/guests", "Guests",
          lambda t: "A guest has no sponsor.",
          "Add a sponsor who is accountable for the guest's access.",
          eval_guest_without_sponsor),
    Check("group_without_owners", "Group without owners", "groups", HIGH, "group", "groups",
          "groups", ("entra.groups",), "/groups", "Groups",
          lambda t: "A Microsoft 365 or security group has no owners.",
          "Add at least two owners.",
          eval_group_without_owners),
    Check("group_single_owner", "Group with a single owner", "groups", LOW, "group", "groups",
          "groups", ("entra.groups",), "/groups", "Groups",
          lambda t: "A Microsoft 365 or security group has exactly one owner.",
          "Add a second owner so the group isn't orphaned when that person leaves.",
          eval_group_single_owner),
    Check("group_with_guests", "Group with guests", "groups", LOW, "group", "groups", "groups",
          ("entra.groups",), "/groups", "Groups",
          lambda t: "A group has one or more guest members.",
          "Check the guests still need to be members and that the group holds nothing they shouldn't see.",
          eval_group_with_guests),
    Check("group_stale", "Stale group", "groups", LOW, "group", "groups", "group_activity",
          ("entra.groups", "groups.mailbox_activity"), "/group-activity", "Group activity",
          lambda t: f"A Microsoft 365 group has had no activity (mail, files, Viva Engage, Planner, "
                    f"channels) for {t.group_inactive_days} days.",
          "Ask the owners whether the group is still needed, then archive it, set an expiration "
          "policy or delete it.",
          eval_group_stale, ("group_inactive_days",), 3),
    Check("shared_channel_external_members", "Shared channel with external members", "teams", MEDIUM,
          "channel", "shared channels", "shared_channels", ("teams.shared_channels",),
          "/shared-channels", "Shared channels",
          lambda t: f"A shared channel hosted here has {t.shared_channel_external_members} or more "
                    "members from other tenants.",
          "Check the people from other tenants still need access to the channel, and that the "
          "partner tenants are ones you trust.",
          eval_shared_channel_external_members, ("shared_channel_external_members",), 3),
    Check("user_in_external_channels", "People in external shared channels", "teams", LOW, "user",
          "people", "external_user_profiles", ("teams.external_tenants",),
          "/shared-channels", "Shared channels",
          lambda t: "A person in this organisation has shared their profile with at least one other tenant "
                    "(B2B direct connect, which shared channels use). One finding per person, with the number "
                    "of partner tenants.",
          "Check the person still needs to work with those tenants, and that the partner tenants are ones "
          "you trust.",
          eval_user_in_external_channels, (), 6),
    Check("teams_app_rsc_write", "Teams app that can change team content", "teams", MEDIUM,
          "teams_app", "Teams apps", "teams_apps", ("teams.installed_apps",), "/teams-apps",
          "Teams apps and permissions",
          lambda t: "A Teams app holds a resource-specific consent permission that can create, "
                    "change, send or delete content in at least one team. Apps from your own "
                    "organisation or sideloaded are high severity.",
          "Check the app is still needed in those teams and that the permissions match what it does; "
          "uninstall it from teams that don't use it.",
          eval_teams_app_rsc_write, phase=3),
    Check("device_stale", "Stale device", "devices", LOW, "device", "devices", "devices",
          ("entra.devices",), "/devices", "Devices",
          lambda t: f"A device has not signed in for {t.device_active_days} days or more.",
          "Disable the device object, then delete it after a grace period.",
          eval_device_stale, ("device_active_days",)),
    Check("licence_exhausted", "Licence exhausted", "licences", HIGH, "licence_sku", "licences",
          "licence_skus", ("licences.skus",), "/licences", "Licences",
          lambda t: "Every enabled unit is assigned (or more are assigned than enabled).",
          "Buy more licences or reclaim unused ones before the next joiner needs one.",
          eval_licence_exhausted),
    Check("licence_nearly_exhausted", "Licence nearly exhausted", "licences", MEDIUM, "licence_sku",
          "licences", "licence_skus", ("licences.skus",), "/licences", "Licences",
          lambda t: f"{t.licence_nearly_exhausted_percent}% or more of the enabled units are assigned, or "
                    f"{t.licence_nearly_exhausted_seats_left} or fewer are left (once half are assigned).",
          "Plan a purchase or reclaim licences from leavers and inactive users.",
          eval_licence_nearly_exhausted,
          ("licence_nearly_exhausted_percent", "licence_nearly_exhausted_seats_left")),
    Check("licence_at_risk", "Licence at risk", "licences", LOW, "licence_sku", "licences",
          "licence_skus", ("licences.skus",), "/licences", "Licences",
          lambda t: f"{t.licence_at_risk_percent}% or more of the enabled units are assigned, "
                    f"{t.licence_at_risk_seats_left} or fewer are left, or units are suspended, "
                    "in warning or locked out.",
          "Check the subscription's renewal and the seats left.",
          eval_licence_at_risk, ("licence_at_risk_percent", "licence_at_risk_seats_left")),
    Check("calendar_shared_externally", "Calendar shared outside the organisation", "exchange", MEDIUM,
          "calendar_permission", "calendar grants", "calendar_sharing",
          ("exchange.calendar_permissions",), "/calendar-sharing", "Calendar sharing",
          lambda t: "A person's primary calendar is shared with someone outside the organisation "
                    "(an address that isn't in the tenant or one of its verified domains). Free/busy "
                    "only is low, subject and location or read is medium, edit or delegate is high.",
          "Check the person outside still needs to see the calendar, and remove the permission "
          "from Outlook (or Set-MailboxFolderPermission) if they don't.",
          eval_calendar_shared_externally, (), 4),
    Check("bookings_named_after_organisation", "Bookings calendar named after the organisation",
          "bookings", LOW, "bookings_business", "Bookings calendars", "bookings",
          ("bookings.businesses",), "/bookings", "Bookings",
          lambda t: "The calendar's name contains the organisation's name or a configured acronym.",
          "Rename the calendar after the service it offers, so people can tell calendars apart.",
          eval_bookings_named_after_org),
    Check("large_list", "Large list", "sharepoint", LOW, "site_list", "SharePoint lists", "site_lists",
          ("sharepoint.lists",), "/sharepoint-lists", "SharePoint lists",
          lambda t: f"A list holds {LARGE_LIST_ITEMS:,} items or more (counting stops there). Document libraries are not checked.",
          "Check the list's views filter on indexed columns, and archive or split old items "
          "before it hits SharePoint's list view threshold and sync limits.",
          eval_large_list, phase=4),
    Check("site_stale", "Stale SharePoint site", "sharepoint", LOW, "site", "SharePoint sites", "sites",
          ("sharepoint.sites",), "/sharepoint-sites", "SharePoint sites",
          lambda t: f"A SharePoint site (not OneDrive, not archived) has had no activity for "
                    f"{t.site_stale_days} days or more, from the usage report.",
          "Ask the owner whether the site is still needed, then archive or delete it.",
          eval_site_stale, ("site_stale_days",), 6),
    Check("site_anyone_links", "Site allows anyone links", "sharepoint", MEDIUM, "site",
          "SharePoint sites", "site_sharing", ("sharepoint.sites",), "/sharepoint-sites",
          "SharePoint sites",
          lambda t: "A site's sharing level allows links that anyone can use without signing in. "
                    "Not collected: the sharing level is not available yet.",
          "Lower the site's sharing level to new and existing guests or less, unless anyone links are needed.",
          eval_site_anyone_links, (), 6, ANYONE_LINKS_UNAVAILABLE),
    Check("powerbi_published_to_web", "Power BI item published to the web", "power_bi", HIGH,
          "powerbi_item", "Power BI items", "powerbi_widely_shared", ("powerbi.widely_shared",),
          "/power-bi", "Power BI",
          lambda t: "A Power BI report is published to the web: anyone with the link can open it without "
                    "signing in.",
          "Check the report holds nothing sensitive, then remove the publish-to-web link in the "
          "Power BI admin portal.",
          eval_powerbi_published_to_web, phase=5),
    Check("powerbi_workspace_without_admin", "Power BI workspace without admin users", "power_bi", MEDIUM,
          "powerbi_workspace", "Power BI workspaces", "powerbi_workspaces", ("powerbi.inventory",),
          "/power-bi", "Power BI",
          lambda t: "A shared (not personal) Power BI workspace has no user with the Admin role, so nobody "
                    "is accountable for it.",
          "Give the workspace at least one named administrator.",
          eval_powerbi_workspace_without_admin, phase=5),
    Check("powerbi_duplicate_models", "Duplicate semantic models", "power_bi", LOW,
          "powerbi_item", "semantic models", "powerbi_models", ("powerbi.inventory",),
          "/power-bi", "Power BI",
          lambda t: "Two or more semantic models have the same name after trimming, ignoring case and "
                    "removing copy suffixes such as \" (1)\" and \" - Copy\". One finding per model.",
          "Keep one certified model, point the reports at it and delete the copies.",
          eval_powerbi_duplicate_model, phase=5),
    Check("own_app_credential", "X-Ray's own app credential ending", "apps", HIGH, "application",
          "app registrations", "own_app", (APPS,), "/admin-overview", "Admin overview",
          lambda t: f"The newest secret or certificate of the app registration X-Ray collects with "
                    f"(matched on the configured client ID) ends in under {t.own_credential_warn_days} days, "
                    "or has ended. Every collector fails once it does.",
          "Add a new client secret or certificate to the app registration, then enter it in Settings.",
          eval_own_app_credential, ("own_credential_warn_days",), 5),
    Check("collector_failing", "Collector failing", "collection", MEDIUM, "collector",
          "collectors", "runs_collectors", (), "/run-history", "Run history",
          lambda t: f"The collector's last {FAILING_RUNS} finished runs both failed (skipped runs are ignored).",
          "Open Run history for the error. A missing permission or an expired secret is the usual cause.",
          eval_collector_failing, (), 5),
    Check("collection_stale", "No recent successful run", "collection", HIGH, "collection",
          "collections", "runs_overall", (), "/run-history", "Run history",
          lambda t: f"Collector runs exist, but none succeeded in the last {t.run_stale_days} days.",
          "Check the schedule is running and that the app registration's credentials are valid.",
          eval_collection_stale, ("run_stale_days",), 5),
)
CHECKS_BY_ID = {c.id: c for c in CHECKS}


def run_check(
    check: Check, rows: Iterable[Mapping[str, Any]], t: Thresholds, now: datetime,
    ctx: Mapping[str, Any] | None = None,
) -> list[Finding]:
    """Every finding of one check over ``rows`` (sorted by name, then ID)."""
    ctx = ctx or {}
    out = [f for f in (check.evaluate(r, t, now, ctx) for r in rows) if f is not None]
    out.sort(key=lambda f: ((f.object_name or "").lower(), f.object_id))
    return out


def severity_of(check: Check, finding: Finding) -> str:
    return finding.severity or check.severity


def check_view(check: Check, t: Thresholds) -> dict[str, Any]:
    """The catalogue part of a check, as the API returns it."""
    return {
        "id": check.id, "title": check.title, "category": check.category,
        "category_label": CATEGORY_LABELS[check.category], "severity": check.severity,
        "object_type": check.object_type, "object_label": check.object_label,
        "rule": check.rule(t), "suggestion": check.suggestion,
        "destination": {"path": check.destination, "label": check.destination_label},
        "thresholds": list(check.thresholds), "collectors": list(check.collectors),
        "phase": check.phase, "unavailable_reason": check.unavailable_reason,
    }


# ---------------------------------------------------------------------------
# Row builders: joined rows for the checks that need more than one table.
# Pure, so the derive step and the demo data build them the same way.
# ---------------------------------------------------------------------------
def sp_rows(
    sps: Iterable[Mapping[str, Any]],
    app_roles: Iterable[Mapping[str, Any]],
    delegated_grants: Iterable[Mapping[str, Any]],
    last_sign_ins: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Service principals with ``app_roles`` = [(name, is_all, is_write)], the
    write scopes of their tenant-wide delegated grants and their last sign-in
    (``last_sign_ins``: appId → datetime)."""
    roles: dict[str, list[tuple[str, bool, bool]]] = {}
    for r in app_roles:
        if r.get("deleted_at") is not None:
            continue
        name = r.get("permission_name") or r.get("app_role_id") or "Unnamed permission"
        roles.setdefault(r["principal_id"], []).append(
            (name, bool(r.get("is_all")), bool(r.get("is_write"))))
    writes: dict[str, list[str]] = {}
    all_users: dict[str, list[str]] = {}
    from shared.app_risk import permission_risk, split_scopes

    for g in delegated_grants:
        if g.get("deleted_at") is not None:
            continue  # any consent type: a grant to one user is still a granted permission
        scopes = split_scopes(g.get("scope"))
        names = [s for s in scopes if permission_risk(s)[1]]
        if names:
            writes.setdefault(g["client_id"], []).extend(names)
        if g.get("consent_type") == "AllPrincipals":
            wide = [s for s in scopes if permission_risk(s)[0]]
            if wide:
                all_users.setdefault(g["client_id"], []).extend(wide)
    out = []
    for sp in sps:
        if sp.get("deleted_at") is not None:
            continue
        out.append({**sp, "app_roles": roles.get(sp["id"], []),
                    "delegated_write": writes.get(sp["id"], []),
                    "delegated_all": all_users.get(sp["id"], []),
                    "last_sign_in_date_time": last_sign_ins.get(sp.get("app_id"))})
    return out


def assignment_rows(
    assignments: Iterable[Mapping[str, Any]], definitions: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Current role assignments with their role's name and privilege flag."""
    defs = {d["id"]: d for d in definitions if d.get("deleted_at") is None}
    out = []
    for a in assignments:
        if a.get("deleted_at") is not None:
            continue
        d = defs.get(a.get("role_definition_id")) or {}
        out.append({**a, "role_name": d.get("display_name"), "is_privileged": d.get("is_privileged")})
    return out


def admin_rows(
    assignments: Iterable[Mapping[str, Any]],
    definitions: Iterable[Mapping[str, Any]],
    users: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Users holding a role (directly), each with ``roles`` = [(role name, kind, privileged)].

    A holder missing from ``users`` gets no sign-in data, so ``admin_activity``
    calls them ``unknown`` and they are not flagged.
    """
    held: dict[str, list[tuple[str | None, str, Any]]] = {}
    for a in assignment_rows(assignments, definitions):
        if a.get("principal_type") != "user":
            continue
        held.setdefault(a["principal_id"], []).append(
            (a.get("role_name"), a.get("kind"), a.get("is_privileged")))
    out = []
    for uid, roles in held.items():
        u = users.get(uid)
        if u is None or u.get("deleted_at") is not None:
            continue
        out.append({**u, "id": uid, "roles": roles})
    return out


def guest_rows(
    users: Iterable[Mapping[str, Any]], guests: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Current guests (``users.user_type = Guest``) with their ``guests`` columns."""
    out = []
    for u in users:
        if str(u.get("user_type") or "").strip().lower() != "guest" or u.get("deleted_at") is not None:
            continue
        g = guests.get(u["id"]) or {}
        out.append({**u, "domain": g.get("domain"), "sponsor_count": g.get("sponsor_count")})
    return out


def teams_app_rows(
    apps: Iterable[Mapping[str, Any]],
    sideloaded: Iterable[Mapping[str, Any]],
    grants: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Teams apps with the write permissions they hold in teams.

    ``apps`` are catalogue rows (``teams_apps``), ``sideloaded`` the installs whose app
    is not in the catalogue (each with ``teams_app_id``, ``display_name``,
    ``azure_ad_app_id``), and ``grants`` the resource-specific consent grants
    (``client_app_id``, ``team_id``, ``permission``, ``is_write``). An app joins its
    grants through its Entra application (client) ID; one without cannot be judged.
    """
    held: dict[str, dict[str, set[str]]] = {}
    for g in grants:
        if g.get("deleted_at") is not None or not g.get("is_write") or not g.get("client_app_id"):
            continue
        slot = held.setdefault(g["client_app_id"], {"names": set(), "teams": set()})
        slot["names"].add(g.get("permission") or "Unnamed permission")
        slot["teams"].add(g.get("team_id"))
    from shared.teams_apps import publisher

    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(app_id: str, name: str | None, method: Any, client: str | None) -> None:
        if app_id in seen:
            return
        seen.add(app_id)
        slot = held.get(client or "")
        out.append({
            "id": app_id, "display_name": name, "publisher": publisher(method),
            "azure_ad_app_id": client, "app_id": client,
            "write_permissions": sorted(slot["names"]) if slot else [],
            "team_count": len(slot["teams"]) if slot else 0,
        })

    for a in apps:
        if a.get("deleted_at") is None:
            add(a["id"], a.get("display_name"), a.get("distribution_method"), a.get("azure_ad_app_id"))
    for i in sideloaded:
        if i.get("deleted_at") is None and i.get("teams_app_id"):
            add(i["teams_app_id"], i.get("display_name"), "sideloaded", i.get("azure_ad_app_id"))
    return out
