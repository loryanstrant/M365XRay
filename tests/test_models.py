"""Model smoke tests: the platform tables round-trip under the test database."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from shared.models import AppConfig, AppUser, BrandingAsset, CollectionRun


async def test_app_config_defaults(session):
    session.add(AppConfig(id=1))
    await session.commit()
    cfg = await session.get(AppConfig, 1)
    assert cfg.time_zone == "UTC"
    assert cfg.tenant_id is None and cfg.client_secret_encrypted is None
    for group in (
        cfg.report_access_group_id,
        cfg.org_view_group_id,
        cfg.exec_view_group_id,
        cfg.admin_group_id,
    ):
        assert group is None
    assert cfg.org_display_name is None and cfg.brand_primary_hex is None


async def test_collection_run_roundtrip(session):
    started = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)
    session.add(
        CollectionRun(
            job_name="scheduled",
            status="success",
            started_at=started,
            stats={"users": 12, "groups": 3},
        )
    )
    await session.commit()

    assert CollectionRun.__tablename__ == "collection_runs"
    assert await session.scalar(select(func.count()).select_from(CollectionRun)) == 1
    run = await session.scalar(select(CollectionRun))
    assert run.job_name == "scheduled"
    assert run.stats == {"users": 12, "groups": 3}
    assert run.finished_at is None


async def test_collection_run_defaults_to_running(session):
    session.add(CollectionRun(job_name="manual"))
    await session.commit()
    run = await session.scalar(select(CollectionRun))
    assert run.status == "running"
    assert run.started_at is not None


async def test_app_user_defaults_to_viewer(session):
    session.add(AppUser(username="someone", password_hash="x"))
    await session.commit()
    user = await session.scalar(select(AppUser))
    assert user.role == "viewer"


async def test_branding_asset_roundtrip(session):
    session.add(BrandingAsset(variant="light", mime="image/png", content=b"\x89PNG", etag="abc"))
    await session.commit()
    asset = await session.get(BrandingAsset, "light")
    assert asset.content == b"\x89PNG"
    assert asset.needs_light_plate is False
