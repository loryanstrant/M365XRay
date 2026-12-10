"""The "licensed, enabled members" population (issues #144, #166, #56).

Many administrators track "enabled members with at least one licence" as their
headcount. This is the one definition of it, so the Users KPI, the Overview, the
footprint figures, the Activity page and the adoption-gap cards all agree:

    a current (not deleted) user, whose user type is Member (a missing type counts as
    a member), whose account is enabled (``account_enabled`` is true; unknown is not
    enabled), and who holds at least one current licence assignment.

``population_conditions`` returns SQLAlchemy conditions on :class:`User`, so a
caller adds its own filters and joins. ``"members"`` (all current members) and
``"all"`` (every current user, guests too) are the wider populations behind the
"show all users" switch.
"""
from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.user_models import User, UserLicence

Population = Literal["licensed_enabled", "members", "all"]
POPULATIONS: tuple[str, ...] = ("licensed_enabled", "members", "all")
DEFAULT_POPULATION: Population = "licensed_enabled"

POPULATION_LABELS: dict[str, str] = {
    "licensed_enabled": "Licensed, enabled members",
    "members": "All members",
    "all": "All users",
}


def population_conditions(
    population: str = DEFAULT_POPULATION,
    *,
    department: str | None = None,
    company: str | None = None,
    country: str | None = None,
    office: str | None = None,
    sku_id: str | None = None,
) -> list[Any]:
    """Conditions on ``User`` for a population, narrowed by optional exact-match filters."""
    if population not in POPULATIONS:
        raise ValueError(f"Unknown population: {population}.")
    conds: list[Any] = [User.deleted_at.is_(None)]
    if population in ("licensed_enabled", "members"):
        conds.append(func.lower(func.coalesce(User.user_type, "member")) == "member")
    if population == "licensed_enabled":
        conds.append(User.account_enabled.is_(True))
        conds.append(User.id.in_(
            select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None))))
    if department is not None:
        conds.append(User.department == department)
    if company is not None:
        conds.append(User.company_name == company)
    if country is not None:
        conds.append(User.country == country)
    if office is not None:
        conds.append(User.office_location == office)
    if sku_id:
        conds.append(User.id.in_(
            select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None),
                                              UserLicence.sku_id == sku_id.lower())))
    return conds


async def count_population(session: AsyncSession, population: str = DEFAULT_POPULATION,
                           **filters: str | None) -> int:
    """How many people are in a population (with optional filters)."""
    return int(await session.scalar(
        select(func.count()).select_from(User).where(*population_conditions(population, **filters))) or 0)


async def population_ids(session: AsyncSession, conds: list[Any]) -> list[str]:
    """The user IDs matching ``conds`` (see :func:`population_conditions`), in ID order."""
    return list((await session.scalars(select(User.id).where(*conds).order_by(User.id))).all())
