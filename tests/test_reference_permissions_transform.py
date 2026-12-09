"""Pure transform and lookup API for the permission catalogue (issue #23)."""
from __future__ import annotations

import pytest

from shared.permission_catalogue import (
    PermissionCatalogue,
    admin_consent_required,
    normalise_type,
    resolve,
    risk_flags,
    seed_catalogue,
)
from shared.permissions import GRAPH_APP_ID
from tests.payloads.permissions.service_principals import SHARED_ID, contoso_sp, graph_sp
from worker.collectors.reference_permissions import (
    TransformError,
    resource_app_ids_from_required_access,
    select_resources,
    transform_service_principal,
)


def test_transform_roles_and_scopes():
    rows, skipped = transform_service_principal(graph_sp())
    assert skipped == 1  # the role without an ID
    by = {(r["permission_type"], r["permission_id"]): r for r in rows}
    # The user-only role is not an API permission.
    assert ("Role", "33333333-0000-4000-8000-000000000001") not in by
    role = by[("Role", "df021288-bdef-4463-88db-98f22de89214")]
    assert role["value"] == "User.Read.All"
    assert role["admin_consent_required"] is True
    assert role["is_broad_scope"] and not role["is_write"]
    assert role["resource_app_id"] == GRAPH_APP_ID
    assert role["resource_display_name"] == "Microsoft Graph"
    assert by[("Role", "741f803b-c850-494e-b5df-cde7c675a1ca")]["is_write"] is True
    user_scope = by[("Scope", "e1fe6dd8-ba31-4d61-89e7-88639da4683d")]
    assert user_scope["admin_consent_required"] is False
    assert user_scope["user_consent_description"] == "Lets the app sign you in."
    assert user_scope["description"] == "Sign in."
    admin_scope = by[("Scope", "a154be20-db9c-4678-8ab7-66f6cc099a59")]
    assert admin_scope["admin_consent_required"] is True
    assert admin_scope["user_consent_description"] is None  # blank becomes None


def test_same_id_as_role_and_scope_gives_two_rows():
    rows, _ = transform_service_principal(graph_sp())
    shared = [r for r in rows if r["permission_id"] == SHARED_ID]
    assert sorted(r["permission_type"] for r in shared) == ["Role", "Scope"]
    assert next(r for r in shared if r["permission_type"] == "Role")["is_enabled"] is False


def test_empty_and_malformed():
    rows, skipped = transform_service_principal({"appId": "AAA", "appRoles": None})
    assert rows == [] and skipped == 0
    with pytest.raises(TransformError):
        transform_service_principal({"displayName": "x"})
    with pytest.raises(TransformError):
        transform_service_principal([])  # type: ignore[arg-type]


def test_risk_flags():
    assert risk_flags("Mail.Read").is_broad_scope is False
    f = risk_flags("Files.ReadWrite.All")
    assert f.is_broad_scope and f.is_write
    assert risk_flags("Sites.FullControl.All").is_write
    assert not risk_flags("Sites.Selected").is_write
    assert not risk_flags(None).is_broad_scope


def test_admin_consent_and_types():
    assert admin_consent_required("Role") is True
    assert admin_consent_required("Scope", "User") is False
    assert admin_consent_required("Scope", "Admin") is True
    assert normalise_type("Application") == "Role"
    assert normalise_type("delegated") == "Scope"
    assert normalise_type("nonsense") is None


def test_seed_resolves_graph_permissions_without_a_database():
    info = resolve(GRAPH_APP_ID.upper(), "DF021288-BDEF-4463-88DB-98F22DE89214", "Application")
    assert info.known and info.name == "User.Read.All"
    assert info.admin_consent_required and info.is_broad_scope and not info.is_write
    scope = resolve(GRAPH_APP_ID, "e1fe6dd8-ba31-4d61-89e7-88639da4683d", "Scope")
    assert scope.name == "User.Read" and scope.admin_consent_required is False
    assert len(seed_catalogue()) > 50


def test_unknown_never_raises():
    info = resolve("00000000-0000-0000-0000-000000000000", "abc", "Role")
    assert not info.known and info.name == "abc"
    assert info.admin_consent_required is None and not info.risky
    assert resolve(None, None, None).name == ""


def test_untyped_lookup_tries_role_then_scope_and_value_lookup():
    rows, _ = transform_service_principal(graph_sp())
    cat = PermissionCatalogue.from_rows(rows)
    assert cat.resolve(GRAPH_APP_ID, SHARED_ID).permission_type == "Role"
    assert cat.resolve(GRAPH_APP_ID, SHARED_ID, "Scope").permission_type == "Scope"
    by_value = cat.resolve_value(GRAPH_APP_ID, "user.read.all", "Scope")
    assert by_value.known and by_value.permission_id == "a154be20-db9c-4678-8ab7-66f6cc099a59"
    unknown = cat.resolve_value(GRAPH_APP_ID, "Mail.ReadWrite.All", "Scope")
    assert not unknown.known and unknown.is_write and unknown.is_broad_scope
    assert cat.resource_name(GRAPH_APP_ID) == "Microsoft Graph"


def test_resource_selection():
    required = [{"resourceAppId": contoso_sp()["appId"].upper()}, {"resourceAppId": "bad"}, {}]
    assert resource_app_ids_from_required_access(required) == {contoso_sp()["appId"]}
    got = select_resources(["zzzzzzzz"], [contoso_sp()["appId"], GRAPH_APP_ID, GRAPH_APP_ID.upper()])
    assert got == [GRAPH_APP_ID, contoso_sp()["appId"]]
