"""``/inventory/cross-tenant``: the cross-tenant access policy and its partners (issue #28).

**Admin only**, checked on the server for every request: partner tenants and
their trust settings are security configuration (``docs/plan/access-model.md``).
Under ``/inventory``, not ``/cross-tenant``, which is a SPA route.

* ``GET /inventory/cross-tenant`` — the default policy and every partner, each
  setting compared with the default (inherits / matches / differs).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.cross_tenant import SETTING_LABELS, SETTINGS, compare_partner, partner_status, describe
from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner
from shared.tenant_names import load_tenant_names
from shared.db import get_session
from shared.models import CollectorRun, CollectorState

COLLECTOR_ID = "entra.cross_tenant"
DEMO_PREFIX = "00000000-0000-0000-"

router = APIRouter(prefix="/inventory/cross-tenant", tags=["admin"])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _settings(row: Any) -> dict[str, Any]:
    return {k: getattr(row, k) for k in SETTINGS}


def partner_view(p: CrossTenantPartner, default: dict[str, Any],
                 resolved: dict[str, Any] | None = None) -> dict[str, Any]:
    comparison = compare_partner(_settings(p), default)
    resolved = resolved or {}
    return {
        "tenant_id": p.tenant_id,
        "display_name": p.display_name,
        "default_domain_name": resolved.get("default_domain_name") or p.default_domain_name,
        "name_status": p.name_status,
        # Name worked out across every source (issue #186): see shared/tenant_names.py.
        "name": resolved.get("name"),
        "name_source": resolved.get("name_source", "graph" if p.display_name else "none"),
        "name_label": resolved.get("label", p.display_name or p.tenant_id),
        "not_found": bool(resolved.get("not_found", p.name_status == "not_found" and not p.display_name)),
        "inferred_domains": resolved.get("inferred_domains", []),
        "is_in_multi_tenant_organization": p.is_in_multi_tenant_organization,
        "is_service_provider": p.is_service_provider,
        "status": partner_status(comparison),
        "differences": sum(1 for c in comparison if c["state"] == "differs"),
        "settings": comparison,
        "demo": p.tenant_id.startswith(DEMO_PREFIX),
    }


def default_view(default: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for key in SETTINGS:
        group, label = SETTING_LABELS[key]
        value = default.get(key)
        if value is None and key not in ("b2b_collab_inbound", "b2b_collab_outbound",
                                         "b2b_direct_inbound", "b2b_direct_outbound"):
            value = False
        out.append({"key": key, "group": group, "label": label, "value": describe(key, value)})
    return out


@router.get("", dependencies=[Depends(require_admin)])
async def cross_tenant(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    # The collected row is "default"; demo data's is "demo-default". Real wins.
    default_row = (await session.execute(
        select(CrossTenantDefault).where(CrossTenantDefault.deleted_at.is_(None))
        .order_by((CrossTenantDefault.id == "default").desc(), CrossTenantDefault.id).limit(1)
    )).scalar_one_or_none()
    default = _settings(default_row) if default_row else {}
    partners = (
        await session.execute(
            select(CrossTenantPartner)
            .where(CrossTenantPartner.deleted_at.is_(None))
            .order_by(CrossTenantPartner.display_name.nulls_last(), CrossTenantPartner.tenant_id)
        )
    ).scalars().all()
    resolved = await load_tenant_names(session)
    rows = [partner_view(p, default, resolved.get(p.tenant_id)) for p in partners]

    def count(state: str, key: str) -> int:
        return sum(1 for r in rows for c in r["settings"] if c["key"] == key and c["state"] == state)

    summary = {
        "partners": len(rows),
        "differ": sum(1 for r in rows if r["status"] == "differs"),
        "default_only": sum(1 for r in rows if r["status"] == "default"),
        "direct_connect_inbound_set": sum(
            1 for r in rows
            for c in r["settings"] if c["key"] == "b2b_direct_inbound" and c["state"] != "inherits"),
        "trust_mfa_differs": count("differs", "trust_mfa"),
        "unnamed": sum(1 for r in rows if r["name_source"] not in ("graph", "partner")),
    }
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected = max([p.updated_at for p in partners if p.updated_at]
                    + ([default_row.updated_at] if default_row and default_row.updated_at else []),
                    default=None)
    return {
        "has_default": default_row is not None,
        "default": default_view(default) if default_row else [],
        "partners": rows,
        "summary": summary,
        "freshness": {
            "collected_at": _iso(collected),
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        },
    }
