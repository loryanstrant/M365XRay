"""``/inventory/profile-extras`` and ``/inventory/secure-score``: role-gated, on the demo seed."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP, ADMIN_GROUP = "org-group", "admin-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
PE = "/inventory/profile-extras"
SS = "/inventory/secure-score"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return ((group_id == ORG_GROUP and principal.object_id == "adoption-oid")
                or (group_id == ADMIN_GROUP and principal.object_id == "admin-oid"))

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")
ADMIN = _as("admin-oid")


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def test_roles(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    for url in (PE, SS, f"{SS}/controls"):
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=_as("someone"))).status_code == 403
    assert (await client.get(PE, headers=ADOPTION)).status_code == 200
    # Secure Score is security data: adoption is not enough.
    assert (await client.get(SS, headers=ADOPTION)).status_code == 403
    assert (await client.get(SS, headers=ADMIN)).status_code == 200


async def test_empty_before_collection(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
    assert (await client.get(PE, headers=ADOPTION)).json()["total"] == 0
    body = (await client.get(SS, headers=ADMIN)).json()
    assert body["latest"] is None and body["history"] == []
    assert (await client.get(f"{SS}/controls", headers=ADMIN)).json()["items"] == []


async def test_profile_extras_list_filter_sort(client):
    await _seed()
    body = (await client.get(PE, headers=ADOPTION, params={"page_size": 200})).json()
    assert body["total"] > 0 and body["summary"]["users"] == body["total"]
    names = [i["display_name"].lower() for i in body["items"]]
    assert names == sorted(names)  # A-Z by default
    assert body["summary"]["photo_present"] + body["summary"]["photo_none"] == body["total"]
    none = (await client.get(PE, headers=ADOPTION, params={"photo": "none"})).json()
    assert none["total"] == body["summary"]["photo_none"]
    assert all(i["photo_status"] == "none" for i in none["items"])
    mailless = (await client.get(PE, headers=ADOPTION, params={"todo": "no_mailbox"})).json()
    assert all(i["todo_open_task_count"] is None for i in mailless["items"])
    desc = (await client.get(PE, headers=ADOPTION, params={"sort": "tasks", "order": "desc"})).json()
    counts = [i["todo_open_task_count"] for i in desc["items"] if i["todo_open_task_count"] is not None]
    assert counts == sorted(counts, reverse=True)


async def test_one_user_and_unknown_user(client):
    await _seed()
    first = (await client.get(PE, headers=ADOPTION)).json()["items"][0]
    one = await client.get(f"{PE}/{first['user_id']}", headers=ADOPTION)
    assert one.status_code == 200 and one.json()["user_id"] == first["user_id"]
    assert (await client.get(f"{PE}/nope", headers=ADOPTION)).status_code == 404


async def test_secure_score_latest_and_history(client):
    await _seed()
    body = (await client.get(SS, headers=ADMIN)).json()
    assert len(body["history"]) == 90
    dates = [h["date"] for h in body["history"]]
    assert dates == sorted(dates)
    assert body["latest"]["date"] == dates[-1] and body["latest"]["control_scores"]
    assert body["latest"]["percent"] and body["latest"]["max_score"] == 330.0


async def test_secure_score_controls_filter_and_sort(client):
    await _seed()
    body = (await client.get(f"{SS}/controls", headers=ADMIN)).json()
    titles = [i["title"].lower() for i in body["items"]]
    assert titles == sorted(titles) and body["total"] == len(titles) > 0
    assert "AzureAD" in body["services"] and "Identity" in body["categories"]
    ident = (await client.get(f"{SS}/controls", headers=ADMIN, params={"category": "Identity"})).json()
    assert ident["items"] and all(i["category"] == "Identity" for i in ident["items"])
    found = (await client.get(f"{SS}/controls", headers=ADMIN, params={"q": "legacy"})).json()
    assert [i["id"] for i in found["items"]] == ["demo-BlockLegacyAuthentication"]  # demo ids are prefixed (#186)
    by_score = (await client.get(f"{SS}/controls", headers=ADMIN,
                                 params={"sort": "score", "order": "desc"})).json()
    scores = [i["score"] for i in by_score["items"] if i["score"] is not None]
    assert scores == sorted(scores, reverse=True) and scores
