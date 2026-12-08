"""Test doubles and payload loading for the collector framework tests (issue #5).

The JSON files beside this module are synthetic Graph responses (fictional
Contoso data), shaped like the Microsoft Learn examples for paging, JSON
batching, delta query and throttling. No real network is used: every Graph
call goes through ``httpx.MockTransport``.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jwt

from worker.graph import GraphClient

_HERE = Path(__file__).parent


def load(name: str) -> Any:
    """A payload from this folder, by file name without ``.json``."""
    return json.loads((_HERE / f"{name}.json").read_text(encoding="utf-8"))


def unsigned_token(roles: list[str]) -> str:
    return jwt.encode({"aud": "https://graph.microsoft.com", "roles": roles}, key="", algorithm="none")


class FakeAuth:
    """Stands in for ``GraphAuth``: hands out an unsigned token with ``roles``."""

    def __init__(self, roles: list[str] | None = None) -> None:
        self.roles = roles or []
        self.calls = 0

    async def token(self, scopes: list[str] | None = None) -> str:
        self.calls += 1
        return unsigned_token(self.roles)


class Sleeps:
    """Records requested sleeps instead of sleeping."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    roles: list[str] | None = None,
    sleeps: Sleeps | None = None,
    **kwargs: Any,
) -> GraphClient:
    return GraphClient(
        FakeAuth(roles),
        transport=httpx.MockTransport(handler),
        sleep=sleeps or Sleeps(),
        **kwargs,
    )


def json_response(status: int, body: Any = None, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body if body is not None else {}, headers=headers or {})
