"""Pure transforms for the groups activity report (issue #38)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from shared.group_activity_report import ReportError, parse_csv, resolve_rows, transform_row

P = Path(__file__).parent / "payloads" / "group_activity"
G1, G2, G3 = (f"11111111-0000-0000-0000-00000000000{i}" for i in (1, 2, 3))


def rows(name="report.csv"):
    return parse_csv((P / name).read_bytes().decode("utf-8"))


def test_parse_strips_bom_and_keeps_quoted_commas():
    r = rows()
    assert len(r) == 5
    assert "Group Display Name" in r[0]
    assert r[1]["Group Display Name"] == "Project Aurora, phase 2"


@pytest.mark.parametrize("text", ["", "   ", "a,b\n1,2\n"])
def test_bad_report_is_rejected(text):
    with pytest.raises(ReportError):
        parse_csv(text)


def test_transform_row_types_and_workload_flags():
    t = transform_row(rows()[0])
    assert t["group_id"] == G1
    assert t["last_activity_date"] == date(2026, 12, 5)
    assert t["period_days"] == 180 and t["member_count"] == 12 and t["external_member_count"] == 1
    assert t["mailbox_received_count"] == 45 and t["mailbox_storage_bytes"] == 14400000
    assert t["mailbox_active"] and t["sharepoint_active"] and not t["engage_active"]
    assert t["is_deleted"] is False


def test_empty_last_activity_and_engage_only_group():
    quiet = transform_row(rows()[1])
    assert quiet["last_activity_date"] is None and not quiet["mailbox_active"]
    engage = transform_row(rows()[2])
    assert engage["engage_active"] and not engage["mailbox_active"]


def test_guest_count_header_alias():
    t = transform_row({"Group Display Name": "x", "Group Id": G1, "Guest Count": "7"})
    assert t["external_member_count"] == 7 and t["mailbox_received_count"] is None


def test_resolve_by_group_id_skips_deleted_and_unknown():
    res = resolve_rows(rows(), [G1, G2, G3], {G1: "Contoso Marketing"})
    assert [r["group_id"] for r in res.rows] == [G1, G2, G3]
    assert res.deleted == 1 and res.unknown_group == 1 and res.unresolved == 0
    assert all(r["resolved_by"] == "group_id" for r in res.rows)


def test_concealed_report_still_resolves_by_group_id():
    res = resolve_rows(rows("report_concealed.csv"), [G1, G2], {G1: "Contoso Marketing"},
                       names_concealed=True)
    assert [r["group_id"] for r in res.rows] == [G1]
    assert res.concealed_rows == 2
    # Hashes are not stored as names.
    assert res.rows[0]["report_group_name"] is None and res.rows[0]["owner_principal_name"] is None
    # No usable ID and a concealed name: counted, never guessed.
    assert res.unresolved == 1


def test_concealment_is_detected_from_the_hash_when_settings_unreadable():
    res = resolve_rows(rows("report_concealed.csv"), [G1], {}, names_concealed=None)
    assert res.concealed_rows == 2 and res.unresolved == 1


def test_missing_id_falls_back_to_a_unique_readable_name():
    raw = [{"Group Display Name": "Contoso Marketing", "Group Id": "", "Exchange Received Email Count": "3"},
           {"Group Display Name": "Twin", "Group Id": ""}]
    res = resolve_rows(raw, [G1, G2, G3], {G1: "contoso marketing", G2: "Twin", G3: "Twin"},
                       names_concealed=False)
    assert [r["group_id"] for r in res.rows] == [G1] and res.by_name == 1
    assert res.rows[0]["resolved_by"] == "name" and res.unresolved == 1


def test_duplicate_rows_for_a_group_are_stored_once():
    r = rows()[0]
    res = resolve_rows([r, r], [G1], {})
    assert len(res.rows) == 1
