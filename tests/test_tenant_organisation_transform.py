"""The ``tenant.organisation`` transform: pure, against synthetic payloads (fictional Contoso)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from worker.collectors.tenant_organisation import (
    SELECT_FIELDS,
    TransformError,
    parse_graph_datetime,
    transform,
    transform_organisation,
)

PAYLOADS = Path(__file__).parent / "payloads" / "tenant"
TENANT = "11111111-2222-3333-4444-555555555555"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def test_organisation_row():
    orgs, domains, complete = transform(load("organization"))
    assert complete is True
    assert len(orgs) == 1
    org = orgs[0]
    assert org["id"] == TENANT
    assert org["display_name"] == "Contoso"
    assert org["tenant_type"] == "AAD"
    assert org["country_letter_code"] == "AU"
    assert org["created_date_time"] == datetime(2018, 6, 1, 9, 15, 27, tzinfo=timezone.utc)
    assert org["on_premises_sync_enabled"] is True
    # Seven fractional digits from Graph are cut to microseconds, not rejected.
    assert org["on_premises_last_sync_date_time"] == datetime(
        2026, 12, 7, 23, 41, 5, 123456, tzinfo=timezone.utc
    )
    assert org["multi_geo_enabled"] is None
    assert org["default_domain"] == "contoso.com"
    assert org["initial_domain"] == "contoso.onmicrosoft.com"
    assert org["verified_domain_count"] == 4
    # raw_json keeps the selected scalars but not the domains (their own table).
    assert "verifiedDomains" not in org["raw_json"]
    assert set(org["raw_json"]) <= set(SELECT_FIELDS)


def test_domain_rows():
    _, domains, _ = transform(load("organization"))
    by_name = {d["name"]: d for d in domains}
    # Lower-cased: Graph returns the name as it was added ("Contoso.com").
    assert set(by_name) == {
        "contoso.onmicrosoft.com", "contoso.com", "fabrikam.contoso.com",
        "contoso.mail.onmicrosoft.com",
    }
    assert all(d["tenant_id"] == TENANT for d in domains)
    assert by_name["contoso.com"]["is_default"] is True
    assert by_name["contoso.com"]["is_initial"] is False
    assert by_name["contoso.onmicrosoft.com"]["is_initial"] is True
    assert by_name["contoso.com"]["capabilities"] == ["Email", "OfficeCommunicationsOnline"]
    assert by_name["fabrikam.contoso.com"]["domain_type"] == "Federated"
    assert by_name["contoso.mail.onmicrosoft.com"]["capabilities"] == []
    assert sum(d["is_default"] for d in domains) == 1


def test_missing_verified_domains_is_not_complete():
    orgs, domains, complete = transform(load("organization_no_domains"))
    assert len(orgs) == 1 and domains == []
    assert complete is False
    assert orgs[0]["verified_domain_count"] is None
    assert orgs[0]["default_domain"] is None


def test_empty_collection():
    assert transform(load("organization_empty")) == ([], [], True)


def test_accepts_a_list_of_objects():
    items = load("organization")["value"]
    assert transform(items)[0][0]["id"] == TENANT


def test_duplicate_domain_names_collapse():
    org = {"id": TENANT, "verifiedDomains": [
        {"name": "Contoso.com", "isDefault": True},
        {"name": "contoso.com", "isDefault": False},
        {"name": ""}, "not-a-dict",
    ]}
    _, domains = transform_organisation(org)
    assert [d["name"] for d in domains] == ["contoso.com"]


def test_rejects_bad_payloads():
    with pytest.raises(TransformError):
        transform({"error": {"code": "x"}})
    with pytest.raises(TransformError):
        transform({"value": [{"displayName": "No id"}]})


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2018-06-01T09:15:27Z", datetime(2018, 6, 1, 9, 15, 27, tzinfo=timezone.utc)),
        ("2018-06-01T09:15:27+10:00", datetime(2018, 5, 31, 23, 15, 27, tzinfo=timezone.utc)),
        ("2018-06-01T09:15:27", datetime(2018, 6, 1, 9, 15, 27, tzinfo=timezone.utc)),
        ("2018-06-01T09:15:27.5Z", datetime(2018, 6, 1, 9, 15, 27, 500000, tzinfo=timezone.utc)),
        (None, None),
        ("", None),
        ("not a date", None),
        (12, None),
    ],
)
def test_parse_graph_datetime(value, expected):
    assert parse_graph_datetime(value) == expected
