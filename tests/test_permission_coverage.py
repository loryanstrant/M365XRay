"""One permission rule for the runner and Test connection.

``Directory.Read.All`` is documented on Microsoft Learn as a higher-privileged
application permission for users, groups (and their owners and members),
devices, the organisation, licences and service principals, so an app
registration granted it instead of the narrower permissions is ready for those
collectors. It does not cover sign-in activity (``AuditLog.Read.All``) or
Bookings (``Bookings.Read.All``).
"""
from __future__ import annotations

import pytest

from shared.permissions import (
    COLLECTORS,
    DIRECTORY_READ_COVERS,
    PERMISSIONS,
    collector_report,
    granted_by,
    is_granted,
)
from worker.collectors.prereq import has_permission


@pytest.mark.parametrize(
    "required",
    ["User.Read.All", "Group.Read.All", "GroupMember.Read.All", "Device.Read.All",
     "Organization.Read.All", "Application.Read.All", "LicenseAssignment.Read.All"],
)
@pytest.mark.parametrize("directory", ["Directory.Read.All", "Directory.ReadWrite.All"])
def test_directory_read_all_grants_the_directory_permissions(required, directory):
    assert granted_by(required, {directory}) == directory


@pytest.mark.parametrize("required", ["AuditLog.Read.All", "Bookings.Read.All", "Sites.Read.All"])
def test_directory_read_all_does_not_grant_others(required):
    assert granted_by(required, {"Directory.Read.All"}) is None


def test_exact_and_readwrite_matches_win():
    assert granted_by("User.Read.All", {"User.Read.All", "Directory.Read.All"}) == "User.Read.All"
    assert granted_by("Group.Read.All", {"Group.ReadWrite.All"}) == "Group.ReadWrite.All"
    assert granted_by("User.Read.All", set()) is None


def _phase_0_and_1() -> set[str]:
    return {c.id for c in COLLECTORS if c.phase <= 1}


def test_report_with_directory_read_all_instead_of_the_narrow_permissions():
    roles = ["Directory.Read.All", "AuditLog.Read.All", "Bookings.Read.All"]
    report = {c["collector_id"]: c for c in collector_report(roles, only=_phase_0_and_1())}
    assert report, "phase 0-1 collectors expected in the report"
    for c in report.values():
        assert c["ready"], c
        for p in c["permissions"]:
            assert p["present"] and p["granted_by"] in roles + [p["name"]]
    org = report["tenant.organisation"]
    assert org["permissions"] == [
        {"name": "Organization.Read.All", "present": True, "granted_by": "Directory.Read.All"}
    ]


def test_report_still_flags_sign_in_activity_without_auditlog():
    report = collector_report(["Directory.Read.All"], only=_phase_0_and_1())
    missing = {p["name"] for c in report for p in c["permissions"] if not p["present"]}
    assert "AuditLog.Read.All" in missing
    assert not missing & DIRECTORY_READ_COVERS


@pytest.mark.parametrize(
    "roles",
    [{"Directory.Read.All"}, {"Directory.ReadWrite.All", "AuditLog.Read.All"},
     {"User.ReadWrite.All"}, set()],
)
def test_runner_and_report_agree_on_every_catalogued_permission(roles):
    for p in PERMISSIONS:
        assert has_permission(p.name, roles) == is_granted(p.name, roles), p.name
    assert COLLECTORS  # the catalogue is not empty


def test_optional_permissions_do_not_block_the_start_gate():
    """The gate and the readiness report both leave out what the module text calls optional."""
    from worker.collectors.prereq import missing_optional_permissions, missing_permissions
    from worker.collectors.registry import CollectorSpec

    def spec(cid, *perms):
        return CollectorSpec(id=cid, title=cid, source="graph", func=lambda ctx: None, permissions=perms)

    sp = spec("entra.service_principals", "Application.Read.All", "Directory.Read.All", "AuditLog.Read.All")
    assert missing_permissions(sp, ["Application.Read.All", "Directory.Read.All"]) == []
    assert missing_optional_permissions(sp, ["Application.Read.All", "Directory.Read.All"]) == ["AuditLog.Read.All"]
    assert missing_permissions(sp, ["Directory.Read.All"]) == []  # Directory.Read.All covers Application.Read.All
    assert missing_permissions(sp, []) == ["Application.Read.All", "Directory.Read.All"]
    usage = spec("groups.mailbox_activity", "Reports.Read.All", "ReportSettings.Read.All")
    assert missing_permissions(usage, ["Reports.Read.All"]) == []
    assert missing_permissions(usage, []) == ["Reports.Read.All"]
    gd = spec("groups.details", "Group.Read.All", "Sites.Read.All")
    assert missing_permissions(gd, ["Group.Read.All"]) == []
    assert missing_optional_permissions(gd, ["Group.Read.All"]) == ["Sites.Read.All"]
    extras = spec("users.profile_extras", "User.Read.All", "Tasks.Read.All")
    assert missing_permissions(extras, ["User.Read.All"]) == []
    assert missing_optional_permissions(extras, ["User.Read.All"]) == ["Tasks.Read.All"]
    for cid in ("usage.mailbox", "sharepoint.sites", "onedrive.accounts"):
        s = spec(cid, "Reports.Read.All", "ReportSettings.Read.All")
        assert missing_permissions(s, ["Reports.Read.All"]) == [], cid
    # Sites.Read.All is still required where it is the point of the collector.
    assert missing_permissions(spec("sharepoint.lists", "Sites.Read.All"), []) == ["Sites.Read.All"]
    # The readiness report still lists them: "ready" means full data, the gate means "can run".
    report = {c["collector_id"]: c for c in collector_report(["Group.Read.All"])}
    assert report["groups.details"]["ready"] is False


def test_every_optional_permission_is_one_the_collector_declares_or_reads_itself():
    """A collector's declared permissions that the catalogue marks optional are real names."""
    from shared.permissions import optional_permission_names
    from worker.collectors import load_collectors

    names = {p.name for p in PERMISSIONS}
    for spec in load_collectors().all():
        if spec.source == "graph":
            assert optional_permission_names(spec.id) <= names, spec.id
