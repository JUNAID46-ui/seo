"""App settings edited in the dashboard (Settings page), stored in the
``app_settings`` table and layered over .env.

``effective(name)`` is what the rest of the code reads: the value saved in
the dashboard when there is one, otherwise the .env value (config.settings),
otherwise the schema default. The table is read through a small in-process
cache (refreshed every CACHE_TTL_S seconds, and at once in the process that
saves), so a key pasted in the Settings page works without editing files
or restarting anything.

Secrets (AI keys, SMTP password, WhatsApp token, service account JSON) are
write-only through the API: GET returns ``{"set": true, "hint": "...wxyz"}``
and never the value.
"""
from __future__ import annotations

import os
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from db.models import AppSetting
from db.session import SessionLocal

CACHE_TTL_S = 10

# name -> (type, default, secret, label). Types: str, int, bool, choice:<a|b>.
SCHEMA: dict[str, tuple[str, object, bool, str]] = {
    # AI (dashboard chat, AI review, AI fixes, AI visibility)
    "ai_api_url": ("str", "https://generativelanguage.googleapis.com/v1beta/openai/", False, "AI API URL (OpenAI-compatible)"),
    "ai_api_key": ("str", "", True, "AI API key"),
    "ai_api_model": ("str", "", False, "AI model"),
    "ai_tools": ("bool", True, False, "Let the AI look up crawl data itself (tool calling)"),
    # AI visibility engines (optional)
    "openai_api_key": ("str", "", True, "OpenAI key (ChatGPT visibility)"),
    "openai_model": ("str", "gpt-4o-mini", False, "OpenAI model"),
    "perplexity_api_key": ("str", "", True, "Perplexity key"),
    "serpapi_key": ("str", "", True, "SerpApi key (Google AI Overview)"),
    # Google data
    "google_service_account": ("str", "", True, "Google service account JSON (Search Console + GA4)"),
    # Branding (white-label reports)
    "agency_name": ("str", "", False, "Agency name"),
    "brand_color": ("str", "#1f4fd1", False, "Brand colour"),
    "logo_data_url": ("str", "", False, "Logo"),
    "report_language": ("choice:en|ur", "en", False, "Report language"),
    # Alerts
    "alert_emails": ("str", "", False, "Alert emails (comma separated)"),
    "smtp_host": ("str", "", False, "SMTP host"),
    "smtp_port": ("int", 587, False, "SMTP port"),
    "smtp_user": ("str", "", False, "SMTP user"),
    "smtp_password": ("str", "", True, "SMTP password"),
    "smtp_from": ("str", "", False, "From address"),
    "smtp_tls": ("bool", True, False, "Use STARTTLS"),
    "whatsapp_provider": ("choice:none|twilio|meta", "none", False, "WhatsApp provider"),
    "whatsapp_token": ("str", "", True, "WhatsApp token (Twilio auth token or Meta access token)"),
    "twilio_account_sid": ("str", "", False, "Twilio account SID"),
    "whatsapp_from": ("str", "", False, "Twilio WhatsApp sender number"),
    "whatsapp_phone_id": ("str", "", False, "Meta phone number ID"),
    "whatsapp_to": ("str", "", False, "WhatsApp numbers to alert (comma separated, with country code)"),
    "alert_health_drop": ("int", 5, False, "Alert when health drops by at least"),
    "alert_on_new_errors": ("bool", True, False, "Alert on new broken URLs"),
}

# .env names for settings that existed before the Settings page.
_ENV_FALLBACK = {"google_service_account": "gsc_service_account"}

_lock = threading.Lock()
_cache: dict = {"values": {}, "at": 0.0}


def _db_settings_enabled() -> bool:
    # Tests set WAT_DB_SETTINGS=off so nothing tries to reach a database
    # behind their back; they fill the cache with set_cache() instead.
    return os.environ.get("WAT_DB_SETTINGS", "on").lower() not in ("off", "0", "false")


def _load(s: Session | None = None) -> dict:
    own = s is None
    s = s or SessionLocal()
    try:
        return {row.key: row.value for row in s.scalars(select(AppSetting))}
    finally:
        if own:
            s.close()


def set_cache(values: dict) -> None:
    with _lock:
        _cache["values"] = dict(values)
        _cache["at"] = time.monotonic()


def stored() -> dict:
    """The saved values (cached). A database error keeps the last good copy."""
    if _db_settings_enabled() and time.monotonic() - _cache["at"] > CACHE_TTL_S:
        try:
            set_cache(_load())
        except Exception:  # noqa: BLE001  database down: keep what we had
            with _lock:
                _cache["at"] = time.monotonic()
    return _cache["values"]


def _coerce(name: str, value):
    typ = SCHEMA[name][0]
    if typ == "int":
        return int(value)
    if typ == "bool":
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "on")
    if typ.startswith("choice:"):
        allowed = typ.split(":", 1)[1].split("|")
        if value not in allowed:
            raise ValueError(f"{name} must be one of {', '.join(allowed)}")
        return value
    return "" if value is None else str(value)


def effective(name: str):
    vals = stored()
    if name in vals and vals[name] not in (None, ""):
        return vals[name]
    env_name = _ENV_FALLBACK.get(name, name)
    env_val = getattr(settings, env_name, None)
    if env_val not in (None, ""):
        return env_val
    return SCHEMA[name][1] if name in SCHEMA else None


class _Eff:
    """``eff.ai_api_key`` reads effective("ai_api_key")."""

    def __getattr__(self, name):
        return effective(name)


eff = _Eff()


def _mask(v) -> dict:
    v = str(v or "")
    return {"set": bool(v), "hint": ("..." + v[-4:]) if len(v) >= 8 else ("set" if v else "")}


def public_view() -> dict:
    out = {}
    vals = stored()
    for name, (typ, default, secret, label) in SCHEMA.items():
        value = effective(name)
        from_db = name in vals and vals[name] not in (None, "")
        src = "dashboard" if from_db else ("env" if value not in (None, "") and value != default else "default")
        out[name] = {"label": label, "type": typ, "secret": secret, "source": src,
                     "value": _mask(value) if secret else value}
    return out


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LOGO_CHARS = 400_000


def _validate(name: str, value):
    if name not in SCHEMA:
        raise ValueError(f"Unknown setting: {name}")
    value = _coerce(name, value)
    if name == "brand_color" and value and not _HEX.match(value):
        raise ValueError("brand_color must look like #1f4fd1")
    if name == "logo_data_url" and value:
        if not re.match(r"^data:image/(png|jpeg|svg\+xml|webp);base64,", value):
            raise ValueError("The logo must be a PNG, JPG, SVG or WebP image")
        if len(value) > MAX_LOGO_CHARS:
            raise ValueError("The logo is too big (keep it under about 300 KB)")
    if name == "ai_api_url" and value and not re.match(r"^https?://", value):
        raise ValueError("AI API URL must start with http:// or https://")
    if name in ("alert_health_drop",) and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def save(s: Session, values: dict, clear: list[str] | None = None) -> None:
    for name, value in (values or {}).items():
        typ, _, secret, _ = SCHEMA.get(name, ("", None, False, ""))
        if secret and (value is None or value == ""):
            continue  # an empty secret field means "keep the saved one"
        value = _validate(name, value)
        row = s.get(AppSetting, name)
        if row is None:
            s.add(AppSetting(key=name, value=value))
        else:
            row.value = value
    for name in clear or []:
        if name not in SCHEMA:
            raise ValueError(f"Unknown setting: {name}")
        row = s.get(AppSetting, name)
        if row is not None:
            s.delete(row)
    s.commit()
    set_cache(_load(s))


# ---------------------------------------------------------------- endpoints
router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class SettingsIn(BaseModel):
    values: dict = {}
    clear: list[str] = []


@router.get("/api/settings")
def get_settings(s: Session = Depends(db)):
    if _db_settings_enabled():
        try:
            set_cache(_load(s))
        except Exception:  # noqa: BLE001
            pass
    return {"settings": public_view()}


@router.put("/api/settings")
def put_settings(body: SettingsIn, s: Session = Depends(db)):
    try:
        save(s, body.values, body.clear)
    except ValueError as e:
        s.rollback()
        raise HTTPException(400, str(e)) from e
    return {"settings": public_view()}


class AiTestIn(BaseModel):
    ai_api_url: str | None = None
    ai_api_key: str | None = None
    ai_api_model: str | None = None


@router.post("/api/settings/ai/test")
def test_ai(body: AiTestIn):
    """Send one tiny request with the given (or saved) AI settings and say
    whether it worked, and if not, why (bad key, wrong model, quota...)."""
    from api import chat

    url = (body.ai_api_url or effective("ai_api_url") or "").strip()
    key = (body.ai_api_key or effective("ai_api_key") or "").strip()
    model = (body.ai_api_model or effective("ai_api_model") or "").strip() or chat.default_model_for(url)
    if not key:
        return {"ok": False, "model": model, "error": "No AI key entered yet."}
    endpoint = url.rstrip("/")
    endpoint = endpoint if endpoint.endswith("/chat/completions") else endpoint + "/chat/completions"
    started = time.monotonic()
    text = chat._call_model(endpoint, {"model": model, "temperature": 0, "messages": [
        {"role": "user", "content": "Reply with the single word OK."}]}, timeout=20, key=key)
    ms = int((time.monotonic() - started) * 1000)
    if text:
        return {"ok": True, "model": model, "reply": text[:80], "ms": ms}
    return {"ok": False, "model": model, "error": chat.last_ai_error() or "No reply", "ms": ms}


def require_admin(request: Request) -> None:
    """Saving settings is for admins when users are switched on (see
    api/users.py); in single-user mode everyone is the admin."""
    user = getattr(request.state, "user", None)
    if user is not None and user.get("role") != "admin":
        raise HTTPException(403, "Only an admin can change settings.")
