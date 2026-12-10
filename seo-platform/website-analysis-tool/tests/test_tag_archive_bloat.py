"""Tests for the tag/category archive index bloat check (B-N4). Run: pytest -q

Real example from desertwaterservices.com (Johna's audit, DW-04):
~370 of 478 indexed URLs were tag archives.
Mocks / synthetic data only, never live crawls or live GSC calls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pipeline  # noqa: E402
from checks import index_bloat  # noqa: E402
from checks.context import Ctx  # noqa: E402

BASE = "https://desertwaterservices.com"


def _page(url, indexable=True):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable,
            "index_reason": "Indexable" if indexable else "noindex",
            "source": "crawl", "meta_robots": "", "x_robots": "",
            "canonical": "", "hreflang": [], "inlinks": 0, "depth": 1}


def _ctx(pages, gsc=None):
    idx = [p for p in pages if p["indexable"]]
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain="desertwaterservices.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=idx,
               sitemap=set(), sitemap_files={}, templates=[], links=[], gsc=gsc)


def _rows(urls):
    return [{"page": u, "query": "water softener tucson", "impressions": 10,
             "clicks": 1, "position": 5.0} for u in urls]


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "tag-archive-bloat")


def test_desertwater_370_of_478_flagged_with_ratio():
    tags = [f"{BASE}/tag/water-{i}/" for i in range(370)]
    content = [f"{BASE}/blog/post-{i}/" for i in range(108)]
    c = _ctx([], gsc={"rows": _rows(tags + content)})
    index_bloat.run(c)
    assert "tag-archive-bloat" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"]["archive_urls"] == 370
    assert issue["evidence"]["indexed_total"] == 478
    assert issue["evidence"]["content_urls"] == 108
    assert issue["evidence"]["archive_share"] == round(370 / 478, 3)
    assert "370 of 478" in issue["title"]
    assert issue["source"] == "Google Search Console"
    assert len(issue["pages"]) == 370
    assert len(issue["evidence"]["top_archives"]) == 25


def test_mostly_content_index_quiet_gsc():
    tags = [f"{BASE}/tag/water-{i}/" for i in range(5)]
    content = [f"{BASE}/blog/post-{i}/" for i in range(100)]
    c = _ctx([], gsc={"rows": _rows(tags + content)})
    index_bloat.run(c)
    assert _keys(c) == set()


def test_exactly_half_quiet_just_over_flagged():
    # Share must be strictly more than half: 10/20 is quiet, 11/20 flags.
    c = _ctx([], gsc={"rows": _rows([f"{BASE}/tag/t-{i}/" for i in range(10)]
                                    + [f"{BASE}/blog/p-{i}/" for i in range(10)])})
    index_bloat.run(c)
    assert _keys(c) == set()
    c2 = _ctx([], gsc={"rows": _rows([f"{BASE}/tag/t-{i}/" for i in range(11)]
                                     + [f"{BASE}/blog/p-{i}/" for i in range(9)])})
    index_bloat.run(c2)
    assert "tag-archive-bloat" in _keys(c2)


def test_small_site_quiet_despite_high_share():
    # 6 of 8 indexed URLs are tags (75%) but below MIN_ARCHIVE_URLS.
    c = _ctx([], gsc={"rows": _rows([f"{BASE}/tag/t-{i}/" for i in range(6)]
                                    + [f"{BASE}/blog/p-{i}/" for i in range(2)])})
    index_bloat.run(c)
    assert _keys(c) == set()


def test_category_archives_count_too():
    tags = [f"{BASE}/category/topic-{i}/" for i in range(30)]
    content = [f"{BASE}/blog/post-{i}/" for i in range(10)]
    c = _ctx([], gsc={"rows": _rows(tags + content)})
    index_bloat.run(c)
    assert "tag-archive-bloat" in _keys(c)
    assert _issue(c)["evidence"]["archive_urls"] == 30


def test_gsc_inspections_pass_counts_fail_does_not():
    # No rows at all: PASS inspections alone build the indexed set,
    # and a non-PASS verdict is not indexed.
    ins = ([{"url": f"{BASE}/tag/t-{i}/", "verdict": "PASS"} for i in range(12)]
           + [{"url": f"{BASE}/blog/p-{i}/", "verdict": "PASS"} for i in range(5)]
           + [{"url": f"{BASE}/tag/unindexed/", "verdict": "FAIL",
               "coverage_state": "Crawled - currently not indexed"}])
    c = _ctx([], gsc={"rows": [], "inspections": ins})
    index_bloat.run(c)
    assert "tag-archive-bloat" in _keys(c)
    issue = _issue(c)
    assert issue["evidence"]["archive_urls"] == 12
    assert issue["evidence"]["indexed_total"] == 17
    assert f"{BASE}/tag/unindexed/" not in issue["pages"]


def test_no_gsc_data_estimate_label_not_confident():
    pages = ([_page(f"{BASE}/tag/water-{i}/") for i in range(30)]
             + [_page(f"{BASE}/blog/post-{i}/") for i in range(10)])
    c = _ctx(pages, gsc=None)
    index_bloat.run(c)
    assert "tag-archive-bloat" in _keys(c)
    issue = _issue(c)
    assert "estimate" in issue["title"].lower()
    assert "Verify in Search Console" in issue["detail"]
    assert "verify in Search Console" in issue["title"]
    assert issue["confidence"] == "Needs manual check"
    assert issue["impact"] == 3
    assert issue["evidence"]["archive_urls"] == 30
    assert issue["evidence"]["indexed_total"] == 40


def test_no_gsc_data_mostly_content_quiet():
    pages = ([_page(f"{BASE}/tag/water-{i}/") for i in range(5)]
             + [_page(f"{BASE}/blog/post-{i}/") for i in range(100)])
    c = _ctx(pages, gsc=None)
    index_bloat.run(c)
    assert _keys(c) == set()


def test_empty_index_quiet():
    c = _ctx([], gsc={"rows": [], "inspections": []})
    index_bloat.run(c)
    assert _keys(c) == set()
    c2 = _ctx([], gsc=None)
    index_bloat.run(c2)
    assert _keys(c2) == set()


def test_real_post_with_tag_in_slug_quiet():
    urls = [f"{BASE}/blog/tagging-tips/",
            f"{BASE}/water-softener-tag/",
            f"{BASE}/blog/how-to-tag-photos/"]
    c = _ctx([], gsc={"rows": _rows(urls)})
    index_bloat.run(c)
    assert _keys(c) == set()


def test_tag_pagination_counts_as_archive():
    tags = [f"{BASE}/tag/water-{i}/" for i in range(10)] + [f"{BASE}/tag/popular/page/2/",
                                                           f"{BASE}/tag/popular/page/3/"]
    content = [f"{BASE}/blog/post-{i}/" for i in range(5)]
    c = _ctx([], gsc={"rows": _rows(tags + content)})
    index_bloat.run(c)
    assert "tag-archive-bloat" in _keys(c)
    assert _issue(c)["evidence"]["archive_urls"] == 12


def test_registered_in_pipeline():
    assert index_bloat in pipeline.CHECK_MODULES
