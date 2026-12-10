"""``teams.user_apps`` end to end: real runner, SQLite, fake Graph (``httpx.MockTransport``), issue #181."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.permissions import is_granted
from shared.teams_app_models import TeamsApp
from shared.teams_apps import is_builtin, other_distribution
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.user_models import User, UserLicence
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.teams_user_apps import COLLECTOR_ID, PERMISSION, transform_user_installs

NOW = datetime.now(timezone.utc)
ROLES = ["TeamsAppInstallation.Read.All"]
# U[0] built-in + organisation + sideloaded apps, U[1] built-in only over two pages, U[2] guest,
# U[3] unlicensed, U[4] disabled, U[5] no Teams (404).
U = [f"33333333-0000-0000-0000-00000000000{i}" for i in range(1, 7)]
S1, S2, S3, O1, SIDE = "app-store-1", "app-store-2", "app-store-3", "app-org-1", "app-side-1"


def install(app_id: str, name: str, *, version: str = "1.0.0") -> dict:
    return {"id": f"inst-{app_id}", "teamsAppDefinition": {
        "teamsAppId": app_id, "displayName": name, "version": version, "publishingState": "published"}}


class FakeGraph:
    def __init__(self) -> None:
        self.batch_urls: list[str] = []
        self.batch_sizes: list[int] = []
        self.paged_urls: list[str] = []
        self.status: dict[str, int] = {}
        self.u0_org = True

    def _item(self, req: dict) -> dict:
        rid, url = req["id"], req["url"]
        self.batch_urls.append(url)
        if rid in self.status:
            return {"id": rid, "status": self.status[rid], "body": {"error": {"code": "x"}}}
        if rid == U[5]:
            return {"id": rid, "status": 404, "body": {"error": {"code": "ResourceNotFound"}}}
        if rid == U[0]:
            value = [install(S1, "Planner"), install(S2, "Wiki"), install(SIDE, "Field bot")]
            if self.u0_org:
                value.append(install(O1, "Intranet links"))
            value.append(install(S1, "Planner"))  # a repeat is counted once
            body: dict = {"value": value}
        else:
            body = {"value": [install(S1, "Planner")],
                    "@odata.nextLink": f"https://graph.microsoft.com/v1.0/users/{rid}/teamwork/installedApps"
                                       "?$expand=teamsAppDefinition&$skiptoken=page2"}
        return {"id": rid, "status": 200, "body": body}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        if url.path == "/v1.0/$batch":
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batch_sizes.append(len(reqs))
            return json_response(200, {"responses": [self._item(r) for r in reqs]})
        if url.path.endswith("/teamwork/installedApps"):
            self.paged_urls.append(unquote(url.query))
            return json_response(200, {"value": [install(S2, "Wiki"), install(S3, "Forms")]})
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _seed(*, catalogue: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="22220000-0000-4000-8000-000000000000",
                        client_id="00000000-0000-0000-0000-00000000c11e", client_secret_encrypted="encrypted"))
        for i, uid in enumerate(U):
            s.add(User(id=uid, display_name=f"User {i}", user_principal_name=f"u{i}@contoso.com",
                       user_type="Guest" if i == 2 else "Member", account_enabled=i != 4))
        await s.flush()
        for i, uid in enumerate(U):
            if i != 3:
                s.add(UserLicence(user_id=uid, sku_id="sku-1"))
        for dep in ("entra.users", "teams.apps_catalogue"):
            s.add(CollectorState(collector_id=dep, enabled=True, last_success_at=NOW))
        if catalogue:
            s.add_all([TeamsApp(id=a, display_name=a, distribution_method="store") for a in (S1, S2, S3)])
            s.add(TeamsApp(id=O1, display_name="Intranet links", distribution_method="organization"))
        await s.commit()


async def _run(fake: FakeGraph, roles=ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _all(model, current: bool = True) -> list:
    async with SessionLocal() as s:
        rows = (await s.execute(select(model))).scalars().all()
    return [r for r in rows if not current or r.deleted_at is None]


def test_registered_and_permission_alternatives():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.permissions == (PERMISSION,) and spec.phase == 3 and spec.default_schedule == "weekly"
    assert set(spec.depends_on) == {"entra.users", "teams.apps_catalogue"}
    assert is_granted(PERMISSION, ["TeamsAppInstallation.ReadForUser.All"])
    assert is_granted(PERMISSION, ["TeamsAppInstallation.Read.All"])
    assert not is_granted(PERMISSION, ["TeamsAppInstallation.ReadForTeam.All"])


def test_built_in_rule():
    assert is_builtin("store") and is_builtin("Store")
    assert not is_builtin("organization") and not is_builtin(None)
    assert other_distribution("organization") == "organization" and other_distribution(None) == "sideloaded"


def test_transform_counts_built_in_and_other():
    catalogue = {S1: "store", S2: "store", O1: "organization"}
    items = [install(S1, "Planner"), install(S1, "Planner"), install(O1, "Intranet"), install(SIDE, "Bot"),
             {"id": "no-app-id"}, "junk"]
    counts, others, app_ids = transform_user_installs("u", items, catalogue)
    assert counts["total_installs"] == 4 and counts["builtin_installs"] == 1 and counts["other_installs"] == 3
    assert {(o["teams_app_id"], o["distribution_method"]) for o in others} == {
        (O1, "organization"), (SIDE, "sideloaded")}
    assert app_ids == [S1, O1, SIDE]


async def test_reads_enabled_licensed_members_with_batch_and_paging():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    counts = {c.user_id: c for c in await _all(UserTeamsAppCount)}
    assert set(counts) == {U[0], U[1]}  # no guest, unlicensed or disabled user; the 404 has no row
    assert (counts[U[0]].total_installs, counts[U[0]].builtin_installs, counts[U[0]].other_installs) == (4, 2, 2)
    # U[1]: Planner on the first page, Wiki and Forms followed from @odata.nextLink: all built in.
    assert (counts[U[1]].total_installs, counts[U[1]].builtin_installs, counts[U[1]].other_installs) == (3, 3, 0)
    others = {(a.user_id, a.teams_app_id): a for a in await _all(UserTeamsApp)}
    assert set(others) == {(U[0], O1), (U[0], SIDE)}
    assert others[(U[0], O1)].distribution_method == "organization"
    assert others[(U[0], SIDE)].distribution_method == "sideloaded"
    assert others[(U[0], SIDE)].display_name == "Field bot"
    # $top is rejected by this endpoint, so it is never sent; the expand is.
    assert fake.batch_urls and all("$top" not in u and "$expand=teamsAppDefinition" in u for u in fake.batch_urls)
    assert all("$top" not in q for q in fake.paged_urls) and len(fake.paged_urls) == 1
    assert max(fake.batch_sizes) <= 20 and sum(fake.batch_sizes) == 3  # U[0], U[1], U[5]
    # People per catalogue app (built-in apps included), zero for an app nobody has.
    apps = {a.id: a.user_install_count for a in await _all(TeamsApp)}
    assert apps == {S1: 2, S2: 2, S3: 1, O1: 1}
    assert row.detail["people"] == 2 and row.detail["no_teams"] == 1 and row.detail["people_with_other_apps"] == 1


async def test_an_uninstalled_app_is_no_longer_current():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.u0_org = False
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    assert {(a.user_id, a.teams_app_id) for a in await _all(UserTeamsApp)} == {(U[0], SIDE)}
    counts = {c.user_id: c for c in await _all(UserTeamsAppCount)}
    assert counts[U[0]].other_installs == 1


async def test_skipped_without_the_permission_and_when_every_read_is_refused():
    await _seed()
    row = await _run(FakeGraph(), roles=["TeamsAppInstallation.ReadForTeam.All"])
    assert row.status == "skipped" and PERMISSION in row.skip_reason
    fake = FakeGraph()
    fake.status = {U[0]: 403, U[1]: 403, U[5]: 403}
    row = await _run(fake)
    assert row.status == "skipped"
    assert await _all(UserTeamsAppCount) == []


async def test_a_failed_read_makes_the_run_partial_and_keeps_the_rest():
    await _seed()
    fake = FakeGraph()
    fake.status = {U[1]: 500}
    row = await _run(fake)
    assert row.status == "partial" and "1 person" in row.error
    assert {c.user_id for c in await _all(UserTeamsAppCount)} == {U[0]}
    assert all(a.user_install_count is None for a in await _all(TeamsApp))  # a lower bound is not written


async def test_skipped_while_the_catalogue_is_empty():
    await _seed(catalogue=False)
    row = await _run(FakeGraph())
    assert row.status == "skipped" and "catalogue" in row.skip_reason
