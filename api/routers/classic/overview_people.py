"""Classic report endpoints for the overview and people area.

Add read-only aggregates here (``/api/classic/overview-people/...``) only when
no existing endpoint serves a page. Sort A-Z by default and accept the same
filter parameters as the slicers on the page. Tests go in
``tests/test_classic_overview_people.py``.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/overview-people", tags=["classic"])
