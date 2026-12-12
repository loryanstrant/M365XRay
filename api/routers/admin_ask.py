"""Ask settings for administrators (issue #67): ``/admin/ask/...``, admin role only.

* ``GET /admin/ask/config`` / ``PUT /admin/ask/config``: endpoint, model, reasoning effort, API key (write-only:
  ``null`` keeps the saved key, ``""`` clears it) and retention. Turning Ask on needs an endpoint, a model and a
  key (422 with the reason otherwise); turning it on is the admin's agreement to what is sent, and is recorded
  with their username and the time. ``consent`` is accepted from older clients and ignored.
* ``POST /admin/ask/test``: one small call with the values given (the saved key when none is given, and only
  against the saved host).
* ``GET /admin/ask/usage?days=30``: model calls and tokens per day, newest first, with totals.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import CurrentUser, require_admin
from shared import ask_config
from shared.ask_models import AskUsage
from shared.db import get_session
from shared.models import AppConfig

router = APIRouter(prefix="/admin/ask", tags=["admin"], dependencies=[Depends(require_admin)])

USAGE_KEYS = ("calls", "failed", "input_tokens", "cached_tokens", "output_tokens")


class AskConfigIn(BaseModel):
    enabled: bool = False
    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""
    api_key: str | None = None
    consent: bool | None = None  # ignored: turning Ask on is the consent
    retention_days: int | None = None


class AskTestIn(BaseModel):
    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""
    api_key: str | None = None


@router.get("/config")
async def get_ask_config(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return ask_config.admin_view(await session.get(AppConfig, 1))


@router.put("/config")
async def put_ask_config(
    body: AskConfigIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    cfg = await session.get(AppConfig, 1)
    if cfg is None:
        cfg = AppConfig(id=1)
        session.add(cfg)
    try:
        ask_config.apply(cfg, enabled=body.enabled, base_url=body.base_url, model=body.model,
                         reasoning_effort=body.reasoning_effort, api_key=body.api_key, consent=body.consent,
                         retention=body.retention_days, username=user.username)
    except ask_config.AskConfigError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cfg.updated_by = user.username
    await session.commit()
    await session.refresh(cfg)
    return ask_config.admin_view(cfg)


@router.post("/test")
async def test_ask_config(body: AskTestIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    cfg = await session.get(AppConfig, 1)
    base_url = body.base_url or (cfg.ask_base_url if cfg else "") or ""
    model = body.model or (cfg.ask_model if cfg else "") or ""
    effort = body.reasoning_effort if body.base_url or body.model or body.reasoning_effort else (
        (cfg.ask_reasoning_effort if cfg else "") or "")
    key = ask_config.key_for_test(cfg, ask_config.clean_base_url(base_url), body.api_key)
    return await ask_config.run_test(base_url, model, effort, key)


@router.get("/usage")
async def ask_usage(
    days: int = Query(30, ge=1, le=366),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    since = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    rows = (await session.execute(
        select(AskUsage.day, *(func.coalesce(func.sum(getattr(AskUsage, k)), 0) for k in USAGE_KEYS))
        .where(AskUsage.day >= since)
        .group_by(AskUsage.day)
        .order_by(AskUsage.day.desc()))).all()
    out = [{"day": d.isoformat() if hasattr(d, "isoformat") else str(d),
            **{k: int(v) for k, v in zip(USAGE_KEYS, values)}} for d, *values in rows]
    totals = {k: sum(r[k] for r in out) for k in USAGE_KEYS}
    return {"days": out, "totals": totals}


__all__ = ["router"]
