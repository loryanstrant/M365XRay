"""``entra.role_assignments`` end to end: real runner, SQLite, fake Graph (issue #24)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.permissions import granted_by
from shared.role_models import RoleAssignment, RoleDefinition
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

COLLECTOR_ID = "entra.role_assignments"
P = Path(__file__).parent / "payloads" / "roles"
FULL = ["RoleManagement.Read.Directory"]
DIRECTORY_ONLY = ["Directory.Read.All"]


def load(name):
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self, *, pim=True, beta=True, eligible=True):
        self.pim, self.beta, self.eligible = pim, beta, eligible
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        self.paths.append(url.path)
        forbidden = json_response(403, load("error_forbidden"))
        if url.path == "/beta/roleManagement/directory/roleDefinitions":
            return json_response(200, load("definitions_beta")) if self.beta else forbidden
        if url.path == "/v1.0/roleManagement/directory/roleDefinitions":
            body = load("definitions_beta")
            for d in body["value"]:
                d.pop("isPrivileged")
            return json_response(200, body)
        if url.path.endswith("/roleAssignmentSchedules"):
            assert "expand=principal" in url.query
            return json_response(200, load("active_schedules")) if self.pim else forbidden
        if url.path.endswith("/roleEligibilitySchedules"):
            return json_response(200, load("eligible_schedules")) if self.eligible else forbidden
        if url.path.endswith("/roleAssignments"):
            return json_response(200, load("role_assignments_plain"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _run(fake, roles) -> CollectorRun:
    async with SessionLocal() as s:
        if await s.get(AppConfig, 1) is None:
            s.add(AppConfig(id=1, tenant_id="11111111-2222-3333-4444-555555555555",
                            client_id="00000000-0000-0000-0000-00000000c11e",
                            client_secret_encrypted="encrypted"))
            now = datetime.now(timezone.utc)
            for dep in ("entra.users", "entra.groups"):
                s.add(CollectorState(collector_id=dep, enabled=True, last_success_at=now))
            await s.commit()
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(
            CollectorRun.collection_run_id == run_id))).scalar_one()


async def _assignments():
    async with SessionLocal() as s:
        return {a.id: a for a in (await s.execute(select(RoleAssignment))).scalars().all()}


def test_registered_with_the_planned_declaration():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.source == "graph" and spec.title == "Admin roles" and spec.phase == 2
    assert spec.permissions == ("RoleManagement.Read.Directory",)


def test_permission_rules():
    assert granted_by("RoleManagement.Read.Directory", {"Directory.Read.All"}) == "Directory.Read.All"
    assert granted_by("RoleEligibilitySchedule.Read.Directory",
                      {"RoleManagement.Read.Directory"}) == "RoleManagement.Read.Directory"
    assert granted_by("RoleEligibilitySchedule.Read.Directory", {"Directory.Read.All"}) is None


async def test_pim_active_and_eligible():
    row = await _run(FakeGraph(), FULL)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["pim"] is True and row.detail["eligible"] == 1 and row.detail["active"] == 2
    assert row.detail["privileged_roles"] == 1
    got = await _assignments()
    assert set(got) == {"active:s-perm-user", "active:s-timed-sp", "eligible:e-group"}
    async with SessionLocal() as s:
        defs = {d.display_name: d.is_privileged for d in (await s.execute(select(RoleDefinition))).scalars()}
    assert defs == {"Global Administrator": True, "Global Reader": False}


async def test_falls_back_to_role_assignments_when_pim_not_permitted():
    fake = FakeGraph()
    row = await _run(fake, DIRECTORY_ONLY)
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["pim"] is False and row.detail["eligible"] is None
    assert "eligible assignments were skipped" in row.detail["eligible_skipped_reason"]
    assert not any(p.endswith("Schedules") for p in fake.paths)
    got = await _assignments()
    assert set(got) == {"active:plain-1"} and got["active:plain-1"].source == "directory"


async def test_falls_back_when_graph_refuses_the_schedules():
    row = await _run(FakeGraph(pim=False), FULL)
    assert row.detail["pim"] is False and "refused" in row.detail["eligible_skipped_reason"]
    assert set(await _assignments()) == {"active:plain-1"}


class NoExpandGraph(FakeGraph):
    """Graph refuses ``$expand=principal`` on the schedules: types must come from the database."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        if url.path.endswith(("/roleAssignmentSchedules", "/roleEligibilitySchedules")):
            self.paths.append(url.path)
            if "expand=principal" in url.query:
                return json_response(400, {"error": {"code": "BadRequest",
                                                     "message": "Expand is not supported"}})
            name = "active_schedules" if url.path.endswith("AssignmentSchedules") else "eligible_schedules"
            body = load(name)
            for item in body["value"]:
                item.pop("principal")
            return json_response(200, body)
        return super().__call__(request)


async def test_untyped_principals_are_looked_up_once_for_just_those_ids():
    """A7: no load of every user and group ID; the output is what it always was."""
    from shared.group_models import Group
    from shared.user_models import User

    async with SessionLocal() as s:
        s.add(User(id="aaaaaaaa-0000-4000-8000-000000000001"))
        s.add(User(id="eeeeeeee-0000-4000-8000-00000000000e"))  # not a principal here
        s.add(Group(id="cccccccc-0000-4000-8000-000000000001", group_type="security"))
        await s.commit()
    row = await _run(NoExpandGraph(), FULL)
    assert row.status == "succeeded", row.error or row.skip_reason
    # Three assignments, three distinct principals without a type: only those are looked up.
    assert row.detail["principals_looked_up"] == 3
    got = await _assignments()
    assert got["active:s-perm-user"].principal_type == "user"
    assert got["eligible:e-group"].principal_type == "group"
    # The service principal isn't in Users or Groups: unknown, as before.
    assert got["active:s-timed-sp"].principal_type == "unknown"
    assert got["active:s-perm-user"].principal_display_name is None


async def test_expanded_principals_need_no_lookup():
    row = await _run(FakeGraph(), FULL)
    assert row.detail["principals_looked_up"] == 0


async def test_eligible_skipped_keeps_stored_eligible_and_beta_fallback():
    await _run(FakeGraph(), FULL)
    row = await _run(FakeGraph(eligible=False, beta=False), FULL)
    assert row.detail["is_privileged_available"] is False
    got = await _assignments()
    assert got["eligible:e-group"].deleted_at is None  # not swept: it wasn't read
    assert row.detail["eligible"] is None
