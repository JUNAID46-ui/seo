"""Tests for tag-page de-duplication (P2-27). Run: pytest -q

A tag/category/topic archive competing with a real content page for
the same topic belongs to tag-page-cannibalisation (B-N5) only — the
same pair must not also appear as a B-N2 same-topic cluster. Tag-vs-tag
and page-vs-page pairs still belong to the clusters. Synthetic data
only; no network, no key.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import run as cannibalisation_run  # noqa: E402
from checks.context import Ctx  # noqa: E402


def _page(url, title, indexable=True):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable, "title": title, "word_count": 500}


def _ctx(pages, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(pages):
    c = _ctx(pages)
    cannibalisation_run(c)
    return c, {i["key"] for i in c.issues}


def _cluster_pages(c):
    clusters = [i for i in c.issues if i["key"] == "same-topic-cluster"]
    return [p["url"] for cl in clusters for grp in cl["evidence"]["clusters"] for p in grp["pages"]]


def test_tag_plus_page_pair_only_under_tag_page_cannibalisation():
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
    ]
    c, keys = _keys(pages)
    assert "tag-page-cannibalisation" in keys
    assert "same-topic-cluster" not in keys
    issue = [i for i in c.issues if i["key"] == "tag-page-cannibalisation"][0]
    assert issue["evidence"]["pairs"] == [{
        "archive": "https://e.com/tag/water-softener/",
        "page": "https://e.com/water-softener-guide/",
        "shared_words": ["softener", "water"],
    }]


def test_category_and_topic_archives_also_deduped():
    pages = [
        _page("https://e.com/category/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
        _page("https://e.com/topic/water-filtration/", "Water Filtration"),
        _page("https://e.com/water-filtration-systems/", "Water Filtration Systems"),
    ]
    c, keys = _keys(pages)
    assert "tag-page-cannibalisation" in keys
    assert "same-topic-cluster" not in keys
    issue = [i for i in c.issues if i["key"] == "tag-page-cannibalisation"][0]
    assert len(issue["evidence"]["pairs"]) == 2


def test_page_vs_page_cluster_still_works():
    pages = [
        _page("https://e.com/water-softener-cost/", "Water Softener Cost"),
        _page("https://e.com/water-softener-cost-guide/", "Water Softener Cost Guide"),
    ]
    c, keys = _keys(pages)
    assert "same-topic-cluster" in keys
    assert "tag-page-cannibalisation" not in keys


def test_tag_vs_tag_cluster_still_works():
    # Two archives on the same topic still cluster under B-N2; the
    # exclusion only splits archive-vs-page pairs.
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/tag/water-softener-systems/", "Water Softener Systems"),
    ]
    c, keys = _keys(pages)
    assert "same-topic-cluster" in keys
    assert "tag-page-cannibalisation" not in keys


def test_archive_and_page_topics_stay_separate_in_mixed_crawl():
    # A mixed crawl: the archive+page pair is B-N5 only, while an
    # unrelated page-vs-page pair still clusters under B-N2.
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
        _page("https://e.com/water-softener-cost/", "Water Softener Cost"),
        _page("https://e.com/water-softener-cost-guide/", "Water Softener Cost Guide"),
    ]
    c, keys = _keys(pages)
    assert keys == {"tag-page-cannibalisation", "same-topic-cluster"}
    # The archive is in no cluster; the guide page still clusters with
    # the cost pages (page-vs-page), which is a different pair and
    # stays under B-N2.
    assert "https://e.com/tag/water-softener/" not in _cluster_pages(c)
    assert set(_cluster_pages(c)) == {
        "https://e.com/water-softener-guide/",
        "https://e.com/water-softener-cost/",
        "https://e.com/water-softener-cost-guide/",
    }
