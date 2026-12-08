"""Demo rows for ``users`` and ``user_licences`` (collector ``entra.users``).

Members are the shared demo tenant's people (``scripts/demo/tenant.py``), with
its manager tree, so every page shows the same "Demo User 001". A handful of
guests from reserved ``.example`` partner domains are added. Some accounts are
disabled, some have never signed in, some haven't for months, so the filters
have something to find.

Licences use demo SKU IDs ``demo_guid("sku", 1..3)``; the ``licence_skus`` demo
generator (issue #13) is expected to use the same numbers.

Markers: user IDs and licence user IDs start with the demo GUID prefix.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.models import User, UserLicence

#: Demo SKU numbers: 1 = the "E5-like" suite, 2 = frontline, 3 = add-on.
DEMO_SKUS = {1: "Demo Enterprise E5", 2: "Demo Frontline F3", 3: "Demo Audio Conferencing"}
#: A demo group the frontline licence is inherited from.
DEMO_LICENCE_GROUP = demo_guid("group", 900)
GUEST_DOMAINS = ["fabrikam-demo.example", "northwind-demo.example", "tailspin-demo.example",
                 "adatum-demo.example", "woodgrove-demo.example", "litware-demo.example",
                 "proseware-demo.example"]
#: Issue #16: enough guests for the Guests page's domain chart and every activity state.
GUESTS = 42


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _sign_ins(rng: random.Random, now: datetime) -> tuple[datetime | None, ...]:
    """(interactive, non-interactive, successful) — mostly recent, some stale, a few never."""
    roll = rng.random()
    if roll < 0.06:
        return None, None, None
    days = rng.randint(0, 6) if roll < 0.75 else rng.randint(31, 400)
    last = now - timedelta(days=days, hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
    non = last + timedelta(hours=rng.randint(1, 30)) if rng.random() < 0.8 else None
    if non is not None and non > now:
        non = now - timedelta(minutes=5)
    ok = max(v for v in (last, non) if v is not None)
    return last, non, ok


def _guest_sign_ins(rng: random.Random, now: datetime,
                    invited: datetime) -> tuple[datetime | None, ...]:
    """Guests: a spread of active, inactive, stale and never signed in (issue #16)."""
    roll = rng.random()
    if roll < 0.12:
        return None, None, None
    age = max(1, (now - invited).days)
    if roll < 0.55:
        days = rng.randint(0, min(age, 80))
    elif roll < 0.8:
        days = rng.randint(min(age, 95), max(min(age, 95), min(age, 360)))
    else:
        days = rng.randint(min(age, 370), max(min(age, 370), age))
    last = now - timedelta(days=days, hours=rng.randint(0, 23))
    return last, None, last


def demo_users(rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
    """Users and guests, as ``users`` rows (shared by both generators below)."""
    seen = _seen_at(ctx)
    created_base = datetime(2019, 4, 1, tzinfo=timezone.utc)
    rows: list[dict[str, Any]] = []
    for p in ctx.tenant.people:
        frontline = p.job_title.endswith("Specialist") and p.department == "Operations"
        skus = [2] if frontline else [1]
        if p.department in ("Sales", "Marketing") and rng.random() < 0.5:
            skus.append(3)
        if rng.random() < 0.04:
            skus = []  # an unlicensed account
        enabled = rng.random() > 0.05
        last, non, ok = _sign_ins(rng, ctx.now)
        rows.append({
            "id": p.object_id,
            "user_principal_name": p.upn,
            "mail": p.mail,
            "display_name": p.display_name,
            "given_name": p.given_name,
            "surname": p.surname,
            "user_type": "Member",
            "account_enabled": enabled,
            "job_title": p.job_title,
            "department": p.department,
            "company_name": "Contoso (demo)",
            "office_location": p.city,
            "city": p.city,
            "country": "Australia" if p.city in ("Sydney", "Melbourne") else (
                "New Zealand" if p.city == "Auckland" else
                "United Kingdom" if p.city == "London" else "United States"),
            "usage_location": {"Sydney": "AU", "Melbourne": "AU", "Auckland": "NZ",
                               "London": "GB", "Seattle": "US"}.get(p.city, "AU"),
            "employee_type": "Employee",
            "created_date_time": created_base + timedelta(days=p.number * 9),
            "on_premises_sync_enabled": None,
            "external_user_state": None,
            "external_user_state_change_date_time": None,
            "creation_type": None,
            "manager_id": ctx.tenant.person(p.manager_key).object_id if p.manager_key else None,
            "assigned_sku_ids": sorted(demo_guid("sku", n) for n in skus),
            "last_sign_in_date_time": last,
            "last_non_interactive_sign_in_date_time": non,
            "last_successful_sign_in_date_time": ok,
            "sign_in_collected_at": seen,
            "raw_json": {"demo": True, "id": p.object_id},
            "updated_at": seen,
            "_skus": skus,
        })
    for n in range(1, GUESTS + 1):
        # Skewed towards the first few partners, like a real tenant.
        domain = GUEST_DOMAINS[min(int(rng.random() ** 1.8 * len(GUEST_DOMAINS)),
                                   len(GUEST_DOMAINS) - 1)]
        oid = demo_guid("user", 900 + n)
        mail = f"guest-{n:03d}@{domain}"
        pending = n % 7 == 0
        invited = ctx.now - timedelta(days=rng.randint(10, 900))
        last, non, ok = (None, None, None) if pending else _guest_sign_ins(rng, ctx.now, invited)
        rows.append({
            "id": oid,
            "user_principal_name": f"{mail.replace('@', '_')}#EXT#@{ctx.tenant.domain}",
            "mail": mail,
            "display_name": f"Demo Guest {n:03d}",
            "given_name": "Demo",
            "surname": f"Guest {n:03d}",
            "user_type": "Guest",
            "account_enabled": True,
            "job_title": None,
            "department": None,
            "company_name": domain.split("-")[0].title(),
            "office_location": None,
            "city": None,
            "country": None,
            "usage_location": None,
            "employee_type": None,
            "created_date_time": invited,
            "on_premises_sync_enabled": None,
            "external_user_state": "PendingAcceptance" if pending else "Accepted",
            "external_user_state_change_date_time": invited + timedelta(
                days=0 if pending else rng.randint(0, 5)),
            "creation_type": "Invitation",
            "manager_id": None,
            "assigned_sku_ids": [],
            "last_sign_in_date_time": last,
            "last_non_interactive_sign_in_date_time": non,
            "last_successful_sign_in_date_time": ok,
            "sign_in_collected_at": _seen_at(ctx),
            "raw_json": {"demo": True, "id": oid},
            "updated_at": _seen_at(ctx),
            "_skus": [],
        })
    return rows


@demo_generator("users", order=30)
class UsersDemo(DemoGenerator):
    model = User

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [{k: v for k, v in r.items() if not k.startswith("_")}
                for r in demo_users(rng, ctx)]

    def demo_rows(self) -> ColumnElement[bool]:
        return User.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("user_licences", order=31)
class UserLicencesDemo(DemoGenerator):
    model = UserLicence

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        # Same users as the users generator: rebuild them from its own seed.
        users = demo_users(random.Random(f"{ctx.seed}:users"), ctx)
        seen = _seen_at(ctx)
        rows = []
        for u in users:
            for n in u["_skus"]:
                by_group = n == 2
                rows.append({
                    "user_id": u["id"],
                    "sku_id": demo_guid("sku", n),
                    "disabled_plans": [],
                    "assigned_directly": not by_group,
                    "assigned_by_groups": [DEMO_LICENCE_GROUP] if by_group else [],
                    "assignment_state": "Active",
                    "assignment_error": None,
                    "raw_json": {"demo": True},
                    "updated_at": seen,
                })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return UserLicence.user_id.startswith(DEMO_GUID_PREFIX)
