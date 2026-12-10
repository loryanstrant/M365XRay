"""Demo rows for the Power BI tables (collectors ``powerbi.inventory`` and ``powerbi.widely_shared``).

Eight workspaces (five shared, three personal) with reports, semantic models, dataflows, and dashboards, owned by and
shared with the demo people (access rows carry the demo person's object ID), a handful of data
sources (one misconfigured, none with credentials) and three widely shared items. Every ID is a demo
GUID (``00000000-0000-0000-…``) so clearing can never touch real rows.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)

_WORKSPACES = ["Finance reporting", "Sales performance", "HR analytics", "Operations dashboards",
               "Marketing insights", "Executive scorecard", "IT service health", "Research data"]
_KINDS = [("report", "report"), ("semantic_model", "model"), ("dataflow", "dataflow"),
          ("dashboard", "dashboard")]
_SOURCES = [("Sql", {"server": "sql01.contoso-demo.example", "database": "Finance"}),
            ("Sql", {"server": "sql02.contoso-demo.example", "database": "Sales"}),
            ("SharePointList", {"url": "https://contoso-demo.example/sites/ops"}),
            ("Web", {"url": "https://api.contoso-demo.example/v1/data"}),
            ("Excel", {"path": "\\\\files01\\finance\\budget.xlsx"})]


def _seen(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=3, minute=10, second=0, microsecond=0) - timedelta(days=1)


def _build(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:powerbi")
    seen = _seen(ctx)
    people = ctx.tenant.people
    src_ids = [demo_guid("pbi_datasource", i + 1) for i in range(len(_SOURCES))]
    out: dict[str, list[dict[str, Any]]] = {"ws": [], "items": [], "access": [], "ds": [], "shared": []}
    for i, (typ, details) in enumerate(_SOURCES):
        out["ds"].append({
            "id": src_ids[i], "datasource_type": typ, "connection_details": details,
            "gateway_id": demo_guid("pbi_datasource", 100 + i) if typ == "Sql" else None,
            "misconfigured": i == 3, "raw_json": {"demo": True}, "updated_at": seen})
    n = 0
    for w, name in enumerate(_WORKSPACES, start=1):
        wid = demo_guid("pbi_workspace", w)
        counts = dict.fromkeys(("report", "semantic_model", "dataflow", "dashboard"), 0)
        members = rng.sample(people, 4)
        for kind, label in _KINDS:
            for _ in range(rng.randint(1, 4)):
                n += 1
                owner = rng.choice(members)
                counts[kind] += 1
                iid = demo_guid("pbi_item", n)
                out["items"].append({
                    "id": iid, "workspace_id": wid, "item_type": kind, "name": f"{name} {label} {n}",
                    "owner": owner.upn, "owner_object_id": owner.object_id,
                    "created_date_time": ctx.now - timedelta(days=rng.randint(30, 700)),
                    "modified_date_time": ctx.now - timedelta(days=rng.randint(0, 120)),
                    "report_type": "PowerBIReport" if kind == "report" else None,
                    "endorsement": rng.choice([None, None, "Promoted", "Certified"]),
                    "datasource_ids": rng.sample(src_ids, rng.randint(1, 2)) if kind != "dashboard" else None,
                    "user_count": 2, "scanned_at": seen, "raw_json": {"demo": True}, "updated_at": seen})
                for p, right in zip(members[:2], ("Owner", "Read")):
                    out["access"].append({
                        "id": f"{wid}|{iid}|{p.upn}", "workspace_id": wid, "item_id": iid,
                        "item_type": kind, "principal_type": "User", "object_id": p.object_id,
                        "identifier": p.upn, "email_address": p.mail, "display_name": p.display_name,
                        "access_right": right, "resolved": True, "raw_json": {"demo": True},
                        "updated_at": seen})
        for p, right in zip(members, ("Admin", "Member", "Contributor", "Viewer")):
            if w == 4 and right == "Admin":
                continue  # one shared workspace with nobody in the Admin role (a concern)
            out["access"].append({
                "id": f"{wid}||{p.upn}", "workspace_id": wid, "item_id": None, "item_type": "workspace",
                "principal_type": "User", "object_id": p.object_id, "identifier": p.upn,
                "email_address": p.mail, "display_name": p.display_name, "access_right": right,
                "resolved": True, "raw_json": {"demo": True}, "updated_at": seen})
        personal = w > 5  # the last three are people's own "My workspace"
        out["ws"].append({
            "id": wid, "name": f"{members[0].display_name} My workspace" if personal else name,
            "workspace_type": "Personal" if personal else "Workspace", "state": "Active",
            "owner": members[0].upn, "owner_object_id": members[0].object_id,
            "is_on_dedicated_capacity": w % 3 == 0, "report_count": counts["report"],
            "semantic_model_count": counts["semantic_model"], "dataflow_count": counts["dataflow"],
            "dashboard_count": counts["dashboard"], "user_count": 4, "scanned_at": seen,
            "raw_json": {"demo": True}, "updated_at": seen})
    # Two copies of one model in two workspaces, a "- Copy" of another, and an Excel workbook.
    models = [i for i in out["items"] if i["item_type"] == "semantic_model"]
    models[1]["name"] = models[0]["name"].upper() + " "
    extra = {**models[2], "id": demo_guid("pbi_item", 900), "name": models[2]["name"] + " - Copy",
             "workspace_id": models[3]["workspace_id"], "created_date_time": ctx.now - timedelta(days=20)}
    out["items"].append(extra)
    wb_ws = out["ws"][0]
    out["items"].append({
        "id": demo_guid("pbi_item", 901), "workspace_id": wb_ws["id"], "item_type": "workbook",
        "name": "Budget workbook", "owner": None, "owner_object_id": None,
        "datasource_ids": [src_ids[4]], "user_count": 0, "scanned_at": seen,
        "raw_json": {"demo": True}, "updated_at": seen})
    wb_ws["workbook_count"] = 1
    reports = [i for i in out["items"] if i["item_type"] == "report"]
    for k, (kind, share_type, right) in enumerate(
            [("published_to_web", "PublishToWeb", "None"), ("org_link", "Link", "Read"),
             ("org_link", "Link", "ReadWrite")]):
        item, sharer = reports[k * 2], rng.choice(people)
        rid = f"{kind}|{item['id']}|{sharer.upn}"
        out["shared"].append({
            "id": rid, "share_kind": kind, "artifact_id": item["id"], "artifact_type": "Report",
            "display_name": item["name"], "access_right": right, "share_type": share_type,
            "sharer_object_id": sharer.object_id, "sharer_identifier": sharer.upn,
            "sharer_email": sharer.mail, "sharer_display_name": sharer.display_name,
            "sharer_resolved": True, "raw_json": {"demo": True}, "updated_at": seen})
    return out


def _marker(col: Any) -> ColumnElement[bool]:
    return col.startswith(DEMO_GUID_PREFIX)


@demo_generator("powerbi_workspaces", order=70)
class PowerBIWorkspacesDemo(DemoGenerator):
    model = PowerBIWorkspace

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["ws"]

    def demo_rows(self) -> ColumnElement[bool]:
        return _marker(PowerBIWorkspace.id)


@demo_generator("powerbi_items", order=71)
class PowerBIItemsDemo(DemoGenerator):
    model = PowerBIItem

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["items"]

    def demo_rows(self) -> ColumnElement[bool]:
        return _marker(PowerBIItem.id)


@demo_generator("powerbi_item_access", order=72)
class PowerBIItemAccessDemo(DemoGenerator):
    model = PowerBIItemAccess

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["access"]

    def demo_rows(self) -> ColumnElement[bool]:
        return _marker(PowerBIItemAccess.workspace_id)


@demo_generator("powerbi_data_sources", order=73)
class PowerBIDataSourcesDemo(DemoGenerator):
    model = PowerBIDataSource

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["ds"]

    def demo_rows(self) -> ColumnElement[bool]:
        return _marker(PowerBIDataSource.id)


@demo_generator("powerbi_widely_shared", order=74)
class PowerBIWidelySharedDemo(DemoGenerator):
    model = PowerBIWidelyShared

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["shared"]

    def demo_rows(self) -> ColumnElement[bool]:
        return _marker(PowerBIWidelyShared.artifact_id)
