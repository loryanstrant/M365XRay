"""``/api/classic/sharepoint-exchange``: role-gated, A-Z, joined as the report pages expect."""
from __future__ import annotations

from datetime import date, datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.db import SessionLocal
from shared.files_models import OneDriveAccount
from shared.group_models import Group
from shared.models import AppConfig
from shared.site_models import Site, SiteList, SiteUsage
from shared.usage_models import UsageReportRow
from shared.user_models import User

ORG_GROUP = "org-group"
BASE = "/api/classic/sharepoint-exchange"
GB = 1024**3


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _seed(*objects, admin_list: bool = False) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, sharepoint_admin_list_enabled=admin_list))
        s.add_all(objects)
        await s.commit()


def _report(report_id: str, key: str, user_id: str | None, metrics: dict, **kw) -> UsageReportRow:
    return UsageReportRow(report_id=report_id, object_key=key, object_id=user_id,
                          resolved_by="object_id" if user_id else "unresolved",
                          report_refresh_date=date(2026, 12, 8), metrics=metrics, **kw)


async def test_requires_sign_in_and_the_adoption_role(client):
    await _seed()
    for path in ("sites", "lists", "onedrive", "file-activity", "mailboxes", "engage", "bookings-staff"):
        assert (await client.get(f"{BASE}/{path}")).status_code == 401
        assert (await client.get(f"{BASE}/{path}", headers=_as("someone"))).status_code == 403


async def test_empty_before_collection(client):
    await _seed()
    for path in ("sites", "lists", "onedrive", "file-activity", "mailboxes", "engage", "bookings-staff"):
        body = (await client.get(f"{BASE}/{path}", headers=ADOPTION)).json()
        assert body["items"] == []
    assert (await client.get(f"{BASE}/sites", headers=ADOPTION)).json()["admin_list"] == {
        "enabled": False, "has_data": False}


async def test_sites_join_usage_on_the_collection_id_not_the_site_id(client):
    await _seed(
        Site(id="h,coll-b,w1", site_collection_id="coll-b", display_name="Beta", web_url="https://x/b",
             group_id="g1", is_personal_site=False),
        Site(id="h,coll-a,w1", site_collection_id="coll-a", display_name="alpha", web_url="https://x/a",
             is_personal_site=False, hub_site_id="coll-a", hub_name="Hub", sharing_capability="Disabled",
             allow_guest_sign_in=False),
        Site(id="h,coll-p,w1", site_collection_id="coll-p", display_name="Personal", is_personal_site=True),
        Group(id="g1", display_name="Beta group", group_type="m365"),
        SiteUsage(site_id="coll-b", report_date=date(2026, 12, 8), root_web_template="Team Site",
                  page_view_count=7, file_count=10, storage_used_bytes=2 * GB,
                  storage_allocated_bytes=25 * GB, last_activity_date=date(2026, 12, 1)),
        admin_list=True,
    )
    body = (await client.get(f"{BASE}/sites", headers=ADOPTION)).json()
    assert [i["name"] for i in body["items"]] == ["alpha", "Beta"]  # A-Z, no personal site
    alpha, beta = body["items"]
    assert beta["has_usage"] and beta["page_views"] == 7 and beta["template"] == "Team Site"
    assert beta["group_name"] == "Beta group" and beta["storage_allocated_bytes"] == 25 * GB
    assert alpha["has_usage"] is False and alpha["page_views"] is None
    assert alpha["is_hub"] is True and alpha["sharing_capability"] == "Disabled"
    assert alpha["allow_guest_sign_in"] is False
    assert body["admin_list"] == {"enabled": True, "has_data": True}
    personal = (await client.get(f"{BASE}/sites", headers=ADOPTION, params={"kind": "personal"})).json()
    assert [i["name"] for i in personal["items"]] == ["Personal"]
    assert (await client.get(f"{BASE}/sites", headers=ADOPTION, params={"kind": "all"})).json()["total"] == 3


async def test_lists_are_generic_only_and_a_to_z(client):
    await _seed(
        Site(id="s1", site_collection_id="c1", display_name="Site one", web_url="https://x/1"),
        SiteList(site_id="s1", id="l2", name="zeta", template="genericList", item_count=5),
        SiteList(site_id="s1", id="l1", name="Alpha", template="genericList", item_count=100000,
                 item_count_capped=True),
        SiteList(site_id="s1", id="l3", name="Docs", template="documentLibrary", item_count=9),
    )
    body = (await client.get(f"{BASE}/lists", headers=ADOPTION)).json()
    assert [i["name"] for i in body["items"]] == ["Alpha", "zeta"]
    assert body["items"][0]["capped"] is True and body["items"][0]["site_name"] == "Site one"


async def test_onedrive_leaves_out_deleted_accounts(client):
    await _seed(
        User(id="u1", display_name="Zed User", user_principal_name="zed@x.com"),
        OneDriveAccount(site_id="a", user_id="u1", file_count=10, active_file_count=4,
                        storage_used_bytes=GB, storage_allocated_bytes=5 * GB),
        OneDriveAccount(site_id="b", owner_display_name="Amy", file_count=1),
        OneDriveAccount(site_id="c", owner_display_name="Gone", is_deleted=True),
    )
    body = (await client.get(f"{BASE}/onedrive", headers=ADOPTION)).json()
    assert [i["name"] for i in body["items"]] == ["Amy", "Zed User"]
    assert body["items"][1]["allocated_bytes"] == 5 * GB


async def test_file_activity_merges_both_reports_on_the_user(client):
    await _seed(
        User(id="u1", display_name="Ann", user_principal_name="ann@x.com", country="AU", company_name="Co"),
        _report("onedrive_activity", "ann@x.com", "u1", {"viewed_or_edited_files": 3, "shared_externally_files": 1}),
        _report("sharepoint_activity", "ann@x.com", "u1", {"viewed_or_edited_files": 8, "synced_files": 2}),
        _report("sharepoint_activity", "bob@x.com", None, {"viewed_or_edited_files": 1}, upn="bob@x.com"),
    )
    body = (await client.get(f"{BASE}/file-activity", headers=ADOPTION)).json()
    assert [i["name"] for i in body["items"]] == ["Ann", "bob@x.com"]
    ann = body["items"][0]
    assert ann["onedrive_viewed_or_edited"] == 3 and ann["onedrive_shared_externally"] == 1
    assert ann["sharepoint_viewed_or_edited"] == 8 and ann["sharepoint_synced"] == 2
    assert ann["country"] == "AU" and ann["company"] == "Co" and ann["resolved"] is True
    assert body["items"][1]["resolved"] is False


async def test_mailboxes_use_each_mailboxs_own_quota(client):
    await _seed(
        User(id="u1", display_name="Ann"),
        _report("mailbox", "ann@x.com", "u1", {
            "item_count": 100, "storage_bytes": 25 * GB, "prohibit_send_receive_quota_bytes": 50 * GB,
            "prohibit_send_quota_bytes": 49 * GB, "has_archive": True}),
        _report("mailbox", "big@x.com", None, {
            "item_count": 5, "storage_bytes": 90 * GB, "prohibit_send_quota_bytes": 100 * GB}, upn="big@x.com"),
        _report("mailbox", "noq@x.com", None, {"item_count": 1, "storage_bytes": GB}, upn="noq@x.com"),
    )
    items = (await client.get(f"{BASE}/mailboxes", headers=ADOPTION)).json()["items"]
    assert [i["name"] for i in items] == ["Ann", "big@x.com", "noq@x.com"]
    assert items[0]["used_pct"] == 50.0 and items[0]["quota_bytes"] == 50 * GB and items[0]["has_archive"] is True
    assert items[1]["used_pct"] == 90.0
    assert items[2]["quota_bytes"] is None and items[2]["used_pct"] is None


async def test_engage_counts(client):
    await _seed(
        _report("engage_user", "a@x.com", None, {"user_state": "Active", "posted": 2, "read": 9, "liked": 0},
                upn="a@x.com", display_name="Amy"),
        _report("engage_user", "b@x.com", None, {"user_state": "Inactive"}, upn="b@x.com", display_name="Ben"),
    )
    items = (await client.get(f"{BASE}/engage", headers=ADOPTION)).json()["items"]
    assert [(i["name"], i["posted"], i["read"], i["liked"]) for i in items] == [("Amy", 2, 9, 0), ("Ben", 0, 0, 0)]
    assert items[0]["state"] == "Active"


async def test_bookings_staff_by_calendar(client):
    await _seed(
        User(id="u1", display_name="Ann"),
        BookingBusiness(id="cal@x.com", display_name="Cal", created_date_time=datetime(2026, 1, 1, tzinfo=timezone.utc)),
        BookingStaffMember(business_id="cal@x.com", id="s2", display_name="Zoe", role="viewer"),
        BookingStaffMember(business_id="cal@x.com", id="s1", display_name="a", user_id="u1", role="administrator"),
        BookingStaffMember(business_id="gone@x.com", id="s3", display_name="Orphan"),
    )
    items = (await client.get(f"{BASE}/bookings-staff", headers=ADOPTION)).json()["items"]
    assert [(i["name"], i["role"]) for i in items] == [("Ann", "administrator"), ("Zoe", "viewer")]
