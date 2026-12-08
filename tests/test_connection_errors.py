"""Testing the Microsoft 365 connection: never raises, always explains.

``worker.connection`` is imported as a module rather than ``from ... import
check_graph_connection``: a bare name starting with ``test_`` in a test module
would be collected by pytest as a test.
"""
from __future__ import annotations

import jwt
import pytest

from api.routers import admin
from shared.crypto import encrypt
from shared.models import AppConfig
from worker import connection


def _unsigned_token(claims: dict) -> str:
    return jwt.encode(claims, key="", algorithm="none")


def test_token_roles_reads_the_roles_claim_sorted():
    token = _unsigned_token({"roles": ["User.Read.All", "Directory.Read.All", "Group.Read.All"]})
    assert connection.token_roles(token) == [
        "Directory.Read.All",
        "Group.Read.All",
        "User.Read.All",
    ]


def test_token_roles_is_empty_without_a_roles_claim():
    assert connection.token_roles(_unsigned_token({"aud": "https://graph.microsoft.com"})) == []


@pytest.mark.asyncio
async def test_an_empty_config_reports_not_configured():
    result = await connection.check_graph_connection(AppConfig(id=1))
    assert result["ok"] is False
    assert result["token_acquired"] is False
    assert result["roles"] == []
    assert "not fully set up" in result["detail"]


def test_build_graph_client_refuses_an_incomplete_config():
    with pytest.raises(connection.NotConfiguredError):
        connection.build_graph_client(AppConfig(id=1, tenant_id="t", client_id="c"))


class _FakeGraph:
    def __init__(self, token: str | None = None, error: Exception | None = None) -> None:
        self._token, self._error = token, error
        self.closed = False

    async def acquire_token(self) -> str:
        if self._error:
            raise self._error
        return self._token

    async def aclose(self) -> None:
        self.closed = True


def _configured() -> AppConfig:
    return AppConfig(id=1, tenant_id="t", client_id="c", client_secret_encrypted=encrypt("s"))


@pytest.mark.asyncio
async def test_a_token_with_roles_is_reported_ok(monkeypatch):
    fake = _FakeGraph(token=_unsigned_token({"roles": ["User.Read.All"]}))
    monkeypatch.setattr(connection, "build_graph_client", lambda cfg: fake)
    result = await connection.check_graph_connection(_configured())
    assert {k: result[k] for k in ("ok", "token_acquired", "roles", "detail")} == {
        "ok": True,
        "token_acquired": True,
        "roles": ["User.Read.All"],
        "detail": None,
    }
    guests = next(c for c in result["collectors"] if c["collector_id"] == "entra.guests")
    assert guests["ready"] is True
    assert fake.closed


@pytest.mark.asyncio
async def test_a_token_without_roles_says_consent_is_missing(monkeypatch):
    fake = _FakeGraph(token=_unsigned_token({}))
    monkeypatch.setattr(connection, "build_graph_client", lambda cfg: fake)
    result = await connection.check_graph_connection(_configured())
    assert result["ok"] is True and result["roles"] == []
    assert "admin consent" in result["detail"]


@pytest.mark.asyncio
async def test_a_failed_token_request_is_reported_not_raised(monkeypatch):
    fake = _FakeGraph(error=RuntimeError("AADSTS7000215: Invalid client secret"))
    monkeypatch.setattr(connection, "build_graph_client", lambda cfg: fake)
    result = await connection.check_graph_connection(_configured())
    assert result["ok"] is False and result["token_acquired"] is False
    assert "AADSTS7000215" in result["detail"]
    assert fake.closed


@pytest.mark.asyncio
async def test_unknown_tenant_is_reported_not_raised(session, monkeypatch):
    session.add(AppConfig(id=1, tenant_id="nope", client_id="c", client_secret_encrypted=encrypt("s")))
    await session.commit()

    async def boom(cfg):
        raise ValueError("Unable to get authority configuration")

    monkeypatch.setattr(admin, "check_graph_connection", boom)
    out = await admin.test_connection(session=session)
    assert out.ok is False and "Tenant ID" in out.detail


@pytest.mark.asyncio
async def test_the_endpoint_passes_the_result_shape_through(session, monkeypatch):
    session.add(_configured())
    await session.commit()

    async def ok(cfg):
        return {"ok": True, "token_acquired": True, "roles": ["Sites.Read.All"], "detail": None}

    monkeypatch.setattr(admin, "check_graph_connection", ok)
    out = await admin.test_connection(session=session)
    assert out.ok is True and out.token_acquired is True and out.roles == ["Sites.Read.All"]


@pytest.mark.asyncio
async def test_the_endpoint_without_any_config_row_says_so(session):
    out = await admin.test_connection(session=session)
    assert out.ok is False and out.token_acquired is False and out.roles == []
    assert "not set up" in out.detail
