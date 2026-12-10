"""Pydantic request/response schemas for the API."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# --- auth ---------------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str


class UserOut(BaseModel):
    username: str
    role: str
    # Entra's display name. None for the password admin and for tokens issued
    # before display names were carried, so the UI falls back to the username.
    display_name: str | None = None
    # The signed-in person's UPN. Reported separately from ``username`` because
    # a demo-bound local admin has a directory identity that is not its account
    # name — showing the account name under the display name says nothing about
    # who is on screen.
    upn: str | None = None
    # The four roles (docs/plan/access-model.md), evaluated on this request.
    # Admin sees everything, so it implies adoption.
    is_admin: bool = False
    # Organisation-wide adoption and inventory views.
    is_adoption: bool = False
    # Has at least one direct report in the collected manager chain.
    is_manager: bool = False
    # Has an Entra identity to scope "my footprint" to. Never true for a local
    # password account.
    has_person_view: bool = False


class AuthConfigOut(BaseModel):
    entra_enabled: bool
    redirect_uri: str
    # Build stamp, repeated here because this endpoint is reachable before
    # sign-in. Knowing which build is live is most useful exactly when you
    # cannot get in to look at the About page.
    build_date: str | None = None
    build_time: str | None = None


# --- admin config -------------------------------------------------------
class AppConfigIn(BaseModel):
    tenant_id: str | None = None
    client_id: str | None = None
    # Write-only: only applied when a non-empty value is supplied.
    client_secret: str | None = None
    report_access_group_id: str | None = None
    adoption_group_id: str | None = None
    admin_group_id: str | None = None
    time_zone: str | None = None
    # Validated against shared.permissions.SEARCH_REGIONS; blank clears it.
    search_region: str | None = None
    # Weeks of run metrics and change log to keep (issue #7). Bounds match
    # shared.history.MIN_RETENTION_WEEKS / MAX_RETENTION_WEEKS.
    retention_weeks: int | None = Field(default=None, ge=4, le=260)
    # Optional Power Platform source on/off (issue #50).
    powerplatform_enabled: bool | None = None
    # SharePoint admin-list source on/off (issues #133, #180); on by default.
    sharepoint_admin_list_enabled: bool | None = None
    # Optional beta Forms usage report on/off (issue #142); off by default.
    forms_usage_enabled: bool | None = None


class AppConfigOut(BaseModel):
    tenant_id: str | None = None
    client_id: str | None = None
    has_client_secret: bool = False
    report_access_group_id: str | None = None
    adoption_group_id: str | None = None
    admin_group_id: str | None = None
    time_zone: str = "UTC"
    search_region: str | None = None
    retention_weeks: int = 104
    powerplatform_enabled: bool = False
    sharepoint_admin_list_enabled: bool = True
    forms_usage_enabled: bool = False
    configured: bool = False
    updated_at: datetime | None = None
    updated_by: str | None = None


class PermissionPresenceOut(BaseModel):
    name: str
    present: bool


class CollectorReadinessOut(BaseModel):
    """One collector's Graph permissions, checked against the token's roles."""

    collector_id: str
    title: str
    phase: int
    permissions: list[PermissionPresenceOut] = []
    ready: bool


class TestConnectionOut(BaseModel):
    ok: bool
    token_acquired: bool = False
    # Application permissions the token actually carries, sorted.
    roles: list[str] = []
    detail: str | None = None
    # Per collector, from shared.permissions. Empty when no token was acquired.
    collectors: list[CollectorReadinessOut] = []


# --- status -------------------------------------------------------------
class CollectionRunOut(BaseModel):
    id: int
    job_name: str
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    stats: dict[str, Any] | None = None


class StatusOut(BaseModel):
    configured: bool
    last_run: CollectionRunOut | None = None


# --- customer branding ---------------------------------------------------
class BrandingOut(BaseModel):
    """Public branding payload.

    Reachable before sign-in, like /auth/config, so the sign-in screen can
    brand itself. Carries no uploaded bytes: the logo is fetched from its own
    URL, which keeps this payload small and lets the image be cached and
    revalidated on its own terms.
    """

    org_display_name: str | None = None
    brand_primary_hex: str | None = None
    # Eleven "#rrggbb" stops each, keyed by stop number AS A STRING. JSON
    # object keys are strings, and the TypeScript side indexes them as strings;
    # a numeric key type-checks there and then misses at runtime. Empty when no
    # colour is set, which is the signal to leave the CSS defaults alone.
    ramp_light: dict[str, str] = {}
    ramp_dark: dict[str, str] = {}
    # True when the dark accent was brightened to reach WCAG AA. Surfaced so
    # the admin is told we changed their colour rather than discovering it.
    dark_accent_lifted: bool = False
    dark_accent_contrast: float | None = None
    # White heading text sits on the sign-in gradient. When its lightest stop
    # would fail AA the panel renders one stop deeper instead.
    gradient_needs_deepening: bool = False
    # Write-only-asset idiom, mirroring has_client_secret above: the bytes
    # never come back in JSON, only whether a logo is there and where it is.
    has_logo_light: bool = False
    has_logo_dark: bool = False
    logo_light_url: str | None = None
    logo_dark_url: str | None = None
    logo_light_needs_plate: bool = False


class BrandingIn(BaseModel):
    org_display_name: str | None = Field(default=None, max_length=80)
    brand_primary_hex: str | None = None


class BrandingAdminOut(BrandingOut):
    """Adds what only an admin needs to see."""

    logo_light_bytes: int | None = None
    logo_dark_bytes: int | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None


class RampPreviewIn(BaseModel):
    brand_primary_hex: str


class RampPreviewOut(BaseModel):
    """A derivation with nothing written — powers the live Settings preview."""

    ramp_light: dict[str, str]
    ramp_dark: dict[str, str]
    light_accent_contrast: float
    dark_accent_contrast: float
    dark_accent_lifted: bool
    gradient_needs_deepening: bool
