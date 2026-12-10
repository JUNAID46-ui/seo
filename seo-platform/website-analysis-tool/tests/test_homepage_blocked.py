"""Edge case 4: homepage that is a bot-protection page.

Drive the real crawl entry point (run_pipeline -> crawl_site) with a
mocked homepage serving a Cloudflare challenge page — no live crawl.
The crawl must raise CrawlBlocked at the preflight, be marked failed
(with finished_at set, not left running), and produce no partial
report: no Page/Issue rows, and both report endpoints refuse it with
409, the same guard report.pdf already had. report.html used to render
an empty report for a failed crawl; it now refuses too.

Edge case 5 / P1-03 guard: the same entry point with a small real page
carrying a reCAPTCHA widget must NOT be blocked — the crawl proceeds
and the homepage is saved.
"""
import asyncio
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pipeline  # noqa: E402
from api import main as api_main  # noqa: E402
from crawler import engine  # noqa: E402
from db.models import Base, Crawl, Issue, Page, Site  # noqa: E402

for _tbl in Base.metadata.tables.values():
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

START = "https://example.com/"

# Thin Cloudflare challenge page: "Just a moment" title + challenge
# script, almost no visible text — the guard.py Cloudflare marker.
CF_HTML = """<html><head><title>Just a moment...</title></head><body>
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>
<div class="cf-chl-wrap"><p>Checking if the site connection is secure</p>
<p>Please wait while we verify you are human.</p></div></body></html>"""

# Small real contact page with a reCAPTCHA widget: >60 visible words,
# so the P1-03 rule says it is real content, not a challenge page.
WORDS = " ".join(f"word{i}" for i in range(120))
CONTACT_HTML = (
    "<html><head><title>Contact us - Example Shop</title></head><body>"
    "<h1>Contact us</h1><p>" + WORDS + "</p>"
    "<form action='/contact' method='post'>"
    '<div class="g-recaptcha" data-sitekey="6Lc_example"></div>'
    "<button type='submit'>Send message</button></form>"
    "</body></html>"
)


class _FakeResponse:
    def __init__(self, url, status=200, text="", ctype="text/html"):
        self.url = url
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = {"content-type": ctype}
        self.extensions = {}

    def __str__(self):
        return self.url


class _FakeHttpClient:
    """Serves `home_html` for the homepage; everything else is a 404."""

    def __init__(self, home_html):
        self.home_html = home_html

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        u = str(url)
        if u == START:
            return _FakeResponse(u, 200, self.home_html)
        return _FakeResponse(u, 404, "", "text/plain")

    async def head(self, url, **kw):
        return _FakeResponse(str(url), 404, "", "text/plain")


@pytest.fixture
def sqlite_crawl():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    s = maker()
    site = Site(domain="example.com", start_url=START)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="queued",
                  options={"max_pages": 10, "concurrency": 1, "delay_ms": 0,
                           "respect_robots": False, "rendering": "raw", "psi_pages": 0},
                  stats={}, progress=[])
    s.add(crawl)
    s.commit()
    crawl_id = crawl.id
    s.close()
    return maker, crawl_id


def _patch(monkeypatch, maker, home_html):
    @contextmanager
    def scope():
        sess = maker()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    monkeypatch.setattr(engine, "session_scope", scope)
    monkeypatch.setattr(pipeline, "session_scope", scope)
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(home_html))


def _counts(maker, crawl_id):
    s = maker()
    pages = s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id))
    issues = s.scalar(select(func.count()).select_from(Issue).where(Issue.crawl_id == crawl_id))
    row = s.get(Crawl, crawl_id)
    s.close()
    return pages, issues, row


def test_blocked_homepage_fails_crawl_and_produces_no_report(monkeypatch, sqlite_crawl):
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker, CF_HTML)

    result = pipeline.run_pipeline(crawl_id)
    assert result == {"crawl_id": crawl_id, "blocked": True}

    pages, issues, row = _counts(maker, crawl_id)
    assert row.status == "failed"
    assert row.finished_at is not None
    assert (row.stats or {}).get("blocked") is True
    assert "Cloudflare" in (row.error or "")
    assert pages == 0
    assert issues == 0

    # No partial report through either endpoint.
    s = maker()
    with pytest.raises(HTTPException) as exc_pdf:
        api_main.report_pdf(crawl_id, s)
    assert exc_pdf.value.status_code == 409
    with pytest.raises(HTTPException) as exc_html:
        api_main.report_html(crawl_id, s)
    assert exc_html.value.status_code == 409
    s.close()


def test_blocked_homepage_raises_crawl_blocked_at_engine(monkeypatch, sqlite_crawl):
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker, CF_HTML)

    with pytest.raises(engine.CrawlBlocked, match="Cloudflare"):
        asyncio.run(engine.crawl_site(crawl_id))
    pages, _issues, row = _counts(maker, crawl_id)
    assert pages == 0
    assert row.status == "running"  # engine leaves the status; the pipeline marks it failed


class _FakeCrawl:
    def __init__(self):
        self.id = 1
        self.site_id = 1
        self.status = "queued"
        self.options = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
                        "respect_robots": False, "rendering": "raw",
                        "render_count": 0, "mobile_count": 0, "external_check": 0}
        self.stats = {}
        self.progress = []
        self.error = None
        self.finished_at = None


class _FakeSite:
    id = 1
    start_url = START
    domain = "example.com"


class _FakeSession:
    """Fake DB session, same pattern as test_crawl_cancel.py: the
    engine's final save runs Postgres-only SQL (UPDATE pages p ...,
    md5()) that SQLite cannot execute, so a real SQLite session
    cannot drive a successful crawl end to end here. The session
    records the inserted Page rows instead."""

    def __init__(self):
        self.crawl = _FakeCrawl()
        self.site = _FakeSite()
        self.executed = []

    def get(self, model, pk):
        return self.crawl if model is Crawl else self.site

    def execute(self, stmt, params=None):
        self.executed.append((stmt, params))
        return None

    def scalar(self, stmt):
        return None

    def add(self, obj):
        pass


def test_small_recaptcha_homepage_is_not_blocked(monkeypatch):
    """P1-03 still holds at the crawl entry point: a small real page
    with a reCAPTCHA widget crawls normally instead of failing."""
    session = _FakeSession()

    @contextmanager
    def scope():
        yield session

    monkeypatch.setattr(engine, "session_scope", scope)
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient(CONTACT_HTML))

    result = asyncio.run(engine.crawl_site(1))
    assert result.get("cancelled") is False
    saved = [r for _stmt, params in session.executed if isinstance(params, list)
             for r in params if isinstance(r, dict) and r.get("url") == START]
    assert saved, "homepage was not saved — the crawl treated it as blocked"
    assert session.crawl.status == "running"
