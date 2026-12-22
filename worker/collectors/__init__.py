"""The collector framework (issue #5).

* :mod:`worker.collectors.registry` — ``@collector(...)`` and the dependency graph.
* :mod:`worker.collectors.base` — :class:`CollectorContext`, :class:`CollectorResult`.
* :mod:`worker.collectors.prereq` — source and permission checks (skip reasons).
* :mod:`worker.collectors.runner` — :func:`run_collection`, the DAG runner.

Real collectors live in modules listed in :data:`COLLECTOR_MODULES`, one per
domain (``worker/collectors/tenant.py`` …), imported by :func:`load_collectors`.

"""
from __future__ import annotations

import importlib

from worker.collectors.base import CollectorContext, CollectorResult, CollectorSkip
from worker.collectors.registry import (
    REGISTRY,
    CollectorSpec,
    Registry,
    RegistryError,
    collector,
)

#: Modules that register collectors with ``@collector``. Add yours here.
COLLECTOR_MODULES: list[str] = [
    "worker.collectors.tenant_organisation",
    "worker.collectors.reference_products",  # issue #12
    "worker.collectors.licences_skus",  # issue #13
    "worker.collectors.entra_devices",
    "worker.collectors.entra_users",
    "worker.collectors.entra_groups",  # issue #17
    "worker.collectors.bookings_businesses",
    "worker.collectors.entra_guests",  # issue #16
    "worker.collectors.entra_cross_tenant",  # issue #28
    "worker.collectors.reference_permissions",  # issue #23
    "worker.collectors.entra_role_assignments",  # issue #24
    "worker.collectors.entra_applications",  # issue #25
    "worker.collectors.entra_service_principals",  # issue #26
    "worker.collectors.groups_details",  # issue #32
    "worker.collectors.groups_planner",  # issue #36
    "worker.collectors.groups_mailbox_activity",  # issue #38
    "worker.collectors.teams_teams",  # issues #33 (teams.teams, teams.channels)
    "worker.collectors.teams_channel_messages",
    "worker.collectors.teams_sharing",  # issue #34 (teams.shared_channels, teams.external_tenants)
    "worker.collectors.teams_apps",  # issue #35
    "worker.collectors.teams_user_apps",  # issue #181
    "worker.collectors.sharepoint_sites",  # issues #42, #43 (sharepoint.sites, sharepoint.lists)
    "worker.collectors.sharepoint_media_files",  # issue #44
    "worker.collectors.sharepoint_sharing_activity",  # issue #62 (sharepoint.sharing_activity)
    "worker.collectors.onedrive",  # issue #45 (onedrive.accounts, onedrive.files)
    "worker.collectors.exchange_calendar",  # issue #46
    "worker.collectors.powerplatform",  # issues #49, #50
    "worker.collectors.powerbi_inventory",  # issues #51, #52
    "worker.collectors.powerbi_widely_shared",  # issue #52
    "worker.collectors.users_profile_extras",  # issue #59
    "worker.collectors.security_secure_score",  # issue #61
    "worker.collectors.usage_reports",  # issues #54, #55 (every usage.* collector)
]


def load_collectors() -> Registry:
    """Import every collector module (idempotent) and return the registry."""
    for name in COLLECTOR_MODULES:
        importlib.import_module(name)
    return REGISTRY


__all__ = [
    "COLLECTOR_MODULES",
    "REGISTRY",
    "CollectorContext",
    "CollectorResult",
    "CollectorSkip",
    "CollectorSpec",
    "Registry",
    "RegistryError",
    "collector",
    "load_collectors",
]
