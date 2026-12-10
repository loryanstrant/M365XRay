"""``users.profile_extras`` end to end: real runner, SQLite, fake Graph (``httpx.MockTransport``)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.profile_extras_models import UserProfileExtras
from shared.user_models import User, UserLicence
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner
from worker.collectors.users_profile_extras import COLLECTOR_ID, TASK_PAGES

TENANT = "11111111-2222-3333-4444-555555555555"
U = [f"22222222-0000-0000-0000-00000000000{i}" for i in range(1, 7)]
# U[0] photo + 2 lists, U[1] no photo + 1 empty list, U[2] no mailbox, U[3] guest, U[4] unlicensed,
# U[5] licensed member with a big list.
ALL = ["User.Read.All", "Tasks.Read.All", "ProfilePhoto.Read.All"]
NO_PHOTO = ["User.Read.All", "Tasks.Read.All"]


class FakeGraph:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.batches = 0

    def _item(self, req: dict) -> dict:
        parts = unquote(urlsplit(req["url"]).path).strip("/").split("/")
        uid = parts[1]
        rid = req["id"]

        def ok(body):
            return {"id": rid, "status": 200, "body": body}

        def err(code):
            return {"id": rid, "status": code, "body": {"error": {"code": "x"}}}

        if parts[2] == "photo":
            if uid == U[0] or uid == U[5]:
                return ok({"id": "240x240", "width": 240, "height": 240})
            return err(404)
        if parts[2:4] == ["todo", "lists"] and len(parts) == 4:
            if "$select" in req["url"] or "$top" in req["url"]:
                return err(400)  # live: $select on todo/lists is invalidRequest
            if uid == U[2]:
                return err(404)
            default = {"id": "a", "wellknownListName": "defaultList"}
            flagged = {"id": "f", "wellknownListName": "flaggedEmails"}
            user = {"id": "b", "wellknownListName": "none"}
            return ok({"value": {U[0]: [default, user, flagged], U[1]: [default]}.get(uid, [default])})
        if parts[-1] == "tasks":
            lid = parts[4]
            assert lid != "f"  # the flagged-email list is never read
            url = unquote(req["url"])
            assert "status ne 'completed'" in url and "$count" not in url
            skip = int(url.split("$skip=")[1]) if "$skip=" in url else 0
            base = f"https://graph.microsoft.com/v1.0/users/{uid}/todo/lists/{lid}/tasks"
            nxt = f"{base}?$filter=status%20ne%20%27completed%27&$skip={skip + 1}"
            if uid == U[0] and lid == "a":  # two pages, one open task each
                return ok({"value": [{"id": "1", "status": "notStarted"}],
                           **({"@odata.nextLink": nxt} if skip == 0 else {})})
            if uid == U[0]:
                return ok({"value": [{"id": "2", "status": "notStarted"}]})
            if uid == U[5]:  # never ends: the page cap is hit
                return ok({"value": [{"id": "x1"}, {"id": "x2"}, {"id": "x3"}], "@odata.nextLink": nxt})
            return ok({"value": []})
        raise AssertionError(req["url"])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert urlsplit(str(request.url)).path == "/v1.0/$batch"
        reqs = json.loads(request.content)["requests"]
        assert len(reqs) <= 20
        self.batches += 1
        self.items.extend(reqs)
        return json_response(200, {"responses": [self._item(r) for r in reqs]})


async def _seed(*, thresholds: dict | None = None) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=TENANT, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted", thresholds=thresholds))
        for i, uid in enumerate(U):
            s.add(User(id=uid, display_name=f"User {i}", user_principal_name=f"u{i}@contoso.com",
                       user_type="Guest" if i == 3 else "Member"))
        await s.flush()
        for i, uid in enumerate(U):
            if i != 4:
                s.add(UserLicence(user_id=uid, sku_id="sku-1"))
        s.add(CollectorState(collector_id="entra.users", enabled=True,
                             last_success_at=datetime.now(timezone.utc)))
        await s.commit()


async def _run(fake: FakeGraph, roles=ALL) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[COLLECTOR_ID],
        graph_factory=lambda config: make_client(fake, roles=list(roles)),
    )
    async with SessionLocal() as s:
        return (await s.execute(
            select(CollectorRun).where(CollectorRun.collection_run_id == run_id)
        )).scalar_one()


async def _rows() -> dict[str, UserProfileExtras]:
    async with SessionLocal() as s:
        return {r.user_id: r for r in (await s.execute(select(UserProfileExtras))).scalars().all()}


def test_registered():
    spec = load_collectors().get(COLLECTOR_ID)
    assert spec.depends_on == ("entra.users",)
    assert set(spec.permissions) == {"User.Read.All", "Tasks.Read.All"}
    assert spec.phase == 6


async def test_licensed_members_only_with_photo_and_todo_counts():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake)
    assert row.status == "succeeded", row.error or row.skip_reason
    d = await _rows()
    assert set(d) == {U[0], U[1], U[2], U[5]}  # no guest, no unlicensed user
    assert d[U[0]].photo_status == "present" and d[U[0]].photo_width == 240
    assert (d[U[0]].todo_list_count, d[U[0]].todo_open_task_count) == (1, 3)
    assert (d[U[0]].todo_default_open_task_count, d[U[0]].todo_user_open_task_count) == (2, 1)
    assert d[U[0]].todo_tasks_capped is False
    assert d[U[1]].photo_status == "none" and d[U[1]].todo_open_task_count == 0
    assert d[U[2]].todo_status == "no_mailbox" and d[U[2]].todo_list_count is None
    # Capped only when the page cap is hit: TASK_PAGES pages of 3 open tasks, a lower bound.
    assert d[U[5]].todo_tasks_capped is True and d[U[5]].todo_open_task_count == 3 * TASK_PAGES
    # The image itself is never requested.
    assert not any("$value" in i["url"] for i in fake.items)
    assert row.detail["users_read"] == 4 and row.detail["users_without_mailbox"] == 1
    assert row.detail["photo_note"] == "collected"


async def test_photo_is_skipped_with_a_reason_without_the_permission():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake, roles=NO_PHOTO)
    assert row.status == "succeeded"
    d = await _rows()
    assert {r.photo_status for r in d.values()} == {"skipped"}
    assert d[U[0]].todo_open_task_count == 3
    assert not any(i["url"].endswith("/photo") for i in fake.items)
    assert "ProfilePhoto.Read.All" in row.detail["photo_note"]


async def test_skipped_photos_are_read_once_the_permission_arrives():
    await _seed()
    fake = FakeGraph()
    await _run(fake, roles=NO_PHOTO)
    fake.items.clear()
    assert (await _run(fake, roles=NO_PHOTO)).status == "succeeded" and fake.items == []
    await _run(fake, roles=ALL)
    assert (await _rows())[U[0]].photo_status == "present"


async def test_weekly_refresh_only_reads_stale_users():
    await _seed()
    fake = FakeGraph()
    await _run(fake)
    fake.items.clear()
    await _run(fake)
    assert fake.items == []
    async with SessionLocal() as s:
        r = await s.get(UserProfileExtras, U[1])
        r.collected_at = datetime.now(timezone.utc) - timedelta(days=8)
        await s.commit()
    await _run(fake)
    assert {i["url"].split("/")[2] for i in fake.items} == {U[1]}


async def test_per_run_cap_limits_users_and_the_rest_waits(monkeypatch):
    import dataclasses

    import worker.collectors.users_profile_extras as mod
    from shared.threshold_settings import DEFAULTS

    async def _small(session):
        return dataclasses.replace(DEFAULTS, profile_extras_per_run=3)

    monkeypatch.setattr(mod, "load_thresholds", _small)
    await _seed()
    fake = FakeGraph()
    row = await _run(fake)
    assert len(await _rows()) == 3
    assert row.detail["per_run_cap"] == 3 and row.detail["more_users_waiting"] is True
    await _run(fake)  # the next run picks up the fourth user only
    assert len(await _rows()) == 4


def test_the_refresh_and_cap_are_settings():
    from shared.threshold_settings import effective, validate

    assert effective().profile_extras_refresh_days == 7 and effective().profile_extras_per_run == 20000
    assert validate(None, {"profile_extras_per_run": 5000}) == {"profile_extras_per_run": 5000}
    try:
        validate(None, {"profile_extras_refresh_days": 0})
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("out-of-range value accepted")


async def test_everything_missing_skips_the_run_with_a_reason():
    await _seed()
    row = await _run(FakeGraph(), roles=["User.Read.All"])
    assert row.status == "skipped"
