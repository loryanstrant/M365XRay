"""Ask's model settings (issue #67): load, validate, save and test.

The settings live on the single ``app_config`` row (migration 0051). The API key is encrypted with
:mod:`shared.crypto` (Fernet, like the client secret) and is write-only: nothing here returns it, only whether
one is saved.

Rules (``docs/plan/ask.md``):

* Ask is **available** only when it is turned on and configured (endpoint, model and key). Every ``/ask`` route
  except ``/ask/status`` returns 404 otherwise.
* Turning it on is the admin's agreement to send question context to the model provider; no separate consent
  box. The admin and the time it was first turned on are recorded (``ask_consented_by`` / ``ask_consented_at``);
  turning it off clears them.
* The endpoint is stored as pasted, e.g. ``https://<resource>.openai.azure.com/openai/v1/responses`` or
  ``…/openai/responses?api-version=…``. :func:`responses_url` works out the URL each call goes to.
* A saved key is only ever sent to the host it was saved for: changing the endpoint's host needs the key to be
  entered again, and Test uses the saved key only against the saved host.
* Conversations are kept 7 to 365 days (default 90) after their last update.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from shared.crypto import CryptoError, decrypt, encrypt
from shared.models import AppConfig

EFFORTS: tuple[str, ...] = ("", "none", "minimal", "low", "medium", "high")
DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 7
MAX_RETENTION_DAYS = 365
TEST_PROMPT = "Reply with the single word OK."

PROVIDER_NOTE = (
    "Questions, and the X-Ray data Ask looks up to answer them, are sent to the language model configured by "
    "your administrator."
)

#: Hosts that take Azure's ``api-key`` header. Anything else gets ``Authorization: Bearer``.
_AZURE_HOST_SUFFIXES = (".openai.azure.com", ".cognitiveservices.azure.com")


class AskConfigError(ValueError):
    """A setting that can't be saved; the message says why (shown to the admin)."""


@dataclass(frozen=True)
class ModelConfig:
    """What one model call needs. Never serialised: it carries the decrypted key."""

    base_url: str
    model: str
    reasoning_effort: str
    api_key: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def clean_base_url(url: str | None) -> str:
    """An endpoint as pasted, kept whole (path and query): only spaces and a trailing slash are trimmed."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.path.endswith("/"):
        url = urlunsplit(parts._replace(path=parts.path.rstrip("/")))
    return url


def responses_url(url: str | None) -> str:
    """The URL a Responses API call goes to, from the endpoint as saved.

    * A path ending in ``/responses`` is used as is, with its query (``?api-version=…``).
    * An Azure OpenAI host with no path, or only ``/openai``, uses the v1 API: ``/openai/v1/responses`` (the
      un-versioned ``/openai/responses`` needs an ``api-version`` and answers 404 without one).
    * Anything else gets ``/responses`` added to its path, e.g. ``https://api.openai.com/v1``.
    """
    parts = urlsplit(clean_base_url(url))
    path = parts.path.rstrip("/")
    if path.endswith("/responses"):
        pass
    elif is_azure(url or "") and path in ("", "/openai"):
        path = "/openai/v1/responses"
    else:
        path = path + "/responses"
    return urlunsplit(parts._replace(path=path))


def host_of(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def is_azure(base_url: str) -> bool:
    host = host_of(base_url)
    return any(host.endswith(s) for s in _AZURE_HOST_SUFFIXES)


def auth_headers(base_url: str, api_key: str) -> dict[str, str]:
    """One auth header, chosen by host: ``api-key`` for Azure OpenAI, ``Authorization: Bearer`` otherwise."""
    headers = {"Content-Type": "application/json"}
    if is_azure(base_url):
        headers["api-key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def owner_key(user: Any) -> str:
    """The identity a conversation belongs to: the Entra object ID, or the local account's username."""
    oid = getattr(user, "oid", None)
    return oid.lower() if oid else f"local:{user.username}"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_base_url(url: str | None) -> str:
    url = clean_base_url(url)
    if not url:
        return ""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host or re.search(r"\s", url):
        raise AskConfigError(
            "The endpoint should be a URL such as https://<resource>.openai.azure.com/openai/v1/responses.")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in ("localhost", "127.0.0.1")):
        raise AskConfigError("The endpoint must start with https:// so the API key is never sent unencrypted.")
    return url


def validate_model(model: str | None) -> str:
    model = (model or "").strip()
    if len(model) > 120 or re.search(r"\s", model):
        raise AskConfigError("The model (deployment name) can't contain spaces or be longer than 120 characters.")
    return model


def validate_effort(effort: str | None) -> str:
    effort = (effort or "").strip().lower()
    if effort not in EFFORTS:
        raise AskConfigError(
            "Reasoning effort should be one of: " + ", ".join(e for e in EFFORTS if e) + ", or blank.")
    return effort


def validate_retention(days: int | None) -> int:
    if days is None:
        return DEFAULT_RETENTION_DAYS
    if not MIN_RETENTION_DAYS <= int(days) <= MAX_RETENTION_DAYS:
        raise AskConfigError(
            f"Keep conversations for {MIN_RETENTION_DAYS} to {MAX_RETENTION_DAYS} days.")
    return int(days)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def configured(cfg: AppConfig | None) -> bool:
    return bool(cfg and cfg.ask_base_url and cfg.ask_model and cfg.ask_api_key_encrypted)


def consented(cfg: AppConfig | None) -> bool:
    """Turning Ask on is the consent; kept for the status shape."""
    return bool(cfg and cfg.ask_enabled)


def available(cfg: AppConfig | None) -> bool:
    return bool(cfg and cfg.ask_enabled) and configured(cfg)


def retention_days(cfg: AppConfig | None) -> int:
    days = cfg.ask_retention_days if cfg is not None else None
    if not days:
        return DEFAULT_RETENTION_DAYS
    return max(MIN_RETENTION_DAYS, min(MAX_RETENTION_DAYS, int(days)))


def unavailable_reason(cfg: AppConfig | None) -> str | None:
    if available(cfg):
        return None
    if not (cfg and cfg.ask_enabled):
        return "An administrator hasn't turned on Ask."
    # Turned on but not (or no longer) fully configured.
    return "Ask isn't set up yet: an administrator needs to enter a model endpoint, model and API key."


def status_view(cfg: AppConfig | None) -> dict[str, Any]:
    """``GET /ask/status``: the same for every signed-in user."""
    return {
        "enabled": bool(cfg and cfg.ask_enabled),
        "configured": configured(cfg),
        "consented": consented(cfg),
        "available": available(cfg),
        "reason": unavailable_reason(cfg),
        "retention_days": retention_days(cfg),
        "model": (cfg.ask_model or None) if cfg else None,
        "provider_note": PROVIDER_NOTE,
    }


def admin_view(cfg: AppConfig | None) -> dict[str, Any]:
    """``GET /admin/ask/config``. Never the key: only whether one is saved."""
    return {
        "enabled": bool(cfg and cfg.ask_enabled),
        "base_url": (cfg.ask_base_url or "") if cfg else "",
        "model": (cfg.ask_model or "") if cfg else "",
        "reasoning_effort": (cfg.ask_reasoning_effort or "") if cfg else "",
        "has_api_key": bool(cfg and cfg.ask_api_key_encrypted),
        "consented_at": _iso(cfg.ask_consented_at) if cfg else None,
        "consented_by": cfg.ask_consented_by if cfg else None,
        "retention_days": retention_days(cfg),
        "efforts": list(EFFORTS),
    }


def saved_key(cfg: AppConfig | None) -> str | None:
    if not (cfg and cfg.ask_api_key_encrypted):
        return None
    try:
        return decrypt(cfg.ask_api_key_encrypted)
    except CryptoError:
        return None


def model_config(cfg: AppConfig | None) -> ModelConfig | None:
    """The settings one model call needs, or None when Ask isn't available or the key can't be read."""
    if not available(cfg):
        return None
    key = saved_key(cfg)
    if not key:
        return None
    return ModelConfig(base_url=clean_base_url(cfg.ask_base_url), model=cfg.ask_model or "",
                       reasoning_effort=cfg.ask_reasoning_effort or "", api_key=key)


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------
def apply(
    cfg: AppConfig,
    *,
    enabled: bool,
    base_url: str | None,
    model: str | None,
    reasoning_effort: str | None,
    api_key: str | None,
    consent: bool | None = None,
    retention: int | None,
    username: str,
    now: datetime | None = None,
) -> None:
    """Validate and write the settings onto ``cfg`` (not committed). Raises :class:`AskConfigError`.

    ``api_key``: None keeps the saved key, "" clears it, anything else replaces it. ``consent`` is ignored (turning
    Ask on is the consent); it is accepted so older clients still save.
    """
    now = now or datetime.now(timezone.utc)
    url = validate_base_url(base_url)
    name = validate_model(model)
    effort = validate_effort(reasoning_effort)
    keep_days = validate_retention(retention if retention is not None else retention_days(cfg))

    new_key = api_key.strip() if isinstance(api_key, str) else None
    old_host = host_of(cfg.ask_base_url)
    if new_key is None and cfg.ask_api_key_encrypted and old_host and url and host_of(url) != old_host:
        raise AskConfigError("Enter the API key again when you change the endpoint's host.")
    has_key = bool(new_key) if new_key is not None else bool(cfg.ask_api_key_encrypted)

    if enabled:
        missing = [label for label, ok in (("an endpoint", url), ("a model", name), ("an API key", has_key)) if not ok]
        if missing:
            raise AskConfigError("To turn Ask on, enter " + _and(missing) + ".")

    cfg.ask_base_url = url or None
    cfg.ask_model = name or None
    cfg.ask_reasoning_effort = effort or None
    if new_key is not None:
        cfg.ask_api_key_encrypted = encrypt(new_key) if new_key else None
    if enabled:
        if cfg.ask_consented_at is None:
            cfg.ask_consented_at = now
            cfg.ask_consented_by = username
    else:
        cfg.ask_consented_at = None
        cfg.ask_consented_by = None
    cfg.ask_enabled = bool(enabled)
    cfg.ask_retention_days = keep_days


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------
def key_for_test(cfg: AppConfig | None, base_url: str, api_key: str | None) -> str | None:
    """The key a Test uses: the one given, else the saved one but only against the saved host."""
    if api_key and api_key.strip():
        return api_key.strip()
    if cfg is not None and host_of(base_url) and host_of(base_url) == host_of(cfg.ask_base_url):
        return saved_key(cfg)
    return None


async def run_test(base_url: str, model: str, effort: str, api_key: str | None,
                   *, timeout: float = 60, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """One small Responses API call with these values: ``{ok, message, seconds}``."""
    try:
        base_url, model, effort = validate_base_url(base_url), validate_model(model), validate_effort(effort)
    except AskConfigError as exc:
        return {"ok": False, "message": str(exc), "seconds": None}
    if not (base_url and model and api_key):
        return {"ok": False, "message": "Needs an endpoint, a model and an API key.", "seconds": None}
    body: dict[str, Any] = {"model": model, "input": TEST_PROMPT, "max_output_tokens": 400}
    if effort:
        body["reasoning"] = {"effort": effort}
    headers = auth_headers(base_url, api_key)
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as http:
            r = await http.post(responses_url(base_url), headers=headers, json=body)
            if r.status_code == 400 and "reasoning" in r.text and "reasoning" in body:
                body.pop("reasoning", None)
                r = await http.post(responses_url(base_url), headers=headers, json=body)
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Couldn't reach the endpoint: {type(exc).__name__}.", "seconds": None}
    seconds = round(time.monotonic() - started, 1)
    if r.status_code >= 400:
        try:
            detail = (r.json().get("error") or {}).get("message") or r.text
        except ValueError:
            detail = r.text
        return {"ok": False, "message": f"HTTP {r.status_code}: {str(detail)[:300]}", "seconds": seconds}
    note = "" if not effort or "reasoning" in body else (
        f" It doesn't accept reasoning effort '{effort}', so calls go without it.")
    return {"ok": True, "message": f"{model} answered in {seconds}s.{note}", "seconds": seconds}


__all__ = [
    "AskConfigError", "DEFAULT_RETENTION_DAYS", "EFFORTS", "ModelConfig", "PROVIDER_NOTE", "admin_view", "apply",
    "auth_headers", "available", "clean_base_url", "responses_url", "configured", "consented", "is_azure", "model_config",
    "owner_key", "retention_days", "run_test", "saved_key", "status_view", "key_for_test", "unavailable_reason",
]
