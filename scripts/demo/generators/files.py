"""Demo rows for media files, OneDrive accounts and Loop / Whiteboard files (issues #44, #45).

Tables: ``media_files``, ``media_file_summary``, ``onedrive_accounts``,
``onedrive_file_counts``, ``onedrive_files``.

Markers: file IDs start with ``demo-``, OneDrive site URLs are on the reserved
``demo-my.sharepoint.example`` host, and the per-run summary and count rows use the region
``DEMO`` with run ID 0, so a demo row can never be mistaken for a tenant's.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.users import _seen_at
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.files_models import (
    MediaFile,
    MediaCreatorTotal,
    MediaFileSummary,
    OneDriveAccount,
    OneDriveFile,
    OneDriveFileCount,
    OneDriveUserList,
)
from shared.files_search import BAND_LABELS
from shared.onedrive_report import upn_key

HOST = "demo-my.sharepoint.example"
SITES_HOST = "demo.sharepoint.example"
GB = 1_073_741_824
EXTENSIONS = {"mp4": 41, "mov": 9, "mkv": 4, "avi": 3, "wmv": 2, "webm": 1}


def _site_guid(n: int) -> str:
    return f"{DEMO_GUID_PREFIX}0000-{n:012d}"


def _personal(person) -> str:
    return f"https://{HOST}/personal/{upn_key(person.upn)}"


@demo_generator("onedrive_accounts", order=70)
class OneDriveAccountsDemo(DemoGenerator):
    model = OneDriveAccount

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:onedrive-accounts")
        today = ctx.now.date()
        out: list[dict[str, Any]] = []
        for p in ctx.tenant.people:
            kind = r.choices(["busy", "steady", "quiet", "empty"], [3, 5, 3, 1])[0]
            files = {"busy": r.randint(2_000, 40_000), "steady": r.randint(100, 2_000),
                     "quiet": r.randint(5, 150), "empty": 0}[kind]
            active = {"busy": int(files * 0.2), "steady": r.randint(0, 60),
                      "quiet": 0, "empty": 0}[kind]
            idle = {"busy": r.randint(0, 2), "steady": r.randint(1, 25),
                    "quiet": r.randint(40, 170), "empty": None}[kind]
            out.append({
                "site_url": _personal(p), "site_id": _site_guid(p.number),
                "user_id": p.object_id, "owner_upn": p.upn, "owner_display_name": p.display_name,
                "is_deleted": False,
                "last_activity_date": None if idle is None else today - timedelta(days=2 + idle),
                "file_count": files, "active_file_count": active,
                "storage_used_bytes": files * r.randint(300_000, 2_500_000),
                "storage_allocated_bytes": 1024 * GB, "report_refresh_date": today - timedelta(days=2),
                "report_period": 30, "resolved_by": "upn", "raw_json": {"demo": True},
                "updated_at": _seen_at(ctx),
            })
        # A few OneDrives of people who have left (deleted, no matching user).
        for n in range(3):
            out.append({
                "site_url": f"https://{HOST}/personal/former_{n + 1}_contoso-demo_example",
                "site_id": _site_guid(900 + n), "user_id": None,
                "owner_upn": f"former-{n + 1}@contoso-demo.example",
                "owner_display_name": f"Former User {n + 1}", "is_deleted": n == 0,
                "last_activity_date": today - timedelta(days=120 + n * 40),
                "file_count": r.randint(50, 900), "active_file_count": 0,
                "storage_used_bytes": r.randint(1, 20) * GB // 4, "storage_allocated_bytes": 1024 * GB,
                "report_refresh_date": today - timedelta(days=2), "report_period": 30,
                "resolved_by": "none", "raw_json": {"demo": True}, "updated_at": _seen_at(ctx),
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return OneDriveAccount.site_url.startswith(f"https://{HOST}/")


@demo_generator("media_files", order=71)
class MediaFilesDemo(DemoGenerator):
    model = MediaFile

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:media-files")
        people = ctx.tenant.people
        out: list[dict[str, Any]] = []
        for n in range(1, 61):
            ext = r.choices(list(EXTENSIONS), list(EXTENSIONS.values()))[0]
            onedrive = r.random() < 0.55
            owner = r.choice(people) if onedrive else None
            drive = f"demo-drive-{n:03d}"
            created = ctx.now - timedelta(days=r.randint(20, 900))
            url = (f"{_personal(owner)}/Documents/Recordings/Recording {n:02d}.{ext}" if owner
                   else f"https://{SITES_HOST}/sites/demo-team-{n % 7 + 1}/Shared Documents/Training/Session {n:02d}.{ext}")
            out.append({
                "drive_item_id": f"demo-{drive}:item{n:03d}",
                "name": f"{'Recording' if owner else 'Session'} {n:02d}.{ext}",
                "extension": ext, "size_bytes": int(r.uniform(0.11, 7.5) * GB),
                "site_id": _site_guid(owner.number) if owner else _site_guid(500 + n % 7),
                "drive_id": drive, "owner_user_id": owner.object_id if owner else None,
                "owner_resolved_by": "site_url" if owner else "none",
                "created_by_display_name": (owner or r.choice(people)).display_name,
                "created_at": created, "modified_at": created + timedelta(days=r.randint(0, 10)),
                "web_url": url, "location_kind": "onedrive" if owner else "site",
                "raw_json": {"demo": True}, "updated_at": _seen_at(ctx),
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return MediaFile.drive_item_id.startswith("demo-")


@demo_generator("media_file_summary", order=72)
class MediaFileSummaryDemo(DemoGenerator):
    model = MediaFileSummary

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        when = _seen_at(ctx)
        bands = dict(zip(BAND_LABELS, [820, 140, 52, 9]))
        rows = [{"run_id": 0, "region": "DEMO", "extension": e, "size_band": None,
                 "file_count": n * 25, "collected_at": when} for e, n in EXTENSIONS.items()]
        rows += [{"run_id": 0, "region": "DEMO", "extension": None, "size_band": b,
                  "file_count": n, "collected_at": when} for b, n in bands.items()]
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return MediaFileSummary.region == "DEMO"


@demo_generator("onedrive_files", order=73)
class OneDriveFilesDemo(DemoGenerator):
    model = OneDriveFile

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:onedrive-files")
        people = ctx.tenant.people
        out: list[dict[str, Any]] = []
        for n in range(1, 46):
            kind = r.choices(["loop", "whiteboard", "fluid"], [5, 3, 1])[0]
            owner = r.choice(people) if r.random() < 0.8 else None
            ext = {"loop": "loop", "whiteboard": "whiteboard", "fluid": "fluid"}[kind]
            title = r.choice(["Project plan", "Retro", "Brainstorm", "Weekly notes", "Roadmap", "Ideas"])
            created = ctx.now - timedelta(days=r.randint(5, 400))
            drive = f"demo-drive-{n:03d}"
            site = _personal(owner) if owner else f"https://{SITES_HOST}/sites/demo-team-{n % 7 + 1}"
            out.append({
                "drive_item_id": f"demo-{drive}:item{n:03d}", "kind": kind,
                "name": f"{title} {n:02d}.{ext}",
                "owner_user_id": owner.object_id if owner else None,
                "owner_resolved_by": "site_url" if owner else "none",
                "site_url": site, "drive_id": drive, "created_at": created,
                "modified_at": created + timedelta(days=r.randint(0, 60)),
                "web_url": f"{site}/Documents/{title} {n:02d}.{ext}",
                "location_kind": "onedrive" if owner else "site",
                "raw_json": {"demo": True}, "updated_at": _seen_at(ctx),
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return OneDriveFile.drive_item_id.startswith("demo-")


@demo_generator("onedrive_file_counts", order=74)
class OneDriveFileCountsDemo(DemoGenerator):
    model = OneDriveFileCount

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        when = _seen_at(ctx)
        return [{"run_id": 0, "region": "DEMO", "kind": k, "hit_count": n, "private_index_ready": False,
                 "truncated": False, "collected_at": when}
                for k, n in (("loop", 130), ("fluid", 14), ("whiteboard", 47), ("list", 310))]

    def demo_rows(self) -> ColumnElement[bool]:
        return OneDriveFileCount.region == "DEMO"


@demo_generator("media_creator_totals", order=75)
class MediaCreatorTotalsDemo(DemoGenerator):
    model = MediaCreatorTotal

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:media-creators")
        when = _seen_at(ctx)
        rows = [{"run_id": 0, "region": "DEMO", "scope": "creator", "creator_email": p.upn.lower(),
                 "creator_user_id": p.object_id, "creator_display_name": p.display_name,
                 "file_count": (n := r.randint(1, 60)), "total_bytes": n * r.randint(80, 900) * 1_048_576,
                 "collected_at": when} for p in ctx.tenant.people[:25]]
        rows.append({"run_id": 0, "region": "DEMO", "scope": "total", "creator_email": None,
                     "creator_user_id": None, "creator_display_name": None,
                     "file_count": 1021 + sum(c["file_count"] for c in rows),
                     "total_bytes": sum(c["total_bytes"] for c in rows) * 3, "collected_at": when})
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return MediaCreatorTotal.region == "DEMO"


@demo_generator("onedrive_user_lists", order=76)
class OneDriveUserListsDemo(DemoGenerator):
    model = OneDriveUserList

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:onedrive-user-lists")
        return [{"site_url": _personal(p).lower(), "user_id": p.object_id, "owner_resolved_by": "accounts",
                 "list_count": r.randint(1, 12), "collected_at": _seen_at(ctx),
                 "raw_json": {"demo": True}, "updated_at": _seen_at(ctx)}
                for p in ctx.tenant.people if r.random() < 0.6]

    def demo_rows(self) -> ColumnElement[bool]:
        return OneDriveUserList.site_url.startswith(f"https://{HOST}/")
