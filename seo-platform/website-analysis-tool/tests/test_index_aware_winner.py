"""Tests for the index-status-aware winner (B-N3). Run: pytest -q

When a duplicate-slug-set (B-N1) or a same-topic-cluster (B-N2) has
several pages, the finding should name the one page to keep — the
member with the strongest index signal (indexed > indexable with
unknown status > not indexed) — and say why that page wins. The
signal comes from GSC URL Inspection verdicts (PASS = indexed);
the crawl's indexable flag alone never names a winner. Without any
GSC inspection data the finding falls back to the existing behaviour
(the generic "keep the indexed one" fix, no URL named).
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import run as cannibalisation_run  # noqa: E402
from checks.context import Ctx  # noqa: E402


def _page(url, title="", indexable=True):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable, "title": title, "word_count": 500}


def _ctx(pages, gsc=None, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[], gsc=gsc)


def _run(pages, gsc=None):
    c = _ctx(pages, gsc=gsc)
    cannibalisation_run(c)
    return c


def _issue(c, key):
    found = [i for i in c.issues if i["key"] == key]
    return found[0] if found else None


# ---------- duplicate-slug-set winner ----------
def test_slug_set_indexed_copy_named_winner():
    # DW-02: only the -2 copy is indexed — it wins, and the detail
    # names it and says why.
    pages = [
        _page("https://e.com/slug/", "Slug", indexable=True),
        _page("https://e.com/slug-2/", "Slug", indexable=True),
    ]
    gsc = {"inspections": [
        {"url": "https://e.com/slug/", "verdict": "FAIL", "coverage_state": "Crawled - currently not indexed"},
        {"url": "https://e.com/slug-2/", "verdict": "PASS", "coverage_state": "Indexed, not submitted in sitemap"},
    ]}
    c = _run(pages, gsc=gsc)
    issue = _issue(c, "duplicate-slug-set")
    assert issue is not None
    s = issue["evidence"]["sets"][0]
    assert s["winner"] == {"url": "https://e.com/slug-2/",
                           "reason": "the only page Google has indexed (GSC inspection: PASS)"}
    assert "https://e.com/slug-2/" in issue["detail"]
    assert "only page Google has indexed" in issue["detail"]


def test_slug_set_indexable_unknown_beats_confirmed_not_indexed():
    # Only the base copy was inspected (FAIL); the -2 copy allows
    # indexing but was never inspected — it still wins over the
    # confirmed-not-indexed page.
    pages = [
        _page("https://e.com/slug/", "Slug", indexable=True),
        _page("https://e.com/slug-2/", "Slug", indexable=True),
    ]
    gsc = {"inspections": [
        {"url": "https://e.com/slug/", "verdict": "FAIL", "coverage_state": "Crawled - currently not indexed"},
    ]}
    c = _run(pages, gsc=gsc)
    issue = _issue(c, "duplicate-slug-set")
    s = issue["evidence"]["sets"][0]
    assert s["winner"]["url"] == "https://e.com/slug-2/"
    assert "only page that allows indexing" in s["winner"]["reason"]


def test_slug_set_no_gsc_data_names_no_winner():
    # No inspection data at all: fallback — no winner named, even
    # though only one copy is indexable.
    pages = [
        _page("https://e.com/slug/", "Slug", indexable=False),
        _page("https://e.com/slug-2/", "Slug", indexable=True),
    ]
    c = _run(pages, gsc=None)
    issue = _issue(c, "duplicate-slug-set")
    assert issue is not None
    assert issue["evidence"]["sets"][0]["winner"] is None
    assert "Index status names the winner" not in issue["detail"]
    # The generic rule is still there.
    assert "if only one is indexed, keep that one" in issue["fix"]


def test_slug_set_both_indexed_names_no_winner():
    # Two indexed copies tie — there is no single winner to name.
    pages = [
        _page("https://e.com/slug/", "Slug", indexable=True),
        _page("https://e.com/slug-2/", "Slug", indexable=True),
    ]
    gsc = {"inspections": [
        {"url": "https://e.com/slug/", "verdict": "PASS"},
        {"url": "https://e.com/slug-2/", "verdict": "PASS"},
    ]}
    c = _run(pages, gsc=gsc)
    issue = _issue(c, "duplicate-slug-set")
    assert issue["evidence"]["sets"][0]["winner"] is None
    assert "Index status names the winner" not in issue["detail"]


# ---------- same-topic-cluster winner ----------
def test_cluster_indexed_page_beats_higher_traffic_unindexed_page():
    # The unindexed page got far more GSC clicks, but index status
    # outranks traffic: the indexed page is the winner.
    pages = [
        _page("https://e.com/whole-house-water-filtration-cost/",
              "Whole House Water Filtration Cost"),
        _page("https://e.com/how-much-does-whole-house-water-filtration-cost/",
              "How Much Does Whole House Water Filtration Cost?"),
    ]
    gsc = {
        "rows": [
            {"query": "whole house water filtration cost", "page": "https://e.com/whole-house-water-filtration-cost/",
             "clicks": 12, "impressions": 90, "position": 8.0},
            {"query": "whole house water filtration cost", "page": "https://e.com/how-much-does-whole-house-water-filtration-cost/",
             "clicks": 240, "impressions": 1800, "position": 4.0},
        ],
        "inspections": [
            {"url": "https://e.com/whole-house-water-filtration-cost/", "verdict": "PASS"},
            {"url": "https://e.com/how-much-does-whole-house-water-filtration-cost/", "verdict": "FAIL",
             "coverage_state": "Crawled - currently not indexed"},
        ],
    }
    c = _run(pages, gsc=gsc)
    issue = _issue(c, "same-topic-cluster")
    assert issue is not None
    cl = issue["evidence"]["clusters"][0]
    assert cl["winner"] == {"url": "https://e.com/whole-house-water-filtration-cost/",
                            "reason": "the only page Google has indexed (GSC inspection: PASS)"}
    assert "https://e.com/whole-house-water-filtration-cost/" in issue["detail"]
    assert "only page Google has indexed" in issue["detail"]


def test_cluster_no_gsc_data_names_no_winner():
    pages = [
        _page("https://e.com/whole-house-water-filtration-cost/",
              "Whole House Water Filtration Cost"),
        _page("https://e.com/whole-house-water-filtration-costs/",
              "Whole House Water Filtration Costs"),
    ]
    c = _run(pages, gsc=None)
    issue = _issue(c, "same-topic-cluster")
    assert issue is not None
    assert issue["evidence"]["clusters"][0]["winner"] is None
    assert "Index status names the winner" not in issue["detail"]
