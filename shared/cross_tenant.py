"""Pure transforms and comparison for the cross-tenant access policy (issue #28).

Graph's ``crossTenantAccessPolicyConfigurationPartner`` (and the ``default``
policy) hold four B2B settings (collaboration and direct connect, each inbound
and outbound), the inbound trust of the partner's Conditional Access claims and
automatic user consent ("automatic redemption"). A partner property that is
``null`` **inherits** the default, so the comparison is three-valued: a partner
setting *inherits* the default, *matches* it (set explicitly, same value) or
*differs* from it.

Everything here is pure (no I/O) and covered by ``tests/test_cross_tenant_transform.py``.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The four B2B settings, stored as normalised JSON (see :func:`normalise_b2b`).
B2B_SETTINGS = (
    "b2b_collab_inbound",
    "b2b_collab_outbound",
    "b2b_direct_inbound",
    "b2b_direct_outbound",
)
#: Graph property for each B2B setting.
B2B_GRAPH_NAMES = {
    "b2b_collab_inbound": "b2bCollaborationInbound",
    "b2b_collab_outbound": "b2bCollaborationOutbound",
    "b2b_direct_inbound": "b2bDirectConnectInbound",
    "b2b_direct_outbound": "b2bDirectConnectOutbound",
}
#: Boolean settings: inbound trust claims and automatic redemption.
BOOL_SETTINGS = (
    "trust_mfa",
    "trust_compliant_device",
    "trust_hybrid_joined",
    "auto_redeem_inbound",
    "auto_redeem_outbound",
)
SETTINGS = B2B_SETTINGS + BOOL_SETTINGS

#: key → (group, label), in display order.
SETTING_LABELS: dict[str, tuple[str, str]] = {
    "b2b_collab_inbound": ("B2B collaboration", "Inbound access"),
    "b2b_collab_outbound": ("B2B collaboration", "Outbound access"),
    "b2b_direct_inbound": ("B2B direct connect", "Inbound access"),
    "b2b_direct_outbound": ("B2B direct connect", "Outbound access"),
    "trust_mfa": ("Inbound trust", "Accept multifactor authentication"),
    "trust_compliant_device": ("Inbound trust", "Accept compliant devices"),
    "trust_hybrid_joined": ("Inbound trust", "Accept Entra hybrid joined devices"),
    "auto_redeem_inbound": ("Automatic redemption", "Inbound"),
    "auto_redeem_outbound": ("Automatic redemption", "Outbound"),
}

ALL_USERS = "AllUsers"
ALL_APPLICATIONS = "AllApplications"


class TransformError(ValueError):
    """A payload doesn't look like what Graph documents."""


def _side(block: Any) -> dict[str, Any] | None:
    """One half (users/groups or applications) of a B2B setting."""
    if not isinstance(block, Mapping):
        return None
    access = block.get("accessType")
    targets = sorted({
        str(t["target"]) for t in block.get("targets") or []
        if isinstance(t, Mapping) and t.get("target")
    })
    if access not in ("allowed", "blocked"):
        return None
    return {"access": access, "targets": targets}


def normalise_b2b(setting: Any) -> dict[str, Any] | None:
    """A ``crossTenantAccessPolicyB2BSetting`` → ``{"users": …, "apps": …}``, or
    ``None`` when the setting is ``null`` (inherited)."""
    if setting is None:
        return None
    if not isinstance(setting, Mapping):
        raise TransformError("a B2B setting is not an object")
    return {
        "users": _side(setting.get("usersAndGroups")),
        "apps": _side(setting.get("applications")),
    }


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def transform_settings(item: Mapping[str, Any]) -> dict[str, Any]:
    """The nine comparable settings from a partner or default policy object."""
    trust = item.get("inboundTrust")
    consent = item.get("automaticUserConsentSettings")
    trust = trust if isinstance(trust, Mapping) else {}
    consent = consent if isinstance(consent, Mapping) else {}
    out: dict[str, Any] = {key: normalise_b2b(item.get(graph)) for key, graph in B2B_GRAPH_NAMES.items()}
    out.update({
        "trust_mfa": _bool(trust.get("isMfaAccepted")),
        "trust_compliant_device": _bool(trust.get("isCompliantDeviceAccepted")),
        "trust_hybrid_joined": _bool(trust.get("isHybridAzureADJoinedDeviceAccepted")),
        "auto_redeem_inbound": _bool(consent.get("inboundAllowed")),
        "auto_redeem_outbound": _bool(consent.get("outboundAllowed")),
    })
    return out


def transform_partner(item: Mapping[str, Any]) -> dict[str, Any]:
    """A partner configuration → a ``cross_tenant_partners`` row (without the name)."""
    tenant_id = item.get("tenantId")
    if not tenant_id or not isinstance(tenant_id, str):
        raise TransformError("partner without a tenantId")
    return {
        "tenant_id": tenant_id.lower(),
        "is_in_multi_tenant_organization": _bool(item.get("isInMultiTenantOrganization")),
        "is_service_provider": _bool(item.get("isServiceProvider")),
        **transform_settings(item),
        "raw_json": {k: item.get(k) for k in ("tenantId", "isInMultiTenantOrganization",
                                              "isServiceProvider")},
    }


def transform_default(item: Mapping[str, Any]) -> dict[str, Any]:
    """The default policy → the single ``cross_tenant_default`` row."""
    if not isinstance(item, Mapping):
        raise TransformError("the default policy is not an object")
    return {"id": "default", **transform_settings(item), "raw_json": {"id": "default"}}


def transform_tenant_info(body: Mapping[str, Any]) -> dict[str, Any]:
    """``findTenantInformationByTenantId`` → name fields."""
    return {
        "display_name": body.get("displayName"),
        "default_domain_name": body.get("defaultDomainName"),
        "federation_brand_name": body.get("federationBrandName"),
    }


# ---------------------------------------------------------------------------
# Comparison with the default
# ---------------------------------------------------------------------------
def _side_text(label: str, side: Mapping[str, Any] | None, all_target: str) -> str:
    if not side:
        return f"{label}: not set"
    targets = side.get("targets") or []
    if targets == [all_target]:
        scope = "all"
    elif not targets:
        scope = "none listed"
    else:
        scope = f"{len(targets)} selected"
    return f"{label} {side['access']} ({scope})"


def describe(key: str, value: Any) -> str:
    """A value in words, e.g. ``Users allowed (all) · Apps blocked (2 selected)``."""
    if key in B2B_SETTINGS:
        if value is None:
            return "Not set"
        return (_side_text("Users", value.get("users"), ALL_USERS) + " · "
                + _side_text("Apps", value.get("apps"), ALL_APPLICATIONS))
    if value is None:
        return "Not set"
    return "Yes" if value else "No"


def effective(key: str, partner: Any, default: Any) -> Any:
    """What applies: the partner's own value, or the default's when inherited."""
    return default if partner is None else partner


def compare_setting(key: str, partner: Any, default: Any) -> dict[str, Any]:
    """One setting for one partner against the default.

    ``state`` is ``inherits`` (partner value ``null``), ``matches`` (explicit and
    equal to the default) or ``differs``. A default that is itself ``null`` for a
    boolean means "off", so an explicit ``False`` matches it.
    """
    base = default
    if key in BOOL_SETTINGS and base is None:
        base = False
    if partner is None:
        state = "inherits"
    elif partner == base:
        state = "matches"
    else:
        state = "differs"
    group, label = SETTING_LABELS[key]
    return {
        "key": key,
        "group": group,
        "label": label,
        "state": state,
        "partner": describe(key, partner) if partner is not None else None,
        "default": describe(key, base),
        "effective": describe(key, effective(key, partner, base)),
    }


def compare_partner(partner: Mapping[str, Any], default: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """All nine settings of a partner against the default (in display order)."""
    default = default or {}
    return [compare_setting(k, partner.get(k), default.get(k)) for k in SETTINGS]


def partner_status(comparison: list[Mapping[str, Any]]) -> str:
    """``differs`` if any setting differs, ``customised`` if some are explicit but
    all match the default, else ``default`` (everything inherited)."""
    states = {c["state"] for c in comparison}
    if "differs" in states:
        return "differs"
    if "matches" in states:
        return "customised"
    return "default"
