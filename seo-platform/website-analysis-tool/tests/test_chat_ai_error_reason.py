"""A failed AI call must say WHY (bad key, missing model, quota) instead of a
bare "AI call failed", and must never echo the key. The provider is faked
with httpx.MockTransport-style responses: no key and no network are needed."""
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import chat  # noqa: E402


def _resp(code, payload):
    req = httpx.Request("POST", "http://ai.local/v1/chat/completions")
    return httpx.Response(code, json=payload, request=req)


@pytest.mark.parametrize("code,hint", [
    (401, "AI_API_KEY"),
    (404, "was not found"),
    (429, "quota"),
    (503, "having problems"),
])
def test_http_error_reason_is_kept_and_key_is_hidden(monkeypatch, code, hint):
    monkeypatch.setattr(chat.settings, "ai_api_key", "secret-key-123")
    payload = {"error": {"code": code, "message": "Provider says no for secret-key-123"}}
    monkeypatch.setattr(chat.httpx, "post", lambda *a, **k: _resp(code, payload))
    assert chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"}) is None
    err = chat.last_ai_error()
    assert f"HTTP {code}" in err and hint in err and "Provider says no" in err
    assert "secret-key-123" not in err
    note = chat._fallback_note()
    assert note.startswith("AI call failed: ") and f"HTTP {code}" in note


def test_gemini_list_shaped_error_body(monkeypatch):
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    payload = [{"error": {"code": 400, "message": "API key not valid."}}]
    monkeypatch.setattr(chat.httpx, "post", lambda *a, **k: _resp(400, payload))
    chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"})
    assert "API key not valid." in chat.last_ai_error()


def test_timeout_and_connect_errors(monkeypatch):
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")

    def slow(*a, **k):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(chat.httpx, "post", slow)
    chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"})
    assert "did not answer in time" in chat.last_ai_error()

    def down(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(chat.httpx, "post", down)
    chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"})
    assert "AI_API_URL" in chat.last_ai_error()


def test_success_clears_the_previous_error(monkeypatch):
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    monkeypatch.setattr(chat.httpx, "post", lambda *a, **k: _resp(429, {"error": {"message": "q"}}))
    chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"})
    assert chat.last_ai_error()
    ok = {"choices": [{"message": {"content": "fine"}}]}
    monkeypatch.setattr(chat.httpx, "post", lambda *a, **k: _resp(200, ok))
    assert chat._call_model("http://ai.local/v1/chat/completions", {"model": "m"}) == "fine"
    assert chat.last_ai_error() is None


def test_no_note_when_ai_is_not_configured(monkeypatch):
    monkeypatch.setattr(chat.settings, "ai_api_key", "")
    assert chat._fallback_note() is None
