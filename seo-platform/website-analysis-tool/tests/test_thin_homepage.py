"""Tests for the thin-homepage check (AM-02, Angela Morris). Run: pytest -q

The existing thin-content check excludes depth 0 (the homepage) by
design -- a homepage is a hub, so the 200-word bar would false-flag
normal homepages -- and that contract is unchanged here. A homepage
with almost no copy at all is a separate finding, thin-homepage, with
its own lower bar (100 words) and homepage wording.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

AM_URL = "https://angelamorrisdesigngroup.com/"
DOMAIN = "angelamorrisdesigngroup.com"


def _html(words=None):
    """Synthetic page with exactly ``words`` words of body copy: the H1
    contributes 1 word and the paragraph the rest."""
    body = " ".join(["content"] * max(0, (words or 8) - 1))
    return (f"<html><head><title>Some page title here</title>"
            f"<meta name=\"description\" content=\"A short description of this page.\"></head>"
            f"<body><main><h1>Home</h1><p>{body}</p></main></body></html>")


def _am_html():
    """The AM-02 homepage as audited: a short intro paragraph, an
    address line, a phone number and an email, nothing more."""
    return ("<html><head><title>Angela Morris Interior Design Group</title>"
            "<meta name=\"description\" content=\"Interior design in Palm Desert.\"></head>"
            "<body><main><h1>Learn About Angela Morris Interior Design Group</h1>"
            "<p>Angela Morris Interior Design Group creates beautiful interiors "
            "for homes across the Coachella Valley.</p>"
            "<p>1200 East Palm Canyon Drive, Palm Desert, California 92260</p>"
            "<p>(760) 555-0148</p><p>hello@angelamorrisdesigngroup.com</p>"
            "</main></body></html>")


def _page(url, depth=1, words=None, html=None):
    p = parse_page(html if html is not None else _html(words), url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, indexable=None, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=pages if indexable is None else indexable,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def test_am02_thin_homepage_flagged_with_word_count():
    home = _page(AM_URL, depth=0, html=_am_html())
    assert 0 < (home["word_count"] or 0) < 100  # the AM-02 shape: barely an introduction
    c = _ctx([home])
    onpage_run(c)
    assert "thin-homepage" in _keys(c)
    issue = _issue(c, "thin-homepage")
    assert issue["pages"] == [AM_URL]
    assert issue["key"] == "thin-homepage"  # stable key, never embeds a URL
    assert issue["evidence"][AM_URL] == f"{home['word_count']} words"
    assert issue["module"] == "On-page"
    assert "services" in issue["fix"] and "areas" in issue["fix"]
    assert "homepage" in issue["title"].lower()


def test_thin_homepage_never_lands_in_thin_content():
    # The thin-content contract is unchanged: depth 0 stays excluded.
    home = _page(AM_URL, depth=0, html=_am_html())
    c = _ctx([home])
    onpage_run(c)
    assert "thin-content" not in _keys(c)


def test_homepage_with_reasonable_copy_quiet():
    home = _page(AM_URL, depth=0, words=250)
    c = _ctx([home])
    onpage_run(c)
    assert "thin-homepage" not in _keys(c)
    assert "thin-content" not in _keys(c)


def test_boundary_99_words_flags_100_words_quiet():
    thin = _page(AM_URL, depth=0, words=99)
    assert thin["word_count"] == 99
    ok = _page("https://example.com/", depth=0, words=100)
    assert ok["word_count"] == 100
    c = _ctx([thin, ok])
    onpage_run(c)
    issue = _issue(c, "thin-homepage")
    assert issue["pages"] == [AM_URL]
    assert issue["evidence"][AM_URL] == "99 words"


def test_non_homepage_thin_pages_behave_as_before():
    # Depth 1 thin pages are thin-content's job, never thin-homepage's.
    short = _page("https://example.com/service/", depth=1, words=150)
    very_short = _page("https://example.com/other/", depth=1, words=50)
    normal = _page("https://example.com/good/", depth=1, words=250)
    c = _ctx([short, very_short, normal])
    onpage_run(c)
    assert "thin-homepage" not in _keys(c)
    issue = _issue(c, "thin-content")
    assert issue["pages"] == [short["url"], very_short["url"]]
    assert issue["evidence"][short["url"]] == "150 words"
    assert issue["evidence"][very_short["url"]] == "50 words"


def test_non_indexable_homepage_quiet():
    home = _page(AM_URL, depth=0, html=_am_html())
    c = _ctx([home], indexable=[])
    onpage_run(c)
    assert "thin-homepage" not in _keys(c)
    assert "thin-content" not in _keys(c)
