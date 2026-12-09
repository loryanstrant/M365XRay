"""The Teams app concern (issue #35): pure check and row builder."""
from __future__ import annotations

from datetime import datetime, timezone

from shared import concerns as C
from shared.threshold_settings import DEFAULTS

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
CHECK = C.CHECKS_BY_ID["teams_app_rsc_write"]


def _grant(client, team, name, write=True, deleted=None):
    return {"client_app_id": client, "team_id": team, "permission": name, "is_write": write, "deleted_at": deleted}


def test_rows_join_grants_through_the_client_id_and_ignore_read_only_and_deleted():
    rows = C.teams_app_rows(
        [{"id": "a1", "display_name": "Polls", "distribution_method": "store", "azure_ad_app_id": "c1"},
         {"id": "a2", "display_name": "Links", "distribution_method": "organization", "azure_ad_app_id": None},
         {"id": "a3", "display_name": "Gone", "distribution_method": "store", "azure_ad_app_id": "c3",
          "deleted_at": NOW}],
        [{"teams_app_id": "s1", "display_name": "Side", "azure_ad_app_id": "c4"},
         {"teams_app_id": "a1", "display_name": "dup", "azure_ad_app_id": "c1"}],
        [_grant("c1", "t1", "ChannelMessage.Send.Group"), _grant("c1", "t2", "ChannelMessage.Send.Group"),
         _grant("c1", "t1", "TeamMember.Read.Group", write=False),
         _grant("c4", "t1", "Channel.Delete.Group", deleted=NOW), _grant("c4", "t3", "Channel.Create.Group")],
    )
    by = {r["id"]: r for r in rows}
    assert set(by) == {"a1", "a2", "s1"}
    assert by["a1"]["write_permissions"] == ["ChannelMessage.Send.Group"] and by["a1"]["team_count"] == 2
    assert by["a2"]["write_permissions"] == [] and by["s1"]["publisher"] == "sideloaded"
    assert by["s1"]["write_permissions"] == ["Channel.Create.Group"]


def test_severity_is_high_off_the_store_and_medium_on_it():
    store = {"id": "a", "display_name": "A", "publisher": "store", "write_permissions": ["X.Send.Group"],
             "team_count": 2, "app_id": "c1"}
    f = CHECK.evaluate(store, DEFAULTS, NOW, {})
    assert f is not None and C.severity_of(CHECK, f) == "medium" and f.link == "/apps/c1"
    org = {**store, "publisher": "organization", "app_id": None}
    f = CHECK.evaluate(org, DEFAULTS, NOW, {})
    assert C.severity_of(CHECK, f) == "high" and f.link == "/teams-apps"
    assert CHECK.evaluate({**store, "write_permissions": []}, DEFAULTS, NOW, {}) is None
    assert CHECK.category == "teams" and CHECK.category in C.CATEGORY_LABELS
