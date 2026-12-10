"""Tests for the page-id-links check (B-N24). Run: pytest -q

Real example from junkreliefsquad.com (Johna's audit, JR-05): header
Free Quote, footer links and Learn More buttons use ?page_id=66 etc.
redirecting to /contact-us/.
Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _page_id_links, run as indexability_run  # noqa: E402

BASE = "https://junkreliefsquad.com"


def _page(url, status=200, indexable=True, source="crawl", final_url=""):
    return {"url": url, "status": status, "content_type": "text/html",
            "indexable": indexable,
            "index_reason": "Indexable" if indexable else "noindex",
            "source": source, "meta_robots": "" if indexable else "noindex",
            "x_robots": "", "canonical": url if status == 200 else "",
            "hreflang": [], "inlinks": 0, "depth": 1, "final_url": final_url}


def _link(from_url, to_url, internal=True):
    return {"from_url": from_url, "to_url": to_url, "anchor": "link",
            "internal": internal, "nofollow": False, "zone": "main"}


def _ctx(pages, links, sitemap=None):
    html = [p for p in pages if p["status"] == 200]
    idx = [p for p in html if p["indexable"]]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="junkreliefsquad.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=links)


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "page-id-links")


def test_page_id_links_flagged_with_counts_and_examples():
    pages = [_page(BASE + "/"), _page(BASE + "/services/")]
    links = [_link(BASE + "/", BASE + "/?page_id=66"),
             _link(BASE + "/services/", BASE + "/?page_id=66"),
             _link(BASE + "/", BASE + "/?page_id=988207"),
             _link(BASE + "/", BASE + "/contact-us/")]
    c = _ctx(pages, links)
    _page_id_links(c)
    assert "page-id-links" in _keys(c)
    issue = _issue(c)
    assert issue["title"] == "2 internal links use WordPress ?page_id= URLs instead of permalinks"
    assert "3 internal links" in issue["detail"]
    assert set(issue["pages"]) == {BASE + "/?page_id=66", BASE + "/?page_id=988207"}
    assert set(issue["evidence"]) == {BASE + "/?page_id=66", BASE + "/?page_id=988207"}
    assert BASE + "/" in issue["evidence"][BASE + "/?page_id=66"]
    assert BASE + "/services/" in issue["evidence"][BASE + "/?page_id=66"]
    assert "pretty permalink" in issue["fix"]


def test_page_id_with_extra_params_flagged():
    # ?page_id= is still the WordPress default URL when other params ride along.
    c = _ctx([_page(BASE + "/")], [_link(BASE + "/", BASE + "/?page_id=77&lang=en")])
    _page_id_links(c)
    assert "page-id-links" in _keys(c)
    assert _issue(c)["pages"] == [BASE + "/?page_id=77&lang=en"]


def test_pretty_permalinks_only_quiet():
    pages = [_page(BASE + "/"), _page(BASE + "/contact-us/"), _page(BASE + "/free-quote/")]
    links = [_link(BASE + "/", BASE + "/contact-us/"),
             _link(BASE + "/", BASE + "/free-quote/")]
    c = _ctx(pages, links)
    _page_id_links(c)
    assert _keys(c) == set()


def test_non_numeric_page_id_quiet():
    # WordPress post IDs are numeric; ?page_id=abc is some other parameter.
    c = _ctx([_page(BASE + "/")], [_link(BASE + "/", BASE + "/?page_id=abc")])
    _page_id_links(c)
    assert _keys(c) == set()


def test_redirecting_page_id_link_names_target():
    # JR-05: ?page_id=66 redirects to /contact-us/ — the target is named
    # so the fix is a copy-paste, not a lookup.
    pages = [_page(BASE + "/"),
             _page(BASE + "/?page_id=66", status=301, indexable=False, final_url=BASE + "/contact-us/"),
             _page(BASE + "/contact-us/")]
    links = [_link(BASE + "/", BASE + "/?page_id=66")]
    c = _ctx(pages, links)
    _page_id_links(c)
    assert "page-id-links" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"][BASE + "/?page_id=66"] == f"Linked from: {BASE}/; redirects to {BASE}/contact-us/"
    assert "redirect" in issue["detail"]
    assert "replace" in issue["fix"].lower()


def test_non_redirecting_page_id_link_flagged_without_target():
    # A ?page_id= URL that loads as 200 is still the wrong URL to link to.
    pages = [_page(BASE + "/"),
             _page(BASE + "/?page_id=66")]
    links = [_link(BASE + "/", BASE + "/?page_id=66")]
    c = _ctx(pages, links)
    _page_id_links(c)
    assert "page-id-links" in _keys(c)
    assert "redirects to" not in _issue(c)["evidence"][BASE + "/?page_id=66"]


def test_external_page_id_link_quiet():
    # Internal links only: another site's ?page_id= links are not ours to fix.
    c = _ctx([_page(BASE + "/")],
             [_link(BASE + "/", "https://example.com/?page_id=66", internal=False)])
    _page_id_links(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_page_id_links():
    pages = [_page(BASE + "/"),
             _page(BASE + "/?page_id=66", status=301, indexable=False, final_url=BASE + "/contact-us/"),
             _page(BASE + "/contact-us/")]
    links = [_link(BASE + "/", BASE + "/?page_id=66")]
    c = _ctx(pages, links)
    indexability_run(c)
    assert "page-id-links" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/?page_id=66"].endswith(f"redirects to {BASE + '/contact-us/'}")
