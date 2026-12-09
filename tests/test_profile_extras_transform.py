"""Pure transforms of ``users.profile_extras``: synthetic Contoso payloads, no network."""
from __future__ import annotations

from datetime import datetime, timezone

from worker.collectors.users_profile_extras import (
    LIST_CAP,
    TASK_CAP,
    build_rows,
    count_tasks,
    lists_request,
    photo_request,
    tasks_request,
    transform_lists,
    transform_photo,
    transform_todo,
)
from worker.graph import BatchResponse

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
U = "11111111-0000-0000-0000-00000000000a"


def resp(rid: str, status: int, body=None) -> BatchResponse:
    return BatchResponse(id=rid, status=status, body=body)


def test_photo_present_keeps_only_metadata():
    out = transform_photo(200, {"@odata.mediaContentType": "image/jpeg", "@odata.mediaEtag": '"BA09"',
                                "id": "240x240", "width": 240, "height": 240})
    assert out == {"photo_status": "present", "photo_width": 240, "photo_height": 240}


def test_photo_404_and_the_1x1_placeholder_mean_none():
    assert transform_photo(404, {})["photo_status"] == "none"
    placeholder = {"@odata.mediaEtag": "", "id": "1x1", "width": 1, "height": 1}
    assert transform_photo(200, placeholder) == {
        "photo_status": "none", "photo_width": None, "photo_height": None}


def test_photo_403_is_skipped_not_none():
    assert transform_photo(403, {"error": {"code": "Authorization_RequestDenied"}})["photo_status"] == "skipped"
    assert transform_photo(500, None)["photo_status"] == "error"
    assert transform_photo(None, None)["photo_status"] == "error"


def test_lists_are_capped_and_a_nextlink_means_more():
    body = {"value": [{"id": f"l{i}"} for i in range(LIST_CAP + 2)]}
    ids, more = transform_lists(body)
    assert len(ids) == LIST_CAP and more
    assert transform_lists({"value": [{"id": "a"}], "@odata.nextLink": "x"}) == (["a"], True)
    assert transform_lists({"value": []}) == ([], False)
    assert transform_lists(None) == ([], False)


def test_task_counts_open_and_capped():
    body = {"value": [{"id": "1", "status": "notStarted"}, {"id": "2", "status": "completed"},
                      {"id": "3", "status": "inProgress"}]}
    assert count_tasks(body) == (3, 2, False)
    assert count_tasks({"value": [{"id": "1"}] * TASK_CAP, "@odata.nextLink": "x"}) == (TASK_CAP, TASK_CAP, True)
    assert count_tasks(None) == (0, 0, False)


def test_todo_sums_the_lists():
    lists = resp("l", 200, {"value": [{"id": "a"}, {"id": "b"}]})
    tasks = {"a": resp("t", 200, {"value": [{"id": "1", "status": "completed"}, {"id": "2"}]}),
             "b": resp("t", 200, {"value": [{"id": "3"}], "@odata.nextLink": "next"})}
    assert transform_todo(lists, tasks) == {
        "todo_status": "collected", "todo_list_count": 2, "todo_task_count": 3,
        "todo_open_task_count": 2, "todo_tasks_capped": True}


def test_todo_statuses():
    assert transform_todo(resp("l", 404), {})["todo_status"] == "no_mailbox"
    assert transform_todo(resp("l", 403), {})["todo_status"] == "forbidden"
    assert transform_todo(resp("l", 500), {})["todo_status"] == "error"
    assert transform_todo(None, {})["todo_status"] == "error"
    # A list whose tasks could not be read is an error, never a lower count.
    lists = resp("l", 200, {"value": [{"id": "a"}]})
    assert transform_todo(lists, {"a": resp("t", 500)})["todo_status"] == "error"
    empty = transform_todo(resp("l", 200, {"value": []}), {})
    assert empty["todo_status"] == "collected" and empty["todo_task_count"] == 0


def test_requests_are_relative_and_selective():
    assert photo_request(U).url == f"/users/{U}/photo"
    assert "$top=100" in lists_request(U).url and "$select=id" in lists_request(U).url
    t = tasks_request(U, "abc")
    assert t.id == f"{U}:tasks:abc" and "/todo/lists/abc/tasks" in t.url and "status" in t.url


def test_rows_with_and_without_the_photo_permission():
    responses = {f"{U}:photo": resp("p", 200, {"id": "96x96", "width": 96, "height": 96}),
                 f"{U}:lists": resp("l", 404)}
    row = build_rows([U], responses, photo=True, todo=True, now=NOW)[0]
    assert row["photo_status"] == "present" and row["todo_status"] == "no_mailbox"
    skipped = build_rows([U], responses, photo=False, todo=True, now=NOW)[0]
    assert skipped["photo_status"] == "skipped" and skipped["photo_width"] is None
    no_todo = build_rows([U], responses, photo=True, todo=False, now=NOW)[0]
    assert no_todo["todo_status"] == "forbidden" and no_todo["todo_task_count"] is None
    assert set(row) == set(skipped) == set(no_todo)
