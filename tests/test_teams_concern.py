"""The concern *shared channel with external members* (issue #34)."""
from __future__ import annotations

from datetime import datetime, timezone

from shared import concerns as C
from shared.threshold_settings import DEFAULTS, effective, validate

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
CHECK = C.CHECKS_BY_ID["shared_channel_external_members"]


def _rows():
    chans = [
        {"team_id": "t1", "id": "c1", "display_name": "Joint delivery", "membership_type": "shared", "is_incoming": False},
        {"team_id": "t1", "id": "c2", "display_name": "Internal only", "membership_type": "shared", "is_incoming": False},
        {"team_id": "t1", "id": "c3", "display_name": "Incoming", "membership_type": "shared", "is_incoming": True},
        {"team_id": "t1", "id": "c4", "display_name": "Standard", "membership_type": "standard", "is_incoming": False},
    ]
    members = [
        {"team_id": "t1", "channel_id": "c1", "tenant_id": "p1", "is_external": True},
        {"team_id": "t1", "channel_id": "c1", "tenant_id": "p2", "is_external": True},
        {"team_id": "t1", "channel_id": "c1", "tenant_id": "own", "is_external": False},
        {"team_id": "t1", "channel_id": "c2", "tenant_id": "own", "is_external": False},
    ]
    return C.shared_channel_rows(chans, members, {"t1": "Project Aurora"})


def test_only_hosted_shared_channels_with_external_members_are_flagged():
    rows = _rows()
    assert [r["id"] for r in rows] == ["c1", "c2"]  # incoming and standard channels are not listed
    found = C.run_check(CHECK, rows, DEFAULTS, NOW)
    assert [f.object_id for f in found] == ["t1/c1"]
    f = found[0]
    assert f.evidence == {"external_members": 2, "internal_members": 1, "external_tenants": 2,
                          "team": "Project Aurora"}
    assert f.link == "/shared-channels"
    assert C.severity_of(CHECK, f) == "medium"


def test_threshold_is_editable_and_applies():
    t = effective({"shared_channel_external_members": 3})
    assert C.run_check(CHECK, _rows(), t, NOW) == []
    assert validate(None, {"shared_channel_external_members": 2}) == {"shared_channel_external_members": 2}
    assert "2 or more" in CHECK.rule(effective({"shared_channel_external_members": 2}))
