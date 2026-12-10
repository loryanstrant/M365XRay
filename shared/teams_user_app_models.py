"""Teams apps installed by each person (collector ``teams.user_apps``, issue #181).

* :class:`UserTeamsAppCount` -- one row per enabled, licensed member that was read: how many Teams apps
  they have installed, split into Microsoft built-in and other. ``collected_at`` is when it was read.
* :class:`UserTeamsApp` -- one row per person and app, **only for apps that are not built in** (the
  organisation's own apps and sideloaded apps). A person has about 70 installs and nearly all are Microsoft's
  own, so storing every one would be tens of millions of rows that say nothing.

The built-in rule (``shared.teams_apps.is_builtin``): an installed app is built in when the Teams app
catalogue (``teams_apps``, collector ``teams.apps_catalogue``) lists it with distribution method ``store``.
Anything else is "other": ``organization`` when the catalogue lists it as the organisation's own app,
``sideloaded`` when the catalogue does not list it at all (sideloaded apps never appear in the catalogue).
Store apps from other publishers count as built in, because the catalogue has no publisher; their installs are
still counted per app in ``teams_apps.user_install_count``.

Both tables join to ``users.id`` directly (the Entra object ID). A ``NULL`` count means "not collected".
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

_TS = DateTime(timezone=True)


class UserTeamsAppCount(ObjectMixin, Base):
    """How many Teams apps one person has installed."""

    __tablename__ = "user_teams_app_counts"
    __object_type__ = None

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    total_installs: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    builtin_installs: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    other_installs: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    collected_at: Mapped[datetime | None] = mapped_column(_TS)


class UserTeamsApp(ObjectMixin, Base):
    """A Teams app that is not built in, installed by one person."""

    __tablename__ = "user_teams_apps"
    __object_type__ = None
    __table_args__ = (Index("ix_user_teams_apps_teams_app_id", "teams_app_id"),)

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    teams_app_id: Mapped[str] = mapped_column(Text, primary_key=True)
    installation_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # organization | sideloaded
    distribution_method: Mapped[str] = mapped_column(Text, default="sideloaded", server_default="sideloaded")
    version: Mapped[str | None] = mapped_column(Text)
    publishing_state: Mapped[str | None] = mapped_column(Text)
