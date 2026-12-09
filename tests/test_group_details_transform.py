"""Pure transform of ``groups.details``: synthetic Contoso payloads, no network."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from worker.collectors.groups_details import (
    read_page,
    requests_for,
    transform_settings,
    transform_site,
)
from worker.graph import BatchResponse

PAYLOADS = Path(__file__).parent / "payloads" / "group_details"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
A, B, C = "11111111-0000-0000-0000-00000000000a", "11111111-0000-0000-0000-00000000000b", "11111111-0000-0000-0000-00000000000c"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def test_settings_map_to_columns():
    assert transform_settings(load("settings")) == {
        "hide_from_address_lists": True,
        "hide_from_outlook_clients": False,
        "allow_external_senders": True,
        "auto_subscribe_new_members": False,
    }


def test_missing_or_odd_settings_are_null_not_false():
    assert transform_settings({"hideFromAddressLists": "yes"}) == {
        "hide_from_address_lists": None, "hide_from_outlook_clients": None,
        "allow_external_senders": None, "auto_subscribe_new_members": None,
    }
    assert transform_settings(None)["allow_external_senders"] is None


def test_site_maps_to_columns():
    site = transform_site(load("site"))
    assert site["site_web_url"] == "https://contoso.sharepoint.com/sites/marketing"
    assert site["site_display_name"] == "Marketing and Comms"
    assert site["site_id"].startswith("contoso.sharepoint.com,")
    assert transform_site({})["site_id"] is None


def test_requests_ask_only_for_what_is_needed():
    both = requests_for(A, settings=True, site=True)
    assert [r.id for r in both] == [f"{A}:settings", f"{A}:site"]
    assert "hideFromAddressLists" in both[0].url and both[1].url.startswith(f"/groups/{A}/sites/root")
    assert [r.id for r in requests_for(A, settings=False, site=True)] == [f"{A}:site"]
    assert requests_for(A, settings=False, site=False) == []


def _resp(rid: str, status: int, body=None) -> BatchResponse:
    return BatchResponse(id=rid, status=status, body=body if body is not None else {})


def test_read_page_handles_found_none_refused_error_and_gone():
    wants = {A: (True, True), B: (True, True), C: (True, False)}
    responses = {
        f"{A}:settings": _resp(f"{A}:settings", 200, load("settings")),
        f"{A}:site": _resp(f"{A}:site", 200, load("site")),
        f"{B}:settings": _resp(f"{B}:settings", 403),
        f"{B}:site": _resp(f"{B}:site", 404),
        f"{C}:settings": _resp(f"{C}:settings", 404),
    }
    out = read_page(wants, responses, NOW)
    by = {r["group_id"]: r for r in out.settings_rows}
    assert by[A]["settings_status"] == "collected" and by[A]["hide_from_address_lists"] is True
    assert by[B]["settings_status"] == "forbidden" and by[B]["allow_external_senders"] is None
    assert out.settings_refused == 1 and out.settings_asked == 2
    assert out.gone == {C}
    sites = {r["group_id"]: r for r in out.site_rows}
    assert sites[A]["site_status"] == "found"
    assert sites[B]["site_status"] == "none" and sites[B]["site_id"] is None
    assert out.errors == []


def test_read_page_records_errors_for_other_statuses():
    out = read_page({A: (True, True)}, {f"{A}:settings": _resp("x", 500)}, NOW)
    assert out.settings_rows[0]["settings_status"] == "error"
    assert out.site_rows[0]["site_status"] == "error"
    assert len(out.errors) == 2
