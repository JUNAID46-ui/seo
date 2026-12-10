"""Tests for the thin-content exclusions (P3-03). Run: pytest -q

The thin-content check already excluded contact / login / cart /
checkout / account URLs (substring match) and depth 0. Privacy, terms
and thank-you pages are thin by design too, so they are now excluded
as well: thank-you via the reused junk-page classifier (_junk_kind in
checks/indexability, round 6) and privacy / terms / cookie-policy via
a small whole-segment list in checks/onpage. Mocks / synthetic data
only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import _is_thin_exempt, run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "example.com"


def _html(words=None):
    """Synthetic page with exactly ``words`` words of body copy: the H1
    contributes 1 word and the paragraph the rest."""
    body = " ".join(["content"] * max(0, (words or 8) - 1))
    return (f"<html><head><title>Some page title here</title>"
            f"<meta name=\"description\" content=\"A short description of this page.\"></head>"
            f"<body><main><h1>Page</h1><p>{body}</p></main></body></html>")


def _page(url, depth=1, words=50):
    p = parse_page(_html(words), url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=DOMAIN, start_url=f"https://{DOMAIN}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=pages, sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def test_thin_privacy_page_quiet():
    c = _ctx([_page("https://example.com/privacy-policy/", words=50)])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_thin_terms_page_quiet():
    c = _ctx([_page("https://example.com/terms-of-service/", words=50)])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_thin_thank_you_page_quiet():
    c = _ctx([_page("https://example.com/thank-you/", words=50)])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_thin_cookie_policy_page_quiet():
    c = _ctx([_page("https://example.com/cookie-policy/", words=50)])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_thin_service_page_still_flags():
    service = _page("https://example.com/plumbing-repair/", words=50)
    privacy = _page("https://example.com/privacy-policy/", words=50)
    terms = _page("https://example.com/terms-of-service/", words=50)
    thanks = _page("https://example.com/thank-you/", words=50)
    c = _ctx([service, privacy, terms, thanks])
    onpage_run(c)
    assert _issue(c, "thin-content")["pages"] == [service["url"]]
    assert _issue(c, "thin-content")["evidence"][service["url"]] == "50 words"


def test_long_privacy_page_was_already_quiet():
    # A privacy page over the 200-word bar never flagged, before or
    # after this change; the exclusion only matters for thin ones.
    page = _page("https://example.com/privacy-policy/", words=250)
    assert page["word_count"] == 250
    c = _ctx([page])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_confirmation_and_thanks_variants_quiet_via_reused_junk_kind():
    # _junk_kind also knows thanks / confirmation, so those come along
    # with the thank-you reuse rather than a new list.
    for url in ("https://example.com/thanks/", "https://example.com/confirmation/",
                "https://example.com/thankyou/", "https://example.com/thank-you-2/"):
        assert _is_thin_exempt(url)
        c = _ctx([_page(url, words=50)])
        onpage_run(c)
        assert "thin-content" not in _keys(c)


def test_duplicate_legal_slug_quiet():
    # A WordPress -2 duplicate of a legal page is the same page type.
    assert _is_thin_exempt("https://example.com/privacy-policy-2/")
    c = _ctx([_page("https://example.com/privacy-policy-2/", words=50)])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_other_junk_kinds_are_not_exempt():
    # Only the thank-you kind is reused: a thin 404 / author / coming-
    # soon page still flags under thin-content (junk-indexed is its
    # own check). Exempting them here would widen P3-03 beyond
    # legal / utility pages.
    for url in ("https://example.com/404/", "https://example.com/author/johndoe/",
                "https://example.com/coming-soon/"):
        assert not _is_thin_exempt(url)
        c = _ctx([_page(url, words=50)])
        onpage_run(c)
        assert "thin-content" in _keys(c)


def test_real_post_about_legal_topic_still_flags():
    # Whole-segment matching only: a blog post about privacy or
    # thank-you notes is content, not a legal / utility page.
    for url in ("https://example.com/blog/privacy-tips/",
                "https://example.com/blog/thank-you-notes/",
                "https://example.com/blog/terms-explained/"):
        assert not _is_thin_exempt(url)
        c = _ctx([_page(url, words=50)])
        onpage_run(c)
        assert "thin-content" in _keys(c)
