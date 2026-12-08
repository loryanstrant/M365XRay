"""Building a Graph client from the stored settings, and testing it.

The credentials live in ``app_config`` (client secret Fernet-encrypted) and are
entered in Settings, never in the environment. The test acquires a token, lists
the application permissions (``roles``) it actually carries, and checks them
per collector against the catalogue in ``shared.permissions``.
"""
from __future__ import annotations

from typing import Any

import jwt

from shared.config import settings
from shared.crypto import decrypt
from shared.models import AppConfig
from shared.permissions import collector_report
from worker.graph import GraphAuth, GraphClient


class NotConfiguredError(RuntimeError):
    """Raised when the Microsoft 365 connection has not been set up yet."""


def build_graph_client(config: AppConfig) -> GraphClient:
    """Construct a Graph client from stored (encrypted) credentials."""
    if not (config.tenant_id and config.client_id and config.client_secret_encrypted):
        raise NotConfiguredError("The Microsoft 365 connection is not fully set up yet.")
    secret = decrypt(config.client_secret_encrypted)
    auth = GraphAuth(config.tenant_id, config.client_id, secret)
    return GraphClient(auth, concurrency=settings.ingest_concurrency)


def token_roles(token: str) -> list[str]:
    """The application permissions in an access token, sorted.

    The token is not verified here: it came straight from Microsoft's token
    endpoint over TLS, and only its claims are read to report what was granted.
    """
    claims = jwt.decode(token, options={"verify_signature": False})
    roles = claims.get("roles") or []
    return sorted(str(r) for r in roles)


async def check_graph_connection(config: AppConfig) -> dict[str, Any]:
    """Acquire a token with the stored credentials and report its permissions.

    Never raises: failures are reported in the result.
    """
    result: dict[str, Any] = {
        "ok": False,
        "token_acquired": False,
        "roles": [],
        "detail": None,
        "collectors": [],
    }
    try:
        graph = build_graph_client(config)
    except NotConfiguredError as exc:
        result["detail"] = str(exc)
        return result
    try:
        token = await graph.acquire_token()
        result["token_acquired"] = True
        result["roles"] = token_roles(token)
        result["collectors"] = collector_report(result["roles"])
        result["ok"] = True
        if not result["roles"]:
            result["detail"] = (
                "Signed in, but the app registration has no application permissions "
                "with admin consent yet."
            )
    except Exception as exc:  # noqa: BLE001 - reported to caller
        result["detail"] = str(exc)
    finally:
        await graph.aclose()
    return result
