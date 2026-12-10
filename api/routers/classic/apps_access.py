"""Classic report endpoints for the apps and access area.

Add read-only aggregates here (``/api/classic/apps-access/...``) only when no
existing endpoint serves a page. Security-sensitive data is admin only: add
``dependencies=[Depends(require_admin)]`` to those endpoints. Sort A-Z by
default and accept the same filter parameters as the slicers on the page.
Tests go in ``tests/test_classic_apps_access.py``.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/apps-access", tags=["classic"])
