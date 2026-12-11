"""SQLAlchemy 2.0 ORM models — platform tables.

Phase 0 carries only what the scaffold itself needs: settings, local accounts,
collection runs and the customer branding assets. Collector tables arrive with
their collectors, each in its own Alembic migration (``docs/plan/data-model.md``).
Postgres-specific column types (JSONB, ARRAY) fall back to portable JSON
variants under SQLite so the test-suite can run without a Postgres instance.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    false,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base

# Portable column type: JSONB on Postgres, plain JSON on SQLite (tests).
JsonType = JSONB().with_variant(JSON(), "sqlite")


class AppConfig(Base):
    """Single-row admin settings. Client secret stored Fernet-encrypted."""

    __tablename__ = "app_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    tenant_id: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[str | None] = mapped_column(Text)
    client_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    # Optional front door: when set, only its members may sign in with Entra.
    # Blank lets any signed-in user in the tenant in (as a person).
    report_access_group_id: Mapped[str | None] = mapped_column(Text)
    # Members get the organisation-wide adoption and inventory views. Blank
    # admits nobody (docs/plan/access-model.md).
    adoption_group_id: Mapped[str | None] = mapped_column(Text)
    # Membership of this group grants administrator rights (everything), so
    # admin does not have to be a shared username and password. Blank grants
    # admin to nobody; the local admin account remains the break-glass path.
    admin_group_id: Mapped[str | None] = mapped_column(Text)
    # IANA zone used to show and schedule local times. One tenant-wide zone.
    time_zone: Mapped[str] = mapped_column(Text, default="UTC", server_default="UTC")
    # Microsoft Search geography code (shared.permissions.SEARCH_REGIONS), e.g.
    # "AUS". The Search API requires one when called with application
    # permissions; only the phase 4 search collectors use it.
    search_region: Mapped[str | None] = mapped_column(Text)
    # Comma-separated acronyms for the Bookings naming check (issue #20): a
    # calendar whose name contains one of them, or the organisation name, is
    # flagged as named after the organisation.
    bookings_name_acronyms: Mapped[str | None] = mapped_column(Text)
    # Weeks of run metrics and change log to keep (issue #7, worker.retention).
    retention_weeks: Mapped[int] = mapped_column(Integer, default=104, server_default="104")
    # Editable thresholds that differ from the defaults (issue #29):
    # {key: int}, keys from shared.thresholds.EDITABLE. NULL = all defaults.
    thresholds: Mapped[dict | None] = mapped_column(JsonType)
    # --- customer branding ---
    # Shown beside the product's own marks, never instead of them.
    org_display_name: Mapped[str | None] = mapped_column(Text)
    # One seed colour, normalised "#rrggbb". The eleven-stop light and dark
    # ramps are derived from it on read (shared.branding) and never stored, so
    # there is one place a colour decision lives.
    brand_primary_hex: Mapped[str | None] = mapped_column(Text)
    # Optional source (issue #50): Power Platform inventory. Off until the
    # maintainer has given the app its Power Platform access (Setup guide).
    powerplatform_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # On by default (issues #133, #180): the SharePoint admin site's hidden aggregated
    # site-collection list (an undocumented Microsoft list), for per-site sharing, hub, guest
    # sign-in, lock and archive state. Fails soft; a Settings switch turns it off.
    sharepoint_admin_list_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    # Off by default (issue #142): the Forms user activity report exists only on the beta
    # Graph endpoint, so usage.forms asks for it only when an administrator turns this on.
    forms_usage_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # --- Ask (issue #67, shared.ask_config): an optional language model. Off until an
    # admin configures it and records consent. The API key is Fernet-encrypted, write-only.
    ask_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ask_base_url: Mapped[str | None] = mapped_column(Text)
    ask_model: Mapped[str | None] = mapped_column(Text)
    ask_reasoning_effort: Mapped[str | None] = mapped_column(Text)
    ask_api_key_encrypted: Mapped[str | None] = mapped_column(Text)
    ask_consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ask_consented_by: Mapped[str | None] = mapped_column(Text)
    ask_retention_days: Mapped[int] = mapped_column(Integer, default=90, server_default="90")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(Text)


class CollectionRun(Base):
    """One record per collection run, for Run history.

    The collector framework (issue #5, ``worker.collectors.runner``) writes one
    row per run with its ``trigger`` and, for a one-collector run, the
    ``collector_id``; each collector's own outcome is a ``collector_runs`` row.
    ``job_name`` is the scaffold's run-kind column, kept for Run history.
    """

    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(Text, index=True)
    # schedule | manual | single
    trigger: Mapped[str] = mapped_column(Text, default="manual", server_default="manual")
    # Set for a one-collector run (trigger "single"); NULL for a full run.
    collector_id: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, default="running")
    stats: Mapped[dict | None] = mapped_column(JsonType)


class CollectorRun(Base):
    """One row per collector per collection run: outcome and telemetry."""

    __tablename__ = "collector_runs"
    __table_args__ = (
        Index("ix_collector_runs_collector_started", "collector_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_run_id: Mapped[int] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="CASCADE"), index=True
    )
    collector_id: Mapped[str] = mapped_column(Text)
    # running | succeeded | partial | failed | skipped
    status: Mapped[str] = mapped_column(Text, default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_read: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_inserted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows_deleted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    api_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    throttle_waits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    throttle_seconds: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    # Free-form extras: setup-guide anchor, batch items, retries, full/incremental …
    detail: Mapped[dict | None] = mapped_column(JsonType)


class CollectorState(Base):
    """Per-collector settings and resumable state."""

    __tablename__ = "collector_state"

    collector_id: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # e.g. "daily", "weekly", "off" — read by the scheduler (issue #6).
    schedule_override: Mapped[str | None] = mapped_column(Text)
    # Position of a long fan-out, so a restarted worker resumes rather than restarts.
    checkpoint: Mapped[dict | None] = mapped_column(JsonType)
    # Graph @odata.deltaLink for the next incremental round.
    delta_link: Mapped[str | None] = mapped_column(Text)
    last_success_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="SET NULL")
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AppUser(Base):
    """Local login account for the password gate."""

    __tablename__ = "app_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(Text, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, default="viewer")  # admin | viewer
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BrandingAsset(Base):
    """An uploaded customer logo.

    Deliberately NOT columns on ``app_config``. That row is read via
    ``session.get(AppConfig, 1)`` on nearly every request — including the
    public, pre-sign-in ``GET /auth/config`` — and ``session.get()`` loads every
    column, so two 1 MB images there would turn the hottest read in the app into
    a 2 MB one. A separate table also makes "remove the dark logo" a single
    DELETE instead of three column-nullings that have to stay consistent.
    """

    __tablename__ = "branding_asset"

    # "light" | "dark" — the background the logo is meant to sit on.
    variant: Mapped[str] = mapped_column(Text, primary_key=True)
    mime: Mapped[str] = mapped_column(Text)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    # First 16 hex chars of sha256(sanitised bytes). Serves as the ETag and as
    # the ?v= cache-buster, so replacing a logo changes its URL and the browser
    # fetches the new one instead of showing the old one indefinitely.
    etag: Mapped[str] = mapped_column(Text)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    # Admin preference, pre-ticked when the browser measures the logo as dark:
    # render it on a soft white plate when it sits on a dark background.
    needs_light_plate: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Tenant (collector ``tenant.organisation``, issue #10)
# ---------------------------------------------------------------------------
class Organisation(Base):
    """The Microsoft Entra tenant (Graph ``organization``): one row per tenant.

    Normally exactly one current row. If the connection in Settings is pointed
    at another tenant, the old row is soft-deleted by the next complete run.
    ``id`` is the tenant ID, kept as text so the demo marker (a ``LIKE`` on the
    demo GUID prefix) works on both Postgres and SQLite.
    """

    __tablename__ = "organisation"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    # AAD | AAD B2C | CIAM
    tenant_type: Mapped[str | None] = mapped_column(Text)
    # ISO 3166 alpha-2, e.g. "AU"
    country_letter_code: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(Text)
    preferred_language: Mapped[str | None] = mapped_column(Text)
    default_usage_location: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    on_premises_sync_enabled: Mapped[bool | None] = mapped_column(Boolean)
    on_premises_last_sync_date_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # isMultipleDataLocationsForServicesEnabled (Multi-Geo)
    multi_geo_enabled: Mapped[bool | None] = mapped_column(Boolean)
    partner_tenant_type: Mapped[str | None] = mapped_column(Text)
    # Denormalised from verified_domains for cheap reads (the SharePoint
    # collectors ask sites/root for their host and use this only as a fallback).
    default_domain: Mapped[str | None] = mapped_column(Text)
    initial_domain: Mapped[str | None] = mapped_column(Text)
    verified_domain_count: Mapped[int | None] = mapped_column(Integer)
    raw_json: Mapped[dict | None] = mapped_column(JsonType)
    first_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VerifiedDomain(Base):
    """A verified domain of the tenant (Graph ``organization.verifiedDomains``).

    Keyed on the lower-cased domain name: a domain can be verified in only one
    tenant at a time.
    """

    __tablename__ = "verified_domains"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(Text, index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_initial: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Managed | Federated
    domain_type: Mapped[str | None] = mapped_column(Text)
    # e.g. ["Email", "OfficeCommunicationsOnline"]
    capabilities: Mapped[list | None] = mapped_column(JsonType)
    raw_json: Mapped[dict | None] = mapped_column(JsonType)
    first_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


from shared.history_models import ObjectChange, ObjectMixin, Principal, RunMetric  # noqa: E402,F401  (issue #7)
from shared.schedule_models import RunRequest, RunSchedule  # noqa: E402,F401  (issue #6)
from shared.licence_models import LicenceSku, LicenceSkuIgnore, ReferenceProduct, ReferenceServicePlan  # noqa: E402,F401  (issues #12, #13)
from shared.device_models import Device, DeviceOwner  # noqa: E402,F401  (issue #19)
from shared.user_models import User, UserLicence  # noqa: E402,F401  (issue #14)
from shared.group_models import Group, GroupOwner  # noqa: E402,F401  (issue #17)
from shared.bookings_models import BookingBusiness, BookingStaffMember  # noqa: E402,F401  (issue #20)
from shared.guest_models import Guest, UserSponsor  # noqa: E402,F401  (issue #16)
from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner  # noqa: E402,F401  (issue #28)
from shared.permission_models import ReferencePermission  # noqa: E402,F401  (issue #23)
from shared.role_models import RoleAssignment, RoleDefinition  # noqa: E402,F401  (issue #24)
from shared.app_models import (  # noqa: E402,F401  (issues #25, #26)
    AppCredentialSignIn, Application, ApplicationCredential, ApplicationOwner, ApplicationPermission,
    AppSignInActivity, DelegatedGrant, ServicePrincipal, ServicePrincipalAppRole, ServicePrincipalOwner,
)
from shared.concern_models import Concern  # noqa: E402,F401  (issue #29)
from shared.group_details_models import GroupDetail  # noqa: E402,F401  (issue #32)
from shared.planner_models import PlannerPlan  # noqa: E402,F401  (issue #36)
from shared.powerplatform_models import (  # noqa: E402,F401  (issue #50)
    PpApp, PpConnection, PpCustomConnector, PpDlpPolicy, PpEnvironment, PpFlow, PpResourceConnector,
)
from shared.profile_extras_models import UserProfileExtras  # noqa: E402,F401  (issue #59)
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount  # noqa: E402,F401  (issue #181)
from shared.secure_score_models import SecureScore, SecureScoreControl  # noqa: E402,F401  (issue #61)
from shared.group_activity_models import GroupReportActivity  # noqa: E402,F401  (issue #38)
from shared.group_activity_state_models import GroupActivity  # noqa: E402,F401  (issue #39)
from shared.usage_models import UsageReportRow, UsageReportTotals  # noqa: E402,F401  (issues #54, #55)
from shared.team_models import (  # noqa: E402,F401  (issues #33, #34)
    Channel, ExternalTenant, ExternalUserProfile, SharedChannelMember, SharedChannelTeam, Team,
)
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp  # noqa: E402,F401  (issue #35)
from shared.site_models import Site, SiteList, SiteSharingActivity, SiteUsage  # noqa: E402,F401  (issues #42, #43, #62)
from shared.files_models import (  # noqa: E402,F401  (issues #44, #45)
    MediaFile, MediaFileSummary, OneDriveAccount, OneDriveFile, OneDriveFileCount,
)
from shared.calendar_models import CalendarPermission, CalendarSharingCheck  # noqa: E402,F401  (issue #46)
from shared.powerbi_models import (  # noqa: E402,F401  (issues #51, #52)
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)
from shared.footprint_models import UserFootprint, UserFootprintColumn  # noqa: E402,F401  (issue #58)
from shared.ask_models import AskMessage, AskSession, AskUsage  # noqa: E402,F401  (issue #67)
