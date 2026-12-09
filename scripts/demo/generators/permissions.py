"""Demo rows for the permission catalogue (collector ``reference.permissions``).

Table: ``reference_permissions``.

Markers: every resource application ID and permission ID is a demo GUID
(``00000000-0000-0000-0005-…``, numbers from 900000 up so they can't meet the
app registration demo apps), so no demo row can collide with a real resource
such as Microsoft Graph, which the built-in seed in
``shared.permission_catalogue`` already names. The resources are fictional; the
permission names are modelled on Microsoft's public ones (reference data).

The sample covers every flag: application and delegated permissions, admin
consent needed and not, broad (``.All``) and write permissions, a disabled one.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.models import ReferencePermission
from shared.permission_catalogue import ROLE, SCOPE, admin_consent_required, risk_flags

_BASE = 900_000


@dataclass(frozen=True)
class DemoPermission:
    type: str  # Role or Scope
    value: str
    name: str
    description: str
    admin: bool | None = None  # scopes only
    enabled: bool = True


@dataclass(frozen=True)
class DemoResource:
    n: int
    name: str
    permissions: tuple[DemoPermission, ...]


RESOURCES: tuple[DemoResource, ...] = (
    DemoResource(1, "Contoso Demo Directory API", (
        DemoPermission(ROLE, "User.Read.All", "Read all users' full profiles",
                       "Allows the app to read user profiles without a signed-in user."),
        DemoPermission(ROLE, "User.ReadWrite.All", "Read and write all users' full profiles",
                       "Allows the app to create, update and delete users without a signed-in user."),
        DemoPermission(ROLE, "Group.Read.All", "Read all groups",
                       "Allows the app to read all groups without a signed-in user."),
        DemoPermission(ROLE, "Directory.ReadWrite.All", "Read and write directory data",
                       "Allows the app to read and write data in your organisation's directory."),
        DemoPermission(ROLE, "Reports.Read.All", "Read all usage reports",
                       "Allows the app to read all usage reports without a signed-in user."),
        DemoPermission(ROLE, "Legacy.Sync", "Legacy synchronisation (retired)",
                       "Retired. Kept so existing grants still resolve.", enabled=False),
        DemoPermission(SCOPE, "User.Read", "Sign in and read user profile",
                       "Allows users to sign in to the app, and allows the app to read the profile "
                       "of signed-in users.", admin=False),
        DemoPermission(SCOPE, "User.Read.All", "Read all users' full profiles",
                       "Allows the app to read the full set of profile properties of all users.",
                       admin=True),
        DemoPermission(SCOPE, "Files.ReadWrite", "Have full access to your files",
                       "Allows the app to read, create, update and delete your files.", admin=False),
        DemoPermission(SCOPE, "Group.ReadWrite.All", "Read and write all groups",
                       "Allows the app to create groups and read and update all group properties.",
                       admin=True),
        DemoPermission(SCOPE, "offline_access", "Maintain access to data you have given it access to",
                       "Allows the app to see and update the data you gave it access to, even when "
                       "you are not using the app.", admin=False),
    )),
    DemoResource(2, "Contoso Demo HR API", (
        DemoPermission(ROLE, "Employees.Read.All", "Read all employee records",
                       "Allows the app to read every employee record."),
        DemoPermission(ROLE, "Leave.ReadWrite.All", "Read and write all leave requests",
                       "Allows the app to approve, change and cancel leave requests."),
        DemoPermission(SCOPE, "Employees.Read", "Read your employee record",
                       "Allows the app to read your own employee record.", admin=False),
        DemoPermission(SCOPE, "Leave.Write", "Request leave on your behalf",
                       "Allows the app to submit leave requests for you.", admin=False),
        DemoPermission(SCOPE, "Employees.Read.All", "Read all employee records",
                       "Allows the app to read every employee record on behalf of the signed-in "
                       "user.", admin=True),
    )),
    DemoResource(3, "Contoso Demo Reporting API", (
        DemoPermission(ROLE, "Reports.Read", "Read published reports",
                       "Allows the app to read published reports."),
        DemoPermission(SCOPE, "Reports.Read", "Read your reports",
                       "Allows the app to read reports shared with you.", admin=False),
        DemoPermission(SCOPE, "Dataset.FullControl.All", "Full control of all datasets",
                       "Allows the app to read, change and delete every dataset.", admin=True),
    )),
)


def resource_app_id(n: int) -> str:
    return demo_guid("app", _BASE + n)


def permission_id(resource_n: int, index: int) -> str:
    return demo_guid("app", _BASE + resource_n * 1000 + index)


@demo_generator("reference_permissions", order=34)
class ReferencePermissionsDemo(DemoGenerator):
    model = ReferencePermission

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        # A monthly collector: the fictional last run was a few days ago.
        seen_at = ctx.now.replace(hour=3, minute=2, second=0, microsecond=0) - timedelta(days=5)
        rows = []
        for res in RESOURCES:
            for i, p in enumerate(res.permissions, start=1):
                flags = risk_flags(p.value)
                is_scope = p.type == SCOPE
                rows.append({
                    "resource_app_id": resource_app_id(res.n),
                    "permission_type": p.type,
                    "permission_id": permission_id(res.n, i),
                    "resource_display_name": res.name,
                    "value": p.value,
                    "display_name": p.name,
                    "description": p.description,
                    "user_consent_display_name": p.name if is_scope and not p.admin else None,
                    "user_consent_description": p.description if is_scope and not p.admin else None,
                    "admin_consent_required": admin_consent_required(
                        p.type, "Admin" if p.admin else "User"
                    ),
                    "is_enabled": p.enabled,
                    "is_broad_scope": flags.is_broad_scope,
                    "is_write": flags.is_write,
                    "raw_json": {"demo": True},
                    "updated_at": seen_at,
                })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return ReferencePermission.resource_app_id.startswith(DEMO_GUID_PREFIX)
