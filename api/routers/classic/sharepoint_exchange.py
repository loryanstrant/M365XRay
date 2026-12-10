"""Classic report endpoints for the SharePoint, OneDrive and Exchange area.

Add read-only aggregates here (``/api/classic/sharepoint-exchange/...``) only
when no existing endpoint serves a page. Sort A-Z by default and accept the
same filter parameters as the slicers on the page. Tests go in
``tests/test_classic_sharepoint_exchange.py``.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/sharepoint-exchange", tags=["classic"])
