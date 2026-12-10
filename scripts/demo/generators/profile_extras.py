"""Demo rows for ``user_profile_extras`` (collector ``users.profile_extras``).

One row per licensed demo member user, keyed on the demo user ID so clearing can never touch real
rows. Most users have a photo; about a fifth do not; a few have no mailbox (no To Do); a handful of
heavy users have a capped task count. Deterministic for a seed.
"""
from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.users import _seen_at, demo_users
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.profile_extras_models import UserProfileExtras


@demo_generator("user_profile_extras", order=47)
class UserProfileExtrasDemo(DemoGenerator):
    model = UserProfileExtras

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        users = demo_users(random.Random(f"{ctx.seed}:users"), ctx)
        seen = _seen_at(ctx)
        rows = []
        for u in users:
            if u["user_type"] != "Member" or not u["_skus"]:
                continue
            has_photo = rng.random() < 0.8
            no_mailbox = rng.random() < 0.03
            lists = 0 if no_mailbox else rng.choice([1, 1, 2, 2, 3, 4])
            heavy = not no_mailbox and rng.random() < 0.04
            tasks = None if no_mailbox else (100 * lists if heavy else rng.randint(0, 30 * lists))
            open_ = None if tasks is None else (tasks if heavy else int(tasks * rng.uniform(0.2, 0.9)))
            default_open = None if open_ is None else open_ // 2
            user_open = None if open_ is None else open_ - default_open
            rows.append({
                "user_id": u["id"],
                "photo_status": "present" if has_photo else "none",
                "photo_width": 240 if has_photo else None,
                "photo_height": 240 if has_photo else None,
                "todo_status": "no_mailbox" if no_mailbox else "collected",
                "todo_list_count": None if no_mailbox else max(lists - 1, 0),  # user-created lists
                "todo_task_count": None,
                "todo_open_task_count": open_,
                "todo_default_open_task_count": default_open,
                "todo_user_open_task_count": user_open,
                "todo_tasks_capped": heavy,
                "collected_at": seen - timedelta(days=rng.randint(0, 6)),
                "raw_json": {"demo": True},
                "updated_at": seen,
            })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return UserProfileExtras.user_id.startswith(DEMO_GUID_PREFIX)
