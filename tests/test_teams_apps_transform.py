"""Pure transforms and risk helpers for Teams apps (issue #35), on synthetic payloads."""
from __future__ import annotations

import json
from pathlib import Path

from shared.permission_catalogue import PermissionCatalogue, PermissionInfo
from shared.permissions import GRAPH_APP_ID
from shared.teams_apps import describe_rsc, publisher, rsc_is_write
from worker.collectors.teams_apps import (
    batch_requests,
    pick_definition,
    rsc_list,
    strip_private,
    transform_catalogue_app,
    transform_installation,
    transform_permission_grants,
)

P = Path(__file__).parent / "payloads" / "teams_apps"
C1 = "10000000-0000-4000-8000-0000000000c1"
E1 = "aaaa0000-0000-4000-8000-000000000001"


def load(name: str) -> dict:
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))


def test_publisher_kinds():
    assert [publisher(x) for x in ("store", "Organization", "sideloaded", None, "weird")] == [
        "store", "organization", "sideloaded", "sideloaded", "sideloaded"]


def test_rsc_write_judged_from_the_verb():
    for name in ("ChannelMessage.Send.Group", "TeamsTab.ReadWrite.Group", "Channel.Delete.Group",
                 "TeamsTab.Create.Group", "TeamsAppInstallation.ReadWriteForTeam"):
        assert rsc_is_write(name), name
    for name in ("ChannelMessage.Read.Group", "TeamMember.Read.Group", "ChannelMeeting.ReadBasic.Group", "", None):
        assert not rsc_is_write(name), name


def test_describe_rsc_uses_the_catalogue_when_it_knows_the_permission():
    cat = PermissionCatalogue([PermissionInfo(
        resource_app_id=GRAPH_APP_ID, permission_id="x", permission_type="Role",
        value="ChannelMessage.Send.Group", description="Send messages to a channel.")])
    known = describe_rsc(cat, "ChannelMessage.Send.Group", "Application")
    assert known["known"] and known["description"] == "Send messages to a channel." and known["is_write"]
    unknown = describe_rsc(cat, "Made.Up.Group", "application")
    assert not unknown["known"] and unknown["description"] is None
    assert describe_rsc(None, "TeamMember.Read.Group", None)["is_write"] is False


def test_rsc_list_dedupes_and_sorts():
    app = load("catalogue_page1")["value"][0]["appDefinitions"][1]["authorization"]
    out = rsc_list(app, "requiredPermissionSet")
    assert out == [{"name": "ChannelMessage.Read.Group", "type": "application"},
                   {"name": "ChannelMessage.Send.Group", "type": "application"}]
    assert rsc_list(None, "requiredPermissionSet") == [] and rsc_list({}, "") == []


def test_catalogue_picks_the_newest_published_definition():
    items = load("catalogue_page1")["value"]
    polls = transform_catalogue_app(items[0])
    assert polls["id"] == C1 and polls["version"] == "2.0.0" and polls["definition_count"] == 2
    assert polls["azure_ad_app_id"] == E1 and polls["requested_rsc_count"] == 2
    assert polls["requested_rsc_write"] is True and polls["distribution_method"] == "store"
    # A published definition beats a newer one still under review.
    links = transform_catalogue_app(items[1])
    assert links["version"] == "1.0.0" and links["publishing_state"] == "published"
    assert links["distribution_method"] == "organization" and links["azure_ad_app_id"] is None
    assert links["requested_rsc"] == [] and links["requested_rsc_write"] is False
    assert pick_definition([]) is None and pick_definition(None) is None


def test_catalogue_tolerates_missing_parts():
    page = load("catalogue_page2")["value"]
    bare = transform_catalogue_app(page[0])
    assert bare["version"] is None and bare["definition_count"] == 0 and bare["requested_rsc_count"] == 0
    assert transform_catalogue_app(page[1]) is None


def test_installation_notable_only_when_not_plain_store():
    plain = [transform_installation("t", i) for i in load("installed_plain")["value"]]
    assert all(r and not r["_notable"] for r in plain)
    mixed = {r["display_name"]: r for r in (transform_installation("t", i) for i in load("installed_mixed")["value"])}
    assert mixed["Contoso Polls"]["_notable"] and mixed["Contoso Polls"]["consented_rsc"] == [
        {"name": "ChannelMessage.Send.Group", "type": "application"}]
    assert mixed["Quick tool"]["distribution_method"] == "sideloaded" and mixed["Quick tool"]["_notable"]
    assert mixed["Planner"]["_notable"] is False
    row = strip_private(mixed["Contoso Polls"])
    assert "_notable" not in row and row["team_id"] == "t" and row["azure_ad_app_id"] == E1
    assert transform_installation("t", {"teamsApp": {}}) is None


def test_permission_grants_dedupe_and_flag_write():
    rows = transform_permission_grants("t", load("grants_one")["value"])
    assert {r["permission"] for r in rows} == {"ChannelMessage.Send.Group", "TeamMember.Read.Group"}
    by = {r["permission"]: r for r in rows}
    assert by["ChannelMessage.Send.Group"]["is_write"] and not by["TeamMember.Read.Group"]["is_write"]
    assert by["ChannelMessage.Send.Group"]["id"] == "t:g1" and by["ChannelMessage.Send.Group"]["client_app_id"] == E1
    assert transform_permission_grants("t", load("empty")["value"]) == []


def test_batch_requests_two_per_team_within_twenty():
    reqs = batch_requests([f"team-{i}" for i in range(10)])
    assert len(reqs) == 20 and {r.id[:2] for r in reqs} == {"i:", "g:"}
    assert "$expand=teamsApp(" in reqs[0].url and reqs[1].url.endswith("/permissionGrants")
