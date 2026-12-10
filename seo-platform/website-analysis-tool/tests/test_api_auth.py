"""API authentication (P1-07): shared token on every /api route except /api/health.

The token comes from WAT_API_TOKEN, read at request time by
api.auth.require_api_token (constant-time compare). Wiring is
decorator-level in api/main.py plus include_router dependencies for
the spider / chat / AI-review routers, so it covers the real app.

Tests use TestClient(api_main.app) with an in-memory SQLite session
(same pattern as tests/test_pages_search.py). No live Postgres, Celery
or crawl. The health pings are stubbed so /api/health answers 200
without a database.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from api import ai_review as ai_review_mod  # noqa: E402
from api import chat as chat_mod  # noqa: E402
from api import spider as spider_mod  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

TOKEN = "test-token-not-a-real-secret"

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WAT_API_TOKEN", TOKEN)
    # Health pings stubbed: the endpoint must answer without a DB.
    monkeypatch.setattr(api_main, "_db_ok", lambda: True)
    monkeypatch.setattr(api_main, "_redis_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_tasks_status", lambda *a: "ok")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={}, progress=[])
    s.add(crawl)
    s.commit()
    c = TestClient(api_main.app)
    for mod in (api_main, chat_mod, ai_review_mod, spider_mod):
        c.app.dependency_overrides[mod.db] = lambda: s
    return c, crawl.id


def _auth(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


# ---------------- missing / wrong token ----------------

def test_no_token_is_401_on_main_routes(client):
    c, cid = client
    for method, url in (
        ("get", "/api/sites"),
        ("get", "/api/crawls"),
        ("get", f"/api/crawls/{cid}"),
        ("get", f"/api/crawls/{cid}/issues"),
        ("get", f"/api/crawls/{cid}/pages"),
        ("get", "/api/pdf-studio/options"),
    ):
        r = getattr(c, method)(url)
        assert r.status_code == 401, (url, r.status_code, r.text)


def test_no_token_is_401_on_chat_ai_review_and_spider_routes(client):
    c, cid = client
    for method, url in (
        ("get", "/api/ai/status"),
        ("get", f"/api/ai/review/{cid}"),
        ("get", f"/api/crawls/{cid}/spider/pages"),
        ("post", f"/api/crawls/{cid}/chat"),
    ):
        kwargs = {"json": {}} if method == "post" else {}
        r = getattr(c, method)(url, **kwargs)
        assert r.status_code == 401, (url, r.status_code, r.text)


def test_wrong_token_is_401(client):
    c, _cid = client
    r = c.get("/api/sites", headers=_auth("wrong-token"))
    assert r.status_code == 401
    assert "Invalid API token" in r.json()["detail"]


def test_malformed_authorization_header_is_401(client):
    c, _cid = client
    for header in ("Token abc", "Bearer", "Bearer "):
        r = c.get("/api/sites", headers={"Authorization": header})
        assert r.status_code == 401, header


# ---------------- valid token ----------------

def test_valid_token_reaches_main_routes(client):
    c, cid = client
    r = c.get("/api/sites", headers=_auth())
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    assert r.json()[0]["domain"] == "example.com"
    assert r.json()[0]["last_crawl"]["status"] == "done"
    r = c.get(f"/api/crawls/{cid}", headers=_auth())
    assert r.status_code == 200, r.text


def test_valid_token_reaches_chat_ai_review_and_spider_routes(client):
    c, cid = client
    r = c.get("/api/ai/status", headers=_auth())
    assert r.status_code == 200, r.text
    assert "configured" in r.json()
    r = c.get(f"/api/ai/review/{cid}", headers=_auth())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "none"
    r = c.get(f"/api/crawls/{cid}/spider/pages", headers=_auth())
    assert r.status_code == 200, r.text


def test_valid_token_then_endpoint_validation_still_applies(client):
    # Auth passing must not skip the endpoint's own checks: a crawl
    # without confirm_permission is still a 400, not a 201.
    c, _cid = client
    r = c.post("/api/crawls", headers=_auth(), json={"url": "https://example.com/", "confirm_permission": False})
    assert r.status_code == 400


# ---------------- token not configured ----------------

def test_unset_token_is_503_naming_the_fix(client, monkeypatch):
    c, _cid = client
    monkeypatch.delenv("WAT_API_TOKEN", raising=False)
    r = c.get("/api/sites")
    assert r.status_code == 503, r.text
    assert "WAT_API_TOKEN" in r.json()["detail"]
    assert "openssl rand -hex 32" in r.json()["detail"]


# ---------------- /api/health stays public ----------------

def test_health_is_open_without_a_token(client, monkeypatch):
    c, _cid = client
    monkeypatch.delenv("WAT_API_TOKEN", raising=False)
    r = c.get("/api/health")
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True


# ---------------- dashboard never ships the token ----------------

def test_dashboard_browser_code_never_mentions_the_token():
    root = Path(__file__).resolve().parent.parent
    api_js = (root / "dashboard" / "lib" / "api.js").read_text(encoding="utf-8")
    assert "WAT_API_TOKEN" not in api_js
    assert "NEXT_PUBLIC_API_URL" not in api_js
    assert "/api/wat" in api_js
    route_js = (root / "dashboard" / "app" / "api" / "wat" / "[...path]" / "route.js").read_text(encoding="utf-8")
    assert "process.env.WAT_API_TOKEN" in route_js
    assert "NEXT_PUBLIC" not in route_js
