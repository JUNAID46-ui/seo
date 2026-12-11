"""Tests for duplicate slug sets (B-N1). Run: pytest -q

WordPress-style numbered copies — /slug/, /slug-2/, /slug-3/ — are
several URLs competing for one topic, which the content-based
near-duplicate check misses when the copies are rewrites. These tests
prove the URL-pattern check groups the sets, shows each URL's status
and indexable state, and labels the content honestly: copies as
copies, materially different pages as "check content first — may be
rewrites", never as confirmed copies.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import base_slug, run as cannibalisation_run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

BASE_SENTENCE = "How long water treatment systems last depends on maintenance and water quality."
OTHER_SENTENCE = "Completely different article about desert gardening tools and rich soil care."


def _page(url, sentence, indexable=True, marker=""):
    body = (sentence + " ") * 30 + marker
    html = (f"<html><head><title>{marker or 'page'}</title>"
            f'<meta name="description" content="About {marker or "page"}"></head>'
            f"<body><h1>{marker or 'page'}</h1><p>{body}</p></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": indexable, "headers": {}, "inlinks": 2, "source": "crawl"})
    return p


def _sim_page(url, simhash, content_hash, indexable=True):
    """A page with a chosen SimHash, so the content verdict is deterministic.

    Real parse_page SimHashes are hash-luck for a one-word difference
    (distance 0-9), so verdict tests set the hashes directly instead.
    """
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": indexable, "content_hash": content_hash,
            "simhash": simhash, "word_count": 500}


def _ctx(pages, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _issue(pages):
    c = _ctx(pages)
    cannibalisation_run(c)
    found = [i for i in c.issues if i["key"] == "duplicate-slug-set"]
    return c, found[0] if found else None


# ---------- slug normalisation ----------
def test_base_slug_strips_numbered_suffix():
    assert base_slug("https://e.com/slug-2/") == "/slug/"
    assert base_slug("https://e.com/slug-3") == "/slug/"
    assert base_slug("https://e.com/blog/slug-10/") == "/blog/slug/"
    assert base_slug("https://e.com/blog/slug-100/") == "/blog/slug/"
    assert base_slug("https://e.com/slug/") == "/slug/"
    assert base_slug("https://e.com/slug") == "/slug/"


def test_base_slug_keeps_parent_path_and_ignores_minus_one():
    assert base_slug("https://e.com/blog/slug-2/") == "/blog/slug/"
    assert base_slug("https://e.com/other/slug-2/") == "/other/slug/"
    assert base_slug("https://e.com/article-part-1/") == "/article-part-1/"
    assert base_slug("https://e.com/") is None
    assert base_slug("https://e.com/blog/") == "/blog/"


# ---------- grouping ----------
def test_slug_set_grouped_and_flagged_with_all_urls():
    pages = [
        _page("https://e.com/how-long-systems-last/", BASE_SENTENCE, marker="original"),
        _page("https://e.com/how-long-systems-last-2/", BASE_SENTENCE, marker="second"),
        _page("https://e.com/how-long-systems-last-3/", BASE_SENTENCE, marker="third"),
    ]
    c, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "3 pages in 1 duplicate slug sets (-2/-3 copies)"
    assert issue["pages"] == ["https://e.com/how-long-systems-last/",
                              "https://e.com/how-long-systems-last-2/",
                              "https://e.com/how-long-systems-last-3/"]
    assert len(issue["evidence"]["sets"]) == 1
    s = issue["evidence"]["sets"][0]
    assert s["base"] == "/how-long-systems-last/"
    assert [u["url"] for u in s["urls"]] == issue["pages"]
    assert all(u["status"] == 200 and u["indexable"] is True for u in s["urls"])
    # Evidence keys are stable: no URL is ever a key
    assert set(issue["evidence"]) == {"sets"}
    # The verdict for these parse_page pages is whatever the SimHash says;
    # the deterministic verdict cases are covered below with _sim_page.


def test_near_duplicate_pair_labelled_near_duplicates():
    # Two SimHashes 2 bits apart -> 97% similar, the same <= 3 threshold
    # as the on-page duplicate-near check.
    base = int("0123456789abcdef", 16)
    near = base ^ (1 << 0) ^ (1 << 20)
    pages = [
        _sim_page("https://e.com/slug/", f"{base:016x}", "h1"),
        _sim_page("https://e.com/slug-2/", f"{near:016x}", "h2"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["evidence"]["sets"][0]["content"] == "near-duplicates (up to 97% similar)"


def test_simhash_far_apart_is_rewrite_note():
    base = int("0123456789abcdef", 16)
    far = base ^ 0xFFFF0000FFFF0000  # 32 bits apart
    pages = [
        _sim_page("https://e.com/slug/", f"{base:016x}", "h1"),
        _sim_page("https://e.com/slug-2/", f"{far:016x}", "h2"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["evidence"]["sets"][0]["content"] == "check content first — may be rewrites (content differs materially)"


def test_no_hashes_means_content_not_compared():
    pages = [
        _sim_page("https://e.com/slug/", None, None),
        _sim_page("https://e.com/slug-2/", None, None),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["evidence"]["sets"][0]["content"] == "check content first — content not compared"


def test_unrelated_slugs_not_grouped():
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, marker="slug"),
        _page("https://e.com/other/", OTHER_SENTENCE, marker="other"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_large_suffixes_grouped():
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, marker="original"),
        _page("https://e.com/slug-10/", BASE_SENTENCE, marker="ten"),
        _page("https://e.com/slug-100/", BASE_SENTENCE, marker="hundred"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["pages"] == ["https://e.com/slug/", "https://e.com/slug-10/", "https://e.com/slug-100/"]


def test_set_without_base_url_still_flagged():
    # Only the -2/-3 copies exist (the original was deleted or never crawled).
    pages = [
        _page("https://e.com/slug-2/", BASE_SENTENCE, marker="two"),
        _page("https://e.com/slug-3/", BASE_SENTENCE, marker="three"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["evidence"]["sets"][0]["base"] == "/slug/"


def test_single_url_quiet():
    _, issue = _issue([_page("https://e.com/slug-2/", BASE_SENTENCE, marker="two")])
    assert issue is None


def test_trailing_slash_variant_not_a_numbered_set():
    # /slug vs /slug/ is the same page twice, not a -2/-3 copy.
    pages = [
        _page("https://e.com/slug", BASE_SENTENCE, marker="plain"),
        _page("https://e.com/slug/", BASE_SENTENCE, marker="slash"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_same_numbered_slug_under_different_parents_not_grouped():
    pages = [
        _page("https://e.com/blog/slug-2/", BASE_SENTENCE, marker="blog"),
        _page("https://e.com/news/slug-2/", BASE_SENTENCE, marker="news"),
    ]
    _, issue = _issue(pages)
    assert issue is None


# ---------- content verdicts ----------
def test_rewrites_flagged_with_check_content_first_not_as_copies():
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, marker="original"),
        _page("https://e.com/slug-2/", OTHER_SENTENCE, marker="rewrite"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    s = issue["evidence"]["sets"][0]
    assert s["content"] == "check content first — may be rewrites (content differs materially)"
    assert "copies" not in s["content"]
    assert "near-duplicates" not in s["content"]
    # The fix must say to check content first, never blindly "301 the rest"
    assert "check" in issue["fix"].lower() and "first" in issue["fix"].lower()
    assert "301 the rest to it" in issue["fix"]  # only after checking


def test_exact_copies_labelled_as_copies():
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, marker="same"),
        _page("https://e.com/slug-2/", BASE_SENTENCE, marker="same"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["evidence"]["sets"][0]["content"] == "exact copies"


def test_index_state_shown_per_url_and_indexed_winner_named():
    # DW-02: only the -2 copy is indexed — the evidence must show that,
    # and the fix must say to keep the indexed one.
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, indexable=False, marker="original"),
        _page("https://e.com/slug-2/", BASE_SENTENCE, indexable=True, marker="copy two"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    s = issue["evidence"]["sets"][0]
    assert s["urls"] == [{"url": "https://e.com/slug/", "status": 200, "indexable": False},
                         {"url": "https://e.com/slug-2/", "status": 200, "indexable": True}]
    assert s["indexed"] == ["https://e.com/slug-2/"]
    assert "indexed" in issue["fix"].lower()


def test_multiple_sets_reported_together():
    pages = [
        _page("https://e.com/plumbers-charge-install/", BASE_SENTENCE, marker="plumbers"),
        _page("https://e.com/plumbers-charge-install-2/", BASE_SENTENCE, marker="plumbers two"),
        _page("https://e.com/rebates/", OTHER_SENTENCE, marker="rebates"),
        _page("https://e.com/rebates-2/", OTHER_SENTENCE, marker="rebates two"),
        _page("https://e.com/rebates-3/", OTHER_SENTENCE, marker="rebates three"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "5 pages in 2 duplicate slug sets (-2/-3 copies)"
    assert [s["base"] for s in issue["evidence"]["sets"]] == ["/plumbers-charge-install/", "/rebates/"]


def test_numbered_series_with_part_one_is_not_a_copy_set():
    # /post-1/ ... /post-5/ with no plain /post/ page is a series, not copies.
    pages = [_page(f"https://e.com/blog/post-{i}/", BASE_SENTENCE, marker=f"p{i}") for i in range(1, 6)]
    _, issue = _issue(pages)
    assert issue is None


def test_copy_set_still_flagged_when_base_exists_next_to_part_one():
    pages = [
        _page("https://e.com/slug/", BASE_SENTENCE, marker="original"),
        _page("https://e.com/slug-1/", BASE_SENTENCE, marker="one"),
        _page("https://e.com/slug-2/", BASE_SENTENCE, marker="two"),
    ]
    _, issue = _issue(pages)
    assert issue is not None


def test_numbered_series_is_not_a_same_topic_cluster():
    pages = [_page(f"https://e.com/blog/post-{i}/", BASE_SENTENCE, marker=f"Plumbing tips part {i}") for i in range(1, 6)]
    c = _ctx(pages)
    cannibalisation_run(c)
    keys = {i["key"] for i in c.issues}
    assert "duplicate-slug-set" not in keys
    assert not any("cluster" in k for k in keys), keys
