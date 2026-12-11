"""Names for partner tenants (issue #186).

Graph's ``findTenantInformationByTenantId`` can't name every tenant: a deleted or test
tenant is a 404 and is stored as ``name_status = "not_found"``. Rather than show a bare
tenant ID, the name is worked out at read time, best source first:

1. ``graph``: the lookup stored on ``external_tenants`` found it.
2. ``partner``: a configured cross-tenant partner with the same tenant ID has a name.
3. ``member_domain``: the email or UPN domain of the people seen from that tenant
   (shared channel members, inbound shared profiles), shown as "Unknown tenant (domain)".
4. ``none``: nothing. A tenant Graph reported as not found says so; otherwise the ID shows.

Pure functions here, one loader at the bottom. Nothing is stored, so a better source
appearing later is picked up on the next read.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

SOURCE_GRAPH = "graph"
SOURCE_PARTNER = "partner"
SOURCE_MEMBER_DOMAIN = "member_domain"
SOURCE_NONE = "none"

NOT_FOUND_LABEL = "Tenant not found in Microsoft's directory"
NOT_FOUND_HINT = ("Microsoft's directory has no record of this tenant ID. It may have been deleted, "
                  "or it may be a test tenant.")
#: Most domains shown in an "Unknown tenant (...)" label.
MAX_LABEL_DOMAINS = 2


def domain_of(value: str | None) -> str | None:
    """The domain a person's address belongs to, or ``None``.

    Handles plain addresses and guest UPNs (``name_contoso.example#EXT#@home.onmicrosoft.com``,
    whose real domain is encoded in the local part).
    """
    if not value or "@" not in value:
        return None
    local, _, domain = value.strip().rpartition("@")
    marker = local.lower().find("#ext#")
    if marker >= 0:
        base = local[:marker]
        if "_" not in base:
            return None
        domain = base.rsplit("_", 1)[1]
    domain = domain.strip().strip("<>").lower()
    return domain if "." in domain and " " not in domain else None


def member_domains(addresses: Iterable[str | None]) -> list[str]:
    """Distinct domains of ``addresses``, most common first, then A to Z."""
    counts = Counter(d for d in (domain_of(a) for a in addresses) if d)
    return sorted(counts, key=lambda d: (-counts[d], d))


def resolve_tenant_name(
    tenant_id: str,
    ext: Mapping[str, Any] | None = None,
    partner: Mapping[str, Any] | None = None,
    domains: Iterable[str] = (),
) -> dict[str, Any]:
    """The display fields for one partner tenant.

    ``ext`` is the ``external_tenants`` row, ``partner`` the ``cross_tenant_partners`` row
    (either may be ``None``), ``domains`` the member domains seen for the tenant.
    Returns ``name`` (``None`` when nothing names it), ``default_domain_name``,
    ``name_source``, ``name_status``, ``not_found`` (Graph reports no such tenant and
    nothing else names it), ``inferred_domains`` and ``label`` (always something to show).
    """
    ext = ext or {}
    partner = partner or {}
    doms = list(domains)
    status = ext.get("name_status") or partner.get("name_status")
    graph_name = ext.get("display_name") if ext.get("name_status") in (None, "found") else None
    partner_name = partner.get("display_name")
    default_domain = ext.get("default_domain_name") or partner.get("default_domain_name")
    if graph_name:
        name, source = graph_name, SOURCE_GRAPH
    elif partner_name:
        # A partner row's own name came from the same Graph lookup when it says "found".
        name = partner_name
        source = SOURCE_GRAPH if partner.get("name_status") == "found" else SOURCE_PARTNER
    elif doms:
        name, source = f"Unknown tenant ({', '.join(doms[:MAX_LABEL_DOMAINS])})", SOURCE_MEMBER_DOMAIN
    else:
        name, source = None, SOURCE_NONE
    not_found = source in (SOURCE_NONE, SOURCE_MEMBER_DOMAIN) and status == "not_found"
    if name:
        label = name
    elif not_found:
        label = NOT_FOUND_LABEL
    else:
        label = tenant_id
    return {
        "tenant_id": tenant_id, "name": name, "default_domain_name": default_domain,
        "name_source": source, "name_status": status, "not_found": not_found,
        "inferred_domains": doms, "label": label,
    }


def tenant_label(names: Mapping[str, Mapping[str, Any]] | None, tenant_id: str | None) -> str | None:
    """The label for ``tenant_id`` from :func:`load_tenant_names`, else the ID itself."""
    if not tenant_id:
        return None
    entry = (names or {}).get(tenant_id)
    return entry["label"] if entry else tenant_id


def tenant_brief(names: Mapping[str, Mapping[str, Any]] | None, tenant_id: str | None) -> dict[str, Any]:
    """Label, default domain, source and not-found flag for a tenant, for API rows."""
    entry = (names or {}).get(tenant_id or "")
    if not entry:
        return {"name": tenant_id, "domain": None, "source": SOURCE_NONE, "not_found": False}
    return {"name": entry["label"], "domain": entry["default_domain_name"] or (entry["inferred_domains"] or [None])[0],
            "source": entry["name_source"], "not_found": entry["not_found"]}


def tenant_label_map(names: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """``{tenant_id: label}``, for code that only needs strings (concerns)."""
    return {t: str(v["label"]) for t, v in names.items()}


async def load_tenant_names(session: Any) -> dict[str, dict[str, Any]]:
    """Resolved names for every known partner tenant, keyed by tenant ID."""
    from sqlalchemy import select

    from shared.cross_tenant_models import CrossTenantPartner
    from shared.team_models import ExternalTenant, ExternalUserProfile, SharedChannelMember

    ext_rows = {r.tenant_id: r for r in (await session.execute(
        select(ExternalTenant).where(ExternalTenant.deleted_at.is_(None)))).scalars().all()}
    partners = {r.tenant_id: r for r in (await session.execute(
        select(CrossTenantPartner).where(CrossTenantPartner.deleted_at.is_(None)))).scalars().all()}

    def as_map(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        return {"display_name": row.display_name, "default_domain_name": row.default_domain_name,
                "name_status": row.name_status}

    # Member domains are only needed for tenants nothing else names.
    unnamed = [t for t, e in ext_rows.items()
               if not (e.name_status in (None, "found") and e.display_name)
               and not (partners.get(t) and partners[t].display_name)]
    domains: dict[str, list[str]] = {t: [] for t in unnamed}
    if unnamed:
        addresses: dict[str, list[str | None]] = {t: [] for t in unnamed}
        for tid, email in (await session.execute(
                select(SharedChannelMember.tenant_id, SharedChannelMember.email)
                .where(SharedChannelMember.deleted_at.is_(None), SharedChannelMember.is_external.is_(True),
                       SharedChannelMember.tenant_id.in_(unnamed),
                       SharedChannelMember.email.is_not(None)))).all():
            addresses[tid].append(email)
        for tid, upn in (await session.execute(
                select(ExternalUserProfile.tenant_id, ExternalUserProfile.user_principal_name)
                .where(ExternalUserProfile.deleted_at.is_(None), ExternalUserProfile.direction == "inbound",
                       ExternalUserProfile.tenant_id.in_(unnamed),
                       ExternalUserProfile.user_principal_name.is_not(None)))).all():
            addresses[tid].append(upn)
        domains = {t: member_domains(a) for t, a in addresses.items()}

    return {
        tid: resolve_tenant_name(tid, as_map(ext_rows.get(tid)), as_map(partners.get(tid)), domains.get(tid, ()))
        for tid in sorted(set(ext_rows) | set(partners))
    }
