"""Pure transform of ``entra.devices`` against synthetic payloads in ``tests/payloads/devices/``."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shared.device_models import REGISTERED_OWNER, REGISTERED_USER
from worker.collectors.entra_devices import (
    EXPAND_LIMIT,
    TransformError,
    principal_rows,
    principal_type,
    transform_device,
    transform_page,
    transform_related,
)

PAYLOADS = Path(__file__).parent / "payloads" / "devices"
DEV1 = "dddddddd-0000-4000-8000-000000000001"
DEV5 = "dddddddd-0000-4000-8000-000000000005"
USER1 = "aaaaaaaa-0000-4000-8000-000000000001"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def test_device_row_maps_every_selected_field():
    row = transform_device(load("devices_page1")["value"][0])
    assert row["id"] == DEV1
    assert row["device_id"] == "eeeeeeee-0000-4000-8000-000000000001"
    assert row["display_name"] == "CONTOSO-001"
    assert (row["operating_system"], row["operating_system_version"]) == ("Windows", "10.0.26100.4652")
    assert row["trust_type"] == "AzureAd"
    assert row["is_managed"] is True and row["is_compliant"] is True
    assert row["mdm_app_id"] == "0000000a-0000-0000-c000-000000000000"
    assert row["approximate_last_sign_in_date_time"] == datetime(
        2026, 12, 1, 8, 15, 30, 123456, tzinfo=timezone.utc)
    assert row["registration_date_time"].year == 2024
    # Relationships are not kept in raw_json.
    assert "registeredOwners" not in row["raw_json"]


def test_nulls_stay_null():
    row = transform_device(load("devices_page1")["value"][1])
    assert row["is_compliant"] is None
    assert row["mdm_app_id"] is None
    row = transform_device(load("devices_page1")["value"][2])
    assert row["approximate_last_sign_in_date_time"] is None


def test_device_without_id_is_ignored():
    assert transform_device({"displayName": "x"}) is None
    devices, related, _ = transform_page([{"displayName": "x"}, "junk"])
    assert devices == [] and related == []


def test_page_gives_devices_owners_and_users():
    devices, related, overflow = transform_page(load("devices_page1")["value"])
    assert [d["display_name"] for d in devices] == ["CONTOSO-001", "CONTOSO-002", "CONTOSO-003"]
    d1 = {(r["user_id"], r["relationship"]) for r in related if r["device_id"] == DEV1}
    assert d1 == {
        (USER1, REGISTERED_OWNER),
        (USER1, REGISTERED_USER),
        ("aaaaaaaa-0000-4000-8000-000000000002", REGISTERED_USER),
    }
    assert overflow == {}


def test_expand_limit_marks_device_for_a_full_read():
    _, related, overflow = transform_page(load("devices_page2")["value"])
    assert overflow == {"registeredUsers": [DEV5]}
    assert len([r for r in related if r["device_id"] == DEV5 and r["relationship"] == "user"]) == EXPAND_LIMIT


def test_service_principal_owner_and_nameless_user():
    _, related, _ = transform_page(load("devices_page2")["value"])
    sp = next(r for r in related if r["user_id"].startswith("bbbbbbbb"))
    assert sp["principal_type"] == "service_principal"
    nameless = next(r for r in related if r["user_id"].endswith("000000000003"))
    assert nameless["display_name"] is None and nameless["user_principal_name"] is None


def test_ids_only_page_from_the_fallback_has_no_device_rows():
    devices, related, _ = transform_page(load("devices_users_only")["value"])
    assert devices == []
    assert {r["relationship"] for r in related} == {REGISTERED_USER}


def test_empty_page():
    assert transform_page(load("devices_empty")["value"]) == ([], [], {})


def test_not_a_collection_raises():
    with pytest.raises(TransformError):
        transform_page({"value": []})  # type: ignore[arg-type]


def test_duplicate_related_objects_collapse():
    rows = transform_related(DEV1, REGISTERED_USER, [{"id": USER1}, {"id": USER1.upper()}])
    assert len(rows) == 1 and rows[0]["user_id"] == USER1


@pytest.mark.parametrize("odata,expected", [
    ("#microsoft.graph.user", "user"),
    (None, "user"),
    ("#microsoft.graph.servicePrincipal", "service_principal"),
    ("#microsoft.graph.device", "device"),
])
def test_principal_type(odata, expected):
    assert principal_type(odata) == expected


def test_principal_rows_only_for_users():
    _, related, _ = transform_page(load("devices_page2")["value"])
    rows = principal_rows(related)
    assert rows and all(r["principal_type"] == "user" for r in rows)
    assert all(r["source"] == "entra.devices" for r in rows)
    assert not any(r["object_id"].startswith("bbbbbbbb") for r in rows)
    kinds = {r["kind"] for r in rows if r["object_id"] == USER1}
    assert kinds == {"object_id", "upn"}
