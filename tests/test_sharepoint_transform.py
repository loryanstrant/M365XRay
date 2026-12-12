"""Pure transforms for ``sharepoint.sites`` and ``sharepoint.lists`` (issues #42, #43).

Payload shapes follow what a live tenant returned on 10 Dec 2026, with synthetic values.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from worker.collectors import sharepoint_common as T

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
C1 = "aaaaaaaa-0000-0000-0000-000000000001"
W1 = "bbbbbbbb-0000-0000-0000-000000000001"
SITE_ID = f"contoso.sharepoint.example,{C1},{W1}"

SITE = {
    "id": SITE_ID, "name": "Marketing", "displayName": "Marketing team",
    "webUrl": "https://contoso.sharepoint.example/sites/Marketing", "isPersonalSite": False,
    "createdDateTime": "2025-01-02T03:04:05Z", "lastModifiedDateTime": "2026-12-01T00:00:00Z",
    "root": {}, "siteCollection": {"hostname": "contoso.sharepoint.example"},
    "sharepointIds": {"siteId": C1, "webId": W1},
}

HEADER = ("Report Refresh Date,Site Id,Site URL,Owner Display Name,Is Deleted,Last Activity Date,File Count,"
          "Active File Count,Page View Count,Visited Page Count,Storage Used (Byte),Storage Allocated (Byte),"
          "Root Web Template,Owner Principal Name,Report Period")


def test_split_site_id_takes_the_middle_guid():
    assert T.split_site_id(SITE_ID) == ("contoso.sharepoint.example", C1, W1)
    assert T.split_site_id("garbage") == ("garbage", None, None)


def test_site_row_from_a_live_shaped_item():
    row = T.transform_site(SITE, now=NOW, group_by_site={SITE_ID: "g-1"},
                           usage_by_collection={C1: {"owner_display_name": "Alex", "owner_principal_name": "a@x.example"}})
    assert row["id"] == SITE_ID and row["site_collection_id"] == C1 and row["web_id"] == W1
    assert row["host_name"] == "contoso.sharepoint.example"
    assert row["is_personal_site"] is False and row["is_site_collection_root"] is True
    assert row["created_at"] == datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert row["group_id"] == "g-1" and row["owner_display_name"] == "Alex"
    assert row["archive_status"] is None
    # Beta-only fields are not stored.
    assert "lock_state" not in row and "template" not in row


def test_archive_status_is_read_when_graph_returns_it():
    item = {**SITE, "siteCollection": {"hostname": "h", "archivalDetails": {"archiveStatus": "fullyArchived"}}}
    assert T.transform_site(item, now=NOW)["archive_status"] == "fullyArchived"


def test_site_without_an_id_is_refused():
    with pytest.raises(T.TransformError):
        T.transform_site({"displayName": "x"}, now=NOW)


def test_usage_csv_joins_on_the_site_collection_guid():
    text = "﻿" + HEADER + "\n" + (
        f"2026-12-08,{C1.upper()},https://contoso.sharepoint.example/sites/Marketing,Alex,False,2026-12-05,"
        "120,30,500,40,1048576,26843545600,GROUP,a@x.example,30\n"
        ",not-a-guid,,,False,,,,,,,,,,30\n")
    rows = T.parse_usage_csv(text)
    assert list(rows) == [C1]
    r = rows[C1]
    assert r["report_date"] == date(2026, 12, 8) and r["last_activity_date"] == date(2026, 12, 5)
    assert r["file_count"] == 120 and r["storage_used_bytes"] == 1048576 and r["period"] == "D30"
    assert r["site_url"].endswith("/Marketing") and r["url_concealed"] is False


def test_concealed_report_drops_names_but_keeps_the_numbers():
    text = HEADER + f"\n2026-12-08,{C1},{'A' * 32},{'B' * 32},False,,5,1,0,0,10,20,STS,{'C' * 32},D30\n"
    r = T.parse_usage_csv(text)[C1]
    assert r["url_concealed"] is True and r["site_url"] is None and r["owner_display_name"] is None
    assert r["file_count"] == 5


def test_usage_report_without_site_id_is_an_error():
    with pytest.raises(T.UsageReportError):
        T.parse_usage_csv("Site URL\nx\n")
    with pytest.raises(T.UsageReportError):
        T.parse_usage_csv("")


def test_hidden_lists_are_dropped_on_the_client():
    items = [
        {"id": "l1", "name": "Documents", "displayName": "Documents", "webUrl": "https://x/Shared%20Documents",
         "list": {"template": "documentLibrary", "hidden": False, "contentTypesEnabled": True}},
        {"id": "l2", "displayName": "appdata", "list": {"template": "genericList", "hidden": True}},
        {"id": "l3", "displayName": "User Information List", "list": {"template": "genericList", "hidden": False},
         "system": {}},
        {"displayName": "no id", "list": {}},
    ]
    rows = T.visible_lists(SITE_ID, items, now=NOW)
    assert [r["id"] for r in rows] == ["l1", "l3"]
    assert rows[0]["template"] == "documentLibrary" and rows[0]["content_types_enabled"] is True
    assert rows[0]["is_system"] is False and rows[1]["is_system"] is True
    assert rows[0]["item_count"] is None  # libraries and system lists are never counted
    assert rows[1]["item_count"] is None and rows[1]["items_delta_link"] is None
