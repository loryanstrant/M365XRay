"""Concerns engine, pure layer (issue #29): every check, the row builders and the thresholds."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared import concerns as C
from shared.threshold_settings import DEFAULTS, describe, effective, validate
from shared.thresholds import EDITABLE

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def ids(check_id, rows, t=DEFAULTS, ctx=None):
    return [f.object_id for f in C.run_check(C.CHECKS_BY_ID[check_id], rows, t, NOW, ctx or {})]


def test_catalogue_is_complete_and_consistent():
    keys = {s.key for s in EDITABLE}
    assert len(C.CHECKS) == len(C.CHECKS_BY_ID) == 30
    cats = {c for c, _ in C.CATEGORIES}
    for check in C.CHECKS:
        assert check.category in cats and check.severity in C.SEVERITIES
        assert set(check.thresholds) <= keys
        assert (check.collectors or check.source.startswith("runs_")) and check.destination.startswith("/")
        view = C.check_view(check, DEFAULTS)
        assert view["rule"] and view["suggestion"] and view["category_label"]


def test_app_credentials_judged_on_the_newest_end_date():
    rows = [
        {"id": "expired", "app_id": "a1", "display_name": "B", "credentials_latest_expiry": ago(3)},
        {"id": "soon", "app_id": "a2", "display_name": "A", "credentials_latest_expiry": ago(-10)},
        {"id": "fine", "display_name": "C", "credentials_latest_expiry": ago(-200)},
        {"id": "none", "display_name": "D", "credentials_latest_expiry": None},
    ]
    assert ids("app_credential_expired", rows) == ["expired"]
    assert ids("app_credential_expiring", rows) == ["soon"]
    f = C.run_check(C.CHECKS_BY_ID["app_credential_expiring"], rows, DEFAULTS, NOW)[0]
    assert f.evidence["days_left"] == 10 and f.link == "/apps/a2"
    # An edited warning window catches the 200-day one.
    assert ids("app_credential_expiring", rows, effective({"app_credential_warn_days": 365})) == ["soon", "fine"]


def test_app_without_owners_ignores_unread_owners():
    rows = [{"id": "x", "owner_count": 0}, {"id": "y", "owner_count": None}, {"id": "z", "owner_count": 2}]
    assert ids("app_without_owners", rows) == ["x"]


def _sp(i, kind="other_tenant", **kw):
    return {"id": i, "app_id": f"app-{i}", "display_name": i, "publisher_kind": kind,
            "service_principal_type": "Application", "account_enabled": True,
            "created_date_time": ago(400), **kw}


def test_service_principal_permission_checks_skip_microsoft():
    sps = [_sp("all"), _sp("write"), _sp("ms", "microsoft"), _sp("clean"), _sp("deleg"),
           _sp("readall"), _sp("oneuser"), _sp("msdeleg", "microsoft")]
    roles = [
        {"principal_id": "all", "permission_name": "User.Read.All", "is_all": True, "is_write": False},
        {"principal_id": "write", "permission_name": "Mail.ReadWrite", "is_all": False, "is_write": True},
        {"principal_id": "ms", "permission_name": "Directory.ReadWrite.All", "is_all": True, "is_write": True},
        {"principal_id": "clean", "permission_name": "Gone.All", "is_all": True, "is_write": False,
         "deleted_at": NOW},
    ]
    grants = [
        {"client_id": "deleg", "scope": "openid Files.ReadWrite.All", "consent_type": "AllPrincipals"},
        {"client_id": "clean", "scope": "Mail.ReadWrite", "consent_type": "Principal"},
        # Read-only .All, admin-consented for everyone: tenant-wide reach on behalf of any user.
        {"client_id": "readall", "scope": "openid Sites.Read.All", "consent_type": "AllPrincipals"},
        # Read-only .All consented by one user, and a Microsoft app: not flagged.
        {"client_id": "oneuser", "scope": "Sites.Read.All", "consent_type": "Principal"},
        {"client_id": "msdeleg", "scope": "Sites.Read.All", "consent_type": "AllPrincipals"},
    ]
    rows = C.sp_rows(sps, roles, grants, {})
    assert ids("sp_tenant_wide_permission", rows) == ["all", "deleg", "readall"]
    found = {f.object_id: f for f in
             C.run_check(C.CHECKS_BY_ID["sp_tenant_wide_permission"], rows, DEFAULTS, NOW)}
    assert found["readall"].evidence["permissions"] == ["Sites.Read.All"]
    assert found["readall"].evidence["access"] == "delegated, all users"
    assert "delegated_all_users" not in found["all"].evidence
    # Every grant counts, whoever consented: "clean" holds a per-user (Principal) write scope.
    assert ids("sp_write_permission", rows) == ["clean", "deleg", "write"]
    f = C.run_check(C.CHECKS_BY_ID["sp_write_permission"], rows, DEFAULTS, NOW)[1]
    assert f.evidence["permissions"] == ["Files.ReadWrite.All"]


def test_unused_service_principal_needs_sign_in_data():
    sps = [_sp("old"), _sp("recent"), _sp("never"), _sp("new-never", created_date_time=ago(5)),
           _sp("ms-old", "microsoft"), _sp("mi", service_principal_type="ManagedIdentity"),
           _sp("off", account_enabled=False)]
    sign_ins = {"app-old": ago(120), "app-recent": ago(3), "app-ms-old": ago(500),
                "app-mi": ago(500), "app-off": ago(500)}
    rows = C.sp_rows(sps, [], [], sign_ins)
    assert ids("sp_unused", rows, ctx={"sign_in_available": True}) == ["never", "old"]
    assert ids("sp_unused", rows, ctx={"sign_in_available": False}) == []
    assert ids("sp_unused", rows, effective({"app_unused_days": 200}),
               ctx={"sign_in_available": True}) == ["never"]


def _u(uid, days, collected=True, **kw):
    return {"id": uid, "display_name": uid, "sign_in_collected_at": NOW if collected else None,
            "last_successful_sign_in_date_time": None if days is None else ago(days), **kw}


def test_inactive_admin_and_permanent_privileged():
    defs = [{"id": "ga", "display_name": "Global Administrator", "is_privileged": True},
            {"id": "gr", "display_name": "Global Reader", "is_privileged": False},
            {"id": "x", "display_name": "Unknown role", "is_privileged": None}]
    a = lambda i, role, pid, kind="active", permanent=True, ptype="user": {  # noqa: E731
        "id": i, "kind": kind, "role_definition_id": role, "principal_id": pid,
        "principal_type": ptype, "permanent": permanent, "principal_display_name": pid}
    assignments = [a("1", "ga", "old"), a("2", "gr", "reader-old"), a("3", "ga", "fresh"),
                   a("4", "x", "never", kind="eligible", permanent=False), a("5", "ga", "nodata"),
                   a("6", "ga", "sp", ptype="servicePrincipal"),
                   a("7", "ga", "fresh", kind="eligible", permanent=True)]
    users = {u["id"]: u for u in [_u("old", 200), _u("reader-old", 200), _u("fresh", 2),
                                  _u("never", None), _u("nodata", None, collected=False)]}
    admins = C.admin_rows(assignments, defs, users)
    assert ids("inactive_admin", admins) == ["never", "old"]
    f = {x.object_id: x for x in C.run_check(C.CHECKS_BY_ID["inactive_admin"], admins, DEFAULTS, NOW)}
    assert f["never"].evidence["eligible_only"] is True and f["old"].link == "/users/old"
    rows = C.assignment_rows(assignments, defs)
    # Active, permanent, privileged (or unknown): not the reader, not the eligible ones.
    assert sorted(ids("permanent_privileged_assignment", rows)) == ["1", "3", "5", "6"]


def test_guest_checks():
    users = [
        _u("never-old", None, user_type="Guest", created_date_time=ago(60)),
        _u("never-new", None, user_type="Guest", created_date_time=ago(5)),
        _u("stale", 400, user_type="Guest", created_date_time=ago(900)),
        _u("ok", 10, user_type="Guest", created_date_time=ago(900)),
        _u("nodata", None, collected=False, user_type="Guest", created_date_time=ago(900)),
        _u("member", None, user_type="Member", created_date_time=ago(900)),
    ]
    guests = {"never-old": {"sponsor_count": 0, "domain": "fabrikam.example"},
              "ok": {"sponsor_count": 2}, "stale": {"sponsor_count": None}}
    rows = C.guest_rows(users, guests)
    assert {r["id"] for r in rows} == {"never-old", "never-new", "stale", "ok", "nodata"}
    assert ids("guest_never_signed_in", rows) == ["never-old"]
    assert ids("guest_inactive", rows) == ["stale"]
    assert ids("guest_without_sponsor", rows) == ["never-old"]
    assert ids("guest_inactive", rows, effective({"guest_stale_days": 500, "guest_active_days": 90})) == []


def test_stale_device():
    rows = [
        {"id": "old", "display_name": "B", "approximate_last_sign_in_date_time": ago(100)},
        {"id": "new", "display_name": "A", "approximate_last_sign_in_date_time": ago(10)},
        {"id": "never-old", "display_name": "C", "registration_date_time": ago(300)},
        {"id": "never-new", "display_name": "D", "registration_date_time": ago(3)},
    ]
    assert ids("device_stale", rows) == ["old", "never-old"]


def test_group_checks():
    rows = [
        {"id": "a", "display_name": "A", "group_type": "m365", "owner_count": 0, "guest_count": 3},
        {"id": "b", "display_name": "B", "group_type": "security", "owner_count": 1, "guest_count": 0},
        {"id": "c", "display_name": "C", "group_type": "distribution", "owner_count": 0,
         "owners_supported": False, "guest_count": None},
        {"id": "d", "display_name": "D", "group_type": "m365", "owner_count": None},
    ]
    assert ids("group_without_owners", rows) == ["a"]
    assert ids("group_single_owner", rows) == ["b"]
    assert ids("group_with_guests", rows) == ["a"]


def test_licence_checks_follow_licence_health_and_skip_ignored():
    sku = lambda i, consumed, enabled, **kw: {"sku_id": i, "display_name": i,  # noqa: E731
                                              "consumed_units": consumed, "enabled_units": enabled, **kw}
    rows = [sku("full", 10, 10), sku("ninety", 91, 100), sku("eighty", 80, 100), sku("low", 10, 100),
            sku("ignored", 10, 10), sku("warn", 1, 100, warning_units=5)]
    ctx = {"ignored_skus": {"ignored"}}
    assert ids("licence_exhausted", rows, ctx=ctx) == ["full"]
    assert ids("licence_nearly_exhausted", rows, ctx=ctx) == ["ninety"]
    assert ids("licence_at_risk", rows, ctx=ctx) == ["eighty", "warn"]
    edited = effective({"licence_at_risk_percent": 85})
    assert ids("licence_at_risk", rows, edited, ctx=ctx) == ["warn"]


def test_large_list_uses_the_capped_flag_and_the_100000_line():
    rows = [
        {"site_id": "s", "id": "capped", "display_name": "A", "item_count": 100_000, "item_count_capped": True},
        {"site_id": "s", "id": "exact", "display_name": "B", "item_count": 100_000, "item_count_capped": False},
        {"site_id": "s", "id": "small", "display_name": "C", "item_count": 99_999, "item_count_capped": False},
        {"site_id": "s", "id": "uncounted", "display_name": "D", "item_count": None},
    ]
    assert ids("large_list", rows) == ["s|capped", "s|exact"]
    f = C.run_check(C.CHECKS_BY_ID["large_list"], rows, DEFAULTS, NOW)[0]
    assert f.evidence["capped"] is True and f.evidence["item_count"] == 100_000


def test_bookings_named_after_organisation():
    rows = [{"id": "1", "display_name": "Contoso bookings"}, {"id": "2", "display_name": "IT help desk"},
            {"id": "3", "display_name": "Fitness classes"}]
    ctx = {"organisation_name": "Contoso Pty Ltd", "acronyms": ["IT"]}
    assert ids("bookings_named_after_organisation", rows, ctx=ctx) == ["1", "2"]


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
def test_effective_ignores_bad_overrides():
    t = effective({"app_unused_days": 120, "nonsense": 4, "admin_inactive_days": "x",
                   "guest_active_days": 99999})
    assert t.app_unused_days == 120 and t.admin_inactive_days == DEFAULTS.admin_inactive_days
    assert t.guest_active_days == DEFAULTS.guest_active_days
    # A stored pair out of order falls back to the defaults for that pair.
    t = effective({"licence_at_risk_percent": 95, "licence_nearly_exhausted_percent": 90})
    assert (t.licence_at_risk_percent, t.licence_nearly_exhausted_percent) == (75, 90)


def test_validate_stores_only_differences_and_resets():
    stored = validate(None, {"app_unused_days": 120, "admin_inactive_days": 90})
    assert stored == {"app_unused_days": 120}
    assert validate(stored, {"app_unused_days": None}) == {}
    with pytest.raises(ValueError, match="between"):
        validate(None, {"app_unused_days": 1})
    with pytest.raises(ValueError, match="Unknown"):
        validate(None, {"nope": 3})
    with pytest.raises(ValueError, match="whole number"):
        validate(None, {"app_unused_days": 1.5})
    with pytest.raises(ValueError, match="higher share"):
        validate(None, {"licence_at_risk_percent": 95})
    # Seats left may be equal.
    assert validate(None, {"licence_at_risk_seats_left": 2}) == {"licence_at_risk_seats_left": 2}


def test_describe_lists_every_editable_threshold():
    d = describe(effective({"app_unused_days": 120}))
    assert len(d) == len(EDITABLE)
    row = next(r for r in d if r["key"] == "app_unused_days")
    assert (row["value"], row["default"], row["unit"]) == (120, 90, "days")
