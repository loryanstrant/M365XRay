"""``groups.details`` end to end: real runner, SQLite, fake Graph (``httpx.MockTransport``)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.group_details_models import GroupDetail
from shared.group_models import Group
from shared.models import AppConfig, CollectorRun, CollectorState
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.groups_details import COLLECTOR_ID

TENANT = "11111111-2222-3333-4444-555555555555"
G = [f"11111111-0000-0000-0000-00000000000{i}" for i in range(1, 6)]
ROLES = ["Group.Read.All", "Sites.Read.All"]


class FakeGraph:
    def __init__(self) -> None:
        self.settings_status = 200
        self.no_site: set[str] = set()
        self.items: list[dict] = []

    def _item(self, req: dict) -> dict:
        parts = unquote(urlsplit(req["url"]).path).strip("/").split("/")
        gid = parts[1]
        if len(parts) == 2:  # the group itself: settings
            if self.settings_status != 200:
                return {"id": req["id"], "status": self.settings_status,
                        "body": {"error": {"code": "ErrorAccessDenied"}}}
            return {"id": req["id"], "status": 200, "body": {
                "id": gid, "hideFromAddressLists": gid == G[0], "hideFromOutlookClients": False,
                "allowExternalSenders": True, "autoSubscribeNewMembers": False}}
        if gid in self.no_site:
            return {"id": req["id"], "status": 404, "body": {"error": {"code": "itemNotFound"}}}
        return {"id": req["id"], "status": 200, "body": {
            "id": f"contoso.sharepoint.com,{gid},{gid}", "displayName": "Site",
            "webUrl": f"https://contoso.sharepoint.com/sites/{gid[-1]}"}}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert urlsplit(str(request.url)).path == "/v1.0/$batch"
        reqs = json.loads(request.content)["requests"]
        assert len(reqs) <= 20
        self.items.extend(reqs)
        return json_response(200, {"responses": [self._item(r) for r in reqs]})


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        for i, gid in enumerate(G):
            s.add(Group(id=gid, display_name=f"Group {i}", group_type="m365" if i < 3 else "security",
                        is_dynamic=False, is_team=False, is_viva_engage=False,
                        owners_supported=True))
        s.add(CollectorState(collector_id="entra.groups", enabled=True,
                             last_success_at=datetime.now(timezone.utc)))
        await s.commit()


async def _run(fake: FakeGraph, roles=ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _details() -> dict[str, GroupDetail]:
    async with SessionLocal() as s:
        return {d.group_id: d for d in (await s.execute(select(GroupDetail))).scalars().all()}


def test_registered():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.depends_on == ("entra.groups",)
    assert set(spec.permissions) == {"Group.Read.All", "Sites.Read.All"}
    assert spec.phase == 3


async def test_reads_only_m365_groups_and_links_sites():
    await _seed()
    fake = FakeGraph()
    fake.no_site.add(G[2])
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    d = await _details()
    assert set(d) == set(G[:3])  # the two security groups are not asked about
    assert d[G[0]].hide_from_address_lists is True and d[G[1]].hide_from_address_lists is False
    assert d[G[0]].allow_external_senders is True and d[G[0]].settings_status == "collected"
    assert d[G[0]].site_status == "found" and d[G[0]].site_web_url.startswith("https://contoso")
    assert d[G[2]].site_status == "none" and d[G[2]].site_id is None
    assert len(fake.items) == 6
    assert row.detail["sites_found"] == 2 and row.detail["groups_without_site"] == 1


async def test_second_run_reads_only_what_is_stale():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.items.clear()
    row = await _run(fake)
    assert row.status == "succeeded" and fake.items == []
    # Settings are re-read after the 28-day backstop (sooner on the rolling cycle, see
    # tests/test_efficiency_teams_groups.py); a read a week ago is still fresh.
    async with SessionLocal() as s:
        det = await s.get(GroupDetail, G[0])
        det.collected_at = datetime.now(timezone.utc) - timedelta(days=29)
        await s.commit()
    await _run(fake)
    assert [i["url"].split("?")[0] for i in fake.items] == [f"/groups/{G[0]}"]


async def test_refused_settings_stop_after_one_page_and_site_still_collected():
    await _seed()
    fake = FakeGraph()
    fake.settings_status = 403
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    d = await _details()
    assert all(x.settings_status == "forbidden" and x.hide_from_address_lists is None for x in d.values())
    assert all(x.site_status == "found" for x in d.values())
    assert row.detail["settings_refused"] == 3 and "Group.Read.All" in row.detail["settings_note"]


async def test_groups_after_the_refused_page_are_forbidden_not_collected(monkeypatch):
    """Found live: once settings were blocked, later groups got a row from their site link
    and the column default made them look "collected" with no values."""
    from worker.collectors import groups_details
    monkeypatch.setattr(groups_details, "PAGE", 2)
    await _seed()
    fake = FakeGraph()
    fake.settings_status = 403
    row = await _run(fake)
    assert row.status == "succeeded", row.error
    d = await _details()
    assert set(d) == set(G[:3])
    assert {x.settings_status for x in d.values()} == {"forbidden"}
    assert all(x.site_status == "found" for x in d.values())
    # Only the first page asked for settings.
    assert sum(1 for i in fake.items if "/sites/" not in i["url"]) == 2


async def test_deleted_group_retires_its_details():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    async with SessionLocal() as s:
        (await s.get(Group, G[1])).deleted_at = datetime.now(timezone.utc)
        await s.commit()
    await _run(fake)
    d = await _details()
    assert d[G[1]].deleted_at is not None and d[G[0]].deleted_at is None


async def test_runs_without_the_sites_permission_and_records_what_was_skipped():
    """Sites.Read.All is optional here: settings are read, the site link is not asked for."""
    await _seed()
    fake = FakeGraph()
    row = await _run(fake, roles=["Group.Read.All"])
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["skipped_optional_permissions"] == ["Sites.Read.All"]
    assert "Sites.Read.All" in row.detail["sites_skipped"]
    assert not any("/sites/" in r["url"] for r in fake.items)
    d = await _details()
    assert d[G[0]].settings_status == "collected" and d[G[0]].site_web_url is None


async def test_skipped_without_the_groups_permission():
    await _seed()
    row = await _run(FakeGraph(), roles=["Sites.Read.All"])
    assert row.status == "skipped" and "Group.Read.All" in row.skip_reason
