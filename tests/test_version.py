"""The version is stated in several places; they must agree (0.2.0 after phase 1)."""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from shared.version import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent


def test_phase_1_version():
    assert APP_VERSION == "0.2.0"


def test_every_copy_of_the_version_agrees():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == APP_VERSION
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == APP_VERSION
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == APP_VERSION
    assert lock["packages"][""]["version"] == APP_VERSION
    azure = (ROOT / "azure.yaml").read_text(encoding="utf-8")
    assert re.search(r"m365-xray@(\S+)", azure).group(1) == APP_VERSION
