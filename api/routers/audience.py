"""One router per audience, each gated at the router (docs/plan/access-model.md).

A reporting route goes on the router for the narrowest audience that may see
it, so the role check cannot be forgotten on an individual endpoint:

* ``person_router`` (``/me/...``): the signed-in person's own footprint. The
  user always comes from the session, never from a path or query parameter.
* ``manager_router`` (``/team/...``): a reporting line. The caller's own by
  default; another manager's for adoption and admin only, via
  :func:`api.auth.team_members`.
* ``adoption_router``: organisation-wide adoption and inventory views. Admin
  implies adoption. Security-sensitive pages go on the admin router instead.

Objects outside the caller's scope return 404, exactly like missing ones
(:func:`api.auth.require_person_in_scope`). The routers are empty until the
collectors that feed them land (phases 1 and 6).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api.auth import require_adoption, require_manager, require_person

person_router = APIRouter(prefix="/me", tags=["person"], dependencies=[Depends(require_person)])

manager_router = APIRouter(
    prefix="/team", tags=["manager"], dependencies=[Depends(require_manager)]
)

adoption_router = APIRouter(tags=["adoption"], dependencies=[Depends(require_adoption)])
