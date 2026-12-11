"""Partner tenant names beyond Graph: partner row, member domain, not found (issue #186)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared.cross_tenant_models import CrossTenantPartner
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.team_models import Channel, ExternalTenant, SharedChannelMember, Team
from shared.tenant_names import (
    NOT_FOUND_LABEL,
    domain_of,
    member_domains,
    resolve_tenant_name,
    tenant_brief,
)
from worker.collectors import entra_cross_tenant as ct

TID = "bbbbbbbb-0000-0000-0000-000000000001"
NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


def test_domain_of_plain_and_guest_addresses():
    assert domain_of("Ann@Fabrikam.Example") == "fabrikam.example"
    assert domain_of("ann_fabrikam.example#EXT#@home.onmicrosoft.com") == "fabrikam.example"
    assert domain_of("a_b_northwind.example#EXT#@home.onmicrosoft.com") == "northwind.example"
    assert domain_of("nounderscore#EXT#@home.onmicrosoft.com") is None
    assert domain_of("not-an-address") is None and domain_of(None) is None
    assert domain_of("x@localhost") is None


def test_member_domains_most_common_first():
    got = member_domains(["a@b.example", "c@a.example", "d@a.example", None, "e@b.example", "f@c.example"])
    assert got == ["a.example", "b.example", "c.example"]


def test_graph_name_wins():
    r = resolve_tenant_name(TID, {"display_name": "Fabrikam", "default_domain_name": "fabrikam.example",
                                  "name_status": "found"}, None, ["other.example"])
    assert (r["name"], r["name_source"], r["label"], r["not_found"]) == ("Fabrikam", "graph", "Fabrikam", False)
    assert r["default_domain_name"] == "fabrikam.example"


def test_partner_row_names_a_tenant_graph_could_not():
    ext = {"display_name": None, "name_status": "not_found"}
    r = resolve_tenant_name(TID, ext, {"display_name": "Contoso Partner", "name_status": "error"}, ["x.example"])
    assert (r["name"], r["name_source"], r["not_found"]) == ("Contoso Partner", "partner", False)


def test_member_domain_fallback():
    ext = {"display_name": None, "name_status": "not_found"}
    r = resolve_tenant_name(TID, ext, None, ["a.example", "b.example", "c.example"])
    assert r["name_source"] == "member_domain" and r["label"] == "Unknown tenant (a.example, b.example)"
    assert r["not_found"] is True and r["inferred_domains"][0] == "a.example"


def test_not_found_with_no_other_name_and_unresolved_tenant():
    r = resolve_tenant_name(TID, {"display_name": None, "name_status": "not_found"})
    assert (r["name"], r["name_source"], r["label"], r["not_found"]) == (None, "none", NOT_FOUND_LABEL, True)
    pending = resolve_tenant_name(TID, {"display_name": None, "name_status": "error"})
    assert pending["label"] == TID and pending["not_found"] is False
    assert tenant_brief({}, TID)["name"] == TID


def test_not_found_is_retried_after_the_ttl():
    cached = {"name_status": "not_found", "name_resolved_at": NOW}
    assert not ct.needs_lookup(cached, NOW + timedelta(days=ct.NAME_TTL_DAYS - 1))
    assert ct.needs_lookup(cached, NOW + timedelta(days=ct.NAME_TTL_DAYS + 1))
    resp = SimpleNamespace(ok=False, status=404, body=None)
    fields = ct.name_fields(resp, NOW, None)
    assert fields["name_status"] == "not_found" and fields["name_resolved_at"] == NOW


# --- API --------------------------------------------------------------------
@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == "org-group" and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def test_shared_channels_names_a_tenant_graph_cannot_find(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id="org-group"))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add(Team(id="t1", display_name="Team One"))
        s.add(Channel(team_id="t1", id="c1", display_name="Shared one", membership_type="shared",
                      is_incoming=False))
        s.add(ExternalTenant(tenant_id=TID, display_name=None, name_status="not_found"))
        s.add(SharedChannelMember(team_id="t1", channel_id="c1", user_id="u1", tenant_id=TID,
                                  is_external=True, email="ann_fabrikam.example#EXT#@home.onmicrosoft.com"))
        s.add(ExternalTenant(tenant_id="bbbbbbbb-0000-0000-0000-000000000002", display_name=None,
                             name_status="not_found"))
        s.add(CrossTenantPartner(tenant_id="bbbbbbbb-0000-0000-0000-000000000003", display_name="Known Partner",
                                 name_status="found"))
        await s.commit()
    token = create_access_token("adoption-oid@contoso.com", "viewer", oid="adoption-oid",
                                upn="adoption-oid@contoso.com")
    body = (await client.get("/inventory/shared-channels", headers={"Authorization": f"Bearer {token}"})).json()
    by_id = {t["tenant_id"]: t for t in body["tenants"]}
    named = by_id[TID]
    assert named["name_source"] == "member_domain" and named["name_label"] == "Unknown tenant (fabrikam.example)"
    assert named["not_found"] is True
    bare = by_id["bbbbbbbb-0000-0000-0000-000000000002"]
    assert bare["name"] is None and bare["name_label"] == NOT_FOUND_LABEL and bare["not_found"] is True
    member = body["members"][0]
    assert member["tenant_name"] == "Unknown tenant (fabrikam.example)"
    assert member["tenant"]["domain"] == "fabrikam.example" and member["tenant"]["not_found"] is True
    assert body["channels"][0]["partner_tenants"] == []
