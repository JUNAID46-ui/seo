"""Tests for the verification accuracy layer (P0-02, P0-03). Run: pytest -q

P0-02: the re-check queue is capped at 500, so with more error URLs the
worst ones must be re-checked first (5xx/timeouts, then most-linked 4xx)
and the rest reported as unknown (persistent=None), never as
verified-persistent.
P0-03: a page that failed during the crawl and then recovers must get real
content again (re-fetch + parse), not an empty 200; when the re-fetch
fails it is labelled clearly and kept out of sitemap-dirty.

All tests use mocks / synthetic rows only — no live crawl, no live HTTP,
no database.
"""
import asyncio
import sys
import zlib
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks import indexability  # noqa: E402
from scoring import verification  # noqa: E402
from scoring.verification import RECOVERED_UNPARSED, _rank_errors, _refetch_recovered  # noqa: E402


# ---------- fake DB session ----------
class _FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.executed = []  # (statement, params)

    def scalars(self, stmt):
        return list(self.rows)

    def execute(self, stmt, *args):
        self.executed.append((stmt, args))
        return SimpleNamespace()


def _fake_scope(session):
    @contextmanager
    def scope():
        yield session
    return scope


def _rows(urls):
    """urls: list of (url, status, inlinks) -> fake Page rows."""
    return [SimpleNamespace(url=u, status=st, inlinks=n) for u, st, n in urls]


# ---------- P0-02: ranking ----------
def test_rank_errors_worst_first():
    rows = [("https://e.com/a404", 404, 50), ("https://e.com/b500", 500, 0),
            ("https://e.com/c404", 404, 200), ("https://e.com/d0", 0, 1),
            ("https://e.com/e500", 500, 9), ("https://e.com/f404", 404, 200)]
    ranked = _rank_errors(rows)
    assert [u for u, _, _ in ranked] == [
        "https://e.com/e500",   # 5xx, most-linked first
        "https://e.com/d0",     # timeout counts as worst, like 5xx
        "https://e.com/b500",
        "https://e.com/c404",   # 4xx, most-linked first (url tie-break)
        "https://e.com/f404",
        "https://e.com/a404",
    ]


def test_verify_rechecks_worst_500_and_marks_rest_unknown(monkeypatch):
    # 10 x 500 + 590 x 404 with distinct inlink counts = 600 error rows.
    rows = [(f"https://e.com/err500-{i}", 500, i) for i in range(10)]
    rows += [(f"https://e.com/err404-{i}", 404, i) for i in range(590)]
    session = _FakeSession(_rows(rows))
    monkeypatch.setattr(verification, "session_scope", _fake_scope(session))
    seen = {}

    async def fake_verify_all(bad):
        seen["bad"] = list(bad)
        return ({u: {"statuses": [st, st], "persistent": True, "recovered": False, "checked": True}
                 for u, st in bad}, {})

    monkeypatch.setattr(verification, "_verify_all", fake_verify_all)
    log = []
    result = verification.verify(1, log.append)

    # The queue is the 10 500s + the 490 most-linked 404s (inlinks 589..100).
    assert len(seen["bad"]) == 500
    assert seen["bad"][:10] == [(f"https://e.com/err500-{i}", 500) for i in range(9, -1, -1)]
    assert seen["bad"][10] == ("https://e.com/err404-589", 404)
    assert seen["bad"][-1] == ("https://e.com/err404-100", 404)
    # The 100 least-linked 404s were never re-checked: unknown, not persistent.
    skipped = [f"https://e.com/err404-{i}" for i in range(100)]
    assert set(result) == {u for u, _ in seen["bad"]} | set(skipped)
    for u in skipped:
        assert result[u]["persistent"] is None
        assert result[u]["checked"] is False
        assert result[u]["statuses"] == [404]
    for u, _ in seen["bad"]:
        assert result[u]["persistent"] is True
    assert any("not re-checked" in m for m in log)


def test_verify_empty_returns_empty_without_rechecking(monkeypatch):
    session = _FakeSession([])
    monkeypatch.setattr(verification, "session_scope", _fake_scope(session))
    called = []

    async def fake_verify_all(bad):
        called.append(bad)
        return {}, {}

    monkeypatch.setattr(verification, "_verify_all", fake_verify_all)
    assert verification.verify(1) == {}
    assert called == []


# ---------- P0-03: re-fetch + parse recovered pages ----------
RECOVERED_HTML = ("<html lang=\"en\"><head><title>Fixed Page</title>"
                  "<link rel=\"canonical\" href=\"https://example.com/fixed\"></head>"
                  "<body><h1>Fixed</h1><p>" + "word " * 100 + "</p>"
                  "<a href=\"/other\">Other</a></body></html>")
NOINDEX_HTML = ("<html><head><title>Hidden</title><meta name=\"robots\" content=\"noindex\">"
                "</head><body><p>" + "word " * 80 + "</p></body></html>")
BLOCKED_HTML = ("<html><head><title>Just a moment</title></head>"
                "<body><p>Checking your browser</p></body></html>")


def _transport():
    def handler(request):
        path = request.url.path
        if path == "/fixed":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=RECOVERED_HTML)
        if path == "/noindex":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=NOINDEX_HTML)
        if path == "/blocked":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=BLOCKED_HTML)
        if path == "/pdf":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        return httpx.Response(500, text="boom")
    return httpx.MockTransport(handler)


def test_refetch_parses_recovered_page_like_crawler():
    async def go():
        async with httpx.AsyncClient(transport=_transport()) as client:
            return await _refetch_recovered(client, ["https://example.com/fixed", "https://example.com/noindex",
                                                     "https://example.com/blocked", "https://example.com/pdf",
                                                     "https://example.com/still-broken"])
    out = asyncio.run(go())
    fixed = out["https://example.com/fixed"]
    assert fixed["title"] == "Fixed Page" and fixed["word_count"] >= 100
    assert fixed["h1"] == ["Fixed"] and fixed["status"] == 200
    assert fixed["indexable"] is True and fixed["index_reason"] == "Indexable"
    assert fixed["html"] == RECOVERED_HTML and "links" not in fixed  # links are not stored
    noindex = out["https://example.com/noindex"]
    assert noindex["indexable"] is False and noindex["index_reason"] == "noindex"
    blocked = out["https://example.com/blocked"]
    assert blocked["content_type"] == "blocked" and blocked["indexable"] is False
    # Non-HTML and still-failing GETs yield no parsed content at all.
    assert "https://example.com/pdf" not in out and "https://example.com/still-broken" not in out


def test_verify_writes_parsed_fields_for_recovered_page(monkeypatch):
    url = "https://example.com/fixed"
    session = _FakeSession(_rows([(url, 500, 3)]))
    monkeypatch.setattr(verification, "session_scope", _fake_scope(session))
    parsed = {url: {"status": 200, "content_type": "text/html", "title": "Fixed Page", "word_count": 120,
                    "h1": ["Fixed"], "indexable": True, "index_reason": "Indexable", "html": RECOVERED_HTML}}
    result_in = {url: {"statuses": [500, 200], "persistent": False, "recovered": True, "checked": True}}

    async def fake_verify_all(bad):
        assert bad == [(url, 500)]
        return result_in, parsed

    monkeypatch.setattr(verification, "_verify_all", fake_verify_all)
    result = verification.verify(1)
    assert result[url]["persistent"] is False and result[url]["recovered"] is True
    params = [dict(s.compile().params) for s, _ in session.executed]
    update = next(p for p in params if p.get("title") == "Fixed Page")
    assert update["indexable"] is True and update["index_reason"] == "Indexable" and update["status"] == 200
    assert update["word_count"] == 120
    html_row = next(p for p in params if "html" in p and isinstance(p["html"], bytes))
    assert zlib.decompress(html_row["html"]).decode() == RECOVERED_HTML


def test_verify_labels_recovery_when_refetch_fails(monkeypatch):
    url = "https://example.com/flaky"
    session = _FakeSession(_rows([(url, 0, 0)]))
    monkeypatch.setattr(verification, "session_scope", _fake_scope(session))

    async def fake_verify_all(bad):
        return ({url: {"statuses": [0, 200], "persistent": False, "recovered": True, "checked": True}}, {})

    monkeypatch.setattr(verification, "_verify_all", fake_verify_all)
    verification.verify(1)
    params = [dict(s.compile().params) for s, _ in session.executed]
    assert params and params[0]["status"] == 200
    assert params[0]["index_reason"] == RECOVERED_UNPARSED


# ---------- consumer: indexability ----------
def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(pages, verification=None, sitemap=None):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="e.com", start_url="https://e.com/", cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[],
              verification=verification or {})
    ctx._links_to = {}
    return ctx


def _by_key(ctx, key):
    return next((i for i in ctx.issues if i["key"] == key), None)


def test_unchecked_server_errors_are_likely_not_persistent():
    pages = [_page("https://e.com/", depth=0),
             _page("https://e.com/ok1"), _page("https://e.com/ok2"),
             _page("https://e.com/down", status=500, indexable=False, index_reason="HTTP 500"),
             _page("https://e.com/unchecked", status=500, indexable=False, index_reason="HTTP 500"),
             _page("https://e.com/no-entry", status=0, indexable=False, index_reason="Fetch failed")]
    v = {"https://e.com/down": {"statuses": [500, 500], "persistent": True, "checked": True},
         "https://e.com/unchecked": {"statuses": [500], "persistent": None, "checked": False}}
    ctx = _ctx(pages, verification=v)
    indexability.run(ctx)
    confirmed = _by_key(ctx, "server-errors")
    assert confirmed is not None and confirmed["pages"] == ["https://e.com/down"]
    assert confirmed["confidence"] == "Confirmed"
    unchecked = _by_key(ctx, "server-errors-unchecked")
    assert unchecked is not None and unchecked["confidence"] == "Likely"
    assert set(unchecked["pages"]) == {"https://e.com/unchecked", "https://e.com/no-entry"}


def test_broken_internal_confidence_drops_when_not_all_rechecked():
    pages = [_page("https://e.com/", depth=0), _page("https://e.com/ok1"), _page("https://e.com/ok2"),
             _page("https://e.com/gone", status=404, indexable=False, index_reason="HTTP 404"),
             _page("https://e.com/also-gone", status=404, indexable=False, index_reason="HTTP 404")]
    v = {"https://e.com/gone": {"statuses": [404, 404], "persistent": True, "checked": True},
         "https://e.com/also-gone": {"statuses": [404], "persistent": None, "checked": False}}
    ctx = _ctx(pages, verification=v)
    indexability.run(ctx)
    assert _by_key(ctx, "broken-internal")["confidence"] == "Likely"
    v2 = {u: {"statuses": [404, 404], "persistent": True, "checked": True}
          for u in ("https://e.com/gone", "https://e.com/also-gone")}
    ctx2 = _ctx(pages, verification=v2)
    indexability.run(ctx2)
    assert _by_key(ctx2, "broken-internal")["confidence"] == "Confirmed"


def test_unparsed_recovered_page_excluded_from_sitemap_dirty():
    recovered = _page("https://e.com/recovered", status=200, content_type=None, indexable=False,
                      index_reason=RECOVERED_UNPARSED)
    dirty = _page("https://e.com/broken", status=404, indexable=False, index_reason="HTTP 404")
    pages = [_page("https://e.com/", depth=0), _page("https://e.com/ok1"), _page("https://e.com/ok2"),
             recovered, dirty]
    ctx = _ctx(pages, sitemap={"https://e.com/recovered", "https://e.com/broken"})
    indexability.run(ctx)
    row = _by_key(ctx, "sitemap-dirty")
    assert row is not None and row["pages"] == ["https://e.com/broken"]
