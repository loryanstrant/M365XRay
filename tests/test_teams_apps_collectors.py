"""``teams.apps_catalogue`` and ``teams.installed_apps`` end to end: real runner, SQLite,
fake Graph with synthetic payloads (issue #35)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.app_models import ServicePrincipal
from shared.db import SessionLocal
from shared.group_models import Group
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.team_models import Team
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

PAYLOADS = Path(__file__).parent / "payloads" / "teams_apps"
NOW = datetime.now(timezone.utc)
ROLES = ["AppCatalog.Read.All", "TeamsAppInstallation.Read.All"]
C1, C2, C3 = (f"10000000-0000-4000-8000-0000000000c{i}" for i in (1, 2, 3))
E1, E2 = "aaaa0000-0000-4000-8000-000000000001", "aaaa0000-0000-4000-8000-000000000002"
TEAMS = [f"7e000000-0000-4000-8000-0000000000{i:02d}" for i in range(1, 6)]


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self) -> None:
        self.installed = {t: "installed_plain" for t in TEAMS}
        self.installed[TEAMS[0]] = "installed_mixed"
        self.installed[TEAMS[1]] = "installed_mixed"
        self.grants = {t: "empty" for t in TEAMS}
        self.grants[TEAMS[0]] = "grants_one"
        self.item_status: dict[str, int] = {}
        self.catalogue_status: int | None = None
        self.batch_ids: list[str] = []
        self.catalogue_queries: list[str] = []

    def _item(self, req: dict) -> dict:
        rid = req["id"]
        self.batch_ids.append(rid)
        if rid in self.item_status:
            status = self.item_status[rid]
            return {"id": rid, "status": status,
                    "body": load("error_forbidden" if status == 403 else "error_not_found")}
        kind, team = rid.split(":", 1)
        name = (self.installed if kind == "i" else self.grants).get(team)
        if name is None:
            return {"id": rid, "status": 404, "body": load("error_not_found")}
        return {"id": rid, "status": 200, "headers": {}, "body": load(name)}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        q = unquote(url.query)
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path == "/v1.0/appCatalogs/teamsApps":
            self.catalogue_queries.append(q)
            if self.catalogue_status:
                return json_response(self.catalogue_status, load("error_forbidden"))
            return json_response(200, load("catalogue_page2" if "skiptoken=page2" in q else "catalogue_page1"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _seed(teams: list[str] = TEAMS) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="22220000-0000-4000-8000-000000000000",
                        client_id="00000000-0000-0000-0000-00000000c11e", client_secret_encrypted="encrypted"))
        s.add(CollectorState(collector_id="entra.groups", enabled=True, last_success_at=NOW))
        for i, t in enumerate(teams):
            s.add(Group(id=t, display_name=f"Team {i}", group_type="m365", is_team=True))
        s.add(Group(id="7e000000-0000-4000-8000-00000000ffff", display_name="Not a team",
                    group_type="m365", is_team=False))
        await s.commit()


async def _run(fake: FakeGraph, ids: list[str], *, roles=ROLES) -> dict[str, CollectorRun]:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single" if len(ids) == 1 else "manual", collector_ids=ids,
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        rows = (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalars().all()
    return {r.collector_id: r for r in rows}


async def _all(model, current: bool = True) -> list:
    async with SessionLocal() as s:
        rows = (await s.execute(select(model))).scalars().all()
    return [r for r in rows if not current or r.deleted_at is None]


def test_registered_and_independent():
    reg = load_collectors()
    c, i = reg.get("teams.apps_catalogue"), reg.get("teams.installed_apps")
    assert c.permissions == ("AppCatalog.Read.All",) and c.depends_on == () and c.phase == 3
    assert i.permissions == ("TeamsAppInstallation.ReadForTeam.All",) and i.depends_on == ("entra.groups",)


async def test_catalogue_follows_paging_and_links_to_entra_apps():
    await _seed()
    async with SessionLocal() as s:
        s.add(ServicePrincipal(id="bbbb0000-0000-4000-8000-000000000001", app_id=E1, display_name="Polls app"))
        await s.commit()
    fake = FakeGraph()
    row = (await _run(fake, ["teams.apps_catalogue"]))["teams.apps_catalogue"]
    assert row.status == "succeeded", row.error or row.skip_reason
    apps = {a.id: a for a in await _all(TeamsApp)}
    assert set(apps) == {C1, C2, C3}  # the item without an id is skipped
    assert apps[C1].azure_ad_app_id == E1 and apps[C1].requested_rsc_write is True
    assert apps[C2].distribution_method == "organization" and apps[C3].definition_count == 0
    assert row.detail["apps"] == 3 and row.detail["matched_in_this_tenant"] == 1
    assert row.detail["by_distribution"] == {"store": 2, "organization": 1}
    assert len(fake.catalogue_queries) == 2 and all("$top" not in q for q in fake.catalogue_queries)
    assert apps[C1].install_count is None  # installs come from the other collector


async def test_catalogue_skipped_without_permission_and_when_refused():
    await _seed()
    row = (await _run(FakeGraph(), ["teams.apps_catalogue"], roles=["User.Read.All"]))["teams.apps_catalogue"]
    assert row.status == "skipped" and "AppCatalog.Read.All" in row.skip_reason
    fake = FakeGraph()
    fake.catalogue_status = 403
    row = (await _run(fake, ["teams.apps_catalogue"]))["teams.apps_catalogue"]
    assert row.status == "skipped"


async def test_installed_apps_stores_notable_installs_counts_the_rest_and_reads_grants():
    await _seed()
    fake = FakeGraph()
    async with SessionLocal() as s:  # what teams.teams leaves behind
        s.add_all([Team(id=t, display_name=t[-2:]) for t in TEAMS])
        await s.commit()
    runs = await _run(fake, ["teams.apps_catalogue", "teams.installed_apps"])
    row = runs["teams.installed_apps"]
    assert row.status == "succeeded", row.error or row.skip_reason
    # Every install is counted on the team (#141), stored row or not.
    async with SessionLocal() as s:
        counts = {t.id: t.installed_app_count for t in (await s.execute(select(Team))).scalars().all()}
    assert [counts[t] for t in TEAMS] == [3, 3, 2, 2, 2]
    # Only the five teams (not the plain group) were read, two items each.
    assert sorted(set(fake.batch_ids)) == sorted([f"i:{t}" for t in TEAMS] + [f"g:{t}" for t in TEAMS])
    assert row.detail["teams"] == 5 and row.detail["installations"] == 2 * 3 + 3 * 2
    installs = await _all(TeamInstalledApp)
    # Contoso Polls (consent) and the sideloaded app in two teams; Planner and Wiki not stored.
    assert sorted((i.team_id, i.display_name) for i in installs) == sorted(
        [(t, n) for t in TEAMS[:2] for n in ("Contoso Polls", "Quick tool")])
    grants = await _all(TeamPermissionGrant)
    assert {g.permission for g in grants} == {"ChannelMessage.Send.Group", "TeamMember.Read.Group"}
    assert all(g.team_id == TEAMS[0] and g.client_app_id == E1 for g in grants)
    apps = {a.id: a for a in await _all(TeamsApp)}
    assert apps[C1].install_count == 2 and apps[C2].install_count == 0
    assert row.detail["uncatalogued_apps"] >= 1


async def test_installed_apps_second_run_retires_removed_installs_and_grants():
    await _seed()
    fake = FakeGraph()
    await _run(fake, ["teams.installed_apps"])
    fake.installed[TEAMS[1]] = "installed_plain"
    fake.grants[TEAMS[0]] = "empty"
    row = (await _run(fake, ["teams.installed_apps"]))["teams.installed_apps"]
    assert row.status == "succeeded", row.error
    assert {i.team_id for i in await _all(TeamInstalledApp)} == {TEAMS[0]}
    assert await _all(TeamPermissionGrant) == []


async def test_installed_apps_partial_when_a_team_fails_and_nothing_is_swept():
    await _seed()
    fake = FakeGraph()
    await _run(fake, ["teams.installed_apps"])
    before = len(await _all(TeamInstalledApp))
    fake.item_status[f"i:{TEAMS[1]}"] = 500
    row = (await _run(fake, ["teams.installed_apps"]))["teams.installed_apps"]
    assert row.status == "partial" and "could not be read" in row.error
    assert len(await _all(TeamInstalledApp)) == before


async def test_installed_apps_gone_team_is_skipped_not_failed():
    await _seed()
    fake = FakeGraph()
    fake.item_status[f"i:{TEAMS[2]}"] = 404
    row = (await _run(fake, ["teams.installed_apps"]))["teams.installed_apps"]
    assert row.status == "succeeded" and row.detail["gone"] == 1


async def test_installed_apps_all_refused_is_a_permission_skip():
    await _seed()
    fake = FakeGraph()
    for t in TEAMS:
        fake.item_status[f"i:{t}"] = 403
        fake.item_status[f"g:{t}"] = 403
    row = (await _run(fake, ["teams.installed_apps"]))["teams.installed_apps"]
    assert row.status == "skipped" and "TeamsAppInstallation" in row.skip_reason


async def test_installed_apps_accepts_read_all_in_place_of_read_for_team():
    await _seed()
    row = (await _run(FakeGraph(), ["teams.installed_apps"], roles=["TeamsAppInstallation.Read.All"]))[
        "teams.installed_apps"]
    assert row.status == "succeeded"
    skipped = (await _run(FakeGraph(), ["teams.installed_apps"], roles=["Group.Read.All"]))["teams.installed_apps"]
    assert skipped.status == "skipped"


async def test_installed_apps_resumes_from_a_checkpoint_with_its_tally():
    await _seed()
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="teams.installed_apps", enabled=True, checkpoint={
            "run_id": 0, "data": {"after_id": TEAMS[2], "tally": {C1: 7}, "stats": {"teams": 3}}}))
        await s.commit()
    fake = FakeGraph()
    row = (await _run(fake, ["teams.installed_apps"]))["teams.installed_apps"]
    assert row.status == "succeeded", row.error
    assert sorted(set(fake.batch_ids)) == sorted([f"i:{t}" for t in TEAMS[3:]] + [f"g:{t}" for t in TEAMS[3:]])
    assert row.detail["teams"] == 5  # 3 before the restart, 2 after
