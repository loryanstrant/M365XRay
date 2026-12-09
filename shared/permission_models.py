"""The permission catalogue table (collector ``reference.permissions``, issue #23).

One row per app role (application permission) or delegated scope of a resource
application such as Microsoft Graph. Public reference data read from the
resource's service principal, not tenant data. Read it through
:mod:`shared.permission_catalogue`, not directly.

The key is (resource application ID, permission type, permission ID): Microsoft
Graph has an ID that is both an app role and a scope, so the ID alone is not unique.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin


class ReferencePermission(ObjectMixin, Base):
    __tablename__ = "reference_permissions"

    # The resource's appId, lower case (Graph is 00000003-0000-0000-c000-000000000000).
    resource_app_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # "Role" (app role, application permission) or "Scope" (oauth2PermissionScope, delegated).
    permission_type: Mapped[str] = mapped_column(Text, primary_key=True)
    permission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    resource_display_name: Mapped[str | None] = mapped_column(Text, index=True)
    # The permission's value, e.g. "User.Read.All" (the name in a token or a grant).
    value: Mapped[str | None] = mapped_column(Text, index=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    # appRole.description, or oauth2PermissionScope.adminConsentDescription.
    description: Mapped[str | None] = mapped_column(Text)
    # Scopes only: the wording a user sees on a consent prompt.
    user_consent_display_name: Mapped[str | None] = mapped_column(Text)
    user_consent_description: Mapped[str | None] = mapped_column(Text)
    # Roles: always true. Scopes: type == "Admin".
    admin_consent_required: Mapped[bool | None] = mapped_column(Boolean)
    is_enabled: Mapped[bool | None] = mapped_column(Boolean)
    # Risk flags worked out from the value (shared.permission_catalogue.risk_flags).
    is_broad_scope: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
