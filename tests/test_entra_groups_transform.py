"""Pure transforms of the ``entra.groups`` collector, against synthetic payloads."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from worker.collectors.entra_groups import (
    SELECT,
    SELECT_NO_LABELS,
    TransformError,
    classify_group,
    detail_requests,
    is_relationship_only,
    odata_count,
    read_detail,
    rolling_quota,
    transform_delta,
    transform_delta_page,
    transform_group,
    transform_owners,
)
from worker.graph import BatchResponse

PAYLOADS = Path(__file__).parent / "payloads" / "groups"
G1 = "11111111-0000-0000-0000-000000000001"
G2 = "11111111-0000-0000-0000-000000000002"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def _items(*names: str) -> list[dict]:
    return [i for n in names for i in load(n)["value"]]


@pytest.mark.parametrize(
    ("types", "mail", "security", "expected"),
    [
        (["Unified"], True, False, "m365"),
        (["Unified", "DynamicMembership"], True, True, "m365"),
        ([], False, True, "security"),
        (["DynamicMembership"], False, True, "security"),
        ([], True, True, "mail_security"),
        ([], True, False, "distribution"),
        (None, None, None, "security"),
    ],
)
def test_classify_follows_the_learn_group_types_table(types, mail, security, expected):
    assert classify_group(types, mail, security) == expected


def test_select_asks_for_the_planned_properties():
    for prop in ("groupTypes", "membershipRule", "resourceProvisioningOptions", "visibility",
                 "mailEnabled", "securityEnabled", "createdDateTime", "expirationDateTime",
                 "assignedLabels"):
        assert prop in SELECT.split(",")
    assert "assignedLabels" not in SELECT_NO_LABELS.split(",")
    # B2: owners and members are tracked through delta ($expand is ignored on delta).
    for rel in ("members", "owners"):
        assert rel in SELECT.split(",") and rel in SELECT_NO_LABELS.split(",")


def test_m365_team_with_label():
    row = transform_group(load("delta_page_1")["value"][0])
    assert row["id"] == G1
    assert row["group_type"] == "m365"
    assert row["is_team"] is True and row["is_dynamic"] is False and row["is_viva_engage"] is False
    assert row["visibility"] == "Private"
    assert row["sensitivity_labels"] == [
        {"label_id": "aaaaaaaa-0000-0000-0000-000000000001", "display_name": "Confidential"}
    ]
    assert row["owners_supported"] is True
    assert row["created_date_time"] == datetime(2021, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
    assert "@odata.type" not in row["raw_json"]
    assert "owners@delta" not in row["raw_json"] and "members@delta" not in row["raw_json"]


def test_dynamic_security_group_and_seven_digit_fractions():
    row = transform_group(load("delta_page_1")["value"][1])
    assert row["group_type"] == "security"
    assert row["is_dynamic"] is True
    assert row["membership_rule"].startswith("(user.userType")
    assert row["membership_rule_processing_state"] == "On"
    assert row["sensitivity_labels"] == []
    assert row["created_date_time"].microsecond == 123456


def test_labels_missing_is_none_not_empty():
    row = transform_group(load("delta_page_2")["value"][0])
    assert row["sensitivity_labels"] is None


def test_distribution_and_mail_security_have_no_owners_in_graph():
    dl, mesg, _ = (transform_group(i) for i in load("delta_page_2")["value"][:3])
    assert (dl["group_type"], dl["owners_supported"]) == ("distribution", False)
    assert (mesg["group_type"], mesg["owners_supported"]) == ("mail_security", False)


def test_on_premises_synced_groups_have_no_owners_in_graph():
    item = {"id": G2, "securityEnabled": True, "mailEnabled": False, "onPremisesSyncEnabled": True}
    assert transform_group(item)["owners_supported"] is False


def test_viva_engage_from_behaviour_options_or_beta_ids():
    engage = load("delta_page_2")["value"][2]
    assert transform_group(engage)["is_viva_engage"] is True
    plain = load("delta_page_1")["value"][0]
    assert transform_group(plain)["is_viva_engage"] is False
    assert transform_group(plain, engage_ids=frozenset({G1}))["is_viva_engage"] is True
    assert transform_group({**plain, "creationOptions": ["YammerProvisioning"]})["is_viva_engage"]


def test_group_without_id_is_rejected():
    with pytest.raises(TransformError):
        transform_group({"displayName": "No id"})


def test_delta_full_round_across_pages():
    rows, removed, principals = transform_delta(_items("delta_page_1", "delta_page_2"))
    assert len(rows) == 5 and removed == []
    kinds = {(p["identifier"], p["kind"]) for p in principals}
    assert (G1, "object_id") in kinds
    assert ("mkt@contoso.com", "proxy") in kinds


def test_delta_removed_and_duplicates():
    first = load("delta_page_1")["value"][0]
    later = {**first, "displayName": "Renamed"}
    items = [first, later, {"id": G2, "@removed": {"reason": "deleted"}}, {"bad": 1}, "x"]
    rows, removed, _ = transform_delta(items)
    assert [r["display_name"] for r in rows] == ["Renamed"]
    assert removed == [G2]
    # Removed then re-added in the same round: the later item wins.
    rows, removed, _ = transform_delta([{"id": G2, "@removed": {}}, {"id": G2, "securityEnabled": True}])
    assert [r["id"] for r in rows] == [G2] and removed == []


def test_empty_delta():
    assert transform_delta([]) == ([], [], [])


def test_owners_by_object_id_with_types():
    items = [
        {"@odata.type": "#microsoft.graph.user", "id": "AAAAAAAA-0000-0000-0000-000000000001",
         "displayName": "Adele Vance", "userPrincipalName": "adele@contoso.com"},
        {"@odata.type": "#microsoft.graph.servicePrincipal", "id": "bbbbbbbb-0000-0000-0000-000000000002",
         "displayName": "Provisioning app"},
        {"@odata.type": "#microsoft.graph.device", "id": "cccccccc-0000-0000-0000-000000000003"},
        {"id": "not-a-guid"},
        {"@odata.type": "#microsoft.graph.user", "id": "aaaaaaaa-0000-0000-0000-000000000001"},
    ]
    rows = transform_owners(G1, items)
    assert [(r["principal_id"], r["principal_type"]) for r in rows] == [
        ("aaaaaaaa-0000-0000-0000-000000000001", "user"),
        ("bbbbbbbb-0000-0000-0000-000000000002", "service_principal"),
        ("cccccccc-0000-0000-0000-000000000003", "other"),
    ]
    assert all(r["group_id"] == G1 for r in rows)


def test_odata_count():
    assert odata_count({"@odata.count": 7, "value": []}) == 7
    assert odata_count({"value": []}) is None
    assert odata_count("7") is None


def test_detail_requests_carry_consistency_level_and_skip_owners_when_unsupported():
    reqs = detail_requests(G1, owners=True)
    assert [r.id for r in reqs] == [f"{G1}:members", f"{G1}:guests", f"{G1}:owners"]
    assert reqs[0].headers == {"ConsistencyLevel": "eventual"}
    assert "$count=true" in reqs[1].url and "userType eq 'Guest'" in reqs[1].url
    assert [r.id for r in detail_requests(G1, owners=False)] == [f"{G1}:members", f"{G1}:guests"]


def _resp(rid: str, status: int, body=None) -> BatchResponse:
    return BatchResponse(id=rid, status=status, body=body)


def test_read_detail_counts_owners_gone_and_errors():
    g3 = "11111111-0000-0000-0000-000000000003"
    g4 = "11111111-0000-0000-0000-000000000004"
    responses = {
        f"{G1}:members": _resp("", 200, {"@odata.count": 12, "value": [{"id": "x"}]}),
        f"{G1}:guests": _resp("", 200, {"@odata.count": 2, "value": []}),
        f"{G1}:owners": _resp("", 200, {
            "value": [{"@odata.type": "#microsoft.graph.user",
                       "id": "aaaaaaaa-0000-0000-0000-000000000001"}],
            "@odata.nextLink": "https://graph.microsoft.com/v1.0/groups/x/owners?$skiptoken=2",
        }),
        # Distribution group: no owners request, guest filter refused.
        f"{G2}:members": _resp("", 200, {"@odata.count": 40, "value": []}),
        f"{G2}:guests": _resp("", 400, {"error": {"code": "Request_UnsupportedQuery"}}),
        # Deleted between the delta round and the detail pass.
        f"{g3}:members": _resp("", 404),
        f"{g3}:guests": _resp("", 404),
        # Members failed; owners fine.
        f"{g4}:members": _resp("", 500),
        f"{g4}:guests": _resp("", 200, {"@odata.count": 0}),
        f"{g4}:owners": _resp("", 200, {"value": []}),
    }
    out = read_detail([G1, G2, g3, g4], {G1, g4}, responses)
    assert out.counts[G1] == {"member_count": 12, "guest_count": 2}
    assert len(out.owners[G1]) == 1 and G1 in out.more_owners
    assert out.counts[G2] == {"member_count": 40, "guest_count": None}
    assert G2 not in out.owners
    assert out.guest_errors == 1
    assert out.gone == {g3}
    assert out.counts[g4] == {"member_count": None, "guest_count": 0}
    assert out.owners[g4] == []
    assert out.errors == [f"{g4}: members 500"]
    # A failed member count is retried next run rather than overwriting the stored one.
    assert out.failed == {g4}


# --- B2: owners and members from delta, rolling recount ---------------------------------
U1 = "aaaaaaaa-0000-0000-0000-000000000001"
U2 = "aaaaaaaa-0000-0000-0000-000000000002"
SP = "bbbbbbbb-0000-0000-0000-000000000001"


def _user_ref(oid: str, removed: bool = False) -> dict:
    ref = {"@odata.type": "#microsoft.graph.user", "id": oid}
    if removed:
        ref["@removed"] = {"reason": "deleted"}
    return ref


def test_delta_page_takes_owners_and_members_from_delta():
    page = transform_delta_page(_items("delta_page_1", "delta_page_2"))
    assert len(page.rows) == 5 and page.removed == []
    assert {(o["group_id"], o["principal_id"], o["principal_type"]) for o in page.owners_added} == {
        (G1, U1, "user"), (G1, U2, "user"),
        ("11111111-0000-0000-0000-000000000005", SP, "service_principal")}
    assert all(o["display_name"] is None for o in page.owners_added)  # names come from stored rows
    assert page.owners_removed == []
    # Two members on G1 in page 1, one more in the split item on page 2.
    assert (page.members_added, page.members_removed) == (3, 0)
    assert len(page.touched) == 5


def test_split_member_item_does_not_overwrite_the_group():
    first = load("delta_page_1")["value"][0]
    split = {"id": G1, "members@delta": [_user_ref(U2)]}
    page = transform_delta_page([first, split])
    assert [r["display_name"] for r in page.rows] == ["Contoso Marketing"]
    assert page.touched == [G1] and page.members_added == 3
    assert is_relationship_only(split) and not is_relationship_only(first)
    assert is_relationship_only({"id": G1, "@odata.type": "#microsoft.graph.group"})


def test_owner_and_member_removals_are_applied_in_order():
    items = [
        {"id": G1, "displayName": "A", "owners@delta": [_user_ref(U1), _user_ref(U2, removed=True)],
         "members@delta": [_user_ref(U1, removed=True), _user_ref(U2)]},
        # Later in the same round U1 stops owning and U2 owns again: the later change wins.
        {"id": G1, "owners@delta": [_user_ref(U1, removed=True), _user_ref(U2)]},
    ]
    page = transform_delta_page(items)
    assert [(o["group_id"], o["principal_id"]) for o in page.owners_added] == [(G1, U2)]
    assert page.owners_removed == [(G1, U1)]
    assert page.owner_groups == [G1]
    assert (page.members_added, page.members_removed) == (1, 1)


def test_a_removed_group_drops_its_pending_owner_changes():
    items = [{"id": G1, "displayName": "A", "owners@delta": [_user_ref(U1)]},
             {"id": G1, "@removed": {"reason": "deleted"}}]
    page = transform_delta_page(items)
    assert page.rows == [] and page.removed == [G1]
    assert page.owners_added == [] and page.touched == [] and page.owner_groups == []


def test_rolling_quota_is_one_seventh_rounded_up():
    assert rolling_quota(0) == 0
    assert rolling_quota(1) == 1
    assert rolling_quota(7) == 1
    assert rolling_quota(8) == 2
    assert rolling_quota(100_000) == 14_286


@pytest.mark.parametrize("groups", [1, 5, 7, 13, 100, 1001])
def test_rolling_recount_covers_every_group_within_seven_runs(groups):
    """Oldest-counted first, one-seventh a run: after seven runs every group has been recounted."""
    counted = {f"g{i:05d}": None for i in range(groups)}  # never counted (NULL sorts first)
    refreshed: set[str] = set()
    for run in range(1, 8):
        order = sorted(counted, key=lambda g: (counted[g] is not None, counted[g] or 0, g))
        for gid in order[: rolling_quota(len(counted))]:
            counted[gid] = run
            refreshed.add(gid)
    assert refreshed == set(counted)
