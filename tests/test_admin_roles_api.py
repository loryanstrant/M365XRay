"""Admin roles API (issue #24): admin-only gates, filters, paging, inactive admins, SPA route."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser, User
from shared.security import hash_password
from shared.role_models import RoleAssignment, RoleDefinition

NOW = datetime.now(timezone.utc)
GA, GR = "11111111-0000-4000-8000-0000000000a1", "11111111-0000-4000-8000-0000000000a2"
U_ACTIVE, U_OLD, U_NEVER, U_NODATA = (f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in range(1, 5))
SP, GRP = "bbbbbbbb-0000-4000-8000-000000000001", "cccccccc-0000-4000-8000-000000000001"
ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}
VIEWER = {"Authorization": f"Bearer {create_access_token('v@contoso.com', 'viewer', oid=U_ACTIVE, upn='v@contoso.com')}"}


@pytest_asyncio.fixture
async def client():
    from api.main import app
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as c:
            yield c


def _a(i, role, pid, ptype, kind="active", permanent=True, name=None):
    return RoleAssignment(id=f"{kind}:{i}", kind=kind, source="pim", role_definition_id=role,
                          principal_id=pid, principal_type=ptype, principal_display_name=name,
                          permanent=permanent, directory_scope_id="/",
                          first_seen_run_id=1, last_seen_run_id=1)


def _u(uid, name, days, collected=True):
    return User(id=uid, display_name=name, user_type="Member", account_enabled=True,
                sign_in_collected_at=NOW if collected else None,
                last_successful_sign_in_date_time=None if days is None else NOW - timedelta(days=days),
                first_seen_run_id=1, last_seen_run_id=1)


async def _seed():
    async with SessionLocal() as s:
        s.add(AppConfig(id=1))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add_all([
            RoleDefinition(id=GA, display_name="Global Administrator", is_privileged=True,
                           first_seen_run_id=1, last_seen_run_id=1),
            RoleDefinition(id=GR, display_name="Global Reader", is_privileged=False,
                           first_seen_run_id=1, last_seen_run_id=1),
            _u(U_ACTIVE, "Adele Vance", 3), _u(U_OLD, "Old Admin", 200),
            _u(U_NEVER, "Never Admin", None), _u(U_NODATA, "No Data", None, collected=False),
            _a(1, GA, U_ACTIVE, "user"), _a(2, GA, U_OLD, "user"),
            _a(3, GR, U_NEVER, "user", kind="eligible", permanent=False),
            _a(4, GA, SP, "servicePrincipal", name="Backup app"),
            _a(5, GR, GRP, "group", name="Admins", kind="eligible"),
            _a(6, GR, U_NODATA, "user"),
        ])
        await s.commit()


async def test_admin_only_everywhere(client):
    await _seed()
    for path in ("/admin/roles/summary", "/admin/roles/assignments", "/admin/roles/inactive-admins"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=VIEWER)).status_code == 403
        assert (await client.get(path, headers=ADMIN)).status_code == 200


async def test_summary_counts_and_per_role(client):
    await _seed()
    d = (await client.get("/admin/roles/summary", headers=ADMIN)).json()
    t = d["totals"]
    assert (t["assignments"], t["active"], t["eligible"]) == (6, 4, 2)
    assert (t["permanent"], t["time_bound"], t["privileged_permanent"]) == (5, 1, 3)
    assert t["inactive_admins"] == 2 and t["roles_in_use"] == 2
    assert [r["role_name"] for r in d["roles"]] == ["Global Administrator", "Global Reader"]
    ga = d["roles"][0]
    assert (ga["assignments"], ga["users"], ga["service_principals"]) == (3, 2, 1)
    assert {x["type"]: x["count"] for x in d["by_principal_type"]}["group"] == 1


async def test_assignment_filters_sort_and_paging(client):
    await _seed()
    get = lambda **p: client.get("/admin/roles/assignments", params=p, headers=ADMIN)  # noqa: E731
    d = (await get()).json()
    names = [i["principal_name"] for i in d["items"]]
    assert names == sorted(names, key=str.lower) and d["total"] == 6
    assert (await get(kind="eligible")).json()["total"] == 2
    assert (await get(permanence="time_bound")).json()["total"] == 1
    assert (await get(principal_type="servicePrincipal")).json()["total"] == 1
    assert (await get(privileged="true", permanence="permanent", kind="active")).json()["total"] == 3
    assert (await get(role_id=GR)).json()["total"] == 3
    assert (await get(q="old admin")).json()["items"][0]["activity_state"] == "inactive"
    inactive = (await get(inactive="true")).json()
    assert {i["principal_id"] for i in inactive["items"]} == {U_OLD, U_NEVER}
    page = (await get(page_size=2, page=3)).json()
    assert len(page["items"]) == 2 and page["total"] == 6
    desc = (await get(sort="principal", order="desc")).json()["items"]
    assert [i["principal_name"] for i in desc] == sorted(names, key=str.lower, reverse=True)
    assert (await get(sort="nonsense")).status_code == 422


async def test_inactive_admins_lists_users_with_their_roles(client):
    await _seed()
    d = (await client.get("/admin/roles/inactive-admins", headers=ADMIN)).json()
    assert d["total"] == 2 and [i["display_name"] for i in d["items"]] == ["Never Admin", "Old Admin"]
    old = d["items"][1]
    assert old["activity_state"] == "inactive" and old["privileged"] is True
    assert old["roles"][0]["role_name"] == "Global Administrator"
    assert d["items"][0]["activity_state"] == "never_signed_in"


async def test_demo_data_fills_the_page(client):
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
    d = (await client.get("/admin/roles/summary", headers=ADMIN)).json()
    t = d["totals"]
    assert t["assignments"] > 20 and t["eligible"] > 0 and t["inactive_admins"] >= 2
    assert t["privileged_permanent"] > 0
    types = {x["type"]: x["count"] for x in d["by_principal_type"]}
    assert types["group"] > 0 and types["servicePrincipal"] > 0
