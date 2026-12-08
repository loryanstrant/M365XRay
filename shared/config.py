"""Application configuration loaded from environment variables.

Secrets and connection details come from the environment (docker-compose,
Container Apps secrets). Graph credentials themselves are NOT stored here — they
live encrypted in the ``app_config`` table and are entered via the admin UI.
"""
from __future__ import annotations

import logging
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("shared.config")

#: Placeholder signing key. Acceptable on a developer machine, never in production.
DEFAULT_SECRET_KEY = "dev-insecure-change-me"
MIN_SECRET_KEY_LENGTH = 32
# A real Fernet key is 44 characters; the Azure template's default is 72. Anything
# shorter is hashed into a key by shared.crypto, which makes a guessable value
# exactly as strong as the guess.
MIN_FERNET_KEY_LENGTH = 32
_PLACEHOLDER_ADMIN_PASSWORDS = frozenset({"change-me", "changeme"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database ---------------------------------------------------------
    # Async SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@db:5432/m365xray
    database_url: str = Field(
        default="postgresql+psycopg://m365xray:m365xray@db:5432/m365xray",
        alias="DATABASE_URL",
    )

    # --- Security ---------------------------------------------------------
    # Signs session/JWT tokens for the password gate.
    secret_key: str = Field(default="dev-insecure-change-me", alias="SECRET_KEY")
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt the secrets entered in Settings,
    # such as the app-registration client secret.
    fernet_key: str = Field(default="", alias="FERNET_KEY")
    access_token_expire_minutes: int = Field(
        default=60 * 12, alias="ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    # Reverse proxies in front of the API that append the connecting address to
    # X-Forwarded-For (Azure Container Apps ingress, the bundled Caddy: 1). Sign-in
    # throttling reads the address that many entries from the RIGHT, because the
    # left-hand entries are supplied by the client and can be anything. Set 0 when
    # the API is reachable directly with no proxy, so the socket peer is used.
    trusted_proxy_hops: int = Field(default=1, ge=0, le=5, alias="TRUSTED_PROXY_HOPS")

    # Optional first-run admin bootstrap (created only if no users exist).
    admin_username: str | None = Field(default=None, alias="ADMIN_USERNAME")
    admin_password: str | None = Field(default=None, alias="ADMIN_PASSWORD")

    # --- App --------------------------------------------------------------
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    # Directory holding the built frontend bundle (served by the API in prod).
    frontend_dist: str = Field(default="frontend/dist", alias="FRONTEND_DIST")
    # External origin of this deployment, e.g. https://xray.contoso.com.
    # Only needed when running behind a proxy that does not set forwarded
    # headers; it determines the Entra redirect URI. Leave blank to infer.
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")

    # --- Collection tuning ------------------------------------------------
    # Concurrent Graph requests per client. Issue #5 makes this per API host.
    ingest_concurrency: int = Field(default=15, alias="INGEST_CONCURRENCY")

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @model_validator(mode="after")
    def _refuse_insecure_production(self) -> "Settings":
        """Fail closed: a production start with a guessable key is a mis-deployment.

        Anyone who knows SECRET_KEY can sign a token that says ``role: admin``, so
        running production on the published placeholder is equivalent to having no
        sign-in at all. Outside production the placeholder is allowed (with a
        warning) so ``docker compose up`` and the test suite keep working.
        """
        if not self.secret_key.strip():
            self.secret_key = DEFAULT_SECRET_KEY
        if not self.is_production:
            if self.secret_key == DEFAULT_SECRET_KEY:
                logger.warning(
                    "SECRET_KEY is the development placeholder. Fine locally; "
                    "never for a deployment other people can reach."
                )
            return self

        problems: list[str] = []
        if self.secret_key == DEFAULT_SECRET_KEY or len(self.secret_key) < MIN_SECRET_KEY_LENGTH:
            problems.append(
                f"SECRET_KEY must be a random value of at least {MIN_SECRET_KEY_LENGTH} "
                "characters (it signs every session; anyone who knows it can sign in "
                "as an administrator)"
            )
        if len(self.fernet_key.strip()) < MIN_FERNET_KEY_LENGTH:
            problems.append(
                f"FERNET_KEY must be a generated key of at least {MIN_FERNET_KEY_LENGTH} "
                "characters (it encrypts the app-registration client secret)"
            )
        if (self.admin_password or "").strip().lower() in _PLACEHOLDER_ADMIN_PASSWORDS:
            problems.append("ADMIN_PASSWORD is still the placeholder value")
        if problems:
            raise ValueError(
                "Refusing to start with APP_ENV=production: "
                + "; ".join(problems)
                + ". Generate values with: python -c \"import secrets; "
                "print(secrets.token_urlsafe(64))\""
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
