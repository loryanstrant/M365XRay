"""Apps API (issues #25-#27): admin-only gate, lists with filters and sorting, the App 360
and the SPA routes. Uses the demo tenant, which has every credential state, owners,
Microsoft first-party apps and risk flags."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared.app_models import Application, ServicePrincipal
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP = "org-group"
ADMIN_GROUP = "admin-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id == "adoption-oid") or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")
PATHS = ["/admin/apps/registrations", "/admin/apps/registrations/summary",
         "/admin/apps/service-principals", "/admin/apps/service-principals/summary"]


async def _demo() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        await seed_demo(s)


async def _first_app(client, name: str) -> dict:
    r = await client.get("/admin/apps/registrations", params={"q": name}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()["items"][0]


async def test_every_route_is_admin_only(client):
    await _demo()
    sp = (await client.get("/admin/apps/service-principals", headers=ADMIN)).json()["items"][0]
    for path in [*PATHS, f"/admin/apps/{sp['app_id']}"]:
        assert (await client.get(path)).status_code == 401, path
        assert (await client.get(path, headers=PERSON)).status_code == 403, path
        # Adoption is not enough: credentials and consent are security data.
        assert (await client.get(path, headers=ADOPTION)).status_code == 403, path
        assert (await client.get(path, headers=ADMIN)).status_code == 200, path


async def test_apps_paths_are_left_to_the_spa(client):
    from api.main import app

    paths = list(app.openapi()["paths"])
    assert any(p.startswith("/admin/apps") for p in paths)
    assert not [p for p in paths if p in ("/apps", "/service-principals") or p.startswith("/apps/")]
    assert (await client.get("/apps")).status_code != 401


async def test_registrations_sorted_by_name_and_filtered(client):
    await _demo()
    body = (await client.get("/admin/apps/registrations", headers=ADMIN)).json()
    names = [a["display_name"] for a in body["items"]]
    assert body["total"] == 14 and names == sorted(names, key=str.lower)
    states = {a["credential_state"] for a in body["items"]}
    assert states == {"expired", "expiring", "valid", "none"}

    async def names_for(**params):
        r = await client.get("/admin/apps/registrations", params=params, headers=ADMIN)
        assert r.status_code == 200, r.text
        return {a["display_name"] for a in r.json()["items"]}

    assert await names_for(credential_state="expired") == {"Legacy reporting", "Data export job"}
    assert "Prototype (unused)" in await names_for(credential_state="none")
    assert await names_for(owners="none") == {"Legacy reporting", "Data export job"}
    assert "Contoso HR sync" in await names_for(risk="write")
    assert await names_for(q="payroll") == set()
    assert "Expense portal" in await names_for(q="EXPENSE")
    # A rotated secret (old one lapsed, new one valid) is not a problem.
    assert "Field service app" in await names_for(credential_state="valid")


async def test_registrations_sort_and_page(client):
    await _demo()
    r = await client.get("/admin/apps/registrations",
                         params={"sort": "credentials_latest_expiry", "order": "asc", "page_size": 5},
                         headers=ADMIN)
    body = r.json()
    ends = [a["credentials_latest_expiry"] for a in body["items"] if a["credentials_latest_expiry"]]
    assert len(body["items"]) == 5 and ends == sorted(ends)
    assert (await client.get("/admin/apps/registrations", params={"sort": "nonsense"}, headers=ADMIN)).status_code == 422
    page2 = (await client.get("/admin/apps/registrations", params={"page": 2, "page_size": 10}, headers=ADMIN)).json()
    assert len(page2["items"]) == 4


async def test_registration_owners_link_to_users(client):
    await _demo()
    a = await _first_app(client, "Contoso HR sync")
    assert a["owner_count"] == 2 and all(o["linkable"] for o in a["owners"])
    assert a["has_service_principal"] and a["required_has_all"] and a["required_has_write"]


async def test_summaries(client):
    await _demo()
    s = (await client.get("/admin/apps/registrations/summary", headers=ADMIN)).json()
    assert s["totals"]["registrations"] == 14 and s["totals"]["without_owner"] == 2
    assert sum(s["credential_states"].values()) == 14
    sp = (await client.get("/admin/apps/service-principals/summary", headers=ADMIN)).json()
    assert sp["totals"]["service_principals"] == 4 + 14 + 10 + 3
    assert sp["totals"]["microsoft"] == 4 and sp["sign_in_activity"]["available"]
    assert sp["totals"]["high_privilege"] >= 1 and sp["totals"]["delegated_grants"] > 0


async def test_service_principals_filters_publishers_and_risk(client):
    await _demo()

    async def get(**params):
        r = await client.get("/admin/apps/service-principals", params={"page_size": 100, **params}, headers=ADMIN)
        assert r.status_code == 200, r.text
        return r.json()["items"]

    ms = await get(publisher="microsoft")
    assert {s["display_name"] for s in ms} == {
        "Microsoft Graph", "Office 365 Exchange Online", "Office 365 SharePoint Online", "Microsoft Teams Services"}
    assert all(s["publisher"] == "Microsoft" and s["owner_count"] is None for s in ms)
    assert all(s["service_principal_type"] == "ManagedIdentity" for s in await get(type="ManagedIdentity"))
    high = await get(risk="high")
    assert high and all(s["has_all_scope"] and s["has_write_scope"] for s in high)
    assert all(s["risk"] == "none" for s in await get(risk="none"))
    third = [s for s in await get(publisher="other_tenant")]
    assert any(s["verified_publisher"] for s in third) and any(not s["verified_publisher"] for s in third)
    assert {s["activity"] for s in await get()} >= {"active", "unused", "never"}
    assert all(s["activity"] == "unused" for s in await get(activity="unused"))
    names = [s["display_name"] for s in await get()]
    assert names == sorted(names, key=str.lower)
    desc = await get(sort="risk", order="desc")
    ranks = {"high": 2, "elevated": 1, "none": 0}
    assert [ranks[s["risk"]] for s in desc] == sorted([ranks[s["risk"]] for s in desc], reverse=True)


async def test_app_360_joins_registration_and_service_principal(client):
    await _demo()
    a = await _first_app(client, "Contoso HR sync")
    r = await client.get(f"/admin/apps/{a['app_id'].upper()}", headers=ADMIN)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["registration"]["id"] == a["id"] and d["service_principal"]["app_id"] == a["app_id"]
    assert d["risk"] == "high" and d["demo"] is True
    assert {c["state"] for c in d["credentials"]} <= {"expired", "expiring", "valid"} and d["credentials"]
    assert all("secret" not in k.lower() or k == "kind" for c in d["credentials"] for k in c)
    perms = {p["name"]: p for p in d["permissions"]}
    mail = perms["Mail.ReadWrite.All"]
    assert mail["requested"] and mail["granted"] and mail["is_all"] and mail["is_write"]
    assert mail["resource"] == "Microsoft Graph" and mail["kind"] == "Role"
    assert d["owners"]["registration"] and d["owners"]["service_principal"]
    assert d["portal"]["registration"].endswith(f"/appId/{a['app_id']}")
    assert d["portal"]["enterprise_app"] and d["sign_in"]["available"]


async def test_app_360_delegated_permissions_matched_to_grants(client):
    await _demo()
    d = (await client.get(f"/admin/apps/{(await _first_app(client, 'Marketing automation'))['app_id']}",
                          headers=ADMIN)).json()
    perms = {p["name"]: p for p in d["permissions"]}
    assert perms["Files.ReadWrite.All"]["kind"] == "Scope" and perms["Files.ReadWrite.All"]["granted"]
    assert perms["Files.ReadWrite.All"]["is_all"] and perms["Files.ReadWrite.All"]["is_write"]
    assert d["grants"] and d["grants"][0]["consent_type"] == "AllPrincipals"
    assert "Files.ReadWrite.All" in d["grants"][0]["scopes"]


async def test_app_360_service_principal_only_and_missing(client):
    await _demo()
    sp = next(s for s in (await client.get("/admin/apps/service-principals", params={"publisher": "other_tenant"},
                                           headers=ADMIN)).json()["items"])
    d = (await client.get(f"/admin/apps/{sp['app_id']}", headers=ADMIN)).json()
    assert d["registration"] is None and d["credentials"] == [] and d["service_principal"]["id"] == sp["id"]
    assert d["portal"]["registration"] is None and d["portal"]["enterprise_app"]
    assert (await client.get("/admin/apps/00000000-0000-0000-0000-00000000dead", headers=ADMIN)).status_code == 404
    assert (await client.get("/admin/apps/not-a-guid", headers=ADMIN)).status_code == 404


async def test_unnamed_permissions_show_their_id(client):
    await _demo()
    async with SessionLocal() as s:
        from shared.app_models import ApplicationPermission
        app = (await s.execute(select(Application).where(Application.display_name == "Expense portal"))).scalar_one()
        for p in (await s.execute(select(ApplicationPermission).where(
                ApplicationPermission.application_id == app.id))).scalars():
            p.permission_name = None
            p.is_all = p.is_write = False
        await s.commit()
        app_id = app.app_id
    d = (await client.get(f"/admin/apps/{app_id}", headers=ADMIN)).json()
    requested = [p for p in d["permissions"] if p["requested"]]
    assert requested and all(p["name"] is None and p["permission_id"] for p in requested)


async def test_empty_tenant_lists_are_empty_not_errors(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    for path in PATHS:
        assert (await client.get(path, headers=ADMIN)).status_code == 200
    body = (await client.get("/admin/apps/service-principals", headers=ADMIN)).json()
    assert body["items"] == [] and body["sign_in_activity"]["available"] is False


async def test_demo_rows_are_all_clearable(client):
    await _demo()
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        assert (await s.execute(select(Application))).first() is None
        assert (await s.execute(select(ServicePrincipal))).first() is None
