"""Measure how well each cross-domain join resolves in a populated database.

Usage (inside the worker container, cwd /app):

    python -m scripts.join_coverage [--json /tmp/join_coverage.json]

Each check counts the rows of a source table (soft-deleted rows ignored) and how
many of them find a partner row through the join key. That tells us which joins
are solid enough to build pages and charts on, and which are not.

Counts only: this script never prints or writes a name, email, UPN, ID or any
other row value. Output is the check name, the area pair, row counts and a
percentage. A join the models have no key for is listed as "no key". A failing
check reports ``error: <type>`` and the rest carry on.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass

from sqlalchemy import text

from shared.db import SessionLocal, engine
from shared.usage_reports import SPECS, TEAM_ID, USER_ID

#: Tables that do not carry ``deleted_at`` (they do not use ``ObjectMixin``).
NO_SOFT_DELETE = frozenset({
    "group_activity",
    "media_creator_totals",
    "media_file_summary",
    "onedrive_file_counts",
    "principals",
    "usage_report_totals",
})


def _live(table: str, alias: str) -> str:
    """Soft-delete predicate for ``table`` (always true when it has no such column)."""
    return "TRUE" if table in NO_SOFT_DELETE else f"{alias}.deleted_at IS NULL"


@dataclass(frozen=True)
class Check:
    name: str
    pair: str
    src: str
    #: SQL expression over alias ``a`` giving the join key (NULL = no key value).
    key: str
    #: A correlated EXISTS body (``SELECT 1 FROM ...``) over ``a``.
    exists: str
    where: str = "TRUE"
    note: str = ""

    def sql(self) -> str:
        return (
            "SELECT count(*) AS total, "
            f"count(*) FILTER (WHERE ({self.key}) IS NOT NULL) AS keyed, "
            f"count(*) FILTER (WHERE EXISTS ({self.exists})) AS resolved "
            f"FROM {self.src} a WHERE {_live(self.src, 'a')} AND ({self.where})"
        )


@dataclass(frozen=True)
class NoKey:
    name: str
    pair: str
    reason: str


def link(
    name: str,
    pair: str,
    src: str,
    key: str,
    tgt: str,
    tkey: str,
    *,
    where: str = "TRUE",
    twhere: str = "TRUE",
    note: str = "",
) -> Check:
    """Source ``key`` equals target ``tkey`` (alias ``t``) in a live target row."""
    exists = (
        f"SELECT 1 FROM {tgt} t WHERE {_live(tgt, 't')} AND ({twhere}) "
        f"AND ({tkey}) = ({key})"
    )
    return Check(name, pair, src, key, exists, where, note)


def has_rows(
    name: str,
    pair: str,
    src: str,
    key: str,
    tgt: str,
    tkey: str,
    *,
    where: str = "TRUE",
    twhere: str = "TRUE",
    note: str = "",
) -> Check:
    """Source row has at least one target row (a one-to-many relationship)."""
    return link(name, pair, src, key, tgt, tkey, where=where, twhere=twhere, note=note)


def _any_principal(key: str) -> str:
    return (
        f"SELECT 1 FROM users t WHERE t.deleted_at IS NULL AND t.id = {key} "
        f"UNION ALL SELECT 1 FROM groups t WHERE t.deleted_at IS NULL AND t.id = {key} "
        f"UNION ALL SELECT 1 FROM service_principals t WHERE t.deleted_at IS NULL AND t.id = {key}"
    )


def _usage_checks() -> list[Check]:
    """One check per usage.* report, derived from the report specs (no hand-kept list)."""
    out: list[Check] = []
    for spec in SPECS:
        rid = spec.report_id
        base = f"report_id = '{rid}'"
        if spec.key_kind == TEAM_ID:
            out.append(link(
                f"usage.{rid} → team", "usage report → team",
                "usage_report_rows", "a.object_id", "teams", "t.id", where=base,
            ))
            out.append(link(
                f"usage.{rid} → group", "usage report → group",
                "usage_report_rows", "a.object_id", "groups", "t.id", where=base,
            ))
        elif spec.key_kind == USER_ID:
            out.append(link(
                f"usage.{rid} → user", "usage report → user",
                "usage_report_rows", "a.object_id", "users", "t.id", where=base,
                note="keyed on the report's own User Id column",
            ))
        elif spec.key_kind == "upn":
            out.append(link(
                f"usage.{rid} → user", "usage report → user",
                "usage_report_rows", "a.object_id", "users", "t.id", where=base,
                note="UPN-keyed: object_id comes from the principals lookup at ingest",
            ))
    return out


def build_checks() -> list[Check | NoKey]:
    c: list[Check | NoKey] = []

    # ---- Users -------------------------------------------------------------
    c.append(link("user → manager", "user → manager", "users", "a.manager_id", "users", "t.id"))
    c.append(link(
        "user → manager (excluding guests)", "user → manager", "users", "a.manager_id", "users",
        "t.id", where="a.user_type IS DISTINCT FROM 'Guest'",
    ))
    c.append(has_rows(
        "user → licence rows", "user → licence", "users", "a.id", "user_licences", "t.user_id",
        note="unlicensed users legitimately have none",
    ))
    c.append(link("licence row → user", "licence → user", "user_licences", "a.user_id", "users", "t.id"))
    c.append(link(
        "licence row → tenant SKU", "licence → SKU", "user_licences", "lower(a.sku_id)",
        "licence_skus", "lower(t.sku_id)",
    ))
    c.append(link(
        "licence row → product catalogue", "licence → product", "user_licences",
        "lower(a.sku_id)", "reference_products", "lower(t.sku_id)",
    ))
    c.append(link(
        "tenant SKU → product catalogue", "SKU → product", "licence_skus", "lower(a.sku_id)",
        "reference_products", "lower(t.sku_id)",
    ))
    c.append(Check(
        "licence row → inheriting group", "licence → group", "user_licences",
        "CASE WHEN jsonb_typeof(a.assigned_by_groups) = 'array' "
        "AND jsonb_array_length(a.assigned_by_groups) > 0 THEN 1 END",
        "SELECT 1 FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.assigned_by_groups) "
        "= 'array' THEN a.assigned_by_groups ELSE '[]'::jsonb END) e "
        "JOIN groups t ON t.id = e.value AND t.deleted_at IS NULL",
        note="only rows that name an inheriting group count as keyed",
    ))
    c.append(link(
        "user profile extras → user", "profile extras → user", "user_profile_extras",
        "a.user_id", "users", "t.id",
    ))
    c.append(link(
        "principal lookup (user) → user", "principals → user", "principals", "a.object_id",
        "users", "t.id", where="a.principal_type IN ('user', 'guest')",
    ))
    c.append(link(
        "principal lookup (group) → group", "principals → group", "principals", "a.object_id",
        "groups", "t.id", where="a.principal_type = 'group'",
    ))
    c.append(link(
        "principal lookup (service principal) → service principal", "principals → SP",
        "principals", "a.object_id", "service_principals", "t.id",
        where="a.principal_type = 'service_principal'",
    ))

    # ---- Groups ------------------------------------------------------------
    c.append(has_rows(
        "group → owners", "group → owners", "groups", "a.id", "group_owners", "t.group_id",
        where="a.owners_supported",
        note="only group types Graph returns owners for",
    ))
    c.append(link(
        "group owner (user) → user", "group owner → user", "group_owners", "a.principal_id",
        "users", "t.id", where="a.principal_type = 'user'",
    ))
    c.append(link(
        "group owner (service principal) → service principal", "group owner → SP",
        "group_owners", "a.principal_id", "service_principals", "t.id",
        where="a.principal_type = 'service_principal'",
    ))
    c.append(link("group owner → group", "group owner → group", "group_owners", "a.group_id", "groups", "t.id"))
    c.append(NoKey(
        "group → members", "group → members",
        "no members table: groups only carry member_count / guest_count / owner_count",
    ))
    c.append(link(
        "group (is_team) → team", "group → team", "groups", "a.id", "teams", "t.id",
        where="a.is_team",
    ))
    c.append(link("team → group", "team → group", "teams", "a.id", "groups", "t.id"))
    c.append(link(
        "group details → group", "group detail → group", "group_details", "a.group_id",
        "groups", "t.id",
    ))
    c.append(has_rows(
        "group (m365) → group details", "group → detail", "groups", "a.id", "group_details",
        "t.group_id", where="a.group_type = 'm365'",
    ))
    c.append(link(
        "group details → SharePoint site", "group → site", "group_details", "a.site_id",
        "sites", "t.id",
        note="null site_id means no site found (see site_status)",
    ))
    c.append(link(
        "site (group-connected) → group", "site → group", "sites", "a.group_id", "groups", "t.id",
        where="a.group_id IS NOT NULL",
    ))
    c.append(link(
        "group activity state → group", "group activity → group", "group_activity",
        "a.group_id", "groups", "t.id",
    ))
    c.append(link(
        "group (m365) → group activity state", "group → activity state", "groups", "a.id",
        "group_activity", "t.group_id", where="a.group_type = 'm365'",
    ))
    c.append(link(
        "group report activity → group", "group report → group", "group_report_activity",
        "a.group_id", "groups", "t.id",
    ))
    c.append(link("planner plan → group", "planner → group", "planner_plans", "a.group_id", "groups", "t.id"))
    c.append(NoKey(
        "group → licence assignment", "group → licence",
        "only reachable from the licence side (user_licences.assigned_by_groups); see that check",
    ))

    # ---- Teams and channels ------------------------------------------------
    c.append(has_rows("team → channels", "team → channels", "teams", "a.id", "channels", "t.team_id"))
    c.append(link("channel → team", "channel → team", "channels", "a.team_id", "teams", "t.id"))
    c.append(link(
        "channel files site → site", "channel → site", "channels", "lower(rtrim(a.files_site_url, '/'))", "sites",
        "lower(t.web_url)", note="joined on the site URL; null where the channel has no files folder of its own (standard channels use the team site)",
    ))
    c.append(link(
        "shared channel team (external) → external tenant", "shared channel → external tenant",
        "shared_channel_teams", "a.tenant_id", "external_tenants", "t.tenant_id",
        where="a.is_external",
    ))
    c.append(link(
        "shared channel member (external) → external tenant", "shared channel → external tenant",
        "shared_channel_members", "a.tenant_id", "external_tenants", "t.tenant_id",
        where="a.is_external",
    ))
    c.append(link(
        "incoming channel → external tenant", "channel → external tenant", "channels",
        "a.tenant_id", "external_tenants", "t.tenant_id", where="a.is_incoming",
    ))
    c.append(link(
        "shared channel member (internal) → user", "shared channel → user",
        "shared_channel_members", "a.user_id", "users", "t.id", where="NOT a.is_external",
    ))
    c.append(link(
        "shared channel → channel", "shared channel → channel", "shared_channel_teams",
        "a.channel_id", "channels", "t.id",
    ))
    c.append(link(
        "external user profile → external tenant", "external profile → external tenant",
        "external_user_profiles", "a.tenant_id", "external_tenants", "t.tenant_id",
    ))
    c.append(link(
        "external tenant → cross-tenant partner policy", "external tenant → partner",
        "external_tenants", "a.tenant_id", "cross_tenant_partners", "t.tenant_id",
        note="tenants without a policy are legitimately unresolved",
    ))
    c.append(link(
        "installed Teams app → team", "installed app → team", "team_installed_apps",
        "a.team_id", "teams", "t.id",
    ))
    c.append(link(
        "installed Teams app → app catalogue", "installed app → app", "team_installed_apps",
        "a.teams_app_id", "teams_apps", "t.id",
    ))
    c.append(link(
        "team permission grant → team", "team grant → team", "team_permission_grants",
        "a.team_id", "teams", "t.id",
    ))
    c.append(link(
        "team permission grant → service principal", "team grant → SP",
        "team_permission_grants", "a.client_id", "service_principals", "t.id",
    ))
    c.append(link(
        "Teams app → app registration", "Teams app → application", "teams_apps",
        "lower(a.azure_ad_app_id)", "applications", "lower(t.app_id)",
        note="most store apps have no registration in this tenant",
    ))
    c.append(link(
        "Teams app → service principal", "Teams app → SP", "teams_apps",
        "lower(a.azure_ad_app_id)", "service_principals", "lower(t.app_id)",
    ))

    # ---- SharePoint and OneDrive --------------------------------------------
    c.append(link("site → hub", "site → hub site", "sites", "a.hub_site_id", "sites", "t.id",
                  where="a.hub_site_id IS NOT NULL"))
    c.append(link("site list → site", "list → site", "site_lists", "a.site_id", "sites", "t.id"))
    c.append(link("site usage → site", "site usage → site", "site_usage", "lower(a.site_id)", "sites", "lower(t.site_collection_id)"))
    c.append(link(
        "site owner UPN → user", "site → owner user", "sites", "lower(a.owner_principal_name)",
        "users", "lower(t.user_principal_name)", where="NOT a.is_personal_site",
        note="joined on UPN: sites carry no owner object ID",
    ))
    c.append(link(
        "OneDrive account → user", "OneDrive → user", "onedrive_accounts", "a.user_id",
        "users", "t.id",
    ))
    c.append(link(
        "OneDrive account → site", "OneDrive → site", "onedrive_accounts", "lower(a.site_id)",
        "sites", "lower(t.site_collection_id)",
    ))
    c.append(link(
        "OneDrive user list → user", "OneDrive list → user", "onedrive_user_lists",
        "a.user_id", "users", "t.id",
    ))
    c.append(link(
        "OneDrive user list → OneDrive account", "OneDrive list → OneDrive",
        "onedrive_user_lists", "lower(a.site_url)", "onedrive_accounts", "lower(t.site_url)",
    ))
    c.append(link(
        "OneDrive file (Loop and other kinds) → owner user", "OneDrive file → user",
        "onedrive_files", "a.owner_user_id", "users", "t.id",
    ))
    c.append(link(
        "OneDrive file → site by URL", "OneDrive file → site", "onedrive_files",
        "lower(a.site_url)", "sites", "lower(t.web_url)",
        note="site_url may be a personal-site root, which sites.web_url holds too",
    ))
    c.append(link(
        "media file → site", "media file → site", "media_files", "lower(a.site_id)", "sites", "lower(t.site_collection_id)",
    ))
    c.append(link(
        "media file → owner user", "media file → user", "media_files", "a.owner_user_id",
        "users", "t.id",
    ))
    c.append(link(
        "media creator total → user", "media creator → user", "media_creator_totals",
        "a.creator_user_id", "users", "t.id",
    ))

    # ---- Calendars ---------------------------------------------------------
    c.append(link(
        "calendar permission → owner user", "calendar → owner user", "calendar_permissions",
        "a.user_id", "users", "t.id",
    ))
    c.append(link(
        "calendar permission → grantee user", "calendar → grantee user", "calendar_permissions",
        "a.shared_with_user_id", "users", "t.id",
        where="NOT a.is_external AND NOT a.is_default_entry",
        note="internal, non-default grantees only",
    ))
    c.append(link(
        "calendar sharing check → user", "calendar check → user", "calendar_sharing_checks",
        "a.user_id", "users", "t.id",
    ))

    # ---- Apps and service principals ---------------------------------------
    c.append(has_rows(
        "app registration → owners", "application → owners", "applications", "a.id",
        "application_owners", "t.application_id",
        note="ownerless apps are a finding, not a join failure",
    ))
    c.append(link(
        "app owner (user) → user", "app owner → user", "application_owners", "a.owner_id",
        "users", "t.id", where="a.owner_type = 'user'",
    ))
    c.append(link(
        "app owner (service principal) → service principal", "app owner → SP",
        "application_owners", "a.owner_id", "service_principals", "t.id",
        where="a.owner_type = 'service_principal'",
    ))
    c.append(link(
        "app owner → app registration", "app owner → application", "application_owners",
        "a.application_id", "applications", "t.id",
    ))
    c.append(link(
        "app registration → service principal", "application → SP", "applications",
        "lower(a.app_id)", "service_principals", "lower(t.app_id)",
    ))
    c.append(link(
        "service principal → app registration", "SP → application", "service_principals",
        "lower(a.app_id)", "applications", "lower(t.app_id)",
        where="a.publisher_kind = 'this_tenant'",
        note="own-tenant publisher only; other publishers have no local registration",
    ))
    c.append(has_rows(
        "service principal → owners", "SP → owners", "service_principals", "a.id",
        "service_principal_owners", "t.service_principal_id",
    ))
    c.append(link(
        "service principal owner (user) → user", "SP owner → user", "service_principal_owners",
        "a.owner_id", "users", "t.id", where="a.owner_type = 'user'",
    ))
    c.append(link(
        "app credential → app registration", "credential → application",
        "application_credentials", "a.application_id", "applications", "t.id",
    ))
    c.append(link(
        "app credential sign-in → app registration", "credential sign-in → application",
        "app_credential_sign_ins", "a.app_object_id", "applications", "t.id",
    ))
    c.append(link(
        "app credential sign-in → service principal", "credential sign-in → SP",
        "app_credential_sign_ins", "a.service_principal_object_id", "service_principals", "t.id",
    ))
    c.append(link(
        "app sign-in activity → service principal", "sign-in activity → SP",
        "app_sign_in_activity", "lower(a.app_id)", "service_principals", "lower(t.app_id)",
    ))
    c.append(Check(
        "requested app permission → permission catalogue", "application → permission catalogue",
        "application_permissions", "a.permission_id",
        "SELECT 1 FROM reference_permissions t WHERE t.deleted_at IS NULL "
        "AND lower(t.resource_app_id) = lower(a.resource_app_id) "
        "AND t.permission_type = a.kind AND lower(t.permission_id) = lower(a.permission_id)",
    ))
    c.append(link(
        "requested app permission → app registration", "app permission → application",
        "application_permissions", "a.application_id", "applications", "t.id",
    ))
    c.append(link(
        "granted app role → client service principal", "granted permission → SP",
        "service_principal_app_roles", "a.principal_id", "service_principals", "t.id",
    ))
    c.append(link(
        "granted app role → resource service principal", "granted permission → resource SP",
        "service_principal_app_roles", "a.resource_id", "service_principals", "t.id",
    ))
    c.append(Check(
        "granted app role → permission catalogue", "granted permission → permission catalogue",
        "service_principal_app_roles", "a.app_role_id",
        "SELECT 1 FROM service_principals r JOIN reference_permissions p "
        "ON p.deleted_at IS NULL AND lower(p.resource_app_id) = lower(r.app_id) "
        "AND p.permission_type = 'Role' AND lower(p.permission_id) = lower(a.app_role_id) "
        "WHERE r.deleted_at IS NULL AND r.id = a.resource_id",
        note="catalogue covers the resources the reference collector reads",
    ))
    c.append(link(
        "delegated grant → client service principal", "delegated grant → SP",
        "delegated_grants", "a.client_id", "service_principals", "t.id",
    ))
    c.append(link(
        "delegated grant → resource service principal", "delegated grant → resource SP",
        "delegated_grants", "a.resource_id", "service_principals", "t.id",
    ))
    c.append(link(
        "delegated grant (per user) → user", "delegated grant → user", "delegated_grants",
        "a.principal_id", "users", "t.id", where="a.consent_type = 'Principal'",
    ))
    c.append(Check(
        "delegated grant → permission catalogue", "delegated grant → permission catalogue",
        "delegated_grants", "NULLIF(btrim(a.scope), '')",
        "SELECT 1 FROM service_principals r JOIN reference_permissions p "
        "ON p.deleted_at IS NULL AND lower(p.resource_app_id) = lower(r.app_id) "
        "AND p.permission_type = 'Scope' "
        "AND p.value = ANY (string_to_array(btrim(a.scope), ' ')) "
        "WHERE r.deleted_at IS NULL AND r.id = a.resource_id",
        note="resolved = at least one scope in the grant is in the catalogue",
    ))

    # ---- Roles ---------------------------------------------------------------
    c.append(link(
        "role assignment → role definition", "role assignment → role", "role_assignments",
        "a.role_definition_id", "role_definitions", "t.id",
    ))
    c.append(link(
        "role assignment (user) → user", "role assignment → user", "role_assignments",
        "a.principal_id", "users", "t.id", where="a.principal_type = 'user'",
    ))
    c.append(link(
        "role assignment (group) → group", "role assignment → group", "role_assignments",
        "a.principal_id", "groups", "t.id", where="a.principal_type = 'group'",
    ))
    c.append(link(
        "role assignment (service principal) → service principal", "role assignment → SP",
        "role_assignments", "a.principal_id", "service_principals", "t.id",
        where="a.principal_type = 'servicePrincipal'",
    ))

    # ---- Devices and guests --------------------------------------------------
    c.append(has_rows(
        "device → registered user or owner", "device → user", "devices", "a.id", "device_owners",
        "t.device_id",
    ))
    c.append(link(
        "device owner (user) → user", "device owner → user", "device_owners", "a.user_id",
        "users", "t.id", where="a.principal_type = 'user'",
    ))
    c.append(link("device owner → device", "device owner → device", "device_owners", "a.device_id", "devices", "t.id"))
    c.append(link("guest → user record", "guest → user", "guests", "a.id", "users", "t.id"))
    c.append(has_rows(
        "guest → sponsor", "guest → sponsor", "guests", "a.id", "user_sponsors", "t.user_id",
        note="guests without a sponsor are a finding, not a join failure",
    ))
    c.append(link(
        "sponsor → sponsor user", "sponsor → user", "user_sponsors", "a.sponsor_id", "users",
        "t.id", where="a.sponsor_type = 'user'",
    ))
    c.append(link("sponsored user → user", "sponsor row → guest user", "user_sponsors", "a.user_id", "users", "t.id"))

    # ---- Power Platform ------------------------------------------------------
    c.append(link("Power Platform app → environment", "app → environment", "pp_apps", "a.environment_id", "pp_environments", "t.id"))
    c.append(link("Power Platform app → maker user", "app → user", "pp_apps", "a.owner_object_id", "users", "t.id"))
    c.append(link("Power Platform flow → environment", "flow → environment", "pp_flows", "a.environment_id", "pp_environments", "t.id"))
    c.append(link("Power Platform flow → maker user", "flow → user", "pp_flows", "a.owner_object_id", "users", "t.id"))
    c.append(link("Power Platform connection → environment", "connection → environment", "pp_connections", "a.environment_id", "pp_environments", "t.id"))
    c.append(link("Power Platform connection → maker user", "connection → user", "pp_connections", "a.created_by_object_id", "users", "t.id"))
    c.append(link(
        "resource connector (app) → app", "connector → app", "pp_resource_connectors",
        "a.resource_id", "pp_apps", "t.id", where="a.resource_type = 'app'",
    ))
    c.append(link(
        "resource connector (flow) → flow", "connector → flow", "pp_resource_connectors",
        "a.resource_id", "pp_flows", "t.id", where="a.resource_type = 'flow'",
    ))
    c.append(link(
        "resource connector → environment", "connector → environment", "pp_resource_connectors",
        "a.environment_id", "pp_environments", "t.id",
    ))
    c.append(link(
        "environment security group → group", "environment → group", "pp_environments",
        "a.security_group_id", "groups", "t.id", where="a.security_group_id IS NOT NULL",
    ))
    c.append(link(
        "environment creator → user", "environment → user", "pp_environments",
        "a.created_by_id", "users", "t.id", where="a.created_by_type = 'User'",
        note="assumes created_by_type 'User' marks people; others (system) excluded",
    ))

    # ---- Power BI -------------------------------------------------------------
    c.append(link("Power BI item → workspace", "item → workspace", "powerbi_items", "a.workspace_id", "powerbi_workspaces", "t.id"))
    c.append(link("Power BI item owner → user", "item → user", "powerbi_items", "a.owner_object_id", "users", "t.id"))
    c.append(link(
        "Power BI report → semantic model", "report → dataset", "powerbi_items", "a.dataset_id",
        "powerbi_items", "t.id", where="a.item_type = 'report'",
        twhere="t.item_type = 'semantic_model'",
    ))
    c.append(Check(
        "Power BI semantic model → data source", "dataset → data source", "powerbi_items",
        "CASE WHEN jsonb_typeof(a.datasource_ids) = 'array' "
        "AND jsonb_array_length(a.datasource_ids) > 0 THEN 1 END",
        "SELECT 1 FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.datasource_ids) "
        "= 'array' THEN a.datasource_ids ELSE '[]'::jsonb END) e "
        "JOIN powerbi_data_sources t ON t.id = e.value AND t.deleted_at IS NULL",
        where="a.item_type = 'semantic_model'",
        note="resolved = at least one listed data source is catalogued",
    ))
    c.append(link("Power BI workspace owner → user", "workspace → user", "powerbi_workspaces", "a.owner_object_id", "users", "t.id"))
    c.append(link("Power BI workspace access → workspace", "workspace access → workspace", "powerbi_item_access", "a.workspace_id", "powerbi_workspaces", "t.id"))
    c.append(Check(
        "Power BI workspace access → Entra principal", "workspace user → Entra user/group/SP",
        "powerbi_item_access", "a.object_id", _any_principal("a.object_id"),
    ))
    c.append(link(
        "Power BI item access → item", "item access → item", "powerbi_item_access", "a.item_id",
        "powerbi_items", "t.id", where="a.item_type <> 'workspace'",
    ))
    c.append(Check(
        "Power BI widely shared → sharer principal", "widely shared → Entra user",
        "powerbi_widely_shared", "a.sharer_object_id", _any_principal("a.sharer_object_id"),
    ))
    c.append(link(
        "Power BI widely shared → item", "widely shared → item", "powerbi_widely_shared",
        "a.artifact_id", "powerbi_items", "t.id",
    ))

    # ---- Usage reports (derived from the report specs) ------------------------
    c.extend(_usage_checks())
    c.append(NoKey(
        "usage.engage_community → group", "usage report → group",
        "Viva Engage community report has no ID column; rows are keyed on the display name only",
    ))

    # ---- Bookings -----------------------------------------------------------
    c.append(link(
        "Bookings business → mailbox user", "Bookings → user", "bookings_businesses",
        "a.mailbox_user_id", "users", "t.id",
        note="a booking mailbox is usually a shared mailbox, so it may not be a user",
    ))
    c.append(link(
        "Bookings staff → user", "Bookings staff → user", "bookings_staff", "a.user_id",
        "users", "t.id",
    ))
    c.append(link(
        "Bookings staff → business", "Bookings staff → business", "bookings_staff",
        "a.business_id", "bookings_businesses", "t.id",
    ))
    c.append(NoKey(
        "Bookings business → group", "Bookings → group",
        "no group key on bookings_businesses (only mailbox_user_id and email)",
    ))
    return c


@dataclass
class Result:
    name: str
    pair: str
    total: int | None
    keyed: int | None
    resolved: int | None
    notes: str

    @property
    def percent(self) -> float | None:
        if not self.total:
            return None
        return round(100.0 * (self.resolved or 0) / self.total, 1)


async def run_check(check: Check | NoKey) -> Result:
    if isinstance(check, NoKey):
        return Result(check.name, check.pair, None, None, None, f"no key: {check.reason}")
    try:
        async with SessionLocal() as session:
            await session.execute(text("SET LOCAL statement_timeout = '120s'"))
            row = (await session.execute(text(check.sql()))).one()
    except Exception as exc:  # one bad check must not stop the rest
        return Result(check.name, check.pair, None, None, None, f"error: {type(exc).__name__}")
    total, keyed, resolved = int(row.total), int(row.keyed), int(row.resolved)
    notes: list[str] = []
    if total == 0:
        notes.append("table empty")
    elif keyed < total:
        notes.append(f"{total - keyed} without a key value")
    if check.note:
        notes.append(check.note)
    return Result(check.name, check.pair, total, keyed, resolved, "; ".join(notes))


def _fmt(value: int | float | None, suffix: str = "") -> str:
    return "-" if value is None else f"{value}{suffix}"


def print_table(results: list[Result]) -> None:
    headers = ("check", "total", "resolved", "percent", "notes")
    rows = [
        (r.name, _fmt(r.total), _fmt(r.resolved), _fmt(r.percent, "%"), r.notes)
        for r in results
    ]
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers[:-1])]
    line = "  ".join(h.ljust(w) for h, w in zip(headers[:-1], widths)) + "  " + headers[-1]
    print(line)
    print("-" * len(line))
    for row in rows:
        print("  ".join(v.ljust(w) for v, w in zip(row[:-1], widths)) + "  " + row[-1])


async def main_async(json_path: str) -> None:
    results = [await run_check(check) for check in build_checks()]
    print_table(results)
    payload = [
        {
            "name": r.name,
            "areas": r.pair,
            "total": r.total,
            "keyed": r.keyed,
            "resolved": r.resolved,
            "percent": r.percent,
            "notes": r.notes,
        }
        for r in results
    ]
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    print(f"\nWrote {len(payload)} checks to {json_path}")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Report how well cross-domain joins resolve (counts only).")
    parser.add_argument("--json", default="/tmp/join_coverage.json", help="where to write the JSON copy")
    args = parser.parse_args()
    asyncio.run(main_async(args.json))


if __name__ == "__main__":
    main()
