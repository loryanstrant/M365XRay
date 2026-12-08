"""A developer's local `.env` must not change what the tests see.

``shared.config.Settings`` reads `.env` from the working directory, which is the
repository root when you run ``pytest`` locally. Before ``tests/conftest.py``
pinned the environment, a `.env` with, say, ``TRUSTED_PROXY_HOPS=2`` or
``APP_ENV=production`` made tests pass in CI and fail on one laptop (or the
other way round).
"""
from __future__ import annotations

import os

from shared.config import Settings, settings

import conftest


def test_suite_environment_is_pinned():
    for name, value in conftest.TEST_ENV.items():
        assert os.environ[name] == value, name
    assert settings.app_env == "development"
    assert settings.trusted_proxy_hops == 1
    assert settings.database_url.startswith("sqlite+aiosqlite:///")
    assert not settings.admin_username and not settings.admin_password


def test_settings_at_start_came_from_the_environment_only():
    # Whatever is in the repository's `.env` (if anything), the singleton the app
    # was built with matches settings read with no `.env` at all.
    assert conftest.SETTINGS_AT_START == Settings(_env_file=None).model_dump()


def test_a_stray_dotenv_does_not_leak(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "APP_ENV=production\n"
        "SECRET_KEY=leaked-from-dotenv\n"
        "TRUSTED_PROXY_HOPS=4\n"
        "ADMIN_USERNAME=leaky\n"
        "ADMIN_PASSWORD=change-me\n"
        "INGEST_CONCURRENCY=99\n"
        "LOG_LEVEL=DEBUG\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    # Unset in the environment, so only the `.env` file could supply it.
    monkeypatch.delenv("INGEST_CONCURRENCY", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    s = Settings()

    assert s.app_env == "development"
    assert s.secret_key == conftest.TEST_ENV["SECRET_KEY"]
    assert s.trusted_proxy_hops == 1
    assert s.admin_username == "" and s.admin_password == ""
    assert s.ingest_concurrency == 15  # the default, not the file's 99
    assert s.log_level == "INFO"

    # Control: the file is readable, so the absence above is the guard working.
    explicit = Settings(_env_file=".env")
    assert explicit.ingest_concurrency == 99
    assert explicit.app_env == "development"  # pinned env vars still win
