"""Pure transforms for the OneDrive report and the search results (issues #44, #45).

The shapes are the live ones recorded on 10 Dec 2026 (headers including ``Site Id``,
search hits with ``parentReference.siteId`` and no creator ID), with fictional values.
"""
from __future__ import annotations

import pytest

from shared.files_search import (
    band_for,
    extension_counts,
    parse_container,
    size_band_counts,
    size_ranges,
    site_guid,
    transform_hit,
)
from shared.onedrive_report import (
    ReportError,
    parse_csv,
    personal_segment,
    resolve_rows,
    site_root,
    upn_key,
)

HEADER = ("Report Refresh Date,Site Id,Site URL,Owner Display Name,Is Deleted,Last Activity Date,"
          "File Count,Active File Count,Storage Used (Byte),Storage Allocated (Byte),"
          "Owner Principal Name,Report Period\n")
S1, S2, S3, S4 = (f"aaaaaaaa-0000-0000-0000-00000000000{i}" for i in (1, 2, 3, 4))


def _csv(*rows: str) -> str:
    return "﻿" + HEADER + "\n".join(rows) + "\n"


REPORT = _csv(
    f"2026-12-08,{S1},https://contoso-my.sharepoint.com/personal/ann_contoso_com,Ann One,False,2026-12-01,120,12,5000000,1099511627776,ann@contoso.com,30",
    # UPN changed since the OneDrive was created: only the URL still matches.
    f"2026-12-08,{S2},https://contoso-my.sharepoint.com/personal/bob_contoso_com,Bob Two,False,,0,0,0,1099511627776,bob.two@contoso.com,30",
    f"2026-12-08,{S3},https://contoso-my.sharepoint.com/personal/gone_contoso_com,Gone Three,True,2026-01-01,7,0,1000,1099511627776,gone@contoso.com,30",
    f"2026-12-08,{S1},https://contoso-my.sharepoint.com/personal/ann_contoso_com,Ann Again,False,,1,1,1,1,ann@contoso.com,30",
)
USERS = [("u-ann", "Ann@Contoso.com"), ("u-bob", "bob_two_old@contoso.com"), ("u-b2", "bob@contoso.com")]


def test_personal_segment_and_upn_key():
    assert personal_segment("https://c-my.sharepoint.com/personal/Ann_Contoso_com/Documents/x.mp4") == "ann_contoso_com"
    assert personal_segment("https://c.sharepoint.com/sites/team") is None
    assert upn_key("Ann.Lee@Contoso.com") == "ann_lee_contoso_com"
    assert upn_key("no-at-sign") is None
    assert site_root("https://c.sharepoint.com/sites/team/Shared Documents/a.mp4") == "https://c.sharepoint.com/sites/team"
    assert site_root("https://c.sharepoint.com/") is None


def test_report_parse_needs_the_site_url_column():
    rows = parse_csv(REPORT)
    assert len(rows) == 4 and rows[0]["Site Id"] == S1
    with pytest.raises(ReportError):
        parse_csv("Foo,Bar\n1,2\n")
    with pytest.raises(ReportError):
        parse_csv("  ")


def test_resolution_by_upn_then_site_url_with_totals():
    res = resolve_rows(parse_csv(REPORT), USERS, names_concealed=False)
    by_url = {r["site_url"]: r for r in res.rows}
    assert len(res.rows) == 3  # the duplicate Site Id is dropped
    ann = by_url["https://contoso-my.sharepoint.com/personal/ann_contoso_com"]
    assert ann["user_id"] == "u-ann" and ann["resolved_by"] == "upn" and ann["site_id"] == S1
    assert ann["storage_used_bytes"] == 5_000_000 and str(ann["last_activity_date"]) == "2026-12-01"
    assert ann["report_period"] == 30
    # bob.two@ has no user, but the URL segment "bob_contoso_com" is bob@contoso.com's.
    bob = by_url["https://contoso-my.sharepoint.com/personal/bob_contoso_com"]
    assert bob["user_id"] == "u-b2" and bob["resolved_by"] == "site_url"
    gone = by_url["https://contoso-my.sharepoint.com/personal/gone_contoso_com"]
    assert gone["user_id"] is None and gone["resolved_by"] == "none" and gone["is_deleted"]
    assert (res.by_upn, res.by_site_url, res.unmatched, res.concealed) == (1, 1, 1, 0)
    assert res.totals["accounts"] == 4 and res.totals["deleted"] == 1
    assert res.totals["storage_used_bytes"] == 5_000_000 + 0 + 1000 + 1


def test_concealed_rows_are_counted_not_stored():
    hashed = _csv(f"2026-12-08,{S1},https://c-my.sharepoint.com/personal/ann_c_com,"
                  "0123456789ABCDEF0123456789ABCDEF,False,,5,1,100,200,0123456789ABCDEF0123456789ABCDEF,30")
    res = resolve_rows(parse_csv(hashed), USERS)
    assert res.rows == [] and res.concealed == 1 and res.totals["files"] == 5
    # The tenant setting alone is enough, even if a name looks normal.
    res = resolve_rows(parse_csv(REPORT), USERS, names_concealed=True)
    assert res.rows == [] and res.concealed == 4


def test_blank_site_urls_are_keyed_on_site_id_and_resolved_by_upn():
    blank = _csv(
        f"2026-12-08,{S1.upper()},,Ann One,False,2026-12-01,120,12,5000000,1,ann@contoso.com,30",
        f"2026-12-08,{S2},,Zed Two,False,,3,0,10,1,zed@contoso.com,30",
        f"2026-12-08,{S3},,Bob,False,,4,0,10,1,bob_two_old@contoso.com,30")
    res = resolve_rows(parse_csv(blank), USERS, names_concealed=False,
                       site_urls={S2: "https://contoso-my.sharepoint.com/personal/zed_contoso_com"})
    assert len(res.rows) == 3 and res.totals["accounts"] == 3 and res.unkeyed == 0
    by_id = {r["site_id"]: r for r in res.rows}
    assert by_id[S1]["user_id"] == "u-ann" and by_id[S1]["resolved_by"] == "upn"
    assert by_id[S1]["site_url"] is None
    # Filled from the sites table when the GUID is known there.
    assert by_id[S2]["site_url"].endswith("/personal/zed_contoso_com") and by_id[S2]["user_id"] is None
    assert by_id[S3]["user_id"] == "u-bob"
    assert res.by_upn == 2


def test_missing_site_id_falls_back_to_the_url_as_key():
    rows = _csv(
        "2026-12-08,,https://contoso-my.sharepoint.com/personal/ann_contoso_com,Ann One,False,,1,1,1,1,ann@contoso.com,30",
        "2026-12-08,,,Nobody,False,,9,0,5,1,nobody@contoso.com,30")
    res = resolve_rows(parse_csv(rows), USERS, names_concealed=False)
    assert [r["site_id"] for r in res.rows] == ["https://contoso-my.sharepoint.com/personal/ann_contoso_com"]
    assert res.rows[0]["site_url"] and res.rows[0]["user_id"] == "u-ann"
    # No Site Id and no URL: totals only.
    assert res.unkeyed == 1 and res.totals["accounts"] == 2 and res.totals["files"] == 10


def test_concealed_rows_with_blank_urls_are_still_counted():
    hashed = _csv(f"2026-12-08,{S1},,0123456789ABCDEF0123456789ABCDEF,False,,5,1,100,200,"
                  "0123456789ABCDEF0123456789ABCDEF,30")
    res = resolve_rows(parse_csv(hashed), USERS)
    assert res.rows == [] and res.concealed == 1 and res.totals["accounts"] == 1


# --- search -----------------------------------------------------------------
HIT = {
    "hitId": "ITEM1", "rank": 1, "summary": "...",
    "resource": {
        "@odata.type": "#microsoft.graph.driveItem", "id": "ITEM1", "name": "Big Recording.MP4",
        "size": 2_147_483_648,
        "webUrl": "https://contoso-my.sharepoint.com/personal/ann_contoso_com/Documents/Big Recording.MP4",
        "createdDateTime": "2026-05-01T10:00:00Z", "lastModifiedDateTime": "2026-05-02T10:00:00Z",
        "createdBy": {"user": {"displayName": "Ann One"}},
        "parentReference": {"driveId": "b!drive1",
                            "siteId": f"contoso-my.sharepoint.com,{S1.upper()},bbbbbbbb-0000-0000-0000-000000000001"},
        "listItem": {"fields": {"fileExtension": "mp4"}},
    },
}


def test_container_parsing_is_tolerant():
    assert parse_container({}) == {"total": 0, "more": False, "hits": [], "aggregations": []}
    assert parse_container({"value": [{"hitsContainers": [{"total": 3, "hits": [HIT, "junk"]}]}]})["total"] == 3
    assert len(parse_container({"value": [{"hitsContainers": [{"total": 3, "hits": [HIT, "junk"]}]}]})["hits"]) == 1


def test_hit_transform_gives_site_guid_drive_scoped_id_and_owner_hint():
    t = transform_hit(HIT)
    assert t["drive_item_id"] == "b!drive1:ITEM1" and t["site_id"] == S1
    assert t["extension"] == "mp4" and t["size_bytes"] == 2_147_483_648
    assert t["location_kind"] == "onedrive" and t["owner_hint"] == "ann_contoso_com"
    assert t["site_url"] == "https://contoso-my.sharepoint.com/personal/ann_contoso_com"
    assert t["created_by_display_name"] == "Ann One" and t["created_at"].year == 2026
    assert transform_hit({"resource": {}}) is None
    assert site_guid("host") is None


def test_aggregation_parsing():
    container = {"aggregations": [
        {"field": "fileType", "buckets": [{"key": "mp4", "count": 20}, {"key": "MOV", "count": 7}]},
        {"field": "size", "buckets": [
            {"key": "range(,104857600)", "count": 800},
            {"key": "range(104857600,1073741824)", "count": 100},
            {"key": "range(1073741824,5368709120)", "count": 5},
            {"key": "range(5368709120,)", "count": 1}]},
    ]}
    assert extension_counts(container) == {"mp4": 20, "mov": 7}
    counts = size_band_counts(container)
    assert list(counts.values()) == [800, 100, 5, 1]
    assert band_for(None) == "Under 100 MB" and band_for(7) is None
    assert size_ranges() == [{"to": "104857600"}, {"from": "104857600", "to": "1073741824"},
                             {"from": "1073741824", "to": "5368709120"}, {"from": "5368709120"}]
    # Unrecognised key spelling falls back on order.
    odd = {"aggregations": [{"field": "size", "buckets": [{"key": f"b{i}", "count": i + 1} for i in range(4)]}]}
    assert list(size_band_counts(odd).values()) == [1, 2, 3, 4]
