"""Classic report endpoints for the Power Platform and Power BI area.

Add read-only aggregates here (``/api/classic/powerplatform-powerbi/...``) only
when no existing endpoint serves a page. Both sources are optional: when a
collector was skipped, say so in the response rather than returning an error.
Sort A-Z by default and accept the same filter parameters as the slicers on the
page. Tests go in ``tests/test_classic_powerplatform_powerbi.py``.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/powerplatform-powerbi", tags=["classic"])
