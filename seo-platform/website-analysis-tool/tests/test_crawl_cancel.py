"""Tests for P2-12: crawl cancellation.

POST /api/crawls/{id}/cancel marks a queued/running crawl "cancelled"; the
crawl loop in crawler/engine.py re-reads that flag from the DB (at most
every CANCEL_CHECK_INTERVAL_S) and stops fetching, saving the pages it
already has and ending as "cancelled", not "failed".

Endpoint tests use TestClient + in-memory SQLite (same pattern as
test_ai_review_api.py). Engine tests drive the real crawl_site() with a
fake DB session and a fake HTTP client — no live Postgres, Celery or crawl.
"""
import asyncio
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from crawler import engine  # noqa: E402
from db.models import Base, Crawl, Link, Page, ProgressLog, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


# ---------- cancel endpoint ----------

@pytest.fixture
def api_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    running = Crawl(site_id=site.id, status="running", stats={}, progress=[])
    done = Crawl(site_id=site.id, status="done", stats={}, progress=[])
    queued = Crawl(site_id=site.id, status="queued", stats={}, progress=[])
    s.add_all([running, done, queued])
    s.commit()
    app = FastAPI()
    app.add_api_route("/api/crawls/{crawl_id}/cancel", api_main.cancel_crawl, methods=["POST"])
    app.dependency_overrides[api_main.db] = lambda: s
    return TestClient(app), s, {"running": running.id, "done": done.id, "queued": queued.id}


def test_cancel_running_crawl_marks_it_cancelled(api_client):
    client, s, ids = api_client
    r = client.post(f"/api/crawls/{ids['running']}/cancel")
    assert r.status_code == 200
    assert r.json() == {"id": ids["running"], "status": "cancelled"}
    c = s.get(Crawl, ids["running"])
    assert c.status == "cancelled"
    assert c.finished_at is not None
    # P3-07: the cancel line is an append-only ProgressLog row now, not a
    # read-modify-write of the stored Crawl.progress list.
    rows = s.scalars(select(ProgressLog).where(ProgressLog.crawl_id == ids["running"])).all()
    assert [r.message for r in rows] == ["Cancelled by user"]


def test_cancel_queued_crawl_marks_it_cancelled(api_client):
    client, s, ids = api_client
    r = client.post(f"/api/crawls/{ids['queued']}/cancel")
    assert r.status_code == 200
    assert s.get(Crawl, ids["queued"]).status == "cancelled"


def test_cancel_is_idempotent(api_client):
    client, s, ids = api_client
    assert client.post(f"/api/crawls/{ids['running']}/cancel").status_code == 200
    r = client.post(f"/api/crawls/{ids['running']}/cancel")
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"


def test_cancel_finished_crawl_is_409(api_client):
    client, _s, ids = api_client
    r = client.post(f"/api/crawls/{ids['done']}/cancel")
    assert r.status_code == 409


def test_cancel_missing_crawl_is_404(api_client):
    client, _s, _ids = api_client
    assert client.post("/api/crawls/99999/cancel").status_code == 404


# ---------- engine: cancellation flag + loop ----------

WORDS = " ".join(f"word{i}" for i in range(200))
HOME_HTML = f"""<html><head><title>Example</title></head><body><h1>Home</h1><p>{WORDS}</p>
<a href="/a/">A</a><a href="/b/">B</a></body></html>"""
START = "https://example.com/"


class _FakeResponse:
    def __init__(self, url, status=200, text=""):
        self.url = url
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = {"content-type": "text/html"} if status == 200 else {}

    def __str__(self):
        return self.url


class _FakeHttpClient:
    """Every URL is the homepage; anything else is a 404 with no body."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        url = str(url)
        if "example.com" in url and not any(x in url for x in ("sitemap", "robots.txt", "llms.txt", "this-page-should-not-exist")):
            return _FakeResponse(url, 200, HOME_HTML)
        return _FakeResponse(url, 404, "")

    async def head(self, url, **kw):
        return _FakeResponse(str(url), 200, "")


class _FakeCrawl:
    def __init__(self):
        self.id = 1
        self.site_id = 1
        self.status = "queued"
        self.options = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
                        "respect_robots": False, "rendering": "auto",
                        "render_count": 0, "mobile_count": 0}
        self.stats = {}
        self.progress = []
        self.error = None
        self.finished_at = None


class _FakeSite:
    id = 1
    start_url = START
    domain = "example.com"


class _FakeSession:
    """get(Crawl) flips the crawl to cancelled after `flip_after` reads,
    mimicking a user hitting the cancel endpoint mid-crawl."""

    def __init__(self, flip_after=None):
        self.crawl = _FakeCrawl()
        self.site = _FakeSite()
        self.gets = 0
        self.flip_after = flip_after
        self.executed = []

    def get(self, model, pk):
        if model is Crawl:
            self.gets += 1
            if self.flip_after is not None and self.gets >= self.flip_after:
                self.crawl.status = "cancelled"
            return self.crawl
        return self.site

    def execute(self, stmt, params=None):
        self.executed.append((stmt, params))
        return None

    def scalar(self, stmt):
        return None

    def add(self, obj):
        pass


def _fake_scope(session):
    @contextmanager
    def scope():
        yield session
    return scope


def _saved_page_rows(session):
    """Page rows the engine inserted (PageHtml rows have no status)."""
    rows = []
    for _stmt, params in session.executed:
        if isinstance(params, list):
            rows.extend(r for r in params if isinstance(r, dict) and "status" in r and "url" in r)
    return rows


@pytest.fixture
def patched_engine(monkeypatch):
    monkeypatch.setattr(engine, "CANCEL_CHECK_INTERVAL_S", 0)  # re-read the flag on every check
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient())
    return monkeypatch


def test_crawl_is_cancelled_reads_db_flag(patched_engine):
    session = _FakeSession(flip_after=None)
    patched_engine.setattr(engine, "session_scope", _fake_scope(session))
    assert engine.crawl_is_cancelled(1) is False
    session.crawl.status = "cancelled"
    assert engine.crawl_is_cancelled(1) is True


def test_drain_queue_marks_everything_done():
    q = asyncio.Queue()
    for u in ("https://example.com/a/", "https://example.com/b/"):
        q.put_nowait((u, 0, "crawl"))
    engine._drain_queue(q)
    assert q.empty()
    asyncio.run(q.join())


def test_crawl_site_stops_when_cancelled_and_keeps_partial_pages(patched_engine):
    # P3-07: flip_after counts DB reads of the crawl row, and log_progress
    # no longer reads it (append-only INSERT), so the flip now lands on
    # the 2nd read instead of the 4th — the scenario is the same: the
    # flag is seen after the homepage, before /a/ and /b/ are fetched.
    session = _FakeSession(flip_after=2)
    patched_engine.setattr(engine, "session_scope", _fake_scope(session))
    result = asyncio.run(engine.crawl_site(1))
    assert result["cancelled"] is True
    assert session.crawl.status == "cancelled"
    assert session.crawl.finished_at is not None
    saved = _saved_page_rows(session)
    # Only the homepage was fetched before the flag was seen; /a/ and /b/
    # were queued but never fetched — yet the partial page is still saved.
    assert [r["url"] for r in saved] == [START]
    assert session.crawl.stats["fetched"] == 1


def test_crawl_site_already_cancelled_before_start_does_not_crawl(patched_engine):
    session = _FakeSession(flip_after=None)
    session.crawl.status = "cancelled"
    patched_engine.setattr(engine, "session_scope", _fake_scope(session))
    result = asyncio.run(engine.crawl_site(1))
    assert result["cancelled"] is True
    assert _saved_page_rows(session) == []


def test_crawl_site_finishes_normally_when_never_cancelled(patched_engine):
    session = _FakeSession(flip_after=None)
    patched_engine.setattr(engine, "session_scope", _fake_scope(session))
    result = asyncio.run(engine.crawl_site(1))
    assert result["cancelled"] is False
    # No cancellation: the whole (tiny) site is crawled and saved, and the
    # engine leaves the status alone for the pipeline to mark done.
    assert sorted(r["url"] for r in _saved_page_rows(session)) == sorted(
        [START, "https://example.com/a/", "https://example.com/b/"])
    assert session.crawl.status == "running"
    assert session.crawl.finished_at is None
