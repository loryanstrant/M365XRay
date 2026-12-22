"""``exchange.calendar_permissions`` (#46): transform, collector, concern and read API."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared import concerns as C
from shared.calendar_models import CalendarPermission, CalendarSharingCheck
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser, CollectorRun, CollectorState, VerifiedDomain
from shared.permissions import granted_by
from shared.security import hash_password
from shared.threshold_settings import DEFAULTS, effective
from shared.user_models import User
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.exchange_calendar import COLLECTOR_ID, read_mailbox, transform_permission
from worker.graph import BatchResponse

TENANT = "11111111-2222-3333-4444-555555555555"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
U = [f"22222222-0000-0000-0000-00000000000{i}" for i in range(1, 6)]
SKU = ["sku-1"]
DOMAINS = {"contoso.com"}

DEFAULT = {"id": "d1", "emailAddress": {"name": "My Organization", "address": None},
           "role": "freeBusyRead", "allowedRoles": ["none"], "isInsideOrganization": True,
           "isRemovable": False}
EXTERNAL = {"id": "e1", "emailAddress": {"name": "Pat", "address": "Pat@Fabrikam.example"},
            "role": "write", "allowedRoles": ["read"], "isInsideOrganization": False,
            "isRemovable": True}
INTERNAL = {"id": "i1", "emailAddress": {"name": "Sam", "address": "sam@contoso.com"},
            "role": "read", "allowedRoles": ["read"], "isInsideOrganization": True,
            "isRemovable": True}


# --- Pure pieces ----------------------------------------------------------------
def test_transform_marks_default_and_external():
    d = transform_permission(U[0], DEFAULT, DOMAINS)
    assert d["is_default_entry"] and not d["is_external"] and d["shared_with_address"] is None
    e = transform_permission(U[0], EXTERNAL, DOMAINS)
    assert e["is_external"] and e["shared_with_address"] == "pat@fabrikam.example"
    assert e["shared_with_domain"] == "fabrikam.example"
    assert not transform_permission(U[0], INTERNAL, DOMAINS)["is_external"]
    # Outside the tenant but a verified domain of it: not external.
    verified = {**EXTERNAL, "emailAddress": {"name": "X", "address": "x@contoso.com"}}
    assert not transform_permission(U[0], verified, DOMAINS)["is_external"]
    assert transform_permission(U[0], {"emailAddress": {}}, DOMAINS) is None


def test_read_mailbox_statuses():
    ok = BatchResponse(id="a", status=200, body={"value": [DEFAULT, EXTERNAL]})
    check, rows, _ = read_mailbox(U[0], ok, DOMAINS, NOW)
    assert check["status"] == "collected" and check["permission_count"] == 2
    assert check["external_count"] == 1 and check["default_role"] == "freeBusyRead" and len(rows) == 2
    gone = BatchResponse(id="a", status=404, body={"error": {"code": "MailboxNotEnabledForRESTAPI"}})
    assert read_mailbox(U[0], gone, DOMAINS, NOW)[0]["status"] == "no_mailbox"
    assert read_mailbox(U[0], BatchResponse(id="a", status=403), DOMAINS, NOW)[0]["status"] == "out_of_scope"
    assert read_mailbox(U[0], BatchResponse(id="a", status=429), DOMAINS, NOW)[0] is None


def test_permission_ladder_accepts_broader_calendar_roles():
    assert granted_by("Calendars.ReadBasic.All", {"Calendars.ReadBasic.All"}) == "Calendars.ReadBasic.All"
    for broader in ("Calendars.Read", "Calendars.Read.All", "Calendars.ReadWrite", "Calendars.ReadWrite.All"):
        assert granted_by("Calendars.ReadBasic.All", {broader}) == broader
    # The delegated name doesn't count, nor does an unrelated role.
    assert granted_by("Calendars.ReadBasic.All", {"Calendars.ReadBasic"}) is None
    assert granted_by("Calendars.ReadBasic.All", {"Mail.Read"}) is None


# --- Concern ---------------------------------------------------------------------
def _row(**kw):
    base = {"user_id": "u", "permission_key": "p", "user_name": "Ann", "user_principal_name": "ann@x",
            "shared_with_address": "p@f.example", "shared_with_domain": "f.example",
            "is_external": True, "is_default_entry": False, "role": "read"}
    return {**base, **kw}


def test_concern_severity_by_role():
    check = C.CHECKS_BY_ID["calendar_shared_externally"]
    sev = {r: C.run_check(check, [_row(role=r)], DEFAULTS, NOW, {})[0].severity
           for r in ("freeBusyRead", "limitedRead", "read", "write", "delegateWithPrivateEventAccess")}
    assert sev == {"freeBusyRead": "low", "limitedRead": "medium", "read": "medium",
                   "write": "high", "delegateWithPrivateEventAccess": "high"}
    for skip in (_row(role="none"), _row(is_external=False), _row(is_default_entry=True)):
        assert C.run_check(check, [skip], DEFAULTS, NOW, {}) == []
    assert effective({"calendar_mailboxes_per_run": 1000}).calendar_mailboxes_per_run == 1000


# --- Collector ---------------------------------------------------------------------
class FakeGraph:
    def __init__(self) -> None:
        self.status: dict[str, int] = {}
        self.items: list[dict] = []
        self.shared = {U[0]: [DEFAULT, EXTERNAL], U[1]: [DEFAULT, INTERNAL]}

    def _item(self, req: dict) -> dict:
        uid = unquote(urlsplit(req["url"]).path).strip("/").split("/")[1]
        st = self.status.get(uid, 200)
        if st == 404:
            return {"id": req["id"], "status": 404, "body": {"error": {"code": "MailboxNotEnabledForRESTAPI"}}}
        if st != 200:
            return {"id": req["id"], "status": st, "body": {"error": {"code": "ErrorAccessDenied"}}}
        return {"id": req["id"], "status": 200, "body": {"value": self.shared.get(uid, [DEFAULT])}}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        reqs = json.loads(request.content)["requests"]
        assert len(reqs) <= 20
        self.items.extend(reqs)
        return json_response(200, {"responses": [self._item(r) for r in reqs]})


async def _seed_users() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        s.add(VerifiedDomain(name="contoso.com", tenant_id=TENANT))
        mk = lambda i, **kw: User(id=U[i], user_principal_name=f"u{i}@contoso.com", display_name=f"User {i}",  # noqa: E731
                                  user_type="Member", account_enabled=True, assigned_sku_ids=SKU, **kw)
        s.add_all([mk(0), mk(1), mk(2), mk(3, mail="sam@contoso.com")])
        # Not asked about: unlicensed, a guest.
        s.add(User(id=U[4], display_name="Unlicensed", user_type="Member", account_enabled=True,
                   assigned_sku_ids=[]))
        s.add(CollectorState(collector_id="entra.users", enabled=True, last_success_at=datetime.now(timezone.utc)))
        await s.commit()


async def _run(fake: FakeGraph, roles=("Calendars.ReadBasic.All",)) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def test_registered():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.depends_on == ("entra.users",) and list(spec.permissions) == ["Calendars.ReadBasic.All"]


async def test_collects_licensed_mailboxes_and_skips_no_mailbox():
    await _seed_users()
    fake = FakeGraph()
    fake.status[U[2]] = 404
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert sorted(i["id"] for i in fake.items) == sorted(U[:4])  # not the unlicensed one
    async with SessionLocal() as s:
        checks = {c.user_id: c for c in (await s.execute(select(CalendarSharingCheck))).scalars()}
        perms = {(p.user_id, p.permission_key): p for p in (await s.execute(select(CalendarPermission))).scalars()}
    assert checks[U[2]].status == "no_mailbox" and checks[U[0]].external_count == 1
    assert checks[U[0]].default_role == "freeBusyRead"
    assert perms[(U[0], "e1")].is_external and perms[(U[0], "e1")].role == "write"
    assert perms[(U[0], "d1")].is_default_entry
    assert perms[(U[1], "i1")].shared_with_user_id == U[3]  # resolved through the users table
    assert row.detail["no_mailbox"] == 1 and row.detail["external_grants"] == 1


async def test_second_run_is_incremental_and_removed_grants_are_swept():
    await _seed_users()
    fake = FakeGraph()
    await _run(fake)
    fake.items.clear()
    assert (await _run(fake)).status == "succeeded" and fake.items == []
    async with SessionLocal() as s:
        for c in (await s.execute(select(CalendarSharingCheck).where(CalendarSharingCheck.user_id == U[0]))).scalars():
            c.collected_at = datetime.now(timezone.utc) - timedelta(days=8)
        await s.commit()
    fake.shared[U[0]] = [DEFAULT]  # the external grant was removed
    await _run(fake)
    assert [i["id"] for i in fake.items] == [U[0]]
    async with SessionLocal() as s:
        p = await s.get(CalendarPermission, (U[0], "e1"))
        assert p.deleted_at is not None
        assert (await s.get(CalendarPermission, (U[0], "d1"))).deleted_at is None


async def test_cap_stops_the_run_and_the_next_one_resumes(monkeypatch):
    await _seed_users()
    from worker.collectors import exchange_calendar as mod

    async def _two(session):
        return type("T", (), {"calendar_mailboxes_per_run": 2})()

    monkeypatch.setattr(mod, "load_thresholds", _two)
    fake = FakeGraph()
    assert (await _run(fake)).detail["mailboxes_read"] == 2
    fake.items.clear()
    await _run(fake)
    assert len(fake.items) == 2 and {i["id"] for i in fake.items}.isdisjoint(
        {c for c in U[:2]})
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(CalendarSharingCheck)) == 4


async def test_every_mailbox_refused_skips_with_a_reason():
    await _seed_users()
    fake = FakeGraph()
    fake.status = {u: 403 for u in U}
    row = await _run(fake)
    assert row.status == "skipped" and "Calendars.ReadBasic.All" in row.skip_reason


async def test_skipped_without_any_calendars_permission():
    await _seed_users()
    row = await _run(FakeGraph(), roles=["User.Read.All"])
    assert row.status == "skipped" and "Calendars.ReadBasic.All" in row.skip_reason


# --- Read API ----------------------------------------------------------------------
BASE = "/inventory/calendar-sharing"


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


def _as(oid):
    return {"Authorization": "Bearer " + create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")}


async def _config(seed=True):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id="org-group"))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    if seed:
        async with SessionLocal() as s:
            await seed_demo(s, now=NOW)
            await s.commit()


ADMIN = {"Authorization": "Bearer " + create_access_token("admin", "admin")}


async def test_admin_only(client):
    await _config(seed=False)
    for url in (BASE, f"{BASE}/summary"):
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=_as("adoption-oid"))).status_code == 403
        assert (await client.get(url, headers=_as("person-oid"))).status_code == 403
        assert (await client.get(url, headers=ADMIN)).status_code == 200


async def test_demo_list_sorts_filters_and_pages(client):
    await _config()
    body = (await client.get(BASE, params={"page_size": 500}, headers=ADMIN)).json()
    owners = [(r["owner_name"] or "").lower() for r in body["items"]]
    assert owners == sorted(owners) and body["total"] == len(owners) > 5  # A-Z by default
    assert all(not r["is_default_entry"] for r in body["items"])
    ext = (await client.get(BASE, params={"kind": "external", "sort": "role", "order": "desc",
                                          "page_size": 500}, headers=ADMIN)).json()
    assert ext["total"] > 0 and all(r["is_external"] and r["shared_with_domain"] for r in ext["items"])
    first = (await client.get(BASE, params={"kind": "external", "page_size": 2}, headers=ADMIN)).json()
    assert len(first["items"]) == 2 and first["total"] == ext["total"]
    defaults = (await client.get(BASE, params={"kind": "default", "page_size": 500}, headers=ADMIN)).json()
    assert defaults["total"] > 0 and all(r["is_default_entry"] for r in defaults["items"])
    one = ext["items"][0]
    found = (await client.get(BASE, params={"q": one["shared_with_address"]}, headers=ADMIN)).json()
    assert found["total"] >= 1


async def test_summary_and_concern_filter(client):
    await _config()
    s = (await client.get(f"{BASE}/summary", headers=ADMIN)).json()
    t = s["totals"]
    assert t["external_grants"] > 0 and t["no_mailbox"] > 0 and t["mailboxes_read"] > 0
    assert t["calendars_shared_externally"] == t["external_grants"]  # one external grant each in the demo
    assert s["external_domains"] and s["roles"] and s["default_roles"]
    body = (await client.get(BASE, params={"concern": "calendar_shared_externally", "page_size": 500},
                             headers=ADMIN)).json()
    flagged = {r["permission_key"] for r in body["items"]}
    assert body["total"] > 0 and all(r["is_external"] and r["role"] != "none" for r in body["items"])
    assert (await client.get(BASE, params={"concern": "calendar_shared_externally"},
                             headers=_as("adoption-oid"))).status_code == 403
    assert flagged <= {"demo-ext-0"}


async def test_clear_demo_leaves_no_calendar_rows(client):
    await _config()
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        for model in (CalendarPermission, CalendarSharingCheck):
            assert await s.scalar(select(func.count()).select_from(model)) == 0
