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
        from worker.collectors import load_collectors

        built = {spec.id for spec in load_collectors().all()}
        result["collectors"] = collector_report(result["roles"], only=built)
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


# ---------------------------------------------------------------------------
# Power Platform (optional source, issue #49/#50)
# ---------------------------------------------------------------------------
from worker import powerplatform_client as _pp  # noqa: E402

POWER_PLATFORM_API_APP_ID = _pp.API_APP_ID


def powerplatform_problem(status: int | None, message: str = "") -> str:
    """What a refusal from the Power Platform API means, and the fix, in plain words."""
    if status in (401, 403):
        return _pp.refusal_reason(message)
    if status == 404:
        return "Power Platform couldn't find that (the environment may have no Dataverse database)."
    return f"Power Platform returned an error ({status}): {message[:200]}" if status else message[:200]


async def check_powerplatform_connection(config: AppConfig) -> dict[str, Any]:
    """Test the Power Platform route and say exactly what is missing.

    Steps, in order, each ``{"name", "ok", "detail"}``: Settings switch, a token
    for ``api.powerplatform.com``, listing environments, then listing apps and
    cloud flows in the first environment. Never raises.
    """
    from worker.graph import GraphError

    steps: list[dict[str, Any]] = []
    result: dict[str, Any] = {"ok": False, "enabled": bool(getattr(config, "powerplatform_enabled", False)),
                              "steps": steps, "detail": None}

    def step(name: str, ok: bool, detail: str | None = None) -> bool:
        steps.append({"name": name, "ok": ok, "detail": detail})
        return ok

    step("Switched on in Settings", result["enabled"],
         None if result["enabled"] else "Power Platform is off. Turn it on in Settings so the collectors run.")
    try:
        graph = build_graph_client(config)
    except NotConfiguredError as exc:
        step("Microsoft 365 connection", False, str(exc))
        result["detail"] = str(exc)
        return result
    try:
        try:
            await graph._auth.token(_pp.HOST_SCOPES[_pp.BAP_HOST if _pp.ROUTE == "admin" else _pp.HOST])
        except Exception as exc:  # noqa: BLE001 - reported to caller
            text = str(exc)
            hint = (
                f" The tenant has no Power Platform API service principal yet: create it with "
                f"'az ad sp create --id {POWER_PLATFORM_API_APP_ID}'."
                if "AADSTS500011" in text or "AADSTS650052" in text else ""
            )
            step("Token for Power Platform", False, text[:300] + hint)
            result["detail"] = "No token could be issued for Power Platform."
            return result
        step("Token for Power Platform", True)

        try:
            envs = await graph.request(_pp.environments_url(top=1))
        except GraphError as exc:
            step("List environments", False, powerplatform_problem(exc.status, str(exc)))
            result["detail"] = steps[-1]["detail"]
            return result
        values = [e for e in (envs.get("value") or []) if isinstance(e, dict)]
        step("List environments", True, f"{len(values)} environment(s) visible." if values else "No environments returned.")
        from worker.collectors.powerplatform import transform_environment

        first = transform_environment(values[0]) if values else None
        if first:
            env = first["id"]
            for name, url in (("List Power Apps", _pp.apps_url(env, top=1)),
                              ("List cloud flows", _pp.flows_url(env)),
                              ("List connections", _pp.connections_url(env))):
                try:
                    await graph.request(url)
                    step(name, True)
                except GraphError as exc:
                    step(name, exc.status == 404, powerplatform_problem(exc.status, str(exc)))
        result["ok"] = all(s["ok"] for s in steps if s["name"] != "Switched on in Settings")
        result["detail"] = "Power Platform is reachable." if result["ok"] else next(
            (s["detail"] for s in steps if not s["ok"] and s["detail"]), None)
        return result
    finally:
        await graph.aclose()
