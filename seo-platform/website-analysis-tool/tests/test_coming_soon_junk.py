"""Tests for coming-soon / under-construction junk pages (B-N48).

Extends B-N7: coming-soon / under-construction / maintenance patterns
added to _junk_kind, so an indexable coming-soon page is flagged by the
existing junk-indexed issue — no second junk check. Real example from
shelbydesigngroup.com (Johna's audit, SD-01): /coming-soon/ live with
"Our website is under construction" and set to index, follow.
Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _junk_indexed, _junk_kind, run as indexability_run  # noqa: E402

BASE = "https://shelbydesigngroup.com"


def _page(url, indexable=True, source="crawl"):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable,
            "index_reason": "Indexable" if indexable else "noindex",
            "source": source, "meta_robots": "" if indexable else "noindex",
            "x_robots": "", "canonical": "", "hreflang": [], "inlinks": 0,
            "depth": 1}


def _ctx(pages, sitemap=None):
    idx = [p for p in pages if p["indexable"]]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="shelbydesigngroup.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "junk-indexed")


def test_coming_soon_page_indexable_flagged():
    # SD-01: /coming-soon/ live and indexable.
    assert _junk_kind("/coming-soon/") == ("coming-soon / under-construction page", None)
    c = _ctx([_page(BASE + "/coming-soon/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/coming-soon/"] == "coming-soon / under-construction page"


def test_under_construction_page_flagged():
    assert _junk_kind("/under-construction/") == ("coming-soon / under-construction page", None)
    c = _ctx([_page(BASE + "/under-construction/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)


def test_maintenance_page_flagged():
    assert _junk_kind("/maintenance/") == ("coming-soon / under-construction page", None)
    assert _junk_kind("/maintenance-mode/") == ("coming-soon / under-construction page", None)
    c = _ctx([_page(BASE + "/maintenance/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)


def test_noindex_coming_soon_page_stays_quiet():
    # junk-indexed only flags indexable pages: a noindex coming-soon
    # page is already handled and stays quiet.
    c = _ctx([_page(BASE + "/coming-soon/", indexable=False)])
    _junk_indexed(c)
    assert _keys(c) == set()


def test_real_post_about_coming_soon_features_not_flagged():
    # Whole-segment rule: a genuine post about coming-soon features is
    # not a coming-soon placeholder page.
    assert _junk_kind("/blog/coming-soon-features/") == (None, None)
    c = _ctx([_page(BASE + "/blog/coming-soon-features/")])
    _junk_indexed(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_coming_soon():
    pages = [_page(BASE + "/"),
             _page(BASE + "/coming-soon/"),
             _page(BASE + "/blog/coming-soon-features/")]
    c = _ctx(pages)
    indexability_run(c)
    assert "junk-indexed" in _keys(c)
    assert set(_issue(c)["pages"]) == {BASE + "/coming-soon/"}
