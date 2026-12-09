"""App registrations, service principals and what they hold (issues #25, #26).

Collector ``entra.applications`` writes:

* :class:`Application` — one row per app registration (Graph ``application``),
  keyed on the registration's object ID. ``app_id`` is the client ID that
  service principals, sign-in reports and tokens refer to.
* :class:`ApplicationCredential` — its client secrets and certificates, with
  start and end dates. **Never the secret or key material**: Graph returns
  ``secretText`` and ``key`` as null on a read, and the transform drops them
  regardless.
* :class:`ApplicationOwner` — its owners (users or service principals).
* :class:`ApplicationPermission` — what it *asks for* (``requiredResourceAccess``),
  one row per permission, named where the resource's definitions could be read.

Collector ``entra.service_principals`` writes:

* :class:`ServicePrincipal` — one row per service principal (enterprise app,
  managed identity …) with its publisher kind (Microsoft first party or not).
* :class:`ServicePrincipalOwner`, :class:`ServicePrincipalAppRole` (application
  permissions *granted* to it, from ``appRoleAssignments``) and
  :class:`DelegatedGrant` (tenant-wide ``oauth2PermissionGrants``).
* :class:`AppSignInActivity` (one row per app: last sign-in of each kind) and
  :class:`AppCredentialSignIn` (last use of each credential), both from the
  beta reports.

Risk flags (``is_all``, ``is_write``) are per permission and come from
``shared.app_risk``; the counts and rolled-up flags on the parent rows are
rebuilt wholesale by the ``apps.risk`` derive step.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin

_TS = DateTime(timezone=True)


class Application(ObjectMixin, Base):
    """An app registration. ``id`` is the directory object ID (not the client ID)."""

    __tablename__ = "applications"
    __object_type__ = "application"
    __tracked_fields__ = ("display_name", "sign_in_audience", "publisher_domain")
    __table_args__ = (Index("ix_applications_app_id", "app_id"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(_TS)
    # AzureADMyOrg | AzureADMultipleOrgs | AzureADandPersonalMicrosoftAccount | PersonalMicrosoftAccount
    sign_in_audience: Mapped[str | None] = mapped_column(Text)
    publisher_domain: Mapped[str | None] = mapped_column(Text)
    verified_publisher_name: Mapped[str | None] = mapped_column(Text)
    disabled_by_microsoft: Mapped[str | None] = mapped_column(Text)
    password_credential_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    key_credential_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The newest credential end date (drives Expired / Expiring) and the soonest
    # end date still ahead of the collection.
    credentials_latest_expiry: Mapped[datetime | None] = mapped_column(_TS)
    credentials_next_expiry: Mapped[datetime | None] = mapped_column(_TS)
    # NULL until owners have been read.
    owner_count: Mapped[int | None] = mapped_column(Integer)
    owners_collected_at: Mapped[datetime | None] = mapped_column(_TS)
    # Derived (``apps.risk``): what the registration asks for.
    required_permission_count: Mapped[int | None] = mapped_column(Integer)
    required_has_all: Mapped[bool | None] = mapped_column(Boolean)
    required_has_write: Mapped[bool | None] = mapped_column(Boolean)


class ApplicationCredential(ObjectMixin, Base):
    """A client secret (``secret``) or certificate (``certificate``) of an app registration."""

    __tablename__ = "application_credentials"
    __object_type__ = "application_credential"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_application_credentials_end", "end_date_time"),)

    application_id: Mapped[str] = mapped_column(Text, primary_key=True)
    key_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # secret | certificate
    kind: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    start_date_time: Mapped[datetime | None] = mapped_column(_TS)
    end_date_time: Mapped[datetime | None] = mapped_column(_TS)
    # certificates: AsymmetricX509Cert | X509CertAndPassword; usage: Verify | Sign
    key_type: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[str | None] = mapped_column(Text)


class ApplicationOwner(ObjectMixin, Base):
    """An owner of an app registration (a user, or a service principal)."""

    __tablename__ = "application_owners"
    __object_type__ = "application_owner"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_application_owners_owner", "owner_id"),)

    application_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # user | service_principal | other
    owner_type: Mapped[str] = mapped_column(Text, default="user", server_default="user")
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)


class ApplicationPermission(ObjectMixin, Base):
    """One permission an app registration asks for (``requiredResourceAccess``)."""

    __tablename__ = "application_permissions"
    __object_type__ = None
    __table_args__ = (Index("ix_application_permissions_resource", "resource_app_id"),)

    application_id: Mapped[str] = mapped_column(Text, primary_key=True)
    resource_app_id: Mapped[str] = mapped_column(Text, primary_key=True)
    permission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Role (application permission) | Scope (delegated permission)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    # NULL when no definition could be found: show the ID.
    permission_name: Mapped[str | None] = mapped_column(Text)
    is_all: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ServicePrincipal(ObjectMixin, Base):
    """A service principal. ``id`` is its object ID; ``app_id`` its client ID."""

    __tablename__ = "service_principals"
    __object_type__ = "service_principal"
    __tracked_fields__ = ("display_name", "account_enabled", "app_role_assignment_required")
    __table_args__ = (
        Index("ix_service_principals_app_id", "app_id"),
        Index("ix_service_principals_publisher_kind", "publisher_kind"),
        Index("ix_service_principals_type", "service_principal_type"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    app_display_name: Mapped[str | None] = mapped_column(Text)
    # Application | ManagedIdentity | Legacy | SocialIdp | ServiceIdentity
    service_principal_type: Mapped[str | None] = mapped_column(Text)
    account_enabled: Mapped[bool | None] = mapped_column(Boolean)
    app_owner_organization_id: Mapped[str | None] = mapped_column(Text)
    # microsoft | this_tenant | other_tenant | unknown
    publisher_kind: Mapped[str] = mapped_column(Text, default="unknown", server_default="unknown")
    publisher_name: Mapped[str | None] = mapped_column(Text)
    verified_publisher_name: Mapped[str | None] = mapped_column(Text)
    sign_in_audience: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(_TS)
    app_role_assignment_required: Mapped[bool | None] = mapped_column(Boolean)
    tags: Mapped[list | None] = mapped_column(JsonType)
    homepage: Mapped[str | None] = mapped_column(Text)
    preferred_sso_mode: Mapped[str | None] = mapped_column(Text)
    disabled_by_microsoft: Mapped[str | None] = mapped_column(Text)
    credential_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    credentials_latest_expiry: Mapped[datetime | None] = mapped_column(_TS)
    # NULL until owners have been read (Microsoft first-party apps are skipped).
    owner_count: Mapped[int | None] = mapped_column(Integer)
    owners_collected_at: Mapped[datetime | None] = mapped_column(_TS)
    # Derived (``apps.risk``).
    app_role_count: Mapped[int | None] = mapped_column(Integer)
    delegated_grant_count: Mapped[int | None] = mapped_column(Integer)
    has_all_scope: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    has_write_scope: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ServicePrincipalOwner(ObjectMixin, Base):
    __tablename__ = "service_principal_owners"
    __object_type__ = "service_principal_owner"
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_service_principal_owners_owner", "owner_id"),)

    service_principal_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_type: Mapped[str] = mapped_column(Text, default="user", server_default="user")
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)


class ServicePrincipalAppRole(ObjectMixin, Base):
    """An application permission granted to a service principal (an ``appRoleAssignment``)."""

    __tablename__ = "service_principal_app_roles"
    __object_type__ = "service_principal_app_role"
    __tracked_fields__ = ()
    __table_args__ = (
        Index("ix_service_principal_app_roles_principal", "principal_id"),
        Index("ix_service_principal_app_roles_resource", "resource_id"),
    )

    # The assignment's own ID.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The service principal holding the permission (the client).
    principal_id: Mapped[str] = mapped_column(Text)
    # The service principal that exposes it (Microsoft Graph, SharePoint …).
    resource_id: Mapped[str] = mapped_column(Text)
    resource_display_name: Mapped[str | None] = mapped_column(Text)
    app_role_id: Mapped[str | None] = mapped_column(Text)
    permission_name: Mapped[str | None] = mapped_column(Text)
    is_all: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_date_time: Mapped[datetime | None] = mapped_column(_TS)


class DelegatedGrant(ObjectMixin, Base):
    """A delegated permission grant (``oauth2PermissionGrant``): one client, one resource."""

    __tablename__ = "delegated_grants"
    __object_type__ = "delegated_grant"
    __tracked_fields__ = ("scope",)
    __table_args__ = (
        Index("ix_delegated_grants_client", "client_id"),
        Index("ix_delegated_grants_resource", "resource_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Service principal object IDs of the client and the resource API.
    client_id: Mapped[str] = mapped_column(Text)
    resource_id: Mapped[str | None] = mapped_column(Text)
    # AllPrincipals (admin consent for everyone) | Principal (one user)
    consent_type: Mapped[str | None] = mapped_column(Text)
    principal_id: Mapped[str | None] = mapped_column(Text)
    # Space-separated permission names, as Graph returns them.
    scope: Mapped[str | None] = mapped_column(Text)
    is_all: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class AppSignInActivity(ObjectMixin, Base):
    """Last sign-in of an app, by kind (beta ``servicePrincipalSignInActivities``), keyed on ``appId``."""

    __tablename__ = "app_sign_in_activity"
    __object_type__ = None

    app_id: Mapped[str] = mapped_column(Text, primary_key=True)
    last_sign_in_date_time: Mapped[datetime | None] = mapped_column(_TS)
    delegated_client_last_sign_in: Mapped[datetime | None] = mapped_column(_TS)
    delegated_resource_last_sign_in: Mapped[datetime | None] = mapped_column(_TS)
    app_client_last_sign_in: Mapped[datetime | None] = mapped_column(_TS)
    app_resource_last_sign_in: Mapped[datetime | None] = mapped_column(_TS)


class AppCredentialSignIn(ObjectMixin, Base):
    """Last use of one credential (beta ``appCredentialSignInActivities``)."""

    __tablename__ = "app_credential_sign_ins"
    __object_type__ = None
    __table_args__ = (
        Index("ix_app_credential_sign_ins_app", "app_id"),
        Index("ix_app_credential_sign_ins_key", "key_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    key_id: Mapped[str | None] = mapped_column(Text)
    app_id: Mapped[str | None] = mapped_column(Text)
    app_object_id: Mapped[str | None] = mapped_column(Text)
    service_principal_object_id: Mapped[str | None] = mapped_column(Text)
    resource_id: Mapped[str | None] = mapped_column(Text)
    # application | servicePrincipal
    credential_origin: Mapped[str | None] = mapped_column(Text)
    key_type: Mapped[str | None] = mapped_column(Text)
    key_usage: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(_TS)
    expiration_date_time: Mapped[datetime | None] = mapped_column(_TS)
    last_sign_in_date_time: Mapped[datetime | None] = mapped_column(_TS)
