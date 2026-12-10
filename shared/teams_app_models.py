"""The Teams app catalogue, installed apps and resource-specific consent (issue #35).

Collector ``teams.apps_catalogue`` writes:

* :class:`TeamsApp` — one row per app in the tenant's Teams app catalogue
  (``appCatalogs/teamsApps``: the Microsoft Teams store and the organisation's
  own catalogue), keyed on the Teams app ID (not the manifest ID).
  ``azure_ad_app_id`` is the Entra application (client) ID taken from the app
  definition's ``authorization.clientAppId``; it is how a Teams app joins to
  ``applications.app_id`` / ``service_principals.app_id`` and to App 360. The
  join is made when the page is read, so it is never stale.

Collector ``teams.installed_apps`` writes:

* :class:`TeamInstalledApp` — one row per app installed in a team that is worth
  a row: every sideloaded or organisation app, and every app that asks for
  resource-specific consent. Microsoft's store apps with no consent (the ~60
  that every team starts with) are *counted* (``TeamsApp.install_count``) but
  not stored per team: at 100,000 teams that would be six million rows that say
  nothing (``DECISIONS.md``).
* :class:`TeamPermissionGrant` — one row per resource-specific consent grant
  (``teams/{id}/permissionGrants``): which Entra app holds which permission on
  which team.

Team IDs are group object IDs. ``TeamsApp.install_count`` depends on the installs,
is written by ``teams.installed_apps`` and is ``NULL`` until it has run: a
``NULL`` means "not collected", never zero.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin

_TS = DateTime(timezone=True)


class TeamsApp(ObjectMixin, Base):
    """An app in the Teams app catalogue (Graph ``teamsApp`` with its latest definition)."""

    __tablename__ = "teams_apps"
    __object_type__ = "teams_app"
    __tracked_fields__ = ("display_name", "version", "publishing_state")
    __table_args__ = (
        Index("ix_teams_apps_display_name", "display_name"),
        Index("ix_teams_apps_azure_ad_app_id", "azure_ad_app_id"),
        Index("ix_teams_apps_distribution_method", "distribution_method"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The id in the app's manifest. Empty for store apps (their ID is the manifest ID).
    external_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # store | organization (as Graph spells them; sideloaded apps never appear in the catalogue)
    distribution_method: Mapped[str] = mapped_column(Text, default="store", server_default="store")
    version: Mapped[str | None] = mapped_column(Text)
    # published | submitted | rejected
    publishing_state: Mapped[str | None] = mapped_column(Text)
    short_description: Mapped[str | None] = mapped_column(Text)
    last_modified_date_time: Mapped[datetime | None] = mapped_column(_TS)
    definition_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # The Entra application (client) ID, lower case; NULL for apps without one.
    azure_ad_app_id: Mapped[str | None] = mapped_column(Text)
    # [{"name": "ChannelMessage.Read.Group", "type": "application" | "delegated"}]
    requested_rsc: Mapped[list | None] = mapped_column(JsonType)
    requested_rsc_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    requested_rsc_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Written by teams.installed_apps: installations seen (one per team). NULL
    # until it has run.
    install_count: Mapped[int | None] = mapped_column(Integer)
    installs_collected_at: Mapped[datetime | None] = mapped_column(_TS)
    # Written by teams.user_apps (issue #181): how many people have it installed, built-in apps
    # included. NULL until that collector has run.
    user_install_count: Mapped[int | None] = mapped_column(Integer)
    user_installs_collected_at: Mapped[datetime | None] = mapped_column(_TS)


class TeamInstalledApp(ObjectMixin, Base):
    """An app installed in a team (Graph ``teamsAppInstallation``), for the apps worth a row."""

    __tablename__ = "team_installed_apps"
    __object_type__ = None
    __table_args__ = (
        Index("ix_team_installed_apps_app", "teams_app_id"),
        Index("ix_team_installed_apps_azure_ad_app_id", "azure_ad_app_id"),
    )

    team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The installation's own ID (base64 of "<team id>##<app id>").
    installation_id: Mapped[str] = mapped_column(Text, primary_key=True)
    teams_app_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # store | organization | sideloaded
    distribution_method: Mapped[str | None] = mapped_column(Text)
    version: Mapped[str | None] = mapped_column(Text)
    azure_ad_app_id: Mapped[str | None] = mapped_column(Text)
    # What the app asks for, and what was consented at install (names only).
    requested_rsc_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    consented_rsc: Mapped[list | None] = mapped_column(JsonType)


class TeamPermissionGrant(ObjectMixin, Base):
    """A resource-specific consent grant on a team (``teams/{id}/permissionGrants``)."""

    __tablename__ = "team_permission_grants"
    __object_type__ = None
    __table_args__ = (
        Index("ix_team_permission_grants_client_app", "client_app_id"),
        Index("ix_team_permission_grants_team", "team_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    team_id: Mapped[str] = mapped_column(Text)
    # The app that holds the permission: Entra application (client) ID and its service principal.
    client_app_id: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[str | None] = mapped_column(Text)
    # The API that exposes it (Microsoft Graph for every Teams RSC permission today).
    resource_app_id: Mapped[str | None] = mapped_column(Text)
    # Application | Delegated
    permission_type: Mapped[str | None] = mapped_column(Text)
    permission: Mapped[str | None] = mapped_column(Text)
    # The permission can change data in the team (Write, Create, Delete, Send, Manage …).
    is_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
