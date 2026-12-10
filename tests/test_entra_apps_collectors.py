"""``entra.applications`` and ``entra.service_principals`` end to end: real runner,
SQLite, fake Graph with synthetic payloads (issues #25, #26)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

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
from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, CollectorState
from tests.payloads.framework.fakes import json_response, make_client
from worker import derive
from worker.collectors import load_collectors, runner

PAYLOADS = Path(__file__).parent / "payloads" / "apps"
TENANT = "22220000-0000-4000-8000-000000000000"
ROLES = ["Application.Read.All", "AuditLog.Read.All", "Directory.Read.All", "User.Read.All"]
NOW = datetime.now(timezone.utc)
APP1, APP2, APP3 = (f"11110000-0000-4000-8000-00000000000{i}" for i in (1, 2, 3))
S1, S2, S3 = (f"51110000-0000-4000-8000-00000000000{i}" for i in (1, 2, 3))
GRAPH_SP = "90000000-0000-4000-8000-000000000001"
GRAPH_APP = "00000003-0000-0000-c000-000000000000"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self) -> None:
        self.app_owners = {APP1: "owners_user_and_sp", APP2: "owners_paged_1", APP3: "owners_empty"}
        self.sp_owners = {S1: "owners_user_and_sp", S2: "owners_empty", S3: "owners_empty"}
        self.assignments = {S1: "assignments_s1", GRAPH_SP: "assignments_empty",
                            S2: "assignments_empty", S3: "assignments_empty"}
        self.item_status: dict[str, int] = {}
        self.sign_in_status: int | None = None
        self.requests: list[httpx.Request] = []
        self.batch_urls: list[str] = []
        self.throttle_once: set[str] = set()
        self.overrides: dict[str, dict] = {}

    def _item(self, req: dict) -> dict:
        url = unquote(req["url"])
        path = urlsplit(url).path
        rid = req["id"]
        self.batch_urls.append(path)
        if rid in self.throttle_once:
            self.throttle_once.discard(rid)
            return {"id": rid, "status": 429, "headers": {"Retry-After": "0"},
                    "body": {"error": {"code": "TooManyRequests"}}}
        if rid in self.item_status:
            return {"id": rid, "status": self.item_status[rid],
                    "body": load("error_forbidden" if self.item_status[rid] == 403 else "error_not_found")}
        parts = path.strip("/").split("/")
        body = None
        if parts[0] == "applications" and parts[2] == "owners":
            body = load(self.app_owners[parts[1]]) if parts[1] in self.app_owners else None
        elif parts[0].startswith("servicePrincipals(appId="):
            if GRAPH_APP in parts[0]:
                body = load("resource_graph")
        elif parts[0] == "servicePrincipals" and len(parts) == 2:
            body = load("resource_graph") if parts[1] == GRAPH_SP else None
        elif parts[0] == "servicePrincipals" and parts[2] == "owners":
            body = load(self.sp_owners[parts[1]]) if parts[1] in self.sp_owners else None
        elif parts[0] == "servicePrincipals" and parts[2] == "appRoleAssignments":
            body = load(self.assignments[parts[1]]) if parts[1] in self.assignments else None
        if body is None:
            return {"id": rid, "status": 404, "body": load("error_not_found")}
        return {"id": rid, "status": 200, "headers": {}, "body": body}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        q = unquote(url.query)
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path == "/v1.0/applications":
            if "skiptoken" not in q:
                assert "$select=" in q and "passwordCredentials" in q and "keyCredentials" in q
            name = "applications_page2" if "skiptoken=page2" in q else "applications_page1"
            return json_response(200, self.overrides.get(name) or load(name))
        if url.path == f"/v1.0/applications/{APP2}/owners":
            return json_response(200, load("owners_paged_2"))
        if url.path == "/v1.0/servicePrincipals":
            return json_response(200, load("sps_page2" if "skiptoken=p2" in q else "sps_page1"))
        if url.path == "/v1.0/oauth2PermissionGrants":
            return json_response(200, load("grants_page2" if "skiptoken=g2" in q else "grants_page1"))
        if url.path.startswith("/beta/reports/"):
            if self.sign_in_status:
                return json_response(self.sign_in_status, load("error_forbidden"))
            if url.path.endswith("servicePrincipalSignInActivities"):
                return json_response(200, load("signins_page2" if "skiptoken=s2" in q else "signins_page1"))
            return json_response(200, load("cred_signins"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        s.add(CollectorState(collector_id="entra.users", enabled=True, last_success_at=NOW))
        await s.commit()


async def _run(fake: FakeGraph, ids: list[str], *, roles=ROLES) -> dict[str, CollectorRun]:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single" if len(ids) == 1 else "manual", collector_ids=ids,
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        rows = (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalars().all()
    return {r.collector_id: r for r in rows}


async def _all(model, current: bool = True) -> list:
    async with SessionLocal() as s:
        rows = (await s.execute(select(model))).scalars().all()
    return [r for r in rows if not current or r.deleted_at is None]


def test_registered_with_the_planned_declarations():
    reg = load_collectors()
    a, s = reg.get("entra.applications"), reg.get("entra.service_principals")
    assert a.permissions == ("Application.Read.All",) and a.depends_on == ("entra.users",)
    assert s.permissions == ("Application.Read.All", "Directory.Read.All", "AuditLog.Read.All")
    assert s.depends_on == ("entra.applications",) and a.phase == s.phase == 2


async def test_applications_collects_credentials_owners_and_named_permissions():
    await _seed()
    fake = FakeGraph()
    runs = await _run(fake, ["entra.applications"])
    row = runs["entra.applications"]
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["apps"] == 3 and row.detail["credentials"] == 4
    apps = {a.id: a for a in await _all(Application)}
    assert set(apps) == {APP1, APP2, APP3}
    assert apps[APP1].password_credential_count == 2 and apps[APP1].key_credential_count == 1
    assert apps[APP1].owner_count == 2 and apps[APP2].owner_count == 2  # second owners page followed
    assert apps[APP3].owner_count == 0
    creds = await _all(ApplicationCredential)
    assert len(creds) == 4
    blob = json.dumps([c.raw_json for c in creds] + [a.raw_json for a in apps.values()], default=str)
    assert "SHOULD-NEVER-BE-STORED" not in blob and "BASE64-KEY-MATERIAL" not in blob
    perms = {(p.application_id, p.permission_id): p for p in await _all(ApplicationPermission)}
    assert len(perms) == 4
    mail = perms[(APP1, "aaaa0001-0000-4000-8000-0000000000a1")]
    assert mail.permission_name == "Mail.ReadWrite.All" and mail.is_all and mail.is_write
    # A resource that isn't in the tenant (404): the ID stays, no risk guessed.
    unnamed = perms[(APP3, "eeee0000-0000-4000-8000-000000000001")]
    assert unnamed.permission_name is None and not unnamed.is_all
    assert {o.owner_type for o in await _all(ApplicationOwner)} == {"user", "service_principal"}
    # One batch of owners; one of resource definitions; no per-app list calls.
    assert sum(1 for p in fake.batch_urls if p.endswith("/owners")) == 3
    assert apps[APP1].required_permission_count is None  # derived later, not by the collector


async def test_applications_second_run_retires_removed_credentials_and_apps():
    await _seed()
    fake = FakeGraph()
    await _run(fake, ["entra.applications"])
    page = load("applications_page1")
    page["value"][0]["passwordCredentials"] = page["value"][0]["passwordCredentials"][:1]
    page["value"] = page["value"][:1]
    page.pop("@odata.nextLink")
    fake.overrides["applications_page1"] = page
    row = (await _run(fake, ["entra.applications"]))["entra.applications"]
    assert row.status == "succeeded", row.error
    assert {a.id for a in await _all(Application)} == {APP1}
    assert len(await _all(ApplicationCredential)) == 2


async def test_applications_partial_when_owner_requests_fail_and_nothing_is_swept():
    await _seed()
    fake = FakeGraph()
    await _run(fake, ["entra.applications"])
    fake.item_status[APP2] = 500
    row = (await _run(fake, ["entra.applications"]))["entra.applications"]
    assert row.status == "partial" and "Owners could not be read for 1" in row.error
    assert len(await _all(Application)) == 3  # nothing swept, stored owners kept
    apps = {a.id: a for a in await _all(Application)}
    assert apps[APP2].owner_count == 2


async def test_applications_retries_throttled_batch_items():
    await _seed()
    fake = FakeGraph()
    fake.throttle_once = {APP1}
    row = (await _run(fake, ["entra.applications"]))["entra.applications"]
    assert row.status == "succeeded"
    apps = {a.id: a for a in await _all(Application)}
    assert apps[APP1].owner_count == 2


async def test_applications_skipped_without_permission():
    await _seed()
    row = (await _run(FakeGraph(), ["entra.applications"], roles=["User.Read.All"]))["entra.applications"]
    assert row.status == "skipped" and "Application.Read.All" in row.skip_reason


async def test_service_principals_end_to_end():
    await _seed()
    fake = FakeGraph()
    runs = await _run(fake, ["entra.applications", "entra.service_principals"])
    row = runs["entra.service_principals"]
    assert row.status == "succeeded", row.error or row.skip_reason
    sps = {s.id: s for s in await _all(ServicePrincipal)}
    assert {s.id for s in sps.values()} == {S1, GRAPH_SP, S2, S3}
    assert sps[GRAPH_SP].publisher_kind == "microsoft" and sps[S1].publisher_kind == "this_tenant"
    assert sps[S2].publisher_kind == "other_tenant" and sps[GRAPH_SP].owner_count is None
    assert sps[S1].owner_count == 2 and sps[S2].owner_count == 0
    # Microsoft's own apps get no owners request; every service principal gets assignments.
    assert not any(GRAPH_SP in p and p.endswith("/owners") for p in fake.batch_urls)
    assert sum(1 for p in fake.batch_urls if p.endswith("/appRoleAssignments")) == 4
    roles = {r.id: r for r in await _all(ServicePrincipalAppRole)}
    assert roles["as000001"].permission_name == "Mail.ReadWrite.All"
    assert roles["as000001"].is_all and roles["as000001"].is_write
    assert roles["as000002"].permission_name == "User.Read.All" and not roles["as000002"].is_write
    assert len(await _all(ServicePrincipalOwner)) == 2
    grants = {g.id: g for g in await _all(DelegatedGrant)}
    assert set(grants) == {"gr000001", "gr000002"} and grants["gr000001"].is_write
    assert row.detail["grants"] == 2 and row.detail["assignments"] == 2
    # Tenant-wide grants: two pages, never one call per service principal.
    assert sum(1 for r in fake.requests if r.url.path.endswith("/oauth2PermissionGrants")) == 2
    signins = {a.app_id: a for a in await _all(AppSignInActivity)}
    assert len(signins) == 2 and len(await _all(AppCredentialSignIn)) == 1
    assert row.detail["sign_in_activity"] == {"collected": True, "reason": None}


async def test_derive_rolls_risk_up_to_service_principals_and_applications():
    await _seed()
    await _run(FakeGraph(), ["entra.applications", "entra.service_principals"])
    async with SessionLocal() as s:
        run_id = (await s.execute(select(CollectorRun.collection_run_id))).scalars().first()
    await derive.run_derive(SessionLocal, run_id)
    sps = {s.id: s for s in await _all(ServicePrincipal)}
    assert (sps[S1].app_role_count, sps[S1].has_all_scope, sps[S1].has_write_scope) == (2, True, True)
    assert (sps[S2].delegated_grant_count, sps[S2].has_all_scope, sps[S2].has_write_scope) == (2, True, True)
    assert (sps[S3].app_role_count, sps[S3].has_all_scope) == (0, False)
    apps = {a.id: a for a in await _all(Application)}
    assert (apps[APP1].required_permission_count, apps[APP1].required_has_all,
            apps[APP1].required_has_write) == (3, True, True)
    assert apps[APP2].required_permission_count == 0 and apps[APP2].required_has_all is False


async def test_sign_in_reports_unavailable_is_reported_not_failed():
    await _seed()
    fake = FakeGraph()
    fake.sign_in_status = 403
    row = (await _run(fake, ["entra.applications", "entra.service_principals"]))["entra.service_principals"]
    assert row.status == "succeeded", row.error
    assert row.detail["sign_in_activity"]["collected"] is False
    assert "sign-in activity" in row.detail["sign_in_activity"]["reason"]
    assert await _all(AppSignInActivity) == []
    assert len(await _all(ServicePrincipal)) == 4


async def test_service_principals_partial_when_a_batch_item_fails():
    await _seed()
    fake = FakeGraph()
    fake.item_status[f"a:{S2}"] = 500
    row = (await _run(fake, ["entra.applications", "entra.service_principals"]))["entra.service_principals"]
    assert row.status == "partial" and "could not be read for 1" in row.error


async def test_service_principals_resume_after_the_checkpoint():
    """A run that failed part-way resumes after the last finished chunk (issue #130)."""
    await _seed()
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="entra.applications", enabled=True, last_success_at=NOW))
        s.add(CollectorState(
            collector_id="entra.service_principals", enabled=True,
            checkpoint={"run_id": 1, "data": {"after_id": S2, "resources": [GRAPH_SP]},
                        "saved_at": NOW.isoformat()}))
        await s.commit()
    fake = FakeGraph()
    row = (await _run(fake, ["entra.service_principals"]))["entra.service_principals"]
    assert row.status == "succeeded", row.error or row.skip_reason
    asked = [p for p in fake.batch_urls if p.endswith("/appRoleAssignments")]
    assert not any(S1 in p or S2 in p for p in asked)
    assert any(S3 in p for p in asked) and any(GRAPH_SP in p for p in asked)
    assert row.detail["resumed_after"] == S2
