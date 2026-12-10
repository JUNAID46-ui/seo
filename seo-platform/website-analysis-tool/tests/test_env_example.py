"""Regression test for P1-04: .env.example must document the Google key.

The NAP consistency check silently skips (status "skipped_no_key") when no
Google key is configured, so the key has to be discoverable from the setup
docs. No key value and no network are needed here.
"""
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings  # noqa: E402
from integrations import google_listings as gl  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = ROOT / ".env.example"


def _env_example_text():
    return ENV_EXAMPLE.read_text(encoding="utf-8")


def test_env_example_documents_google_api_key():
    """GOOGLE_API_KEY is listed as an empty placeholder, with a NAP note."""
    text = _env_example_text()
    # Empty placeholder only — never a real key value.
    assert re.search(r"^GOOGLE_API_KEY=\s*$", text, re.M)
    assert "Knowledge Graph" in text and "Places" in text
    assert "NAP" in text


def test_env_example_documents_kg_api_key():
    """KG_API_KEY is listed too — config.py reads it as a separate variable."""
    text = _env_example_text()
    assert re.search(r"^KG_API_KEY=\s*$", text, re.M)


def test_settings_load_with_empty_keys():
    """config.py loads with all Google keys empty (no crash)."""
    s = Settings(_env_file=None, google_api_key="", kg_api_key="", psi_api_key="")
    assert s.google_api_key == ""
    assert s.kg_api_key == ""
    assert s.psi_api_key == ""


def test_google_key_fallback_order(monkeypatch):
    """Fallback chain: GOOGLE_API_KEY, then KG_API_KEY, then PSI_API_KEY."""
    monkeypatch.setattr(gl.settings, "google_api_key", "")
    monkeypatch.setattr(gl.settings, "kg_api_key", "kg-key")
    monkeypatch.setattr(gl.settings, "psi_api_key", "psi-key")
    assert gl.google_key() == "kg-key"
    monkeypatch.setattr(gl.settings, "kg_api_key", "")
    assert gl.google_key() == "psi-key"
    monkeypatch.setattr(gl.settings, "google_api_key", "google-key")
    assert gl.google_key() == "google-key"


def test_nap_skips_quietly_without_key(monkeypatch):
    """With no key anywhere, the NAP path reports skipped_no_key, no API call."""
    monkeypatch.setattr(gl.settings, "google_api_key", "")
    monkeypatch.setattr(gl.settings, "kg_api_key", "")
    monkeypatch.setattr(gl.settings, "psi_api_key", "")
    assert gl.google_key() == ""
    ctx = SimpleNamespace(site=SimpleNamespace(id=1, domain="example.com"))
    # Session is never touched on the no-key path, so a stub suffices.
    session = SimpleNamespace(get=lambda *a: pytest.fail("no DB access without a key"))
    assert gl.get_listing(session, ctx) == {"status": "skipped_no_key"}
