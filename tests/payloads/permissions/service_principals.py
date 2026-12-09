"""Synthetic service principal payloads for ``reference.permissions`` (fictional resources)."""
from __future__ import annotations

from shared.permissions import GRAPH_APP_ID

CONTOSO_API = "11111111-aaaa-4aaa-8aaa-000000000001"
EMPTY_API = "11111111-aaaa-4aaa-8aaa-000000000002"
SHARED_ID = "22222222-0000-4000-8000-000000000001"


def graph_sp() -> dict:
    """A small Graph-shaped service principal, including an ID shared by a role and a scope."""
    return {
        "id": "99999999-0000-4000-8000-000000000001",
        "appId": GRAPH_APP_ID,
        "displayName": "Microsoft Graph",
        "appRoles": [
            {"id": "df021288-bdef-4463-88db-98f22de89214", "value": "User.Read.All",
             "displayName": "Read all users' full profiles", "description": "Read users.",
             "isEnabled": True, "origin": "Application", "allowedMemberTypes": ["Application"]},
            {"id": "741f803b-c850-494e-b5df-cde7c675a1ca", "value": "User.ReadWrite.All",
             "displayName": "Read and write all users", "description": "Write users.",
             "isEnabled": True, "origin": "Application", "allowedMemberTypes": ["Application"]},
            {"id": SHARED_ID, "value": "Thing.Manage", "displayName": "Manage things",
             "description": "Manage.", "isEnabled": False, "origin": "Application",
             "allowedMemberTypes": ["Application"]},
            {"id": "33333333-0000-4000-8000-000000000001", "value": "Assignable.User",
             "displayName": "User role", "description": "Not an API permission.",
             "isEnabled": True, "allowedMemberTypes": ["User"]},
            {"value": "NoId.Read.All", "displayName": "broken"},
        ],
        "oauth2PermissionScopes": [
            {"id": "e1fe6dd8-ba31-4d61-89e7-88639da4683d", "value": "User.Read", "type": "User",
             "adminConsentDisplayName": "Sign in and read profile",
             "adminConsentDescription": "Sign in.", "userConsentDisplayName": "Sign you in",
             "userConsentDescription": "Lets the app sign you in.", "isEnabled": True},
            {"id": "a154be20-db9c-4678-8ab7-66f6cc099a59", "value": "User.Read.All", "type": "Admin",
             "adminConsentDisplayName": "Read all users", "adminConsentDescription": "Read.",
             "userConsentDisplayName": "", "userConsentDescription": "", "isEnabled": True},
            {"id": SHARED_ID, "value": "Thing.Manage", "type": "Admin",
             "adminConsentDisplayName": "Manage things", "adminConsentDescription": "Manage.",
             "isEnabled": True},
        ],
    }


def contoso_sp() -> dict:
    return {
        "id": "99999999-0000-4000-8000-000000000002",
        "appId": CONTOSO_API,
        "displayName": "Contoso Orders API",
        "appRoles": [
            {"id": "44444444-0000-4000-8000-000000000001", "value": "Orders.FullControl.All",
             "displayName": "Full control of orders", "description": "Everything.",
             "isEnabled": True, "allowedMemberTypes": ["Application"]},
        ],
        "oauth2PermissionScopes": [],
    }


def empty_sp() -> dict:
    return {"id": "99999999-0000-4000-8000-000000000003", "appId": EMPTY_API,
            "displayName": "Empty API", "appRoles": [], "oauth2PermissionScopes": []}
