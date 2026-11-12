from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.config import Settings

ROOT = Path(__file__).resolve().parents[2]

PASADAS_SIN_VALOR = {
    "GITHUB_TOKEN",
    "MCP_INIT_TIMEOUT_SECONDS",
    "MCP_READ_TIMEOUT_SECONDS",
    "MARKDOWN_TIMEOUT_SECONDS",
    "MARKDOWN_MAX_WORKERS",
    "MARKDOWN_MAX_HTML_CHARS",
    "DOCUMENT_TIMEOUT_SECONDS",
    "LOG_LEVEL",
}


def _app_environment() -> dict[str, object]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    env = compose["services"]["app"]["environment"]
    assert isinstance(env, dict)
    return env


def test_every_env_example_setting_reaches_app_container():
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", env_example, flags=re.MULTILINE))
    assert documented

    passed = set(_app_environment())
    missing = sorted(documented - passed)
    assert not missing, f"docker-compose.yml no pasa al contenedor app: {missing}"


def test_passthrough_settings_have_no_duplicate_default_and_exist_in_settings():
    env = _app_environment()
    without_value = {name for name, value in env.items() if value is None}
    assert without_value == PASADAS_SIN_VALOR
    assert PASADAS_SIN_VALOR <= set(Settings.model_fields)

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    image_vars = set(re.findall(r"\b([A-Z][A-Z0-9_]*)=", dockerfile))
    assert not (image_vars & without_value)


def test_settings_accepts_empty_and_custom_conversion_env_vars(monkeypatch):
    for name in PASADAS_SIN_VALOR:
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(_env_file=None)

    for name in PASADAS_SIN_VALOR:
        monkeypatch.setenv(name, "")
    from_empty = Settings(_env_file=None)
    assert from_empty == defaults
    assert from_empty.GITHUB_TOKEN is None

    monkeypatch.setenv("MARKDOWN_TIMEOUT_SECONDS", "25")
    monkeypatch.setenv("MARKDOWN_MAX_WORKERS", "4")
    monkeypatch.setenv("MARKDOWN_MAX_HTML_CHARS", "500000")
    monkeypatch.setenv("DOCUMENT_TIMEOUT_SECONDS", "15")
    monkeypatch.setenv("MCP_INIT_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("MCP_READ_TIMEOUT_SECONDS", "180")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    custom = Settings(_env_file=None)
    assert custom.MARKDOWN_TIMEOUT_SECONDS == 25.0
    assert custom.MARKDOWN_MAX_WORKERS == 4
    assert custom.MARKDOWN_MAX_HTML_CHARS == 500_000
    assert custom.DOCUMENT_TIMEOUT_SECONDS == 15.0
    assert custom.MCP_INIT_TIMEOUT_SECONDS == 45.0
    assert custom.MCP_READ_TIMEOUT_SECONDS == 180.0
    assert custom.LOG_LEVEL == "DEBUG"
