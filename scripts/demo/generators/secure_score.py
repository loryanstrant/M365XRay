"""Demo rows for ``secure_scores`` and ``secure_score_controls`` (collector ``security.secure_score``).

Ninety days of a slowly improving Secure Score for the fictional tenant, and a set of control
profiles. Ids are prefixed with the demo GUID prefix so clearing can never touch real rows.
"""
from __future__ import annotations

import random
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, DEMO_PREFIX, DEMO_TENANT_ID
from shared.secure_score_models import SecureScore, SecureScoreControl

DAYS = 90
#: (control name, title, service, category, max score, tier, cost, impact, state)
_CONTROLS = [
    ("AdminMFAV2", "Require MFA for administrative roles", "AzureAD", "Identity", 10, "Core", "Low", "Low", "Default"),
    ("MFARegistrationV2", "Ensure all users can complete multifactor authentication", "AzureAD", "Identity", 9, "Core", "Moderate", "Moderate", "Default"),
    ("BlockLegacyAuthentication", "Block legacy authentication", "AzureAD", "Identity", 8, "Core", "Moderate", "Moderate", "Default"),
    ("PWAgePolicyNew", "Set password expiration policy to never expire", "AzureAD", "Identity", 4, "Defense in Depth", "Low", "Low", "Reviewed"),
    ("SigninRiskPolicy", "Enable a sign-in risk policy", "AzureAD", "Identity", 7, "Advanced", "High", "Moderate", "Ignored"),
    ("mdo_safelinksforOfficeApps", "Turn on Safe Links for Office applications", "EXO", "Apps", 6, "Defense in Depth", "Low", "Low", "Default"),
    ("mdo_atpprotection", "Turn on Safe Attachments", "EXO", "Apps", 5, "Defense in Depth", "Low", "Low", "Default"),
    ("DLPEnabled", "Apply Data Loss Prevention policies", "IP", "Data", 8, "Advanced", "Moderate", "Moderate", "ThirdParty"),
    ("SPOExternalSharing", "Restrict external sharing in SharePoint", "SPO", "Data", 5, "Core", "Low", "Moderate", "Default"),
    ("IntuneDeviceCompliance", "Require device compliance for access", "Intune", "Device", 7, "Defense in Depth", "High", "High", "Default"),
]


def _scores(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:secure_scores")
    base = ctx.now.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = []
    for back in range(DAYS):
        day = (base - timedelta(days=back)).date()
        created = datetime.combine(day, time(hour=5), tzinfo=timezone.utc)
        progress = (DAYS - back) / DAYS
        control_scores = [
            {"control_name": f"{DEMO_PREFIX}{name}", "control_category": cat,
             "score": float(mx if (i / len(_CONTROLS)) < progress * 0.8 else mx * 0.3),
             "description": title}
            for i, (name, title, _svc, cat, mx, *_rest) in enumerate(_CONTROLS)
        ]
        current = round(sum(c["score"] for c in control_scores) + rng.uniform(-0.5, 0.5), 1) + 120
        rows.append({
            "id": f"{DEMO_TENANT_ID}_{day.isoformat()}",
            "score_date": day,
            "created_date_time": created,
            "azure_tenant_id": DEMO_TENANT_ID,
            "current_score": current,
            "max_score": 330.0,
            "active_user_count": len(ctx.tenant.people),
            "licensed_user_count": len(ctx.tenant.people),
            "enabled_services": ["HasExchange", "HasSharePoint", "HasIntune"],
            "average_comparative_scores": [
                {"basis": "AllTenants", "average_score": 143.2, "category": None},
                {"basis": "TotalSeats", "average_score": 158.9, "category": None},
            ],
            "control_scores": control_scores,
            "raw_json": {"demo": True},
            "updated_at": created,
        })
    return rows


@demo_generator("secure_scores", order=85)
class SecureScoresDemo(DemoGenerator):
    model = SecureScore

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _scores(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return SecureScore.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("secure_score_controls", order=86)
class SecureScoreControlsDemo(DemoGenerator):
    model = SecureScoreControl

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = ctx.now.replace(hour=5, minute=0, second=0, microsecond=0)
        return [{
            "id": f"{DEMO_PREFIX}{name}", "title": title, "service": svc, "control_category": cat,
            "action_type": "Config", "action_url": "https://security.example/secure-score",
            "tier": tier, "max_score": float(mx), "rank": 10 * (i + 1),
            "implementation_cost": cost, "user_impact": impact, "threats": ["Account breach"],
            "deprecated": False, "remediation": f"Demo remediation for: {title}.",
            "remediation_impact": f"{impact} impact on users.", "state": state,
            "last_modified_date_time": None, "raw_json": {"demo": True}, "updated_at": seen,
        } for i, (name, title, svc, cat, mx, tier, cost, impact, state) in enumerate(_CONTROLS)]

    def demo_rows(self) -> ColumnElement[bool]:
        # Real control ids are plain Microsoft names, so the demo ids carry a prefix the API never uses.
        return SecureScoreControl.id.startswith(DEMO_PREFIX)
