"""Demo rows for ``group_details`` (collector ``groups.details``).

One row per demo Microsoft 365 group, keyed on the demo group ID
(``00000000-0000-0000-…``), so clearing can never touch real rows. The settings
follow the group: "Board papers" is hidden from the address lists and Outlook,
a few project groups accept external senders, Viva Engage communities have no
SharePoint site link, and one project group has not been given a site yet.
"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows, _seen_at, _slug
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.group_details_models import GroupDetail


@demo_generator("group_details", order=46)
class GroupDetailsDemo(DemoGenerator):
    model = GroupDetail

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        host = ctx.tenant.domain.split(".")[0]
        out = []
        for r in _all_rows(ctx):
            if r["group_type"] != "m365":
                continue
            name = r["display_name"]
            nick = _slug(name)
            hidden = name == "Board papers"
            engage = bool(r["is_viva_engage"])
            no_site = name == "Project Cobalt"
            seen = _seen_at(ctx)
            out.append({
                "group_id": r["id"],
                "hide_from_address_lists": hidden,
                "hide_from_outlook_clients": hidden,
                "allow_external_senders": name.startswith("Project") and r["guest_count"] > 0
                or name == "All staff",
                "auto_subscribe_new_members": r["is_team"] is False and not hidden and r["member_count"] < 20,
                "settings_status": "collected",
                "site_id": None if (engage or no_site)
                else f"{host}.sharepoint.example,{r['id']},{r['id']}",
                "site_web_url": None if (engage or no_site)
                else f"https://{host}.sharepoint.example/sites/{nick}",
                "site_display_name": None if (engage or no_site) else name,
                "site_status": "none" if (engage or no_site) else "found",
                "collected_at": seen,
                "site_collected_at": seen,
                "raw_json": {"demo": True},
                "updated_at": seen,
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return GroupDetail.group_id.startswith(DEMO_GUID_PREFIX)
