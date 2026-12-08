"""Pure transforms of ``entra.guests`` (issue #16): domain, activity state, sponsors.

Payloads are synthetic (fictional Contoso), shaped like the Microsoft Learn
"List sponsors" example: a mixed collection of ``user`` and ``group`` objects.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared.guest_activity import activity_basis, activity_state, guest_domain, guest_row
from worker.collectors.entra_guests import (
    SPONSOR_SELECT,
    read_sponsors,
    sponsor_request,
    transform_sponsors,
)
from worker.graph import BatchResponse

PAYLOADS = Path(__file__).parent / "payloads" / "guests"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
G1 = "eeeeeeee-0000-4000-8000-000000000001"
G2 = "eeeeeeee-0000-4000-8000-000000000002"
G3 = "eeeeeeee-0000-4000-8000-000000000003"
G4 = "eeeeeeee-0000-4000-8000-000000000004"
G5 = "eeeeeeee-0000-4000-8000-000000000005"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


# --- domain ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mail", "upn", "expected"),
    [
        ("Pat@Fabrikam.Example", "pat_fabrikam.example#EXT#@contoso.onmicrosoft.com", "fabrikam.example"),
        (None, "pat.lee_northwind.example#EXT#@contoso.onmicrosoft.com", "northwind.example"),
        (None, "first_last_tailspin.co.uk#ext#@contoso.onmicrosoft.com", "tailspin.co.uk"),
        ("", "local-guest@contoso.example", "contoso.example"),
        (None, "nodomain#EXT#@contoso.onmicrosoft.com", None),
        (None, "pat_nodot#EXT#@contoso.onmicrosoft.com", None),
        (None, None, None),
        ("not-an-address", None, None),
    ],
)
def test_guest_domain(mail, upn, expected):
    assert guest_domain(mail, upn) == expected


# --- activity -------------------------------------------------------------------
def test_activity_basis_prefers_the_last_successful_sign_in():
    ok = NOW - timedelta(days=10)
    assert activity_basis(ok, NOW - timedelta(days=1), NOW) == ok


def test_activity_basis_falls_back_to_attempts_only_before_successful_existed():
    old = datetime(2023, 6, 1, tzinfo=timezone.utc)
    assert activity_basis(None, old, None) == old
    assert activity_basis(None, None, old) == old
    # A newer attempt with no success recorded is a failed sign-in: no evidence.
    assert activity_basis(None, NOW - timedelta(days=3), None) is None
    assert activity_basis(None, None, None) is None


def test_activity_basis_accepts_naive_datetimes_from_sqlite():
    naive = datetime(2026, 12, 1, 9, 0)
    assert activity_basis(naive, None, None) == naive.replace(tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("days", "state"),
    [(0, "active"), (89, "active"), (90, "inactive"), (364, "inactive"), (365, "stale"),
     (2000, "stale")],
)
def test_activity_state_thresholds(days, state):
    basis = NOW - timedelta(days=days)
    assert activity_state(sign_in_collected=True, basis=basis, now=NOW) == state


def test_activity_state_never_and_unknown():
    assert activity_state(sign_in_collected=True, basis=None, now=NOW) == "never_signed_in"
    # No sign-in data at all (no P1/P2 or no AuditLog.Read.All) is not "never".
    assert activity_state(sign_in_collected=False, basis=None, now=NOW) == "unknown"
    assert activity_state(sign_in_collected=False, basis=NOW, now=NOW) == "unknown"


def test_guest_row_from_a_users_row():
    row = guest_row({
        "id": G1, "mail": "pat@fabrikam.example", "user_principal_name": None,
        "last_successful_sign_in_date_time": NOW - timedelta(days=120),
        "last_sign_in_date_time": None, "last_non_interactive_sign_in_date_time": None,
        "sign_in_collected_at": NOW,
    }, now=NOW)
    assert row == {"id": G1, "domain": "fabrikam.example", "activity_state": "inactive",
                   "activity_at": NOW - timedelta(days=120), "activity_derived_at": NOW}
    never = guest_row({"id": G2, "sign_in_collected_at": NOW}, now=NOW)
    assert never["activity_state"] == "never_signed_in" and never["activity_at"] is None


# --- sponsors -------------------------------------------------------------------
def test_sponsor_request_is_relative_and_selected():
    req = sponsor_request(G1)
    assert req.id == G1
    assert req.to_json()["url"] == f"/users/{G1}/sponsors?$select={SPONSOR_SELECT}"


def test_transform_sponsors_users_and_groups_deduplicated():
    rows = transform_sponsors(G1, load("sponsors_user_and_group")["value"])
    assert [(r["sponsor_id"], r["sponsor_type"]) for r in rows] == [
        ("aaaaaaaa-0000-4000-8000-000000000001", "user"),
        ("cccccccc-0000-4000-8000-000000000001", "group"),
    ]
    user = rows[0]
    assert user["user_id"] == G1 and user["user_principal_name"] == "adele@contoso.example"
    assert rows[1]["mail"] == "partnermanagers@contoso.example"
    assert rows[1]["user_principal_name"] is None
    assert set(user["raw_json"]) == {"id", "@odata.type"}


def test_transform_sponsors_empty_and_junk():
    assert transform_sponsors(G1, load("sponsors_empty")["value"]) == []
    assert transform_sponsors(G1, None) == []
    assert transform_sponsors(G1, ["x", {"id": 5}, {"id": "not-a-guid"}]) == []
    assert transform_sponsors(G1, [{"id": "aaaaaaaa-0000-4000-8000-00000000000f",
                                    "@odata.type": "#microsoft.graph.orgContact"}])[0][
        "sponsor_type"] == "other"


def test_read_sponsors_sorts_out_ok_paged_gone_throttled_and_forbidden():
    responses = {
        G1: BatchResponse(G1, 200, {}, load("sponsors_user_and_group")),
        G2: BatchResponse(G2, 200, {}, load("sponsors_empty")),
        G3: BatchResponse(G3, 200, {}, load("sponsors_paged_1")),
        G4: BatchResponse(G4, 404, {}, load("error_not_found")),
        G5: BatchResponse(G5, 429, {"Retry-After": "3"}, None),
    }
    out = read_sponsors([G1, G2, G3, G4, G5, "eeeeeeee-0000-4000-8000-000000000006"], responses)
    assert len(out.sponsors[G1]) == 2 and out.sponsors[G2] == []
    assert out.more == {G3: load("sponsors_paged_1")["@odata.nextLink"]}
    assert out.gone == {G4}
    assert out.errors == [f"{G5}: 429", "eeeeeeee-0000-4000-8000-000000000006: no response"]
    assert out.forbidden is False

    denied = read_sponsors([G1], {G1: BatchResponse(G1, 403, {}, load("error_forbidden"))})
    assert denied.forbidden and denied.errors == [f"{G1}: 403 Authorization_RequestDenied"]
