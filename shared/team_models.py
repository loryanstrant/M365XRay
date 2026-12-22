"""Teams and channels, and shared-channel sharing (issues #33 and #34).

Imported from ``shared.models`` so Alembic and the app see these tables.

* ``teams`` — one row per team-enabled Microsoft 365 group, keyed on the group's
  object ID (a team's ID *is* its group's ID). Settings come from
  ``GET /teams/{id}`` (``teams.teams``); the channel counts are filled in by
  ``teams.channels``. A count of ``NULL`` means "not collected", never zero.
* ``channels`` — every channel a team sees (``allChannels``): its own standard,
  private and shared channels, and *incoming* shared channels hosted by another
  tenant. Key ``(team_id, id)``: an incoming channel appears once per team it is
  shared with. ``files_web_url`` is the channel's ``filesFolder`` (private and
  shared channels own a SharePoint site).
* ``shared_channel_teams`` — the teams a shared channel is shared with
  (``sharedWithTeams``), host team included.
* ``shared_channel_members`` — direct members of the shared channels hosted in
  this tenant, with their home tenant (``is_external``).
* ``external_user_profiles`` — B2B direct connect profile sharing (beta):
  ``inbound`` = people from other tenants who shared their profile with this
  tenant, ``outbound`` = this tenant's people who shared theirs with another.
* ``external_tenants`` — one row per tenant this tenant shares channels or
  profiles with, with the counts the Shared channels page shows.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin

#: ``channels.membership_type`` values. Graph's v1.0 enum is evolvable, so
#: ``shared`` only comes back with ``Prefer: include-unknown-enum-members``.
MEMBERSHIP_TYPES = ("standard", "private", "shared")
MEMBERSHIP_LABELS = {"standard": "Standard", "private": "Private", "shared": "Shared"}
#: ``external_user_profiles.direction``.
DIRECTIONS = ("inbound", "outbound")


class Team(ObjectMixin, Base):
    """A Microsoft Teams team (Graph ``team``), keyed on its group's ID."""

    __tablename__ = "teams"
    __object_type__ = "team"
    __tracked_fields__ = ("display_name", "is_archived", "visibility", "classification",
                          "allow_private_channels", "guest_settings")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    internal_id: Mapped[str | None] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    specialization: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str | None] = mapped_column(Text)
    classification: Mapped[str | None] = mapped_column(Text)
    is_archived: Mapped[bool | None] = mapped_column(Boolean)
    is_membership_limited_to_owners: Mapped[bool | None] = mapped_column(Boolean)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    member_settings: Mapped[dict | None] = mapped_column(JsonType)
    guest_settings: Mapped[dict | None] = mapped_column(JsonType)
    messaging_settings: Mapped[dict | None] = mapped_column(JsonType)
    fun_settings: Mapped[dict | None] = mapped_column(JsonType)
    discovery_settings: Mapped[dict | None] = mapped_column(JsonType)
    #: ``memberSettings.allowCreatePrivateChannels``, lifted out for filtering.
    allow_private_channels: Mapped[bool | None] = mapped_column(Boolean)
    owners_count: Mapped[int | None] = mapped_column(Integer)
    members_count: Mapped[int | None] = mapped_column(Integer)
    guests_count: Mapped[int | None] = mapped_column(Integer)
    settings_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Filled in by teams.channels.
    channel_count: Mapped[int | None] = mapped_column(Integer)
    private_channel_count: Mapped[int | None] = mapped_column(Integer)
    shared_channel_count: Mapped[int | None] = mapped_column(Integer)
    incoming_channel_count: Mapped[int | None] = mapped_column(Integer)
    channels_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # All installed apps of the team, from teams.installed_apps (#141).
    installed_app_count: Mapped[int | None] = mapped_column(Integer)


class Channel(ObjectMixin, Base):
    """A channel as one team sees it (``allChannels``)."""

    __tablename__ = "channels"
    __object_type__ = "channel"
    __tracked_fields__ = ("display_name", "membership_type", "is_archived")
    __table_args__ = (Index("ix_channels_membership_type", "membership_type"),
                      Index("ix_channels_tenant_id", "tenant_id"))

    team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    # standard | private | shared | unknown
    membership_type: Mapped[str] = mapped_column(Text, default="standard")
    #: The tenant that hosts the channel (``channel.tenantId``).
    tenant_id: Mapped[str | None] = mapped_column(Text)
    #: Hosted by another tenant and shared with this team.
    is_incoming: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_archived: Mapped[bool | None] = mapped_column(Boolean)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    web_url: Mapped[str | None] = mapped_column(Text)
    # filesFolder of a private or shared channel hosted here: its own SharePoint site.
    files_web_url: Mapped[str | None] = mapped_column(Text)
    files_site_url: Mapped[str | None] = mapped_column(Text)
    files_drive_id: Mapped[str | None] = mapped_column(Text)
    files_site_id: Mapped[str | None] = mapped_column(Text)
    # ok | error | not_applicable
    files_status: Mapped[str | None] = mapped_column(Text)
    files_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From teams.channel_messages. Checked with no date means the channel has no messages.
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    messages_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SharedChannelTeam(ObjectMixin, Base):
    """A team a shared channel is shared with (``sharedWithTeams``)."""

    __tablename__ = "shared_channel_teams"
    __object_type__ = "shared_channel_team"
    __tracked_fields__ = ("display_name", "tenant_id")
    __table_args__ = (Index("ix_shared_channel_teams_tenant_id", "tenant_id"),)

    team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    channel_id: Mapped[str] = mapped_column(Text, primary_key=True)
    shared_team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    is_host_team: Mapped[bool | None] = mapped_column(Boolean)
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class SharedChannelMember(ObjectMixin, Base):
    """A member of a shared channel hosted in this tenant: direct, or reaching it via a shared team."""

    __tablename__ = "shared_channel_members"
    __object_type__ = "shared_channel_member"
    __tracked_fields__ = ("roles", "origin")
    __table_args__ = (Index("ix_shared_channel_members_user_id", "user_id"),
                      Index("ix_shared_channel_members_tenant_id", "tenant_id"))

    team_id: Mapped[str] = mapped_column(Text, primary_key=True)
    channel_id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    roles: Mapped[list | None] = mapped_column(JsonType)
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: "direct" (a member of the channel) or "via team" (a member of a team in another
    #: tenant that the channel is shared with: ``allowedMembers``).
    origin: Mapped[str] = mapped_column(Text, default="direct", server_default="direct")
    via_shared_team_id: Mapped[str | None] = mapped_column(Text)


class ExternalUserProfile(ObjectMixin, Base):
    """A B2B direct connect shared user profile (beta ``directory/*SharedUserProfiles``)."""

    __tablename__ = "external_user_profiles"
    __object_type__ = "external_user_profile"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_external_user_profiles_tenant_id", "tenant_id"),)

    direction: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    #: Inbound: the person's home tenant. Outbound: the tenant they shared with.
    tenant_id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)


class ExternalTenant(ObjectMixin, Base):
    """A tenant this tenant shares channels or user profiles with."""

    __tablename__ = "external_tenants"
    __object_type__ = "external_tenant"
    __tracked_fields__ = ("display_name",)

    tenant_id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text, index=True)
    default_domain_name: Mapped[str | None] = mapped_column(Text)
    name_status: Mapped[str | None] = mapped_column(Text)
    name_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: There is a partner configuration for it in cross-tenant access settings.
    is_configured_partner: Mapped[bool | None] = mapped_column(Boolean)
    hosted_channel_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    incoming_channel_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    external_member_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    inbound_profile_count: Mapped[int | None] = mapped_column(Integer)
    outbound_user_count: Mapped[int | None] = mapped_column(Integer)
