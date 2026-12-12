"""B3: owners in the list call and catalogue-first naming, for ``entra.applications`` and
``entra.service_principals`` (real runner, SQLite, fake Graph with synthetic payloads).

Graph allows one ``$expand`` per request on directory objects and returns at most 20
related objects, so owners are expanded on the list (every owner type, by ID) and read
separately only for an object that came back with exactly 20. App role assignments stay
batched. Resource definitions are read only for resources the stored catalogue can't name.
"""
from __future__ import annotations

import json
from urllib.parse import unquote, urlsplit

import httpx

from shared import app_risk
from shared.app_models import Application, ApplicationOwner, ServicePrincipal, ServicePrincipalAppRole
from shared.db import SessionLocal
from shared.user_models import User
from tests.payloads.framework.fakes import json_response
from tests.test_entra_apps_collectors import (
    APP1,
    APP2,
    APP3,
    GRAPH_APP,
    GRAPH_SP,
    S1,
    S2,
    S3,
    FakeGraph,
    _all,
    _run,
    _seed,
)
from worker.collectors import entra_applications, entra_service_principals

USER = "ab000001-0000-4000-8000-000000000001"
OWNER_SP = "ab000001-0000-4000-8000-000000000002"
OTHER_RESOURCE = "99990000-0000-4000-8000-000000000009"


def _ref(oid: str, kind: str = "user") -> dict:
    return {"@odata.type": f"#microsoft.graph.{kind}", "id": oid}


def _twenty(tag: str) -> list[dict]:
    return [_ref(f"ac0000{tag}-0000-4000-8000-{i:012d}") for i in range(20)]


class ExpandGraph(FakeGraph):
    """The fake Graph, honouring ``$expand=owners($select=id)`` on the two list calls."""

    def __init__(self, *, refuse: bool = False) -> None:
        super().__init__()
        self.refuse = refuse
        self.list_queries: list[tuple[str, str]] = []
        self.expanded = {
            APP1: [_ref(USER), _ref(OWNER_SP, "servicePrincipal")],
            APP2: _twenty("01"),  # at the cap: read in full through $batch (2 owners, paged)
            APP3: [],
            S1: [_ref(USER), _ref(OWNER_SP, "servicePrincipal")],
            S2: _twenty("02"),  # at the cap: read in full (none, per the fake)
            S3: [],
            GRAPH_SP: [_ref(USER)],  # Microsoft's own: never stored
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        q = unquote(url.query)
        if url.path not in ("/v1.0/applications", "/v1.0/servicePrincipals"):
            return super().__call__(request)
        self.list_queries.append((url.path, q))
        if self.refuse and "$expand=" in q:
            self.requests.append(request)
            return json_response(400, {"error": {"code": "Request_BadRequest",
                                                 "message": "Expand is not supported here."}})
        resp = super().__call__(request)
        if self.refuse:
            return resp
        body = json.loads(resp.content)
        for item in body.get("value", []):
            item["owners"] = self.expanded.get(item["id"], [])
        return json_response(200, body)


async def _seed_user() -> None:
    async with SessionLocal() as s:
        s.add(User(id=USER, display_name="Alex Example", user_principal_name="alex@contoso.example"))
        await s.commit()


def _owner_reads(fake: FakeGraph) -> list[str]:
    return [p for p in fake.batch_urls if p.endswith("/owners")]


async def test_application_owners_come_with_the_list_and_the_cap_is_read_in_full():
    await _seed()
    await _seed_user()
    fake = ExpandGraph()
    row = (await _run(fake, ["entra.applications"]))["entra.applications"]
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["owners_expanded"] is True and row.detail["owner_reads"] == 1
    first = [q for p, q in fake.list_queries if p == "/v1.0/applications"][0]
    assert "$expand=owners($select=id)" in first and "$top=999" in first
    # Only the registration at the 20-item cap is read separately.
    assert _owner_reads(fake) == [f"/applications/{APP2}/owners"]
    apps = {a.id: a for a in await _all(Application)}
    assert (apps[APP1].owner_count, apps[APP2].owner_count, apps[APP3].owner_count) == (2, 2, 0)
    owners = {(o.application_id, o.owner_id): o for o in await _all(ApplicationOwner)}
    user, sp = owners[(APP1, USER)], owners[(APP1, OWNER_SP)]
    # Every owner type is kept; the user's name comes from the stored user.
    assert (user.owner_type, user.display_name, user.user_principal_name) == (
        "user", "Alex Example", "alex@contoso.example")
    assert sp.owner_type == "service_principal" and sp.display_name is None


async def test_a_stored_owner_name_survives_an_id_only_expand():
    await _seed()
    fake = FakeGraph()  # first run: no expand, names from the full owners read
    await _run(fake, ["entra.applications"])
    row = (await _run(ExpandGraph(), ["entra.applications"]))["entra.applications"]
    assert row.status == "succeeded", row.error
    owners = {(o.application_id, o.owner_id): o for o in await _all(ApplicationOwner)}
    # The owning service principal isn't stored anywhere, but its earlier name is kept.
    assert owners[(APP1, OWNER_SP)].display_name == "Automation"


async def test_service_principal_owners_come_with_the_list_at_100_a_page():
    await _seed()
    await _seed_user()
    fake = ExpandGraph()
    row = (await _run(fake, ["entra.applications", "entra.service_principals"]))[
        "entra.service_principals"]
    assert row.status == "succeeded", row.error or row.skip_reason
    first = [q for p, q in fake.list_queries if p == "/v1.0/servicePrincipals"][0]
    assert "$expand=owners($select=id)" in first and "$top=100" in first
    assert row.detail["owners_expanded"] is True and row.detail["owner_reads"] == 1
    assert [p for p in _owner_reads(fake) if p.startswith("/servicePrincipals/")] == [
        f"/servicePrincipals/{S2}/owners"]
    # App role assignments are still batched for every service principal.
    assert sum(1 for p in fake.batch_urls if p.endswith("/appRoleAssignments")) == 4
    sps = {s.id: s for s in await _all(ServicePrincipal)}
    assert (sps[S1].owner_count, sps[S2].owner_count, sps[S3].owner_count) == (2, 0, 0)
    assert sps[GRAPH_SP].owner_count is None  # Microsoft's own: owners not stored


async def test_refused_expand_falls_back_to_batched_owners():
    await _seed()
    fake = ExpandGraph(refuse=True)
    runs = await _run(fake, ["entra.applications", "entra.service_principals"])
    apps_row, sps_row = runs["entra.applications"], runs["entra.service_principals"]
    assert apps_row.status == "succeeded" and sps_row.status == "succeeded", (
        apps_row.error, sps_row.error)
    assert apps_row.detail["owners_expanded"] is False
    assert sps_row.detail["owners_expanded"] is False
    # Every registration and every non-Microsoft service principal: owners batched, as before.
    assert sum(1 for p in _owner_reads(fake) if p.startswith("/applications/")) == 3
    assert sum(1 for p in _owner_reads(fake) if p.startswith("/servicePrincipals/")) == 3
    apps = {a.id: a for a in await _all(Application)}
    assert (apps[APP1].owner_count, apps[APP2].owner_count) == (2, 2)


async def test_permissions_are_named_from_the_catalogue_before_reading_definitions(monkeypatch):
    known = {
        (GRAPH_APP, "aaaa0001-0000-4000-8000-0000000000a1", app_risk.KIND_ROLE): "Mail.ReadWrite.All",
        (GRAPH_APP, "aaaa0001-0000-4000-8000-0000000000a2", app_risk.KIND_ROLE): "User.Read.All",
        (GRAPH_APP, "bbbb0001-0000-4000-8000-0000000000b1", app_risk.KIND_SCOPE): "User.Read",
    }

    async def catalogue() -> bool:
        app_risk.set_permission_lookup(lambda rid, pid, kind: known.get((rid, pid, kind)))
        return True

    monkeypatch.setattr(entra_applications, "install_catalogue_lookup", catalogue)
    monkeypatch.setattr(entra_service_principals, "install_catalogue_lookup", catalogue)
    try:
        await _seed()
        fake = FakeGraph()
        runs = await _run(fake, ["entra.applications", "entra.service_principals"])
    finally:
        app_risk.set_permission_lookup(None)
    apps_row, sps_row = runs["entra.applications"], runs["entra.service_principals"]
    assert apps_row.status == "succeeded", apps_row.error
    assert sps_row.status == "succeeded", sps_row.error
    # Microsoft Graph is fully named by the catalogue: its definitions are never read.
    assert not any(GRAPH_APP in p for p in fake.batch_urls)
    assert fake.batch_urls.count(f"/servicePrincipals/{GRAPH_SP}") == 0
    # The resource the catalogue doesn't know is still read.
    assert any(OTHER_RESOURCE in p for p in fake.batch_urls)
    assert apps_row.detail["definitions_fetched"] == 1
    assert apps_row.detail["resources_named_from_catalogue"] == 1
    assert sps_row.detail["definitions_fetched"] == 0
    roles = {r.id: r for r in await _all(ServicePrincipalAppRole)}
    assert roles["as000001"].permission_name == "Mail.ReadWrite.All"
    assert roles["as000002"].permission_name == "User.Read.All"
