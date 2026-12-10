"""Classic report endpoints for the groups and Teams area.

Add read-only aggregates here (``/api/classic/groups-teams/...``) only when no
existing endpoint serves a page. Sort A-Z by default and accept the same filter
parameters as the slicers on the page. Tests go in
``tests/test_classic_groups_teams.py``.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/groups-teams", tags=["classic"])
