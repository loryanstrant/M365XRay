"""Profile photo presence and To Do counts per user: ``user_profile_extras`` (collector
``users.profile_extras``, issue #59).

One row per licensed member user, keyed on the Entra object ID (no foreign key: the user row is
written by ``entra.users`` and swept independently). Joinable to ``users.id`` directly, so no UPN
resolution is needed.

* **Photo** — ``GET /users/{id}/photo`` returns metadata only (id, width, height); the image is never
  fetched or stored. A 404 means no photo; a ``1x1`` placeholder (Learn: returned when no photo was
  uploaded) also counts as none. ``photo_status = skipped`` means ``ProfilePhoto.Read.All`` is not
  granted (checked live: 403 without it), so the value is unknown, never "no photo".
* **To Do** — ``users/{id}/todo/lists`` and, per list, the open-task count (``$filter=status ne
  'completed'`` with ``$count``). Lists are identified by ``wellknownListName``: the default list and the
  user-created lists are counted separately and ``flaggedEmails`` is excluded (issue #149).
  ``todo_list_count`` is the number of user-created lists. ``todo_task_count`` (total tasks) is no
  longer collected and stays NULL. A user with no mailbox answers 404 (``todo_status = no_mailbox``).
  ``todo_tasks_capped`` is true only when a response carried no ``@odata.count`` and had a further
  page, or the user has more lists than are read, so the open counts are then lower bounds.

A ``NULL`` count means "not collected", never zero.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

#: ``photo_status`` values.
PHOTO_STATUSES = ("present", "none", "skipped", "error")
#: ``todo_status`` values.
TODO_STATUSES = ("collected", "no_mailbox", "forbidden", "error")


class UserProfileExtras(ObjectMixin, Base):
    """Photo presence and To Do counts of one licensed member user."""

    __tablename__ = "user_profile_extras"
    __object_type__ = "user_profile_extras"
    __tracked_fields__ = ("photo_status",)

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # present | none | skipped | error
    photo_status: Mapped[str] = mapped_column(Text, default="skipped", server_default="skipped")
    photo_width: Mapped[int | None] = mapped_column(Integer)
    photo_height: Mapped[int | None] = mapped_column(Integer)
    # collected | no_mailbox | forbidden | error
    todo_status: Mapped[str] = mapped_column(Text, default="collected", server_default="collected")
    todo_list_count: Mapped[int | None] = mapped_column(Integer)
    todo_task_count: Mapped[int | None] = mapped_column(Integer)
    todo_open_task_count: Mapped[int | None] = mapped_column(Integer)
    #: Open tasks in the default list (``wellknownListName = defaultList``) (issue #149).
    todo_default_open_task_count: Mapped[int | None] = mapped_column(Integer)
    #: Open tasks in user-created lists (every list except ``defaultList`` and ``flaggedEmails``).
    todo_user_open_task_count: Mapped[int | None] = mapped_column(Integer)
    todo_tasks_capped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: When this row was last read; the weekly refresh compares against it.
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
