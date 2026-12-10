"""Tests that GSC URLs match crawled URLs ignoring a trailing slash (P2-02).

Before the fix, checks/search_console matched GSC pages against crawled
URLs exactly, while scoring/priority only fell back to url.rstrip("/") —
so a GSC URL …/page/ never matched the crawled …/page: its clicks were
missed, "pages with clicks now non-indexable" under-reported, and the
priority scorer gave the page no click importance. Both sides now share
scoring.priority.normalize_url, which strips only trailing slashes.

All tests use mocks / synthetic rows only — no live crawl, no live HTTP,
no database. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import search_console  # noqa: E402
from checks.context import Ctx  # noqa: E402
from scoring.priority import normalize_url, score  # noqa: E402


# ---------- fake crawl context ----------
def _page(url, indexable=True, index_reason=""):
    return {"url": url, "depth": 1, "status": 200, "content_type": "text/html",
            "indexable": indexable, "index_reason": index_reason,
            "source": "crawl", "template_id": None}


def _ctx(pages, gsc=None):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="example.co.uk", start_url="https://example.co.uk/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=[p for p in pages if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[], gsc=gsc)


def _row(page, clicks=10):
    # Small impressions / page-1 position: keeps cannibalization and
    # striking-distance quiet so only traffic-nonindexable can fire.
    return {"query": "custom boxes", "page": page, "clicks": clicks, "impressions": 5, "position": 5.0}


def _inspection(url, verdict="FAIL"):
    return {"url": url, "verdict": verdict, "coverage_state": "Crawled - currently not indexed"}


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(pages):
    return {"title": "2 pages have no H1", "impact": 4, "effort": 2, "pages": pages}


# ---------- the shared helper ----------
def test_normalize_url_strips_only_trailing_slash():
    assert normalize_url("https://example.co.uk/page/") == "https://example.co.uk/page"
    assert normalize_url("https://example.co.uk/page") == "https://example.co.uk/page"
    assert normalize_url("https://example.co.uk/page//") == "https://example.co.uk/page"
    assert normalize_url("https://example.co.uk/") == "https://example.co.uk"
    assert normalize_url("") == ""
    # Nothing else is normalized: a different path, case or query is a
    # different URL and must still not match.
    assert normalize_url("https://example.co.uk/Page") != normalize_url("https://example.co.uk/page")
    assert normalize_url("https://example.co.uk/page?x=1") != normalize_url("https://example.co.uk/page")
    assert normalize_url("https://example.co.uk/other") != normalize_url("https://example.co.uk/page")


# ---------- traffic-nonindexable ----------
def test_traffic_nonindexable_fires_for_gsc_slash_variant():
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")],
             gsc={"rows": [_row("https://example.co.uk/page/", clicks=12)], "inspections": []})
    search_console.run(c)
    assert "traffic-nonindexable" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "traffic-nonindexable")
    assert issue["pages"] == ["https://example.co.uk/page"]  # the crawled URL, not the GSC form
    assert issue["evidence"]["https://example.co.uk/page"] == "12 clicks, now: noindex"


def test_traffic_nonindexable_fires_for_crawled_slash_variant():
    c = _ctx([_page("https://example.co.uk/page/", indexable=False, index_reason="noindex")],
             gsc={"rows": [_row("https://example.co.uk/page", clicks=5)], "inspections": []})
    search_console.run(c)
    assert "traffic-nonindexable" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "traffic-nonindexable")
    assert issue["pages"] == ["https://example.co.uk/page/"]


def test_traffic_nonindexable_still_fires_on_exact_match():
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")],
             gsc={"rows": [_row("https://example.co.uk/page", clicks=7)], "inspections": []})
    search_console.run(c)
    assert "traffic-nonindexable" in _keys(c)


def test_slash_variants_clicks_are_summed():
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")],
             gsc={"rows": [_row("https://example.co.uk/page", clicks=6),
                           _row("https://example.co.uk/page/", clicks=4)], "inspections": []})
    search_console.run(c)
    issue = next(i for i in c.issues if i["key"] == "traffic-nonindexable")
    assert issue["evidence"]["https://example.co.uk/page"] == "10 clicks, now: noindex"


# ---------- priority scorer: clicks attributed ----------
def test_clicks_attributed_across_slash_variants_in_priority_score():
    page = "https://example.co.uk/page"
    with_slash = _ctx([_page(page)], gsc={"rows": [_row(page + "/", clicks=10)], "inspections": []})
    exact = _ctx([_page(page)], gsc={"rows": [_row(page, clicks=10)], "inspections": []})
    no_clicks = _ctx([_page(page)], gsc={"rows": [], "inspections": []})
    # The GSC-with-slash case is the one the old rstrip fallback missed:
    # clicks.get(url) missed and clicks.get(url.rstrip("/")) was the same
    # key, so the page got no click importance at all.
    assert score([_issue([page])], with_slash)[0]["priority"] == score([_issue([page])], exact)[0]["priority"] == 8.0
    assert score([_issue([page])], no_clicks)[0]["priority"] == 4.0
    # Reverse direction: crawled URL with slash, GSC URL without.
    crawled_slash = _ctx([_page(page + "/")], gsc={"rows": [_row(page, clicks=10)], "inspections": []})
    assert score([_issue([page + "/"])], crawled_slash)[0]["priority"] == 8.0


# ---------- gsc-not-indexed ----------
def test_gsc_not_indexed_fires_for_slash_variant():
    c = _ctx([_page("https://example.co.uk/page", indexable=True)],
             gsc={"rows": [], "inspections": [_inspection("https://example.co.uk/page/")]})
    search_console.run(c)
    assert "gsc-not-indexed" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "gsc-not-indexed")
    assert issue["pages"] == ["https://example.co.uk/page"]  # the crawled URL
    # Reverse direction: crawled URL with slash, inspection URL without.
    c = _ctx([_page("https://example.co.uk/page/", indexable=True)],
             gsc={"rows": [], "inspections": [_inspection("https://example.co.uk/page")]})
    search_console.run(c)
    assert "gsc-not-indexed" in _keys(c)


# ---------- exact non-matches still do not match ----------
def test_exact_non_matching_urls_still_do_not_match():
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")],
             gsc={"rows": [_row("https://example.co.uk/other", clicks=10),
                           _row("https://example.co.uk/page2", clicks=10),
                           _row("https://example.co.uk/Page", clicks=10),
                           _row("https://example.co.uk/page", clicks=0)],
                  "inspections": []})
    search_console.run(c)
    assert "traffic-nonindexable" not in _keys(c)
    # An inspection of a different URL (slash variant or not) is quiet too,
    # and a PASS verdict on the matching page is quiet.
    c = _ctx([_page("https://example.co.uk/page", indexable=True)],
             gsc={"rows": [], "inspections": [_inspection("https://example.co.uk/other/"),
                                              _inspection("https://example.co.uk/page", verdict="PASS")]})
    search_console.run(c)
    assert "gsc-not-indexed" not in _keys(c)


# ---------- no GSC data ----------
def test_no_gsc_data_is_quiet():
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")], gsc=None)
    search_console.run(c)
    assert c.issues == []
    c = _ctx([_page("https://example.co.uk/page", indexable=False, index_reason="noindex")],
             gsc={"rows": [], "inspections": []})
    search_console.run(c)
    assert c.issues == []
