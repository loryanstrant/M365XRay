"""Every Graph permission in the catalogue is one Graph offers as an application permission (#221).

The setup script looks each catalogued name up in Microsoft Graph's application app roles. A name
that is delegated only (``Calendars.ReadBasic`` was one) is skipped with a warning, so the app ends
up without it and its collector is skipped. This test catches that before it ships, against a
snapshot of Graph's application roles **captured from a live tenant, not typed by hand** (the test
tenant, 22 Dec 2026). Without the snapshot the test skips.

To refresh it (read only, Microsoft Graph PowerShell, any tenant), from the repo root::

    Connect-MgGraph -Scopes Application.Read.All
    (Get-MgServicePrincipal -Filter "appId eq '00000003-0000-0000-c000-000000000000'").AppRoles |
      Where-Object { $_.AllowedMemberTypes -contains 'Application' } |
      Sort-Object Value | Select-Object Value, Id |
      ConvertTo-Json | Set-Content tests/fixtures/graph_application_roles.json -Encoding utf8
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared.permissions import required

SNAPSHOT = Path(__file__).parent / "fixtures" / "graph_application_roles.json"


def application_roles(data: object) -> set[str]:
    """Role names from the snapshot: a list of ``{Value, Id}`` (as captured above), or
    ``appRoles`` objects, of which only those allowed for applications count."""
    items = data.get("value", data) if isinstance(data, dict) else data
    names: set[str] = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        value = item.get("Value") or item.get("value")
        members = item.get("AllowedMemberTypes") or item.get("allowedMemberTypes")
        if value and (members is None or "Application" in members):
            names.add(str(value))
    return names


def test_snapshot_reader_keeps_application_roles_only():
    data = [
        {"Value": "User.Read.All", "Id": "df021288-bdef-4463-88db-98f22de89214"},
        {"value": "Calendars.Read", "allowedMemberTypes": ["Application"]},
        {"value": "Calendars.ReadBasic", "allowedMemberTypes": ["User"]},
    ]
    assert application_roles(data) == {"User.Read.All", "Calendars.Read"}


def test_every_catalogued_graph_permission_is_an_application_role():
    if not SNAPSHOT.exists():
        pytest.skip(
            "No snapshot of Graph's application roles yet: capture "
            "tests/fixtures/graph_application_roles.json from a live tenant (see this module's docstring)."
        )
    offered = application_roles(json.loads(SNAPSHOT.read_text(encoding="utf-8-sig")))
    assert offered, f"{SNAPSHOT.name} holds no application roles"
    missing = sorted(p.name for p in required(resource="graph") if p.name not in offered)
    assert not missing, f"Not application permissions in Microsoft Graph: {', '.join(missing)}"
