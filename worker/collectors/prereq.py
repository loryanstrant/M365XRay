"""Prerequisite checks: is the source set up, and does the token carry the permissions?

A collector that fails a check is *skipped* with a plain-language reason and a
link to the Setup guide section that fixes it — never *failed*. The same rule
applies when Graph itself refuses a call for want of a permission or a licence
(``worker.graph.GraphPermissionError`` / ``GraphLicenceError``).
"""
from __future__ import annotations

from dataclasses import dataclass

from shared.models import AppConfig
from shared.permissions import is_granted, optional_permission_names
from worker.collectors.registry import CollectorSpec

#: Where the Setup guide lives in the app (the page is issue #3's). Anchors below.
SETUP_GUIDE_PATH = "/setup-guide"
ANCHOR_CONNECTION = "connection"
ANCHOR_PERMISSIONS = "permissions"
ANCHOR_LICENCES = "licences"
ANCHOR_POWER_BI = "power-bi"
ANCHOR_POWER_PLATFORM = "power-platform"


def setup_link(anchor: str | None) -> str | None:
    return f"{SETUP_GUIDE_PATH}#{anchor}" if anchor else None


@dataclass(frozen=True)
class Skip:
    reason: str
    setup_anchor: str | None = None


def _graph_configured(config: AppConfig | None) -> bool:
    return bool(
        config
        and config.tenant_id
        and config.client_id
        and config.client_secret_encrypted
    )


def source_skip(spec: CollectorSpec, config: AppConfig | None) -> Skip | None:
    """Why the collector's source isn't usable, or None when it is."""
    if spec.source == "reference":
        return None
    if spec.source == "graph":
        if _graph_configured(config):
            return None
        return Skip(
            "The Microsoft 365 connection isn't set up yet. Add the tenant ID, client ID "
            "and client secret in Settings, then run this again.",
            ANCHOR_CONNECTION,
        )
    # Optional sources. Their settings arrive with their phase (5); until then the
    # flags don't exist and the collectors are skipped. ``getattr`` lets those
    # columns plug in without changing this check.
    if spec.source == "powerbi":
        # No separate switch: the Fabric tenant setting is the switch. With the Graph
        # connection in place the collector tries, and ends as skipped with the reason
        # when Power BI answers 401 (setting off or app not in the group).
        if getattr(config, "powerbi_enabled", False) or _graph_configured(config):
            return None
        return Skip(
            "Power BI is an optional source and isn't set up. To include it, turn on the Power BI "
            "tenant setting \"Service principals can access read-only admin APIs\" for a security "
            "group that contains the app (see the Setup guide).",
            ANCHOR_POWER_BI,
        )
    if spec.source == "powerplatform":
        if getattr(config, "powerplatform_enabled", False):
            if _graph_configured(config):
                return None
            return Skip(
                "The Microsoft 365 connection isn't set up yet. Power Platform uses the same app "
                "registration: add the tenant ID, client ID and client secret in Settings.",
                ANCHOR_CONNECTION,
            )
        return Skip(
            "Power Platform is an optional source and isn't set up. To include it, register "
            "the app as a Power Platform management app and turn Power Platform on in "
            "Settings.",
            ANCHOR_POWER_PLATFORM,
        )
    return Skip(f"Unknown source {spec.source!r}.")  # pragma: no cover


def has_permission(required: str, roles: set[str]) -> bool:
    """One rule for the runner and Test connection: :func:`shared.permissions.is_granted`."""
    return is_granted(required, roles)


def missing_permissions(spec: CollectorSpec, roles: list[str] | set[str]) -> list[str]:
    """Graph application permissions the collector needs and the token lacks.

    Permissions the catalogue marks optional for the collector are left out: it runs without
    them (see :func:`missing_optional_permissions`).

    Only Graph collectors are checked against the token: Power BI and Power
    Platform access comes from a security group or an RBAC role, not ``roles``.
    """
    if spec.source != "graph":
        return []
    have = set(roles)
    optional = optional_permission_names(spec.id)
    return [p for p in spec.permissions if p not in optional and not has_permission(p, have)]


def missing_optional_permissions(spec: CollectorSpec, roles: list[str] | set[str]) -> list[str]:
    """Optional permissions the collector declares and the token lacks (the run records them)."""
    if spec.source != "graph":
        return []
    have = set(roles)
    optional = optional_permission_names(spec.id)
    return [p for p in spec.permissions if p in optional and not has_permission(p, have)]


def permission_skip(spec: CollectorSpec, roles: list[str] | set[str]) -> Skip | None:
    missing = missing_permissions(spec, roles)
    if not missing:
        return None
    names = ", ".join(missing)
    noun = "permission" if len(missing) == 1 else "permissions"
    return Skip(
        f"The app registration doesn't have the {names} application {noun} with admin "
        f"consent, which {spec.title} needs. Grant {'it' if len(missing) == 1 else 'them'} "
        f"(the setup script does this), then run {spec.title} again.",
        ANCHOR_PERMISSIONS,
    )
