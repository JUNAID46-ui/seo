"""Tests for the feed-url-waste check (B-N6). Run: pytest -q

Real example from desertwaterservices.com (Johna's audit, DW-04):
thousands of /tag/.../feed/ URLs being crawled.
Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _feed_url_waste, run as indexability_run  # noqa: E402

BASE = "https://desertwaterservices.com"


def _page(url, indexable=True, source="crawl", status=200,
          content_type="text/html", index_reason=None, meta_robots="",
          x_robots=""):
    # A crawled feed is XML, not HTML: the real crawler records it
    # with index_reason "Not HTML" and no indexable flag at all.
    if content_type == "application/rss+xml":
        indexable, index_reason = None, "Not HTML"
    return {"url": url, "status": status, "content_type": content_type,
            "indexable": indexable,
            "index_reason": index_reason if index_reason is not None else ("Indexable" if indexable else "noindex"),
            "source": source, "meta_robots": meta_robots,
            "x_robots": x_robots, "canonical": "", "hreflang": [], "inlinks": 0,
            "depth": 1}


def _ctx(pages, sitemap=None):
    # html / indexable computed the same way Ctx.load does: only 200
    # HTML pages are html, only flagged pages are indexable.
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    idx = [p for p in pages if p.get("indexable")]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="desertwaterservices.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "feed-url-waste")


def test_feed_in_crawl_flagged():
    c = _ctx([_page(BASE + "/feed/", content_type="application/rss+xml")])
    _feed_url_waste(c)
    assert "feed-url-waste" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"][BASE + "/feed/"] == "Found: crawled"
    assert BASE + "/feed/" in issue["pages"]


def test_tag_feed_in_sitemap_flagged():
    c = _ctx([_page(BASE + "/tag/hard-water-tucson/feed/", source="sitemap",
                    content_type="application/rss+xml")],
             sitemap=[BASE + "/tag/hard-water-tucson/feed/"])
    _feed_url_waste(c)
    assert "feed-url-waste" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/tag/hard-water-tucson/feed/"] == "Found: sitemap"


def test_sitemap_only_feed_with_no_page_row_flagged():
    # In the sitemap, never fetched: no page row, indexable state
    # unknown — still waste, it asks Google to crawl it.
    c = _ctx([], sitemap=[BASE + "/tag/water-filtration-tucson/feed/"])
    _feed_url_waste(c)
    assert "feed-url-waste" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/tag/water-filtration-tucson/feed/"] == "Found: sitemap"


def test_comments_feed_flagged_and_crawled_plus_sitemap_noted():
    c = _ctx([_page(BASE + "/comments/feed/", content_type="application/rss+xml"),
              _page(BASE + "/feed/", content_type="application/rss+xml")],
             sitemap=[BASE + "/comments/feed/"])
    _feed_url_waste(c)
    assert "feed-url-waste" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"][BASE + "/comments/feed/"] == "Found: crawled + sitemap"
    assert issue["evidence"][BASE + "/feed/"] == "Found: crawled"
    assert "2 feed URLs" in issue["title"]
    assert "2 were reached by following links and 1 are listed in the sitemap" in issue["detail"]


def test_normal_blog_page_quiet():
    c = _ctx([_page(BASE + "/blog/how-long-do-water-systems-last/"),
              _page(BASE + "/water-softener-vs-filter/")])
    _feed_url_waste(c)
    assert _keys(c) == set()


def test_real_post_with_feed_in_slug_quiet():
    # Whole-segment match only: a genuine article about feeding stays quiet.
    c = _ctx([_page(BASE + "/blog/how-to-feed-your-dog/"),
              _page(BASE + "/blog/feedback-tips/")])
    _feed_url_waste(c)
    assert _keys(c) == set()


def test_noindex_feed_stays_quiet():
    c = _ctx([_page(BASE + "/feed/", indexable=False, meta_robots="noindex",
                    index_reason="noindex")])
    _feed_url_waste(c)
    assert _keys(c) == set()


def test_robots_blocked_feed_stays_quiet_even_when_in_sitemap():
    # Already blocked: handled, even though the sitemap still lists it.
    c = _ctx([_page(BASE + "/tag/hard-water-tucson/feed/", source="sitemap",
                    status=0, indexable=False, index_reason="Blocked by robots.txt")],
             sitemap=[BASE + "/tag/hard-water-tucson/feed/"])
    _feed_url_waste(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_feed_waste():
    pages = [_page(BASE + "/"),
             _page(BASE + "/blog/how-long-do-water-systems-last/"),
             _page(BASE + "/tag/hard-water-tucson/feed/", content_type="application/rss+xml"),
             _page(BASE + "/feed/", content_type="application/rss+xml")]
    c = _ctx(pages)
    indexability_run(c)
    assert "feed-url-waste" in _keys(c)
    assert set(_issue(c)["pages"]) == {BASE + "/tag/hard-water-tucson/feed/", BASE + "/feed/"}
