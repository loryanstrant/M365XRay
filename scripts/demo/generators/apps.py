"""Demo rows for app registrations and service principals (issues #25, #26).

One fictional estate, built once from the seed and shared by every generator
below (``applications``, ``application_credentials``, ``application_owners``,
``application_permissions``, ``service_principals``, ``service_principal_owners``,
``service_principal_app_roles``, ``delegated_grants``, ``app_sign_in_activity``
and ``app_credential_sign_ins``):

* 14 app registrations with every credential state (expired, expiring, valid,
  none, a rotated secret), owners drawn from the shared demo people (so owner
  links open real demo User pages) and none for two of them, and the
  permissions they ask for;
* a service principal for each, four Microsoft first-party apps, ten third-party
  enterprise apps from other (fictional) tenants and three managed identities;
* application permissions and tenant-wide delegated grants with ``.All`` and
  write risk, and sign-in activity from "yesterday" to "never".

Markers: every ID is a demo GUID (``00000000-0000-0000-…``), including client
IDs, so a demo row can never be mistaken for a tenant's. Names are fictional.
The derived columns the ``apps.*`` derive steps would fill in are computed here
with the same pure functions, because demo seeding doesn't run a collection.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.app_models import (
    AppCredentialSignIn,
    Application,
    ApplicationCredential,
    ApplicationOwner,
    ApplicationPermission,
    AppSignInActivity,
    DelegatedGrant,
    ServicePrincipal,
    ServicePrincipalAppRole,
    ServicePrincipalOwner,
)
from shared.app_risk import permission_risk, publisher_kind, scopes_risk

# The Microsoft resource apps get demo client IDs too, so every demo row is marked.
# 59xx keeps them clear of the registrations (5000 + i) and other apps (51xx, 52xx).
GRAPH_APP_ID = demo_guid("app", 5901)
EXCHANGE_APP_ID = demo_guid("app", 5902)
SHAREPOINT_APP_ID = demo_guid("app", 5903)
TEAMS_APP_ID = demo_guid("app", 5904)
MICROSOFT_TENANT = "f8cdef31-a31e-4b4a-93e4-5f571e91255a"

# (name, kind) -> numbered so each demo permission has a stable demo ID.
_PERMS = [
    ("User.Read.All", "Role"), ("Mail.ReadWrite.All", "Role"), ("Directory.Read.All", "Role"),
    ("Sites.FullControl.All", "Role"), ("Files.Read.All", "Role"), ("Group.ReadWrite.All", "Role"),
    ("Calendars.Read", "Role"), ("User.Read", "Scope"), ("Mail.Read", "Scope"),
    ("Calendars.ReadWrite", "Scope"), ("offline_access", "Scope"), ("Files.ReadWrite.All", "Scope"),
    ("openid", "Scope"), ("Sites.Read.All", "Scope"),
]
_PERM_ID = {p: demo_guid("app", 30000 + i) for i, p in enumerate(_PERMS)}

_PUBLISHERS = [
    ("Fabrikam", "Fabrikam CRM"), ("Northwind Traders", "Northwind Expenses"),
    ("Tailspin Toys", "Tailspin Survey"), ("Adventure Works", "Adventure Works Learning"),
    ("Wingtip", "Wingtip Calendar Sync"), ("Fabrikam", "Fabrikam Signatures"),
    ("Northwind Traders", "Northwind Chat Bridge"), ("Litware", "Litware Backup"),
    (None, "Unverified file converter"), (None, "Free PDF tools"),
]

# name, owners, credential scenario, required permissions
_REGISTRATIONS: list[tuple[str, int, str, list[tuple[str, str]]]] = [
    ("Contoso HR sync", 2, "expiring", [("User.Read.All", "Role"), ("Mail.ReadWrite.All", "Role")]),
    ("Expense portal", 1, "certificate", [("User.Read", "Scope"), ("Mail.Read", "Scope"), ("offline_access", "Scope")]),
    ("Legacy reporting", 0, "expired", [("Directory.Read.All", "Role")]),
    ("Marketing automation", 1, "valid", [("Files.ReadWrite.All", "Scope"), ("Calendars.ReadWrite", "Scope")]),
    ("Field service app", 2, "rotated", [("User.Read", "Scope"), ("Sites.Read.All", "Scope")]),
    ("Intranet search", 1, "valid", [("Sites.FullControl.All", "Role"), ("Files.Read.All", "Role")]),
    ("Onboarding bot", 2, "expiring", [("Group.ReadWrite.All", "Role"), ("User.Read.All", "Role")]),
    ("Meeting room display", 1, "valid", [("Calendars.Read", "Role")]),
    ("Sales dashboard", 1, "certificate", [("User.Read", "Scope"), ("openid", "Scope")]),
    ("Data export job", 0, "expired", [("User.Read.All", "Role"), ("Files.Read.All", "Role")]),
    ("Helpdesk assistant", 3, "valid", [("User.Read", "Scope"), ("Mail.Read", "Scope")]),
    ("Prototype (unused)", 1, "none", [("User.Read", "Scope")]),
    ("Finance reconciliation", 2, "rotated", [("Mail.ReadWrite.All", "Role")]),
    ("Contractor portal", 1, "valid", [("User.Read", "Scope"), ("offline_access", "Scope")]),
]
_MANAGED = ["Build pipeline identity", "Automation runbook identity", "Web app identity"]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=30, second=0, microsecond=0) - timedelta(days=1)


def _credentials(app: int, scenario: str, ctx: DemoContext, rng: random.Random) -> list[dict[str, Any]]:
    now = ctx.now
    n = [0]

    def cred(kind: str, name: str, start_days: int, end_days: int) -> dict[str, Any]:
        n[0] += 1
        return {
            "application_id": demo_guid("app", app), "key_id": demo_guid("app", 20000 + app * 10 + n[0]),
            "kind": kind, "display_name": name,
            "start_date_time": now - timedelta(days=start_days),
            "end_date_time": now + timedelta(days=end_days),
            "key_type": "AsymmetricX509Cert" if kind == "certificate" else None,
            "usage": "Verify" if kind == "certificate" else None,
        }

    return {
        "expiring": [cred("secret", "Production", 330, rng.randint(6, 24))],
        "expired": [cred("secret", "Original", 800, -rng.randint(20, 200))],
        "valid": [cred("secret", "Production", 120, rng.randint(150, 600))],
        "certificate": [cred("certificate", "Signing certificate", 200, rng.randint(120, 500))],
        "rotated": [cred("secret", "Old", 700, -rng.randint(5, 60)), cred("secret", "Current", 60, 300)],
        "none": [],
    }[scenario]


def _build(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:apps")
    now, seen = ctx.now, _seen_at(ctx)
    people = ctx.tenant.people
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in (
        "applications", "credentials", "owners", "permissions", "sps", "sp_owners", "roles",
        "grants", "sign_ins", "cred_sign_ins")}
    own_tenant = ctx.tenant.tenant_id

    # --- Microsoft first-party resource apps ------------------------------
    resources: dict[str, dict[str, Any]] = {}
    for n, (name, app_id) in enumerate([
        ("Microsoft Graph", GRAPH_APP_ID), ("Office 365 Exchange Online", EXCHANGE_APP_ID),
        ("Office 365 SharePoint Online", SHAREPOINT_APP_ID), ("Microsoft Teams Services", TEAMS_APP_ID),
    ], start=1):
        sid = demo_guid("app", 2000 + n)
        resources[app_id] = {"id": sid, "app_id": app_id, "name": name}
        out["sps"].append(_sp_row(sid, app_id, name, "Application", MICROSOFT_TENANT, ctx, None))

    def sp_activity(app_id: str, days: int | None) -> None:
        if days is None:
            return
        last = now - timedelta(days=days, hours=rng.randint(0, 20))
        out["sign_ins"].append({
            "app_id": app_id, "last_sign_in_date_time": last,
            "delegated_client_last_sign_in": last if rng.random() < 0.6 else None,
            "delegated_resource_last_sign_in": None,
            "app_client_last_sign_in": last if rng.random() < 0.6 else None,
            "app_resource_last_sign_in": None,
        })

    for res in resources.values():
        sp_activity(res["app_id"], 0)

    # --- App registrations + their service principals ---------------------
    for i, (name, n_owners, scenario, perms) in enumerate(_REGISTRATIONS, start=1):
        rid, app_id, sid = demo_guid("app", i), demo_guid("app", 5000 + i), demo_guid("app", 1000 + i)
        creds = _credentials(i, scenario, ctx, rng)
        ends = [c["end_date_time"] for c in creds]
        ahead = [e for e in ends if e >= now]
        owner_people = rng.sample(people, n_owners) if n_owners else []
        perm_rows = []
        for pname, kind in perms:
            res = resources[GRAPH_APP_ID]
            is_all, is_write = permission_risk(pname)
            perm_rows.append({
                "application_id": rid, "resource_app_id": res["app_id"], "permission_id": _PERM_ID[(pname, kind)],
                "kind": kind, "permission_name": pname, "is_all": is_all, "is_write": is_write})
        out["applications"].append({
            "id": rid, "app_id": app_id, "display_name": name,
            "created_date_time": now - timedelta(days=rng.randint(60, 1400)),
            "sign_in_audience": "AzureADMultipleOrgs" if i % 5 == 0 else "AzureADMyOrg",
            "publisher_domain": ctx.tenant.domain, "verified_publisher_name": None,
            "disabled_by_microsoft": None,
            "password_credential_count": sum(1 for c in creds if c["kind"] == "secret"),
            "key_credential_count": sum(1 for c in creds if c["kind"] == "certificate"),
            "credentials_latest_expiry": max(ends) if ends else None,
            "credentials_next_expiry": min(ahead) if ahead else None,
            "owner_count": len(owner_people), "owners_collected_at": seen,
            "required_permission_count": len(perm_rows),
            "required_has_all": any(p["is_all"] for p in perm_rows),
            "required_has_write": any(p["is_write"] for p in perm_rows),
        })
        out["credentials"] += creds
        out["permissions"] += perm_rows
        out["owners"] += [{"application_id": rid, "owner_id": p.object_id, "owner_type": "user",
                           "display_name": p.display_name, "user_principal_name": p.upn}
                          for p in owner_people]
        for c in creds:
            if rng.random() < 0.8 and c["end_date_time"] >= now:
                out["cred_sign_ins"].append({
                    "id": demo_guid("app", 40000 + len(out["cred_sign_ins"])), "key_id": c["key_id"],
                    "app_id": app_id, "app_object_id": rid, "service_principal_object_id": None,
                    "resource_id": resources[GRAPH_APP_ID]["id"], "credential_origin": "application",
                    "key_type": "clientSecret" if c["kind"] == "secret" else "certificate",
                    "key_usage": "sign", "created_date_time": c["start_date_time"],
                    "expiration_date_time": c["end_date_time"],
                    "last_sign_in_date_time": now - timedelta(days=rng.randint(0, 20)),
                })
        out["sps"].append(_sp_row(sid, app_id, name, "Application", own_tenant, ctx, ends[-1] if ends else None,
                                  credential_count=len(creds)))
        out["sp_owners"] += [{"service_principal_id": sid, "owner_id": p.object_id, "owner_type": "user",
                              "display_name": p.display_name, "user_principal_name": p.upn}
                             for p in owner_people]
        # Granted: application permissions as assignments, delegated ones as a tenant-wide grant.
        for pname, kind in perms:
            if kind == "Role":
                _assignment(out, ctx, sid, resources[GRAPH_APP_ID], pname, rng)
        scopes = [p for p, k in perms if k == "Scope"]
        if scopes:
            _grant(out, sid, resources[GRAPH_APP_ID]["id"], " ".join(scopes), "AllPrincipals", None)
        sp_activity(app_id, [0, 1, 3, 9, 40, 95, 200, None][(i * 3) % 8])

    # --- Third-party enterprise apps --------------------------------------
    for j, (publisher, name) in enumerate(_PUBLISHERS, start=1):
        sid, app_id = demo_guid("app", 1100 + j), demo_guid("app", 5100 + j)
        org = demo_guid("app", 9000 + (j % 5))
        row = _sp_row(sid, app_id, name, "Application", org, ctx, None, publisher=publisher)
        out["sps"].append(row)
        owner_people = rng.sample(people, rng.choice([0, 1, 1, 2]))
        out["sp_owners"] += [{"service_principal_id": sid, "owner_id": p.object_id, "owner_type": "user",
                              "display_name": p.display_name, "user_principal_name": p.upn}
                             for p in owner_people]
        row["owner_count"], row["owners_collected_at"] = len(owner_people), seen
        pool = ["User.Read", "Mail.Read", "Calendars.ReadWrite", "offline_access", "openid"]
        if publisher is None or j % 4 == 0:
            pool += ["Files.ReadWrite.All", "Mail.Read"]
        picked = sorted(set(rng.sample(pool, rng.randint(2, min(4, len(pool))))))
        _grant(out, sid, resources[GRAPH_APP_ID]["id"], " ".join(picked),
               "AllPrincipals" if j % 3 else "Principal", None if j % 3 else rng.choice(people).object_id)
        if j % 4 == 0:
            _assignment(out, ctx, sid, resources[GRAPH_APP_ID], "Files.Read.All", rng)
        sp_activity(app_id, [2, 11, 30, 130, 400, None][j % 6])

    # --- Managed identities -----------------------------------------------
    for k, name in enumerate(_MANAGED, start=1):
        sid, app_id = demo_guid("app", 1200 + k), demo_guid("app", 5200 + k)
        out["sps"].append(_sp_row(sid, app_id, name, "ManagedIdentity", own_tenant, ctx, None))
        for pname in (["Sites.FullControl.All", "User.Read.All"], ["Group.ReadWrite.All"], ["Mail.ReadWrite.All"])[k - 1]:
            _assignment(out, ctx, sid, resources[GRAPH_APP_ID], pname, rng)
        sp_activity(app_id, [0, 4, None][k - 1])

    # --- Derived columns (what the apps.* derive steps rebuild) -----------
    for sp in out["sps"]:
        roles = [r for r in out["roles"] if r["principal_id"] == sp["id"]]
        grants = [g for g in out["grants"] if g["client_id"] == sp["id"]]
        sp["app_role_count"], sp["delegated_grant_count"] = len(roles), len(grants)
        sp["has_all_scope"] = any(r["is_all"] for r in roles) or any(g["is_all"] for g in grants)
        sp["has_write_scope"] = any(r["is_write"] for r in roles) or any(g["is_write"] for g in grants)
    return out


def _sp_row(sid: str, app_id: str, name: str, kind: str, org: str, ctx: DemoContext,
            latest: datetime | None, *, publisher: str | None = None, credential_count: int = 0) -> dict[str, Any]:
    pk = publisher_kind(org, ctx.tenant.tenant_id)
    return {
        "id": sid, "app_id": app_id, "display_name": name, "app_display_name": name,
        "service_principal_type": kind, "account_enabled": True, "app_owner_organization_id": org,
        "publisher_kind": pk, "publisher_name": None,
        "verified_publisher_name": publisher, "sign_in_audience": "AzureADMyOrg",
        "created_date_time": ctx.now - timedelta(days=500),
        "app_role_assignment_required": False, "tags": ["WindowsAzureActiveDirectoryIntegratedApp"],
        "homepage": None, "preferred_sso_mode": None, "disabled_by_microsoft": None,
        "credential_count": credential_count, "credentials_latest_expiry": latest,
        "owner_count": None if pk == "microsoft" else 0, "owners_collected_at": None if pk == "microsoft" else _seen_at(ctx),
    }


def _assignment(out, ctx: DemoContext, sid: str, resource: dict[str, Any], pname: str, rng) -> None:
    is_all, is_write = permission_risk(pname)
    out["roles"].append({
        "id": demo_guid("app", 50000 + len(out["roles"])), "principal_id": sid,
        "resource_id": resource["id"], "resource_display_name": resource["name"],
        "app_role_id": _PERM_ID[(pname, "Role")],
        "permission_name": pname, "is_all": is_all, "is_write": is_write,
        "created_date_time": ctx.now - timedelta(days=rng.randint(10, 400)),
    })


def _grant(out, client_id: str, resource_id: str, scope: str, consent: str, principal: str | None) -> None:
    is_all, is_write = scopes_risk(scope)
    out["grants"].append({
        "id": demo_guid("app", 60000 + len(out["grants"])), "client_id": client_id,
        "resource_id": resource_id, "consent_type": consent, "principal_id": principal,
        "scope": scope, "is_all": is_all, "is_write": is_write})


def _stamp(rows: list[dict[str, Any]], ctx: DemoContext) -> list[dict[str, Any]]:
    seen = _seen_at(ctx)
    return [{**r, "raw_json": {"demo": True}, "updated_at": seen} for r in rows]


@demo_generator("applications", order=50)
class ApplicationsDemo(DemoGenerator):
    model = Application

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["applications"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return Application.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("application_credentials", order=51)
class ApplicationCredentialsDemo(DemoGenerator):
    model = ApplicationCredential

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["credentials"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ApplicationCredential.application_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("application_owners", order=52)
class ApplicationOwnersDemo(DemoGenerator):
    model = ApplicationOwner

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["owners"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ApplicationOwner.application_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("application_permissions", order=53)
class ApplicationPermissionsDemo(DemoGenerator):
    model = ApplicationPermission

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["permissions"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ApplicationPermission.application_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("service_principals", order=54)
class ServicePrincipalsDemo(DemoGenerator):
    model = ServicePrincipal

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["sps"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ServicePrincipal.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("service_principal_owners", order=55)
class ServicePrincipalOwnersDemo(DemoGenerator):
    model = ServicePrincipalOwner

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["sp_owners"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ServicePrincipalOwner.service_principal_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("service_principal_app_roles", order=56)
class ServicePrincipalAppRolesDemo(DemoGenerator):
    model = ServicePrincipalAppRole

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["roles"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return ServicePrincipalAppRole.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("delegated_grants", order=57)
class DelegatedGrantsDemo(DemoGenerator):
    model = DelegatedGrant

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["grants"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return DelegatedGrant.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("app_sign_in_activity", order=58)
class AppSignInActivityDemo(DemoGenerator):
    model = AppSignInActivity

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["sign_ins"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return AppSignInActivity.app_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("app_credential_sign_ins", order=59)
class AppCredentialSignInsDemo(DemoGenerator):
    model = AppCredentialSignIn

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _stamp(_build(ctx)["cred_sign_ins"], ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return AppCredentialSignIn.id.startswith(DEMO_GUID_PREFIX)
