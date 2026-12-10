"""Issue #3: permission catalogue, setup script, search region and the
per-collector Test connection report."""
from __future__ import annotations

import re
from pathlib import Path

import httpx
import jwt
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared import permissions as perms
from shared.crypto import encrypt
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.setup_script import build_setup_script
from worker import connection

COLLECTORS_MD = Path(__file__).resolve().parents[1] / "docs" / "plan" / "collectors.md"


def _planned_ids_by_phase() -> dict[int, list[str]]:
    """Collector ids from the first column of each phase table in collectors.md."""
    out: dict[int, list[str]] = {}
    phase = None
    for line in COLLECTORS_MD.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## Phase (\d)", line)
        if m:
            phase = int(m.group(1))
            out[phase] = []
            continue
        m = re.match(r"^\| `([a-z0-9_]+\.[a-z0-9_]+)`", line)
        if m and phase is not None:
            out[phase].append(m.group(1))
    return out


# --- catalogue ---------------------------------------------------------------
def test_every_planned_collector_is_in_the_catalogue_with_its_phase():
    planned = _planned_ids_by_phase()
    assert planned[0] and planned[1], "collectors.md tables not parsed"
    for phase, ids in planned.items():
        for cid in ids:
            c = perms.collector(cid)
            assert c is not None, f"{cid} missing from shared.permissions.COLLECTORS"
            assert c.phase == phase, cid


def test_every_phase_0_and_1_graph_collector_has_permissions():
    for cid in _planned_ids_by_phase()[0] + _planned_ids_by_phase()[1]:
        c = perms.collector(cid)
        if c.source == "graph":
            assert perms.permissions_for(cid), f"{cid} has no permissions"


def test_phase_0_and_1_permissions_are_the_verified_least_privileged_set():
    assert {p.name for p in perms.required_up_to(1)} == {
        "Organization.Read.All",
        "User.Read.All",
        "AuditLog.Read.All",
        "Group.Read.All",
        "Device.Read.All",
        "Bookings.Read.All",
    }


def test_permission_names_are_well_formed_unique_and_reference_known_collectors():
    names = [p.name for p in perms.PERMISSIONS]
    assert len(names) == len(set(names))
    known = {c.id for c in perms.COLLECTORS}
    for p in perms.PERMISSIONS:
        assert perms.PERMISSION_NAME_RE.match(p.name), p.name
        assert 0 <= p.phase <= perms.MAX_PHASE
        assert p.reason and p.collectors
        assert set(p.collectors) <= known, p.name
        # A permission's phase is the earliest phase of any collector using it.
        assert p.phase <= min(perms.collector(c).phase for c in p.collectors), p.name


def test_phase_helpers():
    assert [p.name for p in perms.for_phase(0)] == ["Organization.Read.All"]
    up_to_2 = {p.name for p in perms.required_up_to(2)}
    assert "Application.Read.All" in up_to_2 and "Sites.Read.All" not in up_to_2
    assert all(p.resource == "graph" for p in perms.required_up_to(7, resource="graph"))


# --- setup script ------------------------------------------------------------
def test_script_opens_with_prerequisites_and_ends_with_the_three_values():
    script = build_setup_script(1)
    lines = [ln for ln in script.strip().splitlines()]
    assert lines[0].startswith("#")
    first_code = next(ln for ln in lines if not ln.startswith("#"))
    assert first_code == "Install-Module Microsoft.Graph -Scope CurrentUser -Force  # first time only"
    assert lines[lines.index(first_code) + 1] == (
        'Connect-MgGraph -Scopes "Application.ReadWrite.All","AppRoleAssignment.ReadWrite.All"'
    )
    assert lines[-3].startswith('Write-Host "Tenant ID:')
    assert lines[-2].startswith('Write-Host "Client ID:')
    assert lines[-1].startswith('Write-Host "Client secret:')
    for cmdlet in (
        "New-MgApplication", "Add-MgApplicationPassword", "New-MgServicePrincipal",
        "New-MgServicePrincipalAppRoleAssignment",
        "Get-MgServicePrincipal -Filter \"appId eq '$GraphAppId'\"",
    ):
        assert cmdlet in script
    assert "AzureAD" not in script.replace("AzureADMyOrg", "") and "MSOnline" not in script


def test_script_lists_exactly_the_phase_permissions():
    script = build_setup_script(1)
    for p in perms.required_up_to(1):
        assert f"'{p.name}'" in script
    assert "'Application.Read.All'" not in script
    # Non-Graph permissions are never put in the Graph list.
    assert "'Sites.FullControl.All'" not in build_setup_script(7)


def test_script_redirect_uri_is_quoted_safely():
    script = build_setup_script(1, "https://xray.contoso.com/auth/callback'; rm")
    assert "$RedirectUri = 'https://xray.contoso.com/auth/callback''; rm'" in script
    assert "$RedirectUri = ''" in build_setup_script(1)


def test_script_rejects_unknown_phase():
    with pytest.raises(ValueError):
        build_setup_script(99)


# --- search region -----------------------------------------------------------
def test_search_region_normalisation():
    assert perms.normalise_search_region(" aus ") == "AUS"
    assert perms.normalise_search_region("") is None
    assert perms.normalise_search_region(None) is None
    with pytest.raises(ValueError):
        perms.normalise_search_region("Australia")


# --- HTTP --------------------------------------------------------------------
@pytest_asyncio.fixture
async def client():
    from api.main import app

    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def _admin_headers(client: httpx.AsyncClient) -> dict[str, str]:
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add(AppConfig(id=1))
        await s.commit()
    r = await client.post("/auth/login", json={"username": "admin", "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.asyncio
async def test_setup_script_endpoint_is_admin_only(client):
    assert (await client.get("/admin/setup-script")).status_code == 401
    viewer = {"Authorization": f"Bearer {create_access_token('ada@contoso.com', 'viewer', oid='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', upn='ada@contoso.com')}"}
    assert (await client.get("/admin/setup-script", headers=viewer)).status_code == 403
    assert (await client.get("/admin/permissions", headers=viewer)).status_code == 403


@pytest.mark.asyncio
async def test_setup_script_endpoint_returns_the_phase_1_script(client):
    headers = await _admin_headers(client)
    r = await client.get("/admin/setup-script?phase=1", headers=headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    for p in perms.required_up_to(1):
        assert p.name in r.text
    from api.oidc import CALLBACK_PATH

    assert f"$RedirectUri = 'http://test{CALLBACK_PATH}'" in r.text
    r = await client.get("/admin/setup-script?phase=1&include_redirect=false", headers=headers)
    assert "$RedirectUri = ''" in r.text
    assert (await client.get("/admin/setup-script?phase=9", headers=headers)).status_code == 422


@pytest.mark.asyncio
async def test_permissions_endpoint_returns_every_phase(client):
    headers = await _admin_headers(client)
    body = (await client.get("/admin/permissions", headers=headers)).json()
    assert [p["phase"] for p in body["phases"]] == list(range(perms.MAX_PHASE + 1))
    assert {"code": "AUS", "label": "Australia"} in body["search_regions"]


@pytest.mark.asyncio
async def test_search_region_is_validated_saved_and_cleared(client):
    headers = await _admin_headers(client)
    r = await client.put("/admin/config", json={"search_region": "nope"}, headers=headers)
    assert r.status_code == 422 and "isn't a Microsoft Search region" in r.json()["detail"]
    r = await client.put("/admin/config", json={"search_region": "gbr"}, headers=headers)
    assert r.status_code == 200 and r.json()["search_region"] == "GBR"
    # Omitted leaves it alone; blank clears it.
    r = await client.put("/admin/config", json={"time_zone": "UTC"}, headers=headers)
    assert r.json()["search_region"] == "GBR"
    r = await client.put("/admin/config", json={"search_region": ""}, headers=headers)
    assert r.json()["search_region"] is None


# --- Test connection report --------------------------------------------------
class _FakeGraph:
    def __init__(self, token: str) -> None:
        self._token = token

    async def acquire_token(self) -> str:
        return self._token

    async def aclose(self) -> None:
        pass


@pytest.mark.asyncio
async def test_connection_report_marks_each_collector(monkeypatch, client):
    token = jwt.encode(
        {"roles": ["Organization.Read.All", "User.Read.All", "Device.Read.All"]},
        key="", algorithm="none",
    )
    monkeypatch.setattr(connection, "build_graph_client", lambda cfg: _FakeGraph(token))
    headers = await _admin_headers(client)
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.tenant_id, cfg.client_id = "t", "c"
        cfg.client_secret_encrypted = encrypt("s")
        await s.commit()

    body = (await client.post("/admin/test-connection", headers=headers)).json()
    assert body["ok"] is True
    report = {c["collector_id"]: c for c in body["collectors"]}

    assert report["tenant.organisation"]["ready"] is True
    assert report["entra.devices"]["ready"] is True
    assert report["reference.products"] == {
        "collector_id": "reference.products", "title": "Licence product names",
        "phase": 1, "permissions": [], "ready": True,
    }
    users = report["entra.users"]
    assert users["ready"] is False
    assert {"name": "AuditLog.Read.All", "present": False} in users["permissions"]
    assert {"name": "User.Read.All", "present": True} in users["permissions"]
    assert report["bookings.businesses"]["ready"] is False
    # Optional sources have their own setup and aren't judged by Graph roles.
    assert "powerbi.inventory" not in report
    assert "groups.onenote" not in report


def test_power_platform_section_is_emitted_from_phase_5_only():
    assert "powerplatform.com" not in build_setup_script(4)
    script = build_setup_script(5)
    assert "Connect-AzAccount -Tenant $tenantId -UseDeviceAuthentication" in script
    assert "Get-AzAccessToken -ResourceUrl $ResourceUrl" in script and "Invoke-RestMethod" in script
    assert "adminApplications/$($app.AppId)?api-version=2020-10-01" in script
    assert "https://service.powerapps.com/" in script
    assert "https://api.powerplatform.com/authorization/roleAssignments?api-version=2024-10-01" in script
    assert "c886ad2e-27f7-4874-8381-5849b8d8a090" in script
    assert "principalObjectId = $sp.Id" in script and "principalType     = 'ApplicationUser'" in script
    assert 'scope             = "/tenants/$tenantId"' in script
    assert "$status -ne 409" in script and "Power Platform administrator or a Global Administrator" in script
    # Still ends with the three values to paste.
    lines = script.strip().splitlines()
    assert lines[-1].startswith('Write-Host "Client secret:') and lines[-3].startswith('Write-Host "Tenant ID:')
    # The section runs after $app and $sp exist and before the secret is created.
    assert script.index("$sp = Get-MgServicePrincipal") < script.index("adminApplications") < script.index("$secret =")
