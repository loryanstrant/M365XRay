"""Opt-in fictional demo data (issue #8).

Nothing here runs on its own: demo data is loaded and cleared only by an
administrator (Settings, ``POST /admin/seed-demo``, ``POST /admin/clear-demo``)
or the CLI (``python -m scripts.seed_demo [--reset]``). See
``docs/development.md`` → "Demo data" for adding a generator.
"""
from scripts.demo.registry import DemoContext, DemoGenerator, all_generators, demo_generator
from scripts.demo.service import (
    RealDataPresent,
    SeedResult,
    clear_demo,
    demo_counts,
    demo_status,
    seed_demo,
)
from scripts.demo.tenant import (
    DEFAULT_SEED,
    DEMO_DOMAIN,
    DEMO_GUID_PREFIX,
    DEMO_TENANT_ID,
    DemoTenant,
    build_tenant,
    demo_guid,
    demo_id,
)

__all__ = [
    "DEFAULT_SEED",
    "DEMO_DOMAIN",
    "DEMO_GUID_PREFIX",
    "DEMO_TENANT_ID",
    "DemoContext",
    "DemoGenerator",
    "DemoTenant",
    "RealDataPresent",
    "SeedResult",
    "build_tenant",
    "clear_demo",
    "demo_counts",
    "demo_generator",
    "demo_guid",
    "demo_id",
    "demo_status",
    "all_generators",
    "seed_demo",
]
