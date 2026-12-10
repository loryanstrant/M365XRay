"""Pure transforms behind the SharePoint and search parity fixes (issues #133, #134, #137, #138, #148),
on synthetic payloads."""
from __future__ import annotations

from datetime import datetime, timezone

from shared.files_search import (
    MediaTotals,
    admin_host,
    count_user_lists,
    index_doc_id,
    initial_domain_host,
    is_system_created,
    personal_host,
    transform_hit,
    user_list_site,
)
from worker.collectors.sharepoint_common import (
    EXPAND_ITEM_LIMIT,
    expanded_count,
    parse_admin_item,
    visible_lists,
)

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
G1 = "aaaaaaaa-0000-0000-0000-000000000001"
G2 = "aaaaaaaa-0000-0000-0000-000000000002"


# --- #148 hosts --------------------------------------------------------------
def test_hosts_are_built_from_the_root_site_host():
    assert personal_host("contoso.sharepoint.com") == "contoso-my.sharepoint.com"
    assert admin_host("Contoso.SharePoint.com") == "contoso-admin.sharepoint.com"
    # A renamed SharePoint domain keeps its own prefix; sovereign suffixes are kept.
    assert personal_host("fabrikam.sharepoint.us") == "fabrikam-my.sharepoint.us"
    assert personal_host("contoso-my.sharepoint.com") == "contoso-my.sharepoint.com"
    assert admin_host("contoso-my.sharepoint.com") == "contoso-admin.sharepoint.com"
    assert personal_host(None) is None and personal_host("nodots") is None


def test_the_initial_domain_is_only_a_fallback_guess():
    assert initial_domain_host("contoso.onmicrosoft.com") == "contoso.sharepoint.com"
    assert initial_domain_host("") is None and initial_domain_host(None) is None


# --- #134 index document ID --------------------------------------------------
def test_index_doc_id_is_found_wherever_the_fields_sit():
    assert index_doc_id({"resource": {"listItem": {"fields": {"indexdocid": "123"}}}}) == 123
    assert index_doc_id({"resource": {"fields": {"IndexDocId": 456}}}) == 456
    assert index_doc_id({"resource": {"listItem": {"fields": {}}}}) is None
    assert index_doc_id({"resource": {"fields": {"indexdocid": "abc"}}}) is None
    assert index_doc_id({"resource": {"fields": {"indexdocid": True}}}) is None


def _hit(email=None, name="Ann One", size=10):
    user = {"displayName": name}
    if email:
        user["email"] = email
    return {"hitId": "1", "resource": {"id": "1", "size": size, "webUrl": "https://x.example/sites/a/f.mp4",
                                        "createdBy": {"user": user}}}


def test_transform_hit_keeps_the_creator_email_lower_case():
    assert transform_hit(_hit(" Ann@Contoso.com "))["created_by_email"] == "ann@contoso.com"
    assert transform_hit(_hit())["created_by_email"] is None


def test_media_totals_sum_bytes_and_rank_creators_by_count_and_by_size():
    t = MediaTotals()
    for email, size in [("a@x.com", 5), ("a@x.com", 5), ("a@x.com", 5), ("b@x.com", 1000), ("c@x.com", 1),
                        (None, 7)]:
        t.add(transform_hit(_hit(email, size=size)))
    assert (t.files, t.bytes, t.without_creator) == (6, 1023, 1)
    assert t.by_creator["a@x.com"]["file_count"] == 3 and t.by_creator["b@x.com"]["total_bytes"] == 1000
    # Top one by count is a, top one by size is b: the union is kept, alphabetical by e-mail.
    assert [c["creator_email"] for c in t.top(1)] == ["a@x.com", "b@x.com"]
    assert len(t.top(10)) == 3


# --- #138 lists per user -----------------------------------------------------
def _list(url, creator="Ann One", email=None):
    user = {"displayName": creator}
    if email:
        user["email"] = email
    return {"resource": {"webUrl": url, "createdBy": {"user": user}}}


def test_system_created_lists_are_recognised():
    assert is_system_created(_list("https://h/personal/a/Lists/x", creator="SharePoint App", email="app@sharepoint"))
    assert is_system_created(_list("https://h/personal/a/Lists/x", creator="app@sharepoint"))
    assert not is_system_created(_list("https://h/personal/a/Lists/x"))


def test_only_list_urls_in_a_site_count_and_system_lists_are_dropped():
    assert user_list_site(_list("https://H/personal/ann_x_com/Lists/Todo")) == "https://h/personal/ann_x_com"
    assert user_list_site(_list("https://h/personal/ann_x_com/Documents/a.docx")) is None
    assert user_list_site(_list("https://h/elsewhere/Lists/Todo")) is None
    hits = [_list("https://h/personal/a_x_com/Lists/1"), _list("https://h/personal/a_x_com/Lists/2"),
            _list("https://h/personal/a_x_com/Lists/3", creator="app@sharepoint"),
            _list("https://h/personal/b_x_com/Lists/1"), _list("https://h/personal/b_x_com/Pages/p")]
    counts: dict[str, int] = {}
    _, skipped = count_user_lists(hits[:3], counts)
    _, skipped2 = count_user_lists(hits[3:], counts)  # pages accumulate into the same counts
    assert counts == {"https://h/personal/a_x_com": 2, "https://h/personal/b_x_com": 1}
    assert skipped == {"not_a_list": 0, "system": 1} and skipped2 == {"not_a_list": 1, "system": 0}


# --- #137 expanded items -----------------------------------------------------
def _items(n):
    return [{"id": str(i), "lastModifiedDateTime": f"2026-10-{1 + i:02d}T00:00:00Z"} for i in range(n)]


def test_expanded_count_is_exact_below_the_limit_and_untrusted_at_it():
    c = expanded_count({"items": _items(3)})
    assert c["item_count"] == 3 and c["item_pages"] == 0 and c["item_count_capped"] is False
    assert c["last_item_modified_at"] == datetime(2026, 10, 3, tzinfo=timezone.utc)
    assert expanded_count({"items": []})["item_count"] == 0
    assert expanded_count({"items": _items(EXPAND_ITEM_LIMIT - 1)})["item_count"] == EXPAND_ITEM_LIMIT - 1
    assert expanded_count({"items": _items(EXPAND_ITEM_LIMIT)}) is None
    assert expanded_count({"items": _items(2), "items@odata.nextLink": "https://x"}) is None
    assert expanded_count({"displayName": "no items key"}) is None


def test_visible_lists_carry_counts_only_for_the_lists_the_expand_could_count():
    rows = visible_lists("s1", [
        {"id": "a", "list": {"template": "genericList"}, "items": _items(2)},
        {"id": "b", "list": {"template": "genericList"}, "items": _items(EXPAND_ITEM_LIMIT)},
        {"id": "c", "list": {"template": "genericList", "hidden": True}, "items": _items(1)},
    ], now=NOW)
    by = {r["id"]: r for r in rows}
    assert set(by) == {"a", "b"}
    assert by["a"]["item_count"] == 2 and by["a"]["item_count_collected_at"] == NOW
    assert "item_count" not in by["b"] and "item_count_collected_at" not in by["b"]


# --- #133 admin list ---------------------------------------------------------
def test_admin_item_maps_the_confirmed_live_field_names_and_joins_on_the_bare_guid():
    row = parse_admin_item({"fields": {
        "SiteId": "{" + G1.upper() + "}", "ExternalSharing": "ExternalUserSharingOnly", "HubSiteId": G2,
        "AllowGuestUserSignIn": False, "CreatedBy": "alex@contoso.example", "State": 1,
        "ArchiveStatus": "NotArchived", "AnonymousLinkCount": 3, "CompanyLinkCount": 0}})
    assert row == {"site_collection_id": G1, "sharing_capability": "ExternalUserSharingOnly",
                   "hub_site_id": G2, "allow_guest_sign_in": False, "created_by": "alex@contoso.example",
                   "lock_state_code": 1, "admin_archive_status": "NotArchived",
                   "anonymous_link_count": 3, "company_link_count": 0}


def test_admin_item_state_stays_a_raw_code_and_a_hub_points_at_itself():
    hub = parse_admin_item({"fields": {"SiteId": G2, "HubSiteId": G2, "State": "2"}})
    assert hub["hub_site_id"] == hub["site_collection_id"] and hub["lock_state_code"] == 2
    assert hub["sharing_capability"] is None and hub["allow_guest_sign_in"] is None
    none = parse_admin_item({"fields": {"SiteId": G1, "HubSiteId": "00000000-0000-0000-0000-000000000000"}})
    assert none["hub_site_id"] is None and none["created_by"] is None and none["lock_state_code"] is None
    assert parse_admin_item({"fields": {"Title": "x"}}) is None
    assert parse_admin_item({"fields": {"SiteId": "not a guid"}}) is None
    assert parse_admin_item({"fields": {"SiteId": G1, "ExternalSharing": 9}})["sharing_capability"] is None


def test_requested_search_fields_cover_everything_the_transforms_read():
    """With ``fields`` the hit's resource holds only those fields (live), so a field a transform
    reads but the request omits would silently vanish under keyset paging."""
    from worker.collectors.search_common import DRIVE_ITEM_FIELDS, LIST_FIELDS

    full = {"hitId": "h", "resource": {
        "id": "i1", "name": "a.mp4", "size": 5, "webUrl": "https://h/personal/a_x_com/Documents/a.mp4",
        "createdDateTime": "2026-01-01T00:00:00Z", "lastModifiedDateTime": "2026-01-02T00:00:00Z",
        "createdBy": {"user": {"displayName": "A", "email": "a@x.com"}}, "file": {"mimeType": "video/mp4"},
        "parentReference": {"driveId": "d1", "siteId": f"h,{G1},w"}, "fileSystemInfo": {"x": 1},
        "lastModifiedBy": {"user": {}}}}
    only = {"hitId": "h", "resource": {k: v for k, v in full["resource"].items() if k in DRIVE_ITEM_FIELDS}}
    assert transform_hit(only) == transform_hit(full)
    lst = {"resource": {"id": "l1", "webUrl": "https://h/personal/a_x_com/Lists/T", "createdBy": {"user": {
        "displayName": "SharePoint App", "email": "app@sharepoint"}}, "name": "T"}}
    lst_only = {"resource": {k: v for k, v in lst["resource"].items() if k in LIST_FIELDS}}
    assert user_list_site(lst_only) == user_list_site(lst) and is_system_created(lst_only)
