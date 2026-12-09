"""Demo rows for calendar sharing (issue #46): ``calendar_permissions`` and ``calendar_sharing_checks``.

Every licensed, enabled demo member has a "My Organization" default entry (mostly free/busy).
Some share their calendar with colleagues (read, edit, delegate) and a few with people at
fictional partner domains (``*.example``), at every level, so the Calendar sharing page and the
"Calendar shared outside the organisation" concern have something to show. A few people have no
mailbox (unlicensed for Exchange), which the check table records as ``no_mailbox``.

Markers: every ``user_id`` is a demo GUID (``00000000-0000-0000-…``).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.users import GUEST_DOMAINS, demo_users
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.calendar_models import CalendarPermission, CalendarSharingCheck

_EXTERNAL_ROLES = ["freeBusyRead", "freeBusyRead", "limitedRead", "read", "write",
                   "delegateWithPrivateEventAccess"]
_INTERNAL_ROLES = ["limitedRead", "read", "write", "delegateWithoutPrivateEventAccess"]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=3, minute=10, second=0, microsecond=0) - timedelta(days=2)


def _build(ctx: DemoContext) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:calendar_sharing")
    seen = _seen_at(ctx)
    people = [u for u in demo_users(random.Random(f"{ctx.seed}:users"), ctx)
              if u["user_type"] == "Member" and u["account_enabled"] and u["_skus"]]
    perms: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    stamp = {"raw_json": {"demo": True}, "updated_at": seen}
    for n, u in enumerate(people):
        uid = u["id"]
        if n % 23 == 22:  # no Exchange mailbox
            checks.append({"user_id": uid, "collected_at": seen, "status": "no_mailbox",
                           "permission_count": 0, "external_count": 0, "default_role": None, **stamp})
            continue
        default_role = rng.choice(["freeBusyRead"] * 8 + ["limitedRead", "none"])
        rows = [{"user_id": uid, "permission_key": "demo-default", "shared_with_address": None,
                 "shared_with_name": "My Organization", "shared_with_user_id": None,
                 "shared_with_domain": None, "role": default_role, "is_inside_organization": True,
                 "is_removable": False, "is_default_entry": True, "is_external": False}]
        for k in range(rng.choice([0, 0, 0, 1, 1, 2])):
            other = rng.choice(people)
            if other["id"] == uid:
                continue
            rows.append({"user_id": uid, "permission_key": f"demo-int-{k}",
                         "shared_with_address": other["mail"].lower(), "shared_with_name": other["display_name"],
                         "shared_with_user_id": other["id"], "shared_with_domain": ctx.tenant.domain,
                         "role": rng.choice(_INTERNAL_ROLES), "is_inside_organization": True,
                         "is_removable": True, "is_default_entry": False, "is_external": False})
        if n % 9 == 4:  # about one person in nine shares outside
            domain = GUEST_DOMAINS[rng.randrange(len(GUEST_DOMAINS))]
            who = f"partner{n:03d}@{domain}"
            rows.append({"user_id": uid, "permission_key": "demo-ext-0", "shared_with_address": who,
                         "shared_with_name": f"Partner {n:03d}", "shared_with_user_id": None,
                         "shared_with_domain": domain, "role": rng.choice(_EXTERNAL_ROLES),
                         "is_inside_organization": False, "is_removable": True,
                         "is_default_entry": False, "is_external": True})
        perms.extend({**r, **stamp} for r in rows)
        checks.append({"user_id": uid, "collected_at": seen, "status": "collected",
                       "permission_count": len(rows),
                       "external_count": sum(1 for r in rows if r["is_external"]),
                       "default_role": default_role, **stamp})
    return perms, checks


@demo_generator("calendar_permissions", order=65)
class CalendarPermissionsDemo(DemoGenerator):
    model = CalendarPermission

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)[0]

    def demo_rows(self) -> ColumnElement[bool]:
        return CalendarPermission.user_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("calendar_sharing_checks", order=66)
class CalendarSharingChecksDemo(DemoGenerator):
    model = CalendarSharingCheck

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)[1]

    def demo_rows(self) -> ColumnElement[bool]:
        return CalendarSharingCheck.user_id.startswith(DEMO_GUID_PREFIX)
