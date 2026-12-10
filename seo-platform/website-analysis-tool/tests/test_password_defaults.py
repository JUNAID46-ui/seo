"""Weak default passwords: no default Postgres password anywhere.

- config.py must not default DATABASE_URL to a URL with the weak
  password wat/wat: Settings() fails fast with a clear error when
  DATABASE_URL is missing (tests/conftest.py sets a dummy value for
  the suite itself; nothing in the suite connects to it).
- docker-compose.yml must require POSTGRES_PASSWORD from .env with no
  default (${POSTGRES_PASSWORD:?message}) and must not contain a
  default password anywhere.
- .env.example documents WAT_API_TOKEN, ALLOW_PRIVATE_CRAWL and the
  Postgres password instruction, with no real or default password.
"""
import re
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def test_settings_fails_fast_without_database_url(monkeypatch):
    """No DATABASE_URL anywhere -> a clear error, not a silent default."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None)
    assert "database_url" in str(exc.value)
    assert "Field required" in str(exc.value)


def test_settings_accepts_an_explicit_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    s = Settings(_env_file=None, database_url="postgresql+psycopg://wat:secret@localhost:5432/wat")
    assert s.database_url == "postgresql+psycopg://wat:secret@localhost:5432/wat"


def test_config_has_no_default_password():
    text = (ROOT / "config.py").read_text(encoding="utf-8")
    assert "wat:wat" not in text
    assert "POSTGRES_PASSWORD" not in text  # the password lives in .env, not in code


def test_compose_requires_postgres_password_with_no_default():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "wat:wat" not in text
    assert "POSTGRES_PASSWORD: wat" not in text
    assert "${POSTGRES_PASSWORD:?" in text
    parsed = yaml.safe_load(text)
    pg = parsed["services"]["postgres"]["environment"]
    assert pg["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?"), pg["POSTGRES_PASSWORD"]
    # The API/worker DATABASE_URLs take the password from the same env
    # var, never from a literal.
    for svc in ("api", "worker", "wat-beat"):
        url = parsed["services"][svc]["environment"]["DATABASE_URL"]
        assert "${POSTGRES_PASSWORD}" in url, (svc, url)
        assert "wat:wat" not in url
    # The dashboard gets the API token as a server-side env var only.
    dash = parsed["services"]["dashboard"]["environment"]
    assert dash["WAT_API_TOKEN"].startswith("${WAT_API_TOKEN:?"), dash["WAT_API_TOKEN"]
    assert "NEXT_PUBLIC_API_TOKEN" not in text


def test_env_example_documents_token_private_crawl_and_password():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "wat:wat" not in text
    assert re.search(r"^WAT_API_TOKEN=$", text, re.M), text
    assert "openssl rand -hex 32" in text
    assert re.search(r"^ALLOW_PRIVATE_CRAWL=false$", text, re.M), text
    assert re.search(r"^POSTGRES_PASSWORD=$", text, re.M), text
    assert "CHANGE_ME" in text
