"""Tests for same-topic clusters (B-N2). Run: pytest -q

Pages with DIFFERENT slugs whose titles/slugs share most of their
content words compete for the same topic — keyword cannibalisation
that the numbered-copy check (B-N1) and the SimHash content check
both miss. Real examples (desertwaterservices.com, Johna's audit,
2026-12-03, DW-03): whole-house cost x4, Costco cost x2, Sanitizer
vs Reionator x2. These tests prove the clusters form, unrelated
pages stay quiet, pages already in a duplicate-slug-set are not
double-flagged, and the wording says CANDIDATES — similarity is a
signal, not proof of duplication.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import _page_words, _topic_words, run as cannibalisation_run  # noqa: E402
from checks.context import Ctx  # noqa: E402


def _tpage(url, title, indexable=True):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable, "title": title, "word_count": 500}


def _ctx(pages, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _issue(pages):
    c = _ctx(pages)
    cannibalisation_run(c)
    found = [i for i in c.issues if i["key"] == "same-topic-cluster"]
    return c, found[0] if found else None


# ---------- normalisation ----------
def test_topic_words_strip_stop_words_and_stem_plurals():
    assert _topic_words("How Much Does Whole House Water Filtration Cost?") == {
        "whole", "house", "water", "filtration", "cost"}
    assert _topic_words("Whole House Water Filtration Costs") == {
        "whole", "house", "water", "filtration", "cost"}
    assert _topic_words("Best Water Softener Guide") == {"water", "softener"}


def test_page_words_combine_title_and_slug():
    # Slug-only page (no title) still gets topic words from the slug.
    assert _page_words(_tpage("https://e.com/water-testing/", "")) == {"water", "testing"}
    # Title adds words the slug lacks.
    assert _page_words(_tpage("https://e.com/cost/", "Whole House Water Filtration Cost")) == {
        "whole", "house", "water", "filtration", "cost"}


# ---------- DW-03 real examples ----------
def test_whole_house_cost_four_variants_clustered():
    pages = [
        _tpage("https://e.com/whole-house-water-filtration-cost/",
               "Whole House Water Filtration Cost"),
        _tpage("https://e.com/whole-house-water-filtration-costs/",
               "Whole House Water Filtration Costs"),
        _tpage("https://e.com/how-much-does-whole-house-water-filtration-cost/",
               "How Much Does Whole House Water Filtration Cost?"),
        _tpage("https://e.com/whole-house-water-filtration-system-cost/",
               "Whole House Water Filtration System Cost"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "4 pages in 1 same-topic clusters (cannibalisation candidates)"
    assert len(issue["evidence"]["clusters"]) == 1
    cl = issue["evidence"]["clusters"][0]
    assert cl["topic"] == ["cost", "filtration", "house", "water", "whole"]
    assert [p["url"] for p in cl["pages"]] == sorted(p["url"] for p in pages)
    assert all(p["indexable"] is True for p in cl["pages"])
    # Evidence keys are stable: no URL is ever a key
    assert set(issue["evidence"]) == {"clusters"}


def test_costco_cost_two_pages_clustered():
    pages = [
        _tpage("https://e.com/costco-water-softener-cost/", "Costco Water Softener Cost"),
        _tpage("https://e.com/costco-water-softener-cost-guide/",
               "How Much Does a Costco Water Softener Cost?"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    cl = issue["evidence"]["clusters"][0]
    assert cl["topic"] == ["cost", "costco", "softener", "water"]
    assert len(cl["pages"]) == 2


def test_sanitizer_vs_reionator_clustered_at_threshold():
    # Shares 3 of 5 topic words (Jaccard 0.6) — exactly on the threshold.
    pages = [
        _tpage("https://e.com/sanitizer-vs-reionator/",
               "Sanitizer vs Reionator: Which Water Treatment Is Best?"),
        _tpage("https://e.com/reionator-vs-sanitizer-well-water/",
               "Reionator vs Sanitizer for Well Water"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    cl = issue["evidence"]["clusters"][0]
    assert cl["topic"] == ["reionator", "sanitizer", "water"]


def test_multiple_clusters_reported_together():
    pages = [
        _tpage("https://e.com/whole-house-water-filtration-cost/",
               "Whole House Water Filtration Cost"),
        _tpage("https://e.com/whole-house-water-filtration-costs/",
               "Whole House Water Filtration Costs"),
        _tpage("https://e.com/costco-water-softener-cost/", "Costco Water Softener Cost"),
        _tpage("https://e.com/costco-water-softener-cost-guide/",
               "How Much Does a Costco Water Softener Cost?"),
        _tpage("https://e.com/desert-gardening-tips/", "Desert Gardening Tips"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "4 pages in 2 same-topic clusters (cannibalisation candidates)"
    assert [cl["topic"] for cl in issue["evidence"]["clusters"]] == [
        ["cost", "costco", "softener", "water"],
        ["cost", "filtration", "house", "water", "whole"],
    ]
    assert len(issue["pages"]) == 4
    assert "https://e.com/desert-gardening-tips/" not in issue["pages"]


# ---------- quiet cases ----------
def test_unrelated_pages_quiet():
    pages = [
        _tpage("https://e.com/desert-gardening-tips/", "Desert Gardening Tips"),
        _tpage("https://e.com/plumbing-rebates/", "Plumbing Rebates Explained"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_below_threshold_pair_quiet():
    # Shares 2 of 4 topic words (Jaccard 0.5) — related, not the same topic.
    pages = [
        _tpage("https://e.com/water-softener-cost/", "Water Softener Cost"),
        _tpage("https://e.com/water-filtration-cost/", "Water Filtration Cost"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_single_page_quiet():
    _, issue = _issue([_tpage("https://e.com/water-softener-cost/", "Water Softener Cost")])
    assert issue is None


def test_single_topic_word_pages_quiet():
    # One-word topics ("Contact", "Services") would glue unrelated pages.
    pages = [
        _tpage("https://e.com/contact/", "Contact"),
        _tpage("https://e.com/contact-us/", "Contact Us"),
    ]
    _, issue = _issue(pages)
    assert issue is None


# ---------- no double-flagging, honest wording ----------
def test_duplicate_slug_set_pages_not_double_flagged():
    # /slug/ + /slug-2/ with near-identical titles: the slug-set issue
    # fires, the same-topic issue must not.
    pages = [
        _tpage("https://e.com/water-softener-cost/", "Water Softener Cost"),
        _tpage("https://e.com/water-softener-cost-2/", "Water Softener Cost Guide"),
    ]
    c, issue = _issue(pages)
    assert issue is None
    slug_issues = [i for i in c.issues if i["key"] == "duplicate-slug-set"]
    assert len(slug_issues) == 1


def test_cluster_wording_says_candidates_not_duplicates():
    pages = [
        _tpage("https://e.com/whole-house-water-filtration-cost/",
               "Whole House Water Filtration Cost"),
        _tpage("https://e.com/whole-house-water-filtration-costs/",
               "Whole House Water Filtration Costs"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert "CANDIDATES" in issue["detail"]
    assert "signal, not proof" in issue["detail"]
    assert "not confirmed duplicates" in issue["detail"]
    # The fix says verify intent first, never blindly "301 the rest"
    assert "verify" in issue["fix"].lower()
    assert "merge" in issue["fix"].lower()
