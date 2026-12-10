"""Pure Teams transforms (issues #33 and #34) against synthetic payloads."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from worker.collectors import teams_common as T

P = Path(__file__).parent / "payloads" / "teams"
OWN = "11111111-2222-3333-4444-555555555555"
PART = "99999999-aaaa-bbbb-cccc-000000000001"
PART2 = "99999999-aaaa-bbbb-cccc-000000000002"
G = "11111111-0000-0000-0000-0000000000a1"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def load(name):
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))


def test_team_row_keys_on_the_group_and_lifts_settings():
    row = T.transform_team(G, load("team"))
    assert row["id"] == G  # the payload's own id is ignored: the group ID is the key
    assert (row["display_name"], row["visibility"], row["is_archived"]) == ("Contoso Marketing", "private", False)
    assert row["allow_private_channels"] is False
    assert (row["owners_count"], row["members_count"], row["guests_count"]) == (2, 14, 3)
    assert row["guest_settings"] == {"allowCreateUpdateChannels": False, "allowDeleteChannels": False}
    assert row["created_date_time"].year == 2021


def test_team_without_settings_leaves_them_null():
    row = T.transform_team(G, {"displayName": "Bare"})
    assert row["member_settings"] is None and row["allow_private_channels"] is None
    assert row["members_count"] is None and row["is_archived"] is None
    with pytest.raises(T.TransformError):
        T.transform_team(G, [])  # type: ignore[arg-type]


def test_channels_split_hosted_private_shared_and_incoming():
    rows = [T.transform_channel(G, c, own_tenant_id=OWN) for c in load("all_channels")["value"]]
    by = {r["display_name"]: r for r in rows}
    assert by["General"]["membership_type"] == "standard" and not by["General"]["is_incoming"]
    assert by["General"]["files_status"] == "not_applicable"
    assert by["Leadership"]["membership_type"] == "private" and by["Leadership"]["files_status"] is None
    assert by["Joint delivery"]["membership_type"] == "shared" and not by["Joint delivery"]["is_incoming"]
    assert by["Partner forum"]["is_incoming"] and by["Partner forum"]["tenant_id"] == PART
    assert by["Partner forum"]["files_status"] == "not_applicable"  # hosted elsewhere
    assert [r["display_name"] for r in rows if T.needs_files_folder(r)] == ["Leadership", "Joint delivery"]
    assert T.channel_counts(rows) == {"channel_count": 4, "private_channel_count": 1,
                                      "shared_channel_count": 1, "incoming_channel_count": 1}


def test_membership_type_normalisation():
    assert T.membership_type("Shared") == "shared"
    assert T.membership_type(None) == "standard"
    # Without the Prefer header v1.0 says this for a shared channel: never guessed.
    assert T.membership_type("unknownFutureValue") == "unknown"
    assert T.PREFER_ENUMS == {"Prefer": "include-unknown-enum-members"}


def test_channel_without_id_is_rejected():
    with pytest.raises(T.TransformError):
        T.transform_channel(G, {"displayName": "x"}, own_tenant_id=OWN)


def test_files_folder_fields_and_site_url():
    f = T.files_folder_fields(load("files_folder"), NOW)
    assert f["files_status"] == "ok"
    assert f["files_site_url"] == "https://contoso.sharepoint.example/sites/Marketing-Joint"
    assert f["files_drive_id"] == "b!drive" and f["files_site_id"] == "site-1"
    assert T.files_folder_fields({}, NOW)["files_status"] == "error"
    assert T.site_url_from_web_url("https://x.sharepoint.example/teams/A/Shared%20Documents") == \
        "https://x.sharepoint.example/teams/A"
    assert T.site_url_from_web_url("https://x.sharepoint.example/Shared%20Documents") == \
        "https://x.sharepoint.example"
    assert T.site_url_from_web_url(None) is None and T.site_url_from_web_url("nonsense") is None


def test_shared_with_teams_marks_other_tenants_external():
    rows = T.transform_shared_with(G, "c1", load("shared_with_teams")["value"], own_tenant_id=OWN)
    assert [(r["is_host_team"], r["is_external"]) for r in rows] == [(True, False), (False, True)]
    assert rows[1]["tenant_id"] == PART


def test_members_external_means_another_home_tenant():
    rows = T.transform_members(G, "c1", load("channel_members")["value"], own_tenant_id=OWN)
    by = {r["display_name"]: r for r in rows}
    assert by["Adele Vance"]["roles"] == ["owner"] and not by["Adele Vance"]["is_external"]
    assert by["Pat Partner"]["is_external"] and by["Pat Partner"]["tenant_id"] == PART
    # No tenantId on the member: treated as ours.
    assert not by["Sam Same"]["is_external"] and by["Sam Same"]["tenant_id"] == OWN


def test_members_via_a_shared_team_carry_origin_and_inherit_the_team_tenant():
    items = load("allowed_members")["value"]
    shared = T.transform_shared_with(G, "c1", load("shared_with_teams")["value"], own_tenant_id=OWN)
    ext = T.external_shared_teams(shared)
    assert [s["tenant_id"] for s in ext] == [PART]  # the host team is not asked
    via = T.transform_members(G, "c1", items, own_tenant_id=OWN, origin=T.ORIGIN_VIA_TEAM,
                              via_team_id=ext[0]["shared_team_id"], via_tenant_id=ext[0]["tenant_id"])
    assert {r["display_name"]: (r["tenant_id"], r["is_external"], r["origin"]) for r in via} == {
        "Pat Partner": (PART, True, "via team"), "Quinn Remote": (PART, True, "via team"),
        "Riley Remote": (PART, True, "via team")}
    direct = T.transform_members(G, "c1", load("channel_members")["value"], own_tenant_id=OWN)
    merged = T.merge_members(direct, via)
    by = {r["display_name"]: r["origin"] for r in merged}
    assert by["Pat Partner"] == "direct" and by["Quinn Remote"] == "via team" and len(merged) == 5


def test_profiles():
    inbound = T.transform_inbound_profiles(load("inbound_profiles")["value"])
    assert {(r["direction"], r["tenant_id"]) for r in inbound} == {("inbound", PART), ("inbound", PART2)}
    out = T.transform_outbound_profiles("AAAAAAAA-0000-0000-0000-000000000001", load("outbound_tenants")["value"])
    assert {r["tenant_id"] for r in out} == {PART, PART2}
    assert all(r["user_id"] == "aaaaaaaa-0000-0000-0000-000000000001" for r in out)
    assert T.transform_inbound_profiles([{"userId": "x"}, "junk"]) == []  # type: ignore[list-item]


def test_tenant_rollup_counts_each_direction():
    channels = [{"team_id": "t", "id": "c1", "tenant_id": OWN, "is_incoming": False},
                {"team_id": "t", "id": "c2", "tenant_id": PART, "is_incoming": True}]
    shared = [{"team_id": "t", "channel_id": "c1", "tenant_id": OWN, "is_host_team": True},
              {"team_id": "t", "channel_id": "c1", "tenant_id": PART2, "is_host_team": False}]
    members = [{"user_id": "u1", "tenant_id": PART2, "is_external": True},
               {"user_id": "u2", "tenant_id": PART2, "is_external": True},
               {"user_id": "u3", "tenant_id": OWN, "is_external": False}]
    profiles = [{"direction": "inbound", "user_id": "u9", "tenant_id": PART},
                {"direction": "outbound", "user_id": "u3", "tenant_id": PART}]
    roll = T.tenant_rollup(own_tenant_id=OWN, channels=channels, shared_teams=shared, members=members,
                           profiles=profiles, partners={PART2},
                           profiles_collected={"inbound": True, "outbound": False})
    assert set(roll) == {PART, PART2}
    assert roll[PART]["incoming_channel_count"] == 1 and roll[PART]["inbound_profile_count"] == 1
    assert roll[PART]["outbound_user_count"] is None  # that list was not collected
    assert roll[PART2]["hosted_channel_count"] == 1 and roll[PART2]["external_member_count"] == 2
    assert roll[PART2]["is_configured_partner"] and not roll[PART]["is_configured_partner"]
