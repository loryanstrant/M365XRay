"""Users in external shared channels count distinct people (issue #163)."""
from __future__ import annotations

from datetime import datetime, timezone

from shared.concerns_external_users import eval_user_in_external_channels, external_user_rows

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


def _profile(user, tenant, direction="outbound", **extra):
    return {"direction": direction, "user_id": user, "tenant_id": tenant,
            "display_name": f"Person {user}", "user_principal_name": f"{user}@x.example", **extra}


def test_one_user_in_two_tenants_is_one_finding():
    rows = external_user_rows(
        [_profile("u1", "t1"), _profile("u1", "t2")], {"t1": "Fabrikam", "t2": "Adatum"})
    findings = [f for r in rows if (f := eval_user_in_external_channels(r, None, NOW, {}))]
    assert len(findings) == 1
    f = findings[0]
    assert f.object_id == "u1" and f.evidence["tenants"] == 2
    assert f.evidence["tenant_names"] == ["Adatum", "Fabrikam"]


def test_inbound_deleted_and_blank_rows_are_ignored_and_names_fall_back_to_ids():
    rows = external_user_rows([
        _profile("u1", "t1", direction="inbound"),
        _profile("u2", "t1", deleted_at=NOW),
        _profile("u3", "t9"),
        _profile("u4", "t1"),
        _profile("u4", "t1"),
    ])
    assert [r["id"] for r in rows] == ["u3", "u4"]
    assert rows[0]["tenant_names"] == ["t9"] and rows[1]["tenant_count"] == 1


def test_rows_are_sorted_by_name():
    rows = external_user_rows([_profile("b", "t1", display_name="Zoe"), _profile("a", "t1", display_name="adam")])
    assert [r["id"] for r in rows] == ["a", "b"]
