"""Read-time Teams app classification. Never infer installer, intent or safety."""
from __future__ import annotations

from typing import Literal

from sqlalchemy import case, distinct, func, literal, select, true

from shared.team_models import Team
from shared.teams_app_models import TeamInstalledApp, TeamsApp
from shared.teams_apps import PUBLISHERS

AppScope = Literal["apps", "all", "feature", "likely_default", "other"]

# Public Teams catalogue IDs, NOT Entra client IDs or developer-supplied externalIds.
# https://learn.microsoft.com/microsoftteams/apps-in-teams#core-apps
# Teams public web client, hashed-assets/async-entry-f6e10ed452281dcb.js, module 904235.
CORE_FEATURES = {
    "14d6962d-6eeb-4f48-8890-de55454bb136": "Activity",
    "86fcd49b-61a2-4701-b771-54728cd291fb": "Chat",
    "2a84919f-59d8-4441-a975-2a8c2643b741": "Teams",
    "ef56c0de-36fc-4ef8-b417-3d82ba9d073c": "Calendar",
    "20c3440d-c67e-4420-9f80-0e50c39693df": "Calling",
    "5af6a76b-40fc-4ba1-af29-8f49b08e44fd": "Files",
    "66aeee93-507d-479a-a3ef-8f494af43945": "Assignments",
}

# https://learn.microsoft.com/graph/teams-configuring-builtin-tabs
# A built-in tab alone doesn't imply deployment. Require universal observed
# coverage and avoid drawing conclusions from just a handful of teams.
DEFAULT_CANDIDATES = (
    "com.microsoft.teamspace.tab.web", "com.microsoft.teamspace.tab.files.sharepoint",
    "com.microsoft.teamspace.tab.file.staticviewer.word", "com.microsoft.teamspace.tab.file.staticviewer.excel",
    "com.microsoft.teamspace.tab.file.staticviewer.powerpoint", "com.microsoft.teamspace.tab.file.staticviewer.pdf",
    "com.microsoft.teamspace.tab.wiki", "com.microsoft.teamspace.tab.planner",
    "com.microsoftstream.embed.skypeteamstab", "com.microsoft.teamspace.tab.powerbi",
    "81fef3a6-72aa-4648-a763-de824aeafb7d",  # Forms
    "0d820ecd-def2-4297-adad-78056cde7c78",  # OneNote
    "2a527703-1f6f-4559-a332-d8a7d288cd88",  # SharePoint
)
MIN_TEAMS = 10


def app_kind(app_id, distribution, installs):
    counted = select(func.count(Team.id)).where(
        Team.deleted_at.is_(None), Team.installed_app_count.is_not(None)
    ).correlate(None).scalar_subquery()
    store = distribution == "store"
    return case(
        (store & func.lower(app_id).in_(CORE_FEATURES.keys()), "feature"),
        (store & func.lower(app_id).in_(DEFAULT_CANDIDATES)
         & (installs >= MIN_TEAMS) & (installs == counted), "likely_default"),
        else_="other",
    ).label("kind")


def in_scope(kind, scope: AppScope):
    if scope == "all":
        return true()
    return kind != "feature" if scope == "apps" else kind == scope


def named_installs():
    """Only retained installation rows, not the full team totals."""
    i = TeamInstalledApp
    return select(i, app_kind(i.teams_app_id, i.distribution_method, TeamsApp.install_count)).outerjoin(
        TeamsApp, (TeamsApp.id == i.teams_app_id) & TeamsApp.deleted_at.is_(None)
    ).where(i.deleted_at.is_(None))


def app_inventory():
    """Count each catalogue entry once, supplementing only with uncatalogued installs."""
    a, i = TeamsApp, TeamInstalledApp
    catalogue = select(
        a.id, a.display_name, a.distribution_method.label("publisher"), a.version, a.publishing_state,
        a.azure_ad_app_id, a.requested_rsc_count, a.install_count, literal("catalogue").label("source"),
    ).where(a.deleted_at.is_(None))
    found = select(
        i.teams_app_id, func.max(i.display_name), func.min(i.distribution_method), func.max(i.version),
        literal(None), func.max(i.azure_ad_app_id), func.max(i.requested_rsc_count),
        func.count(distinct(i.team_id)), literal("installed"),
    ).where(
        i.deleted_at.is_(None), i.teams_app_id.is_not(None),
        i.teams_app_id.not_in(select(a.id).where(a.deleted_at.is_(None))),
    ).group_by(i.teams_app_id)
    rows = catalogue.union_all(found).subquery()
    publisher = case((rows.c.publisher.in_(PUBLISHERS), rows.c.publisher), else_="unknown")
    return select(
        rows.c.id, rows.c.display_name, publisher.label("publisher"), rows.c.version, rows.c.publishing_state,
        rows.c.azure_ad_app_id, rows.c.requested_rsc_count, rows.c.install_count, rows.c.source,
        app_kind(rows.c.id, rows.c.publisher, rows.c.install_count),
    ).subquery()
