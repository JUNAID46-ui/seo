"""Tests for the junk-indexed check (B-N7). Run: pytest -q

Real examples from desertwaterservices.com (Johna's audit, DW-06):
/404-2/, /thank-you/, /category/uncategorized/, /author/junaidseo/.
Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _junk_indexed, run as indexability_run  # noqa: E402

BASE = "https://desertwaterservices.com"


def _page(url, indexable=True, source="crawl"):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable,
            "index_reason": "Indexable" if indexable else "noindex",
            "source": source, "meta_robots": "" if indexable else "noindex",
            "x_robots": "", "canonical": "", "hreflang": [], "inlinks": 0,
            "depth": 1}


def _ctx(pages, sitemap=None):
    idx = [p for p in pages if p["indexable"]]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="desertwaterservices.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "junk-indexed")


def test_thank_you_page_indexable_flagged():
    c = _ctx([_page(BASE + "/thank-you/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/thank-you/"] == "thank-you / confirmation page"


def test_404_page_indexable_flagged():
    c = _ctx([_page(BASE + "/404-2/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/404-2/"] == "404 page"


def test_uncategorized_category_flagged_including_pagination():
    c = _ctx([_page(BASE + "/category/uncategorized/"),
              _page(BASE + "/category/uncategorized/page/2/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/category/uncategorized/"] == "uncategorized category"
    assert _issue(c)["evidence"][BASE + "/category/uncategorized/page/2/"] == "uncategorized category"


def test_author_archive_flagged_with_username_note():
    c = _ctx([_page(BASE + "/author/johndoe/")])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"][BASE + "/author/johndoe/"] == "author archive — exposes WordPress username 'johndoe'"
    assert "johndoe" in issue["detail"] and "username" in issue["detail"]


def test_noindex_junk_pages_stay_quiet():
    c = _ctx([_page(BASE + "/thank-you/", indexable=False),
              _page(BASE + "/404-2/", indexable=False),
              _page(BASE + "/category/uncategorized/", indexable=False),
              _page(BASE + "/author/johndoe/", indexable=False)])
    _junk_indexed(c)
    assert _keys(c) == set()


def test_normal_blog_post_quiet():
    c = _ctx([_page(BASE + "/blog/how-long-do-water-systems-last/"),
              _page(BASE + "/water-softener-vs-filter/")])
    _junk_indexed(c)
    assert _keys(c) == set()


def test_sitemap_junk_page_flagged_but_bare_author_quiet():
    # A junk URL found via the sitemap and fetched as indexable counts too.
    c = _ctx([_page(BASE + "/thank-you/", source="sitemap")],
             sitemap=[BASE + "/thank-you/"])
    _junk_indexed(c)
    assert "junk-indexed" in _keys(c)
    c2 = _ctx([_page(BASE + "/author/")])
    _junk_indexed(c2)
    assert _keys(c2) == set()


def test_real_post_about_404_errors_not_flagged():
    # Whole-segment match only: a genuine article about 404s is not junk.
    c = _ctx([_page(BASE + "/blog/404-errors-explained/")])
    _junk_indexed(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_junk():
    pages = [_page(BASE + "/"),
             _page(BASE + "/thank-you/"),
             _page(BASE + "/author/johndoe/"),
             _page(BASE + "/blog/how-long-do-water-systems-last/")]
    c = _ctx(pages)
    indexability_run(c)
    assert "junk-indexed" in _keys(c)
    assert set(_issue(c)["pages"]) == {BASE + "/thank-you/", BASE + "/author/johndoe/"}
