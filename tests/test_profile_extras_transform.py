"""Pure transforms of ``users.profile_extras``: synthetic Contoso payloads, no network."""
from __future__ import annotations

from datetime import datetime, timezone

from worker.collectors.users_profile_extras import (
    LIST_CAP,
    TASK_PAGE,
    build_rows,
    count_open_tasks,
    lists_request,
    photo_request,
    relative_next,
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
    assert transform_lists({"value": [{"id": "a"}], "@odata.nextLink": "x"}) == (
        [{"id": "a", "kind": "user"}], True)
    assert transform_lists({"value": []}) == ([], False)
    assert transform_lists(None) == ([], False)


def test_lists_are_told_apart_by_wellknown_name():
    body = {"value": [{"id": "d", "wellknownListName": "defaultList"},
                      {"id": "f", "wellknownListName": "flaggedEmails"},
                      {"id": "u", "wellknownListName": "none"}, {"id": "v"}]}
    lists, more = transform_lists(body)
    assert [(i["id"], i["kind"]) for i in lists] == [
        ("d", "default"), ("f", "flagged"), ("u", "user"), ("v", "user")] and not more


def test_open_task_count_ignores_odata_count_and_reads_pages():
    assert count_open_tasks({"@odata.count": 412, "value": [{"id": "1"}]}) == (1, False)
    body = {"value": [{"id": "1", "status": "notStarted"}, {"id": "2", "status": "completed"}]}
    assert count_open_tasks(body) == (1, False)
    assert count_open_tasks({"value": [{"id": "1"}] * TASK_PAGE, "@odata.nextLink": "x"}) == (TASK_PAGE, True)
    assert count_open_tasks({"openCount": 250, "capped": False}) == (250, False)
    assert count_open_tasks({"openCount": 1000, "capped": True}) == (1000, True)
    assert count_open_tasks(None) == (0, False)


def test_next_link_becomes_a_relative_batch_url():
    link = "https://graph.microsoft.com/v1.0/users/u/todo/lists/l/tasks?$filter=status%20ne%20%27completed%27&$skip=100"
    assert relative_next(link) == "/users/u/todo/lists/l/tasks?$filter=status%20ne%20%27completed%27&$skip=100"


def test_todo_separates_the_default_list_from_user_lists_and_ignores_flagged():
    lists = resp("l", 200, {"value": [
        {"id": "d", "wellknownListName": "defaultList"}, {"id": "f", "wellknownListName": "flaggedEmails"},
        {"id": "u1", "wellknownListName": "none"}, {"id": "u2", "wellknownListName": "none"}]})
    tasks = {"d": resp("t", 200, {"openCount": 7, "capped": False}),
             "u1": resp("t", 200, {"openCount": 2, "capped": False}),
             "u2": resp("t", 200, {"openCount": 0, "capped": False})}  # no response for "f" is needed
    assert transform_todo(lists, tasks) == {
        "todo_status": "collected", "todo_list_count": 2, "todo_task_count": None,
        "todo_open_task_count": 9, "todo_default_open_task_count": 7, "todo_user_open_task_count": 2,
        "todo_tasks_capped": False}


def test_todo_statuses():
    assert transform_todo(resp("l", 404), {})["todo_status"] == "no_mailbox"
    assert transform_todo(resp("l", 403), {})["todo_status"] == "forbidden"
    assert transform_todo(resp("l", 500), {})["todo_status"] == "error"
    assert transform_todo(None, {})["todo_status"] == "error"
    # A list whose tasks could not be read is an error, never a lower count.
    lists = resp("l", 200, {"value": [{"id": "a"}]})
    assert transform_todo(lists, {"a": resp("t", 500)})["todo_status"] == "error"
    empty = transform_todo(resp("l", 200, {"value": []}), {})
    assert empty["todo_status"] == "collected" and empty["todo_open_task_count"] == 0


def test_requests_are_relative_and_selective():
    assert photo_request(U).url == f"/users/{U}/photo"
    assert lists_request(U).url == f"/users/{U}/todo/lists"  # $select answers 400 live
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
