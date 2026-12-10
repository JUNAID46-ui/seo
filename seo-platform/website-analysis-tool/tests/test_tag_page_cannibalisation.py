"""Tests for tag-vs-page cannibalisation (B-N5). Run: pytest -q

A tag/category/topic archive and a real content page targeting the
same topic compete for one search intent — and Google may rank the
thin listing page instead of the content page. Real example
(desertwaterservices.com, Johna's audit, 2026-12-03): tag archives
dominate the index while real content competes with them. These
tests prove the archive-vs-page pair is flagged with both URLs and
the shared topic words, while tag-vs-tag pairs (B-N2 owns those),
page-vs-page pairs, and unrelated tag+page pairs stay quiet.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import _is_archive, _tag_page_pairs, run as cannibalisation_run  # noqa: E402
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


def _issue(pages):
    c = _ctx(pages)
    cannibalisation_run(c)
    found = [i for i in c.issues if i["key"] == "tag-page-cannibalisation"]
    return c, found[0] if found else None


# ---------- archive detection ----------
def test_is_archive_first_segment_only():
    assert _is_archive("https://e.com/tag/water-softener/")
    assert _is_archive("https://e.com/category/water-softener/")
    assert _is_archive("https://e.com/topic/water-softener/")
    assert _is_archive("https://e.com/tags/water-softener/")
    assert not _is_archive("https://e.com/blog/tagging-tips/")
    assert not _is_archive("https://e.com/water-softener-tag/")
    assert not _is_archive("https://e.com/water-softener-guide/")


# ---------- flagging ----------
def test_tag_archive_vs_content_page_flagged():
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "1 tag/category archives competing with a real page for the same topic"
    assert set(issue["evidence"]) == {"pairs"}
    assert issue["evidence"]["pairs"] == [{
        "archive": "https://e.com/tag/water-softener/",
        "page": "https://e.com/water-softener-guide/",
        "shared_words": ["softener", "water"],
    }]
    assert issue["pages"] == ["https://e.com/tag/water-softener/",
                              "https://e.com/water-softener-guide/"]
    # The fix says pick one to rank (usually the page) and noindex the archive.
    assert "usually the real page" in issue["fix"]
    assert "noindex" in issue["fix"].lower()
    assert "compete" in issue["detail"]


def test_category_and_topic_archives_flagged_too():
    pages = [
        _page("https://e.com/category/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
        _page("https://e.com/topic/water-filtration/", "Water Filtration"),
        _page("https://e.com/water-filtration-systems/", "Water Filtration Systems"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert len(issue["evidence"]["pairs"]) == 2
    assert [pr["archive"] for pr in issue["evidence"]["pairs"]] == [
        "https://e.com/category/water-softener/",
        "https://e.com/topic/water-filtration/",
    ]


def test_pairs_reported_directly():
    # Same Jaccard test as the clusters, reused on the pair helper.
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
    ]
    pairs = _tag_page_pairs(_ctx(pages))
    assert pairs == [{"archive": "https://e.com/tag/water-softener/",
                      "page": "https://e.com/water-softener-guide/",
                      "shared_words": ["softener", "water"]}]


# ---------- quiet cases ----------
def test_tag_vs_tag_quiet():
    # Two archives on the same topic belong to B-N2, not to this issue.
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/tag/water-softener-systems/", "Water Softener Systems"),
    ]
    c, issue = _issue(pages)
    assert issue is None
    # B-N2 still owns the pair as a same-topic cluster.
    assert any(i["key"] == "same-topic-cluster" for i in c.issues)


def test_page_vs_page_quiet():
    pages = [
        _page("https://e.com/water-softener-cost/", "Water Softener Cost"),
        _page("https://e.com/water-softener-cost-guide/", "Water Softener Cost Guide"),
    ]
    c, issue = _issue(pages)
    assert issue is None
    assert any(i["key"] == "same-topic-cluster" for i in c.issues)


def test_unrelated_tag_and_page_quiet():
    pages = [
        _page("https://e.com/tag/plumbing/", "Plumbing"),
        _page("https://e.com/water-softener-guide/", "Water Softener Guide"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_below_threshold_tag_and_page_quiet():
    # Shares 1 of 3 topic words (Jaccard 0.33) — related, not the same topic.
    pages = [
        _page("https://e.com/tag/water-softener/", "Water Softener"),
        _page("https://e.com/water-filtration-guide/", "Water Filtration Guide"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_single_word_topic_pages_quiet():
    # One-word topics ("Contact") cannot form a meaningful pair.
    pages = [
        _page("https://e.com/tag/contact/", "Contact"),
        _page("https://e.com/contact-us/", "Contact Us"),
    ]
    _, issue = _issue(pages)
    assert issue is None
