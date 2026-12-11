"""Demo rows for ``sites``, ``site_usage`` and ``site_lists`` (issues #42, #43).

Each demo Microsoft 365 group that has a SharePoint site link (``group_details``) gets
that site, with the same composite ID the group link uses. A few standalone team and
communication sites and some OneDrive personal sites are added. The marker is the
site-collection GUID, which always starts with the demo prefix, so clearing never
touches real rows. Hub, sharing capability and label stay empty (not collected live
either). Lists carry item counts, a few of them capped at 100,000.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows as demo_group_rows
from scripts.demo.generators.groups import _seen_at, _slug
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.site_models import Site, SiteList, SiteSharingActivity, SiteUsage

_STANDALONE = ["Intranet", "Policies and procedures", "HR hub", "Finance reporting", "IT knowledge base",
               "Brand centre", "Sales playbook", "Facilities", "Legal library", "Project archive"]
_LIST_NAMES = [("Documents", "documentLibrary"), ("Site Pages", "documentLibrary"),
               ("Tasks", "genericList"), ("Issue tracker", "genericList"), ("Events", "events"),
               ("Contacts", "contacts"), ("Announcements", "announcements"), ("Links", "links")]


def _build(ctx: DemoContext) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:sharepoint_sites")
    host = ctx.tenant.domain.split(".")[0]
    seen = _seen_at(ctx)
    today = ctx.now.date()
    sites: list[dict[str, Any]] = []
    usage: list[dict[str, Any]] = []
    lists: list[dict[str, Any]] = []

    def add(site_id: str, collection: str, name: str, url: str, group_id: str | None, personal: bool,
            owner: tuple[str, str], created: datetime, template: str) -> None:
        old = rng.random() < 0.25
        last_activity = today - timedelta(days=rng.randint(120, 400) if old else rng.randint(0, 25))
        files = rng.randint(0, 40_000)
        used = files * rng.randint(20_000, 2_000_000)
        n_lists = 0 if personal else rng.randint(2, 6)
        sites.append({
            "id": site_id, "site_collection_id": collection, "web_id": collection,
            "host_name": f"{host}.sharepoint.example", "name": name.replace(" ", ""),
            "display_name": name, "web_url": url, "is_personal_site": personal,
            "is_site_collection_root": True, "data_location_code": None,
            "created_at": created, "last_modified_at": datetime.combine(last_activity, datetime.min.time(), ctx.now.tzinfo),
            "archive_status": None, "group_id": group_id,
            "owner_principal_name": owner[1], "owner_display_name": owner[0],
            "list_count": n_lists if not personal else None,
            "lists_collected_at": None if personal else seen, "collected_at": seen,
            "raw_json": {"demo": True}, "updated_at": seen,
        })
        usage.append({
            "site_id": collection, "report_date": today - timedelta(days=2), "period": "D30",
            "site_url": url, "owner_principal_name": owner[1], "owner_display_name": owner[0],
            "root_web_template": template, "file_count": files,
            "active_file_count": 0 if old else rng.randint(0, files // 3 + 1),
            "page_view_count": 0 if old or personal else rng.randint(0, 5000),
            "visited_page_count": 0 if old or personal else rng.randint(0, 300),
            "storage_used_bytes": used, "storage_allocated_bytes": 25 * 1024**4,
            "last_activity_date": last_activity, "is_deleted": False, "url_concealed": False,
            "raw_json": {"demo": True}, "updated_at": seen,
        })
        for lname, ltemplate in rng.sample(_LIST_NAMES, n_lists):
            # Mostly small; a few big ones, and the odd list that hit the 100,000 count cap.
            roll = rng.random()
            capped = roll > 0.97 or not lists  # the first list is always a capped one
            if capped:
                ltemplate = "genericList"  # the large-list check looks at generic lists only
            items = 100_000 if capped else int(rng.choice([3, 12, 40, 150, 900, 4_200, 30_000]) * (1 + roll))
            newest = datetime.combine(today - timedelta(days=rng.randint(0, 300)), datetime.min.time(), ctx.now.tzinfo)
            lists.append({
                "site_id": site_id, "id": f"{collection[-12:]}-{_slug(lname)}", "name": _slug(lname),
                "display_name": lname, "description": None, "web_url": f"{url}/{_slug(lname)}",
                "template": ltemplate, "is_hidden": False, "is_system": False,
                "content_types_enabled": ltemplate == "documentLibrary",
                "created_at": created, "last_modified_at": datetime.combine(
                    max(today - timedelta(days=rng.randint(0, 200)), created.date()),
                    datetime.min.time(), ctx.now.tzinfo),
                "item_count": items, "item_count_capped": capped, "last_item_modified_at": newest,
                "item_count_collected_at": seen, "item_pages": max(1, items // 5000 + 1),
                "collected_at": seen, "raw_json": {"demo": True}, "updated_at": seen,
            })

    people = ctx.tenant.people
    for g in demo_group_rows(ctx):
        if g["group_type"] != "m365" or g["is_viva_engage"] or g["display_name"] == "Project Cobalt":
            continue
        owner = people[rng.randrange(len(people))]
        add(f"{host}.sharepoint.example,{g['id']},{g['id']}", g["id"], g["display_name"],
            f"https://{host}.sharepoint.example/sites/{_slug(g['display_name'])}", g["id"], False,
            (owner.display_name, owner.upn), g["created_date_time"], "GROUP")
    for i, name in enumerate(_STANDALONE, start=1):
        guid = demo_guid("site", i)
        owner = people[rng.randrange(len(people))]
        add(f"{host}.sharepoint.example,{guid},{guid}", guid, name,
            f"https://{host}.sharepoint.example/sites/{_slug(name)}", None, False,
            (owner.display_name, owner.upn), ctx.now - timedelta(days=rng.randint(200, 1500)),
            "SITEPAGEPUBLISHING" if i % 2 else "STS")
    for p in people[: min(len(people), 25)]:
        guid = demo_guid("site", 1000 + p.number)
        add(f"{host}-my.sharepoint.example,{guid},{guid}", guid, p.display_name,
            f"https://{host}-my.sharepoint.example/personal/{p.key.replace('-', '_')}", None, True,
            (p.display_name, p.upn), ctx.now - timedelta(days=rng.randint(100, 900)), "SPSPERS")
    return sites, usage, lists


@demo_generator("sites", order=47)
class SitesDemo(DemoGenerator):
    model = Site

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)[0]

    def demo_rows(self) -> ColumnElement[bool]:
        return Site.site_collection_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("site_usage", order=48)
class SiteUsageDemo(DemoGenerator):
    model = SiteUsage

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)[1]

    def demo_rows(self) -> ColumnElement[bool]:
        return SiteUsage.site_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("site_lists", order=49)
class SiteListsDemo(DemoGenerator):
    model = SiteList

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)[2]

    def demo_rows(self) -> ColumnElement[bool]:
        return SiteList.site_id.contains(f",{DEMO_GUID_PREFIX}")


@demo_generator("site_sharing_activity", order=49)
class SiteSharingActivityDemo(DemoGenerator):
    """Sharing EVENTS in the last 30 days (beta report), not links that exist today. Most sites are
    quiet; a few have Anyone-link activity so the overview chart and the Sites filter have something
    to show. Personal sites are included, as they are in the report. Its own random stream, so the
    other site rows don't move."""

    model = SiteSharingActivity

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        own = random.Random(f"{ctx.seed}:site_sharing_activity")
        seen = _seen_at(ctx)
        rows: list[dict[str, Any]] = []
        for idx, u in enumerate(_build(ctx)[1]):
            roll = own.random()
            busy = roll > 0.8
            rows.append({
                "site_id": u["site_id"], "period": "D30", "report_date": u["report_date"],
                "anyone_link_events": own.randint(1, 12) if roll > 0.93 or idx % 6 == 2 else 0,
                "organisation_link_events": own.randint(1, 40) if busy else 0,
                "guest_link_events": own.randint(1, 15) if roll > 0.88 else 0,
                "member_link_events": own.randint(1, 60) if roll > 0.7 else 0,
                "external_sharing": roll > 0.6,
                "sensitivity_label_id": None,
                "unmanaged_device_policy": "0",
                "raw_json": {"demo": True}, "updated_at": seen,
            })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return SiteSharingActivity.site_id.startswith(DEMO_GUID_PREFIX)
