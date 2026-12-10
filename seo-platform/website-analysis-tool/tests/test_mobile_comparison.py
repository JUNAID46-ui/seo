"""Tests for P3-08: mobile user-agent comparison runs in parallel.

The mobile comparison in crawler/engine.py used to fetch the (up to 5)
sampled pages one after another. It now uses the same semaphore + gather
pattern as the external-link check. These tests drive the real crawl_site()
with a fake HTTP client — no live crawl, browser or network — and assert:

* every sampled page gets a mobile comparison (with the mobile response's
  data, not the desktop response's),
* the comparisons actually overlap in time (max concurrent mobile
  requests > 1),
* one page failing with an HTTP error does not lose the other pages,
* the saved ``mobile`` dict keeps its exact shape, and the 5-page cap /
  ``mobile_count`` option are unchanged.
"""
import asyncio
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crawler import engine  # noqa: E402
from crawler.parse import parse_page  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


START = "https://example.com/"
PAGES = ["", "a/", "b/", "c/", "d/"]


def _words(n):
    return " ".join(f"word{i}" for i in range(n))


def _desktop_html(slug):
    links = "".join(f'<a href="/{p}">Page {p}</a>' for p in PAGES[1:]) if slug == "" else ""
    return (f"<html><head><title>Desktop {slug or 'Home'}</title></head><body>"
            f"<h1>Desktop {slug or 'Home'}</h1><p>{_words(120)}</p>{links}</body></html>")


def _mobile_html(slug):
    # Deliberately different from the desktop version: different title,
    # fewer words, exactly one link — so the test can tell which response
    # the saved ``mobile`` dict came from.
    return (f"<html><head><title>Mobile {slug or 'Home'}</title></head><body>"
            f"<h1>Mobile {slug or 'Home'}</h1><p>{_words(40)}</p>"
            f'<a href="/">Home</a></body></html>')


class _FakeResponse:
    def __init__(self, url, status=200, text=""):
        self.url = url
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = {"content-type": "text/html"} if status == 200 else {}
        self.extensions = {}

    def __str__(self):
        return self.url


class _FakeHttpClient:
    """Desktop GETs return per-page desktop HTML; GETs carrying the mobile
    user agent return per-page mobile HTML (after a short sleep, so
    overlapping requests are observable). One mobile URL can be made to
    fail with an HTTP error."""

    def __init__(self, fail_mobile_url=None):
        self.fail_mobile_url = fail_mobile_url
        self.mobile_urls = []
        self.active = 0
        self.max_active = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def _is_mobile(self, kw):
        return kw.get("headers", {}).get("user-agent") == engine.settings.mobile_user_agent

    async def get(self, url, **kw):
        url = str(url)
        if self._is_mobile(kw):
            self.mobile_urls.append(url)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(0.05)
                if url == self.fail_mobile_url:
                    raise httpx.HTTPError("mobile fetch failed")
                slug = url[len(START):]
                return _FakeResponse(url, 200, _mobile_html(slug))
            finally:
                self.active -= 1
        if "example.com" in url and not any(x in url for x in ("sitemap", "robots.txt", "llms.txt", "this-page-should-not-exist")):
            return _FakeResponse(url, 200, _desktop_html(url[len(START):]))
        return _FakeResponse(url, 404, "")

    async def head(self, url, **kw):
        return _FakeResponse(str(url), 200, "")


class _FakeCrawl:
    def __init__(self, mobile_count):
        self.id = 1
        self.site_id = 1
        self.status = "queued"
        self.options = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
                        "respect_robots": False, "rendering": "auto",
                        "render_count": 0, "mobile_count": mobile_count}
        self.stats = {}
        self.progress = []
        self.error = None
        self.finished_at = None


class _FakeSite:
    id = 1
    start_url = START
    domain = "example.com"


class _FakeSession:
    def __init__(self, mobile_count):
        self.crawl = _FakeCrawl(mobile_count)
        self.site = _FakeSite()
        self.executed = []

    def get(self, model, pk):
        if model is Crawl:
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
    rows = []
    for _stmt, params in session.executed:
        if isinstance(params, list):
            rows.extend(r for r in params if isinstance(r, dict) and "status" in r and "url" in r)
    return {r["url"]: r for r in rows}


def _run_crawl(monkeypatch, mobile_count=5, fail_mobile_url=None):
    session = _FakeSession(mobile_count)
    client = _FakeHttpClient(fail_mobile_url=fail_mobile_url)
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: client)
    result = asyncio.run(engine.crawl_site(1))
    return result, session, client


def test_mobile_comparison_covers_all_pages_in_parallel(monkeypatch):
    result, session, client = _run_crawl(monkeypatch, mobile_count=5)
    assert result["cancelled"] is False
    rows = _saved_page_rows(session)
    assert sorted(rows) == sorted(START + p for p in PAGES)
    # Every sampled page was requested with the mobile user agent, and the
    # requests overlapped: with the old sequential loop max_active is 1.
    assert sorted(client.mobile_urls) == sorted(START + p for p in PAGES)
    assert client.max_active == 5
    for slug in PAGES:
        row = rows[START + slug]
        expected = parse_page(_mobile_html(slug), START + slug)
        assert set(row["mobile"]) == {"status", "title", "words", "links"}
        assert row["mobile"] == {"status": 200, "title": f"Mobile {slug or 'Home'}",
                                 "words": expected["word_count"], "links": len(expected["links"])}
        # The saved data came from the mobile response, not the desktop one.
        assert row["mobile"]["title"] != parse_page(_desktop_html(slug), START + slug)["title"]
        assert row["mobile"]["words"] != parse_page(_desktop_html(slug), START + slug)["word_count"]


def test_mobile_comparison_one_page_failing_keeps_the_others(monkeypatch):
    failed = START + "c/"
    result, session, client = _run_crawl(monkeypatch, mobile_count=5, fail_mobile_url=failed)
    assert result["cancelled"] is False
    rows = _saved_page_rows(session)
    assert sorted(rows) == sorted(START + p for p in PAGES)
    # The failing page was attempted but got no mobile dict; the rest did.
    assert failed in client.mobile_urls
    assert "mobile" not in rows[failed]
    for slug in ("", "a/", "b/", "d/"):
        assert rows[START + slug]["mobile"]["status"] == 200
        assert rows[START + slug]["mobile"]["title"] == f"Mobile {slug or 'Home'}"


def test_mobile_comparison_respects_mobile_count_cap(monkeypatch):
    result, session, client = _run_crawl(monkeypatch, mobile_count=2)
    assert result["cancelled"] is False
    rows = _saved_page_rows(session)
    # Only the first two pages by depth (home, then /a/) are compared.
    assert sorted(client.mobile_urls) == [START, START + "a/"]
    assert "mobile" in rows[START] and "mobile" in rows[START + "a/"]
    for slug in ("b/", "c/", "d/"):
        assert "mobile" not in rows[START + slug]
