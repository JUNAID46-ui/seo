"""Tests for P1-06: crawl-coverage false positive in list mode.

In list mode the crawler visits exactly the URLs the user listed, so a
1-URL list crawl is complete by definition — yet the crawl-coverage
check fired whenever <= 2 HTML pages were crawled, because it could
not tell list mode from a broken link-following crawl. The engine
stores the mode in c.stats["probes"]["list_mode"]; the check must
skip the issue when that flag is true and keep firing for
link-following crawls.

All tests use mocks / synthetic rows only — no live crawl, no live HTTP,
no database.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import indexability  # noqa: E402
from checks.context import Ctx  # noqa: E402


def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(pages, stats=None, sitemap=None):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats=stats or {}),
              site=SimpleNamespace(domain="e.com", start_url="https://e.com/", cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[],
              verification={})
    ctx._links_to = {}
    return ctx


def _by_key(ctx, key):
    return next((i for i in ctx.issues if i["key"] == key), None)


def test_one_url_list_mode_crawl_is_quiet():
    """A 1-URL list crawl is complete by definition: no crawl-coverage issue."""
    pages = [_page("https://e.com/", depth=0)]
    ctx = _ctx(pages, stats={"probes": {"list_mode": True}})
    indexability.run(ctx)
    assert _by_key(ctx, "crawl-coverage") is None


def test_two_page_list_mode_crawl_is_quiet():
    """A 2-URL list crawl is also complete: no crawl-coverage issue."""
    pages = [_page("https://e.com/", depth=0), _page("https://e.com/about")]
    ctx = _ctx(pages, stats={"probes": {"list_mode": True}})
    indexability.run(ctx)
    assert _by_key(ctx, "crawl-coverage") is None


def test_two_page_link_mode_crawl_still_fires():
    """A 2-page link-following crawl still fires the impact-5 issue."""
    pages = [_page("https://e.com/", depth=0), _page("https://e.com/about")]
    ctx = _ctx(pages, stats={"probes": {"list_mode": False}})
    indexability.run(ctx)
    row = _by_key(ctx, "crawl-coverage")
    assert row is not None
    assert row["impact"] == 5
    assert "2 pages" in row["title"]


def test_one_page_link_mode_without_flag_still_fires():
    """Legacy stats with no list_mode flag behave as link mode (fires)."""
    pages = [_page("https://e.com/", depth=0)]
    ctx = _ctx(pages, stats={})
    indexability.run(ctx)
    row = _by_key(ctx, "crawl-coverage")
    assert row is not None
    assert "1 page" in row["title"]


def test_normal_larger_crawl_unaffected():
    """A larger link-mode crawl never raised crawl-coverage, and still doesn't."""
    pages = [_page("https://e.com/", depth=0)] + [
        _page(f"https://e.com/p{i}") for i in range(1, 6)]
    ctx = _ctx(pages, stats={"probes": {"list_mode": False}})
    indexability.run(ctx)
    assert _by_key(ctx, "crawl-coverage") is None


def test_normal_larger_list_mode_crawl_unaffected():
    """A larger list-mode crawl is quiet too (it was already quiet)."""
    pages = [_page("https://e.com/", depth=0)] + [
        _page(f"https://e.com/p{i}") for i in range(1, 6)]
    ctx = _ctx(pages, stats={"probes": {"list_mode": True}})
    indexability.run(ctx)
    assert _by_key(ctx, "crawl-coverage") is None
