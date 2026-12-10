"""Pure transforms for ``entra.role_assignments`` and the admin activity rule (issue #24)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.role_activity import admin_activity, is_inactive
from worker.collectors.entra_role_assignments import (
    parse_duration,
    schedule_window,
    transform_assignment,
    transform_assignments,
    transform_role_definition,
)

P = Path(__file__).parent / "payloads" / "roles"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def load(name):
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))["value"]


def test_definition_keeps_the_privileged_flag_or_leaves_it_blank():
    a, b = (transform_role_definition(i) for i in load("definitions_beta"))
    assert a["is_privileged"] is True and b["is_privileged"] is False
    v1 = transform_role_definition({"id": "11111111-0000-4000-8000-0000000000a1", "displayName": "X"})
    assert v1["is_privileged"] is None
    assert transform_role_definition({"displayName": "no id"}) is None


def test_permanent_active_assignment_normalises_ids_and_type():
    row = transform_assignments(load("active_schedules"), kind="active", source="pim")[0]
    assert row["id"] == "active:s-perm-user"
    assert row["principal_id"] == "aaaaaaaa-0000-4000-8000-000000000001"
    assert (row["principal_type"], row["permanent"], row["end_at"]) == ("user", True, None)
    assert row["assignment_type"] == "Assigned" and row["start_at"].year == 2026


def test_duration_expiry_and_service_principal():
    row = transform_assignments(load("active_schedules"), kind="active", source="pim")[1]
    assert row["principal_type"] == "servicePrincipal" and row["permanent"] is False
    assert row["end_at"] - row["start_at"] == timedelta(hours=8)
    assert row["assignment_type"] == "Activated"


def test_eligible_with_end_date_has_no_assignment_type():
    row = transform_assignments(load("eligible_schedules"), kind="eligible", source="pim")[0]
    assert row["id"] == "eligible:e-group" and row["principal_type"] == "group"
    assert row["permanent"] is False and row["end_at"].year == 2027
    assert row["assignment_type"] is None


def test_plain_directory_assignment_is_permanent_without_dates():
    row = transform_assignments(load("role_assignments_plain"), kind="active", source="directory")[0]
    assert row["permanent"] is True and row["start_at"] is None and row["source"] == "directory"


def test_type_falls_back_to_known_users_and_groups_then_unknown():
    item = {"id": "x", "principalId": "dddddddd-0000-4000-8000-000000000001",
            "roleDefinitionId": "11111111-0000-4000-8000-0000000000a1"}
    f = lambda **kw: transform_assignment(item, kind="active", source="directory", **kw)  # noqa: E731
    assert f(known_users={"dddddddd-0000-4000-8000-000000000001"})["principal_type"] == "user"
    assert f(known_groups=["dddddddd-0000-4000-8000-000000000001"])["principal_type"] == "group"
    assert f()["principal_type"] == "unknown"


def test_bad_items_are_dropped():
    assert transform_assignments([{"id": "x"}, "nope", None], kind="active", source="pim") == []


def test_duration_and_window_edge_cases():
    assert parse_duration("P1DT2H") == timedelta(days=1, hours=2)
    assert parse_duration("P") is None and parse_duration("nonsense") is None
    assert schedule_window(None) == (None, None, True)
    s, e, perm = schedule_window({"expiration": {"type": "afterDuration", "duration": "bad"}})
    assert (e, perm) == (None, False)


def _u(days, collected=True, **kw):
    return {"sign_in_collected_at": NOW if collected else None,
            "last_successful_sign_in_date_time": None if days is None else NOW - timedelta(days=days), **kw}


def test_admin_activity_states():
    assert admin_activity(_u(5), now=NOW)[0] == "active"
    assert admin_activity(_u(89), now=NOW)[0] == "active"
    assert admin_activity(_u(90), now=NOW)[0] == "inactive"   # "90 days or more" is inactive
    assert admin_activity(_u(91), now=NOW)[0] == "inactive"
    assert admin_activity(_u(None), now=NOW) == ("never_signed_in", None)
    assert admin_activity(_u(5, collected=False), now=NOW) == ("unknown", None)
    assert admin_activity(None, now=NOW) == ("unknown", None)
    assert is_inactive("inactive") and is_inactive("never_signed_in")
    assert not is_inactive("unknown") and not is_inactive("active")
