"""Pure transforms of ``groups.planner``: task summary, plan rows and batch outcomes."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from worker.collectors.groups_planner import (
    parse_time,
    read_plan_details,
    read_plan_lists,
    summarise_tasks,
    transform_plan,
)
from worker.graph import BatchResponse

PAYLOADS = Path(__file__).parent / "payloads" / "planner"
G = "aaaaaaaa-0000-4000-8000-000000000001"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def resp(status: int, body) -> BatchResponse:
    return BatchResponse(id="x", status=status, headers={}, body=body)


def test_parse_time_handles_z_fractions_and_junk():
    assert parse_time("2026-02-01T09:00:00.123Z") == datetime(2026, 2, 1, 9, 0, 0, 123000, tzinfo=timezone.utc)
    assert parse_time(None) is None and parse_time("nonsense") is None and parse_time("") is None


def test_summarise_tasks_counts_open_and_newest():
    out = summarise_tasks(load("tasks_basic")["value"])
    assert out["task_count"] == 3 and out["open_task_count"] == 2
    assert out["last_task_created"] == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)


def test_summarise_tasks_empty_and_missing_percent():
    assert summarise_tasks([]) == {"task_count": 0, "open_task_count": 0, "last_task_created": None}
    out = summarise_tasks([{"id": "a"}, "junk", {"id": "b", "percentComplete": 100}])
    assert out["task_count"] == 2 and out["open_task_count"] == 1 and out["last_task_created"] is None


def test_transform_plan_builds_a_row():
    plan = load("plans_two")["value"][0]
    row = transform_plan(G, plan, buckets=load("buckets_three")["value"],
                         tasks=load("tasks_basic")["value"], now=NOW)
    assert row["id"] == "plan-0000000000000000000000001" and row["group_id"] == G
    assert row["title"] == "Launch checklist"
    assert (row["bucket_count"], row["task_count"], row["open_task_count"]) == (3, 3, 2)
    assert row["tasks_truncated"] is False and row["counts_collected_at"] == NOW
    assert row["raw_json"] == {"id": plan["id"]}


def test_transform_plan_without_id_or_lists():
    assert transform_plan(G, {"title": "x"}, buckets=[], tasks=[]) is None
    row = transform_plan(G, {"id": "p"}, buckets=None, tasks=None, truncated=True)
    assert row["bucket_count"] == 0 and row["task_count"] == 0 and row["tasks_truncated"] is True


def test_read_plan_lists_sorts_outcomes():
    out = read_plan_lists(["g1", "g2", "g3", "g4", "g5"], {
        "g1": resp(200, load("plans_two")),
        "g2": resp(200, load("plans_empty")),
        "g3": resp(404, load("error_not_found")),
        "g4": resp(403, load("error_forbidden")),
        "g5": resp(200, {"value": [{"id": "z"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/x"}),
    })
    assert len(out.plans["g1"]) == 2 and out.plans["g2"] == []
    assert out.gone == {"g3"} and out.forbidden is True
    assert out.errors[0].startswith("g4: 403") and "Authorization_RequestDenied" in out.errors[0]
    assert "g5" in out.more


def test_read_plan_lists_reports_missing_response():
    assert read_plan_lists(["g1"], {}).errors == ["g1: no response"]


def test_read_plan_details_pairs_buckets_and_tasks():
    details, more = read_plan_details(["p1", "p2", "p3"], {
        "b:p1": resp(200, load("buckets_three")), "t:p1": resp(200, load("tasks_basic")),
        "b:p2": resp(200, load("buckets_one")), "t:p2": resp(200, load("tasks_paged_1")),
        "b:p3": resp(200, load("buckets_one")), "t:p3": resp(500, {"error": {"code": "boom"}}),
    })
    assert len(details["p1"].buckets) == 3 and len(details["p1"].tasks) == 3 and details["p1"].error is None
    assert "p2" in more and "skiptoken=page2" in more["p2"]
    assert details["p3"].error == "p3: tasks 500 boom"
