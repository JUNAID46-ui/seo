"""Edge case 4 (mid-crawl variant): homepage fetches fine, but every
page the crawler then fetches is a bot-protection page.

Round 29 (E4) verified the homepage-preflight CrawlBlocked end to end
and added the report.html 409 guard. The mid-crawl variant — engine
line ~688, `crawled_html == 0 and blocked_pages` — was never separately
exercised. It fires when the preflight sees the real homepage but the
worker re-fetch of the homepage and every later page hit the protection
page (the real-world shape: a WAF that starts challenging after the
first request, e.g. rate-limit / session based). The raise happens
before the "Save everything" block, so no Page/Issue rows may exist,
and the pipeline's CrawlBlocked handler must still mark the crawl
failed with finished_at set and stats.blocked, with no "done" claim;
both report endpoints must refuse it with 409.

Drive the real crawl entry point (run_pipeline -> crawl_site) with a
mocked site: the first GET of the homepage returns real HTML, every
later GET returns a Cloudflare challenge page. A sitemap listing two
more pages makes the block count 3 (homepage re-fetch + 2 orphans),
not just 1.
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
PAGE1 = "https://example.com/page1"
PAGE2 = "https://example.com/page2"

# Thin Cloudflare challenge page: "Just a moment" title + challenge
# script, almost no visible text — the guard.py Cloudflare marker.
CF_HTML = """<html><head><title>Just a moment...</title></head><body>
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>
<div class="cf-chl-wrap"><p>Checking if the site connection is secure</p>
<p>Please wait while we verify you are human.</p></div></body></html>"""

WORDS = " ".join(f"word{i}" for i in range(120))
HOME_HTML = (
    "<html><head><title>Example Shop - Home</title></head><body>"
    "<h1>Welcome to Example Shop</h1><p>" + WORDS + "</p>"
    '<nav><a href="/page1">Page one</a> <a href="/page2">Page two</a></nav>'
    "</body></html>"
)

SITEMAP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://example.com/page1</loc></url>
<url><loc>https://example.com/page2</loc></url>
</urlset>"""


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
    """First GET of the homepage returns real HTML (so the preflight
    passes); every later GET of any page returns the Cloudflare
    challenge page. /sitemap.xml lists two more pages, which the
    crawler then checks as orphans — also blocked."""

    def __init__(self):
        self.homepage_hits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        u = str(url)
        if u == START:
            self.homepage_hits += 1
            if self.homepage_hits == 1:
                return _FakeResponse(u, 200, HOME_HTML)
            return _FakeResponse(u, 200, CF_HTML)
        if u == START.rstrip("/") + "/sitemap.xml":
            return _FakeResponse(u, 200, SITEMAP_XML, "application/xml")
        if u in (PAGE1, PAGE2):
            return _FakeResponse(u, 200, CF_HTML)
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


def _patch(monkeypatch, maker):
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
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient())


def _counts(maker, crawl_id):
    s = maker()
    pages = s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id))
    issues = s.scalar(select(func.count()).select_from(Issue).where(Issue.crawl_id == crawl_id))
    row = s.get(Crawl, crawl_id)
    s.close()
    return pages, issues, row


def test_midcrawl_blocked_fails_crawl_and_produces_no_report(monkeypatch, sqlite_crawl):
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker)

    result = pipeline.run_pipeline(crawl_id)
    assert result == {"crawl_id": crawl_id, "blocked": True}

    pages, issues, row = _counts(maker, crawl_id)
    assert row.status == "failed"
    assert row.status != "done"
    assert row.finished_at is not None
    assert (row.stats or {}).get("blocked") is True
    # The mid-crawl error names the vendor like the preflight message
    # does ("Blocked by Cloudflare"), plus the condition and the count:
    # homepage re-fetch + 2 sitemap orphans = 3.
    assert "Blocked by Cloudflare: Every page returned a bot protection page" in (row.error or "")
    assert "(3 URLs)" in (row.error or "")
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


def test_midcrawl_blocked_raises_crawl_blocked_at_engine(monkeypatch, sqlite_crawl):
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker)

    with pytest.raises(engine.CrawlBlocked, match="Blocked by Cloudflare: Every page returned a bot protection page"):
        asyncio.run(engine.crawl_site(crawl_id))
    pages, _issues, row = _counts(maker, crawl_id)
    assert pages == 0
    assert row.status == "running"  # engine leaves the status; the pipeline marks it failed


def test_blocked_message_names_vendor_and_falls_back():
    # Single vendor, as in the mocked Cloudflare crawl above.
    assert engine.blocked_message(3, {"Cloudflare"}) == (
        "Blocked by Cloudflare: Every page returned a bot protection page (3 URLs). "
        "Ask the site owner to allowlist the crawler, then crawl again.")
    # Several vendors: named together, sorted, count and tail kept.
    assert engine.blocked_message(5, {"Akamai", "Cloudflare"}) == (
        "Blocked by Akamai, Cloudflare: Every page returned a bot protection page (5 URLs). "
        "Ask the site owner to allowlist the crawler, then crawl again.")
    # No vendor determinable: the old condition-only wording.
    assert engine.blocked_message(2, set()) == (
        "Every page returned a bot protection page (2 URLs). "
        "Ask the site owner to allowlist the crawler, then crawl again.")
