"""Demo rows for ``devices`` and ``device_owners`` (collector ``entra.devices``).

Markers: every demo device's object ID is a demo GUID (``…-0004-…``), and every
``device_owners`` row hangs off one. Devices are named ``DEMO-LT-0001`` and the
like, and owners are the shared demo people (``user-001`` …), so the same demo
person shows up on the Devices page and, later, on their User page.

The mix is deliberately uneven so every chart has something to say: mostly
Intune-managed Windows laptops and phones, some personal (Workplace-registered)
devices, a few hybrid-joined desktops, stale and dormant devices, devices that
never signed in, and two people with many devices.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.device_models import REGISTERED_OWNER, REGISTERED_USER, Device, DeviceOwner

INTUNE = "0000000a-0000-0000-c000-000000000000"

# (operating system, versions, trust types, manufacturer/model, name prefix, weight)
_KINDS: list[tuple[str, list[str], list[str], tuple[str, str], str, int]] = [
    ("Windows", ["10.0.26100.4652", "10.0.22631.5624", "10.0.19045.6093"],
     ["AzureAd", "AzureAd", "AzureAd", "ServerAd"], ("Contoso Devices", "Demo Laptop 14"), "LT", 46),
    ("iOS", ["18.6", "18.5", "17.7.2"], ["Workplace"], ("Demo Phones", "Demo Phone 15"), "PH", 18),
    ("Android", ["15", "14", "13"], ["Workplace"], ("Demo Phones", "Demo Android 8"), "AN", 12),
    ("MacMDM", ["15.6", "14.7.6"], ["Workplace"], ("Demo Computers", "Demo Book Air"), "MB", 8),
    ("Windows", ["10.0.20348.3932", "10.0.17763.7558"], ["ServerAd"],
     ("Contoso Devices", "Demo Desktop 5"), "DT", 7),
    ("Linux", ["Ubuntu 24.04", "Ubuntu 22.04"], ["Workplace"], ("Demo Computers", "Demo Workstation"), "LX", 3),
]


def _seen_at(ctx: DemoContext) -> datetime:
    """When the latest fictional daily run collected it."""
    return ctx.now.replace(hour=2, minute=10, second=0, microsecond=0) - timedelta(days=1)


def demo_devices(rng: random.Random, ctx: DemoContext) -> tuple[list[dict], list[dict]]:
    """(devices, owner/user links) for the demo tenant. Deterministic for ``rng``."""
    people = ctx.tenant.people
    devices: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    weights = [k[5] for k in _KINDS]
    n = 0

    def add(owner_index: int | None, kind: tuple, *, extra_users: list[int] = ()) -> None:
        nonlocal n
        n += 1
        os_name, versions, trusts, (maker, model), prefix, _ = kind
        trust = rng.choice(trusts)
        roll = rng.random()
        # Sign-in recency: mostly active, a tail of stale, dormant and never.
        if roll < 0.70:
            last = ctx.now - timedelta(days=rng.randint(0, 80), hours=rng.randint(0, 23))
        elif roll < 0.84:
            last = ctx.now - timedelta(days=rng.randint(95, 350))
        elif roll < 0.94:
            last = ctx.now - timedelta(days=rng.randint(370, 900))
        else:
            last = None
        managed = trust != "Workplace" or rng.random() < 0.55
        in_mdm = managed and os_name != "Linux"
        compliant = (rng.random() < 0.86) if in_mdm else (None if rng.random() < 0.5 else False)
        registered = ctx.now - timedelta(days=rng.randint(100, 1500))
        if last is not None and last < registered:
            registered = last - timedelta(days=rng.randint(1, 60))
        oid = demo_guid("device", n)
        devices.append({
            "id": oid,
            "device_id": demo_guid("device", 500_000 + n),
            "display_name": f"DEMO-{prefix}-{n:04d}",
            "operating_system": os_name,
            "operating_system_version": rng.choice(versions),
            "trust_type": trust,
            "is_managed": managed,
            "is_compliant": compliant,
            "mdm_app_id": INTUNE if in_mdm else None,
            "account_enabled": not (last is None and rng.random() < 0.3),
            "approximate_last_sign_in_date_time": last,
            "registration_date_time": registered,
            "manufacturer": maker,
            "model": model,
            "profile_type": "RegisteredDevice",
            "device_ownership": "personal" if trust == "Workplace" and not managed else "company",
            "enrollment_type": None,
            "management_type": "mdm" if in_mdm else None,
            "raw_json": {"demo": True},
        })
        if owner_index is None:
            return
        for idx, rel in [(owner_index, REGISTERED_OWNER), (owner_index, REGISTERED_USER),
                         *[(u, REGISTERED_USER) for u in extra_users]]:
            p = people[idx]
            links.append({
                "device_id": oid,
                "user_id": p.object_id,
                "relationship": rel,
                "principal_type": "user",
                "display_name": p.display_name,
                "user_principal_name": p.upn,
                "raw_json": {"demo": True},
            })

    for i, _person in enumerate(people):
        count = rng.choices([0, 1, 2, 3], weights=[6, 52, 32, 10])[0]
        for _ in range(count):
            add(i, rng.choices(_KINDS, weights=weights)[0])
    # Two people with a drawer full of devices, so "most devices" has a story.
    for i in (4, 17):
        if i < len(people):
            for _ in range(7):
                add(i, rng.choices(_KINDS, weights=weights)[0])
    # Shared meeting-room PCs used by several people, and a few with no owner.
    for _ in range(3):
        users = rng.sample(range(len(people)), 4)
        add(users[0], _KINDS[4], extra_users=users[1:])
    for _ in range(6):
        add(None, rng.choice(_KINDS))
    return devices, links


def _cached(rng: random.Random, ctx: DemoContext) -> tuple[list[dict], list[dict]]:
    # Both generators need the same draw; derive it from the seed, not the shared rng.
    key = "_demo_devices"
    cached = getattr(ctx, key, None)
    if cached is None:
        cached = demo_devices(random.Random(f"{ctx.seed}:devices"), ctx)
        setattr(ctx, key, cached)
    return cached


@demo_generator("devices", order=40)
class DevicesDemo(DemoGenerator):
    model = Device

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = _seen_at(ctx)
        return [{**d, "updated_at": seen} for d in _cached(rng, ctx)[0]]

    def demo_rows(self) -> ColumnElement[bool]:
        return Device.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("device_owners", order=41)
class DeviceOwnersDemo(DemoGenerator):
    model = DeviceOwner

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = _seen_at(ctx)
        return [{**link, "updated_at": seen} for link in _cached(rng, ctx)[1]]

    def demo_rows(self) -> ColumnElement[bool]:
        return DeviceOwner.device_id.startswith(DEMO_GUID_PREFIX)
