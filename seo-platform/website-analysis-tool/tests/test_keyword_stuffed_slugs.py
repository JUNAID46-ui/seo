"""Tests for the keyword-stuffed-slug check (B-N28). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html() -> str:
    return ("<html><head><title>Some page title here</title></head><body><main>"
            "<h1>Some page heading</h1><p>Enough real content to read here.</p>"
            "</main></body></html>")


def _page(url):
    p = parse_page(_html(), url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="junkreliefsquad.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# Real case: audit JR-12, junkreliefsquad.com -- 11 hyphenated words.
JR12_URL = ("https://junkreliefsquad.com/blog/trusted-professional-local-moving-"
            "services-in-san-francisco-safe-efficient-movers/")
JR12_SLUG = ("trusted-professional-local-moving-services-in-san-francisco-"
             "safe-efficient-movers")


def test_jr12_example_slug_flagged():
    c = _ctx([_page(JR12_URL)])
    onpage_run(c)
    assert "keyword-stuffed-slug" in _keys(c)
    issue = _issue(c, "keyword-stuffed-slug")
    assert issue["pages"] == [JR12_URL]
    assert issue["key"] == "keyword-stuffed-slug"  # stable key, never embeds a URL
    ev = issue["evidence"][JR12_URL]
    assert JR12_SLUG in ev
    assert "11 words" in ev and "81 characters" in ev
    assert "301" in issue["fix"]


def test_normal_short_slugs_quiet():
    c = _ctx([_page("https://junkreliefsquad.com/water-softener-cost/"),
              _page("https://junkreliefsquad.com/contact-us/")])
    onpage_run(c)
    assert "keyword-stuffed-slug" not in _keys(c)


def test_homepage_quiet():
    c = _ctx([_page("https://junkreliefsquad.com/")])
    onpage_run(c)
    assert "keyword-stuffed-slug" not in _keys(c)


def test_five_and_six_word_slugs_quiet():
    c = _ctx([_page("https://junkreliefsquad.com/professional-junk-removal-services-san-francisco/"),
              _page("https://junkreliefsquad.com/trusted-junk-removal-services-san-francisco-bay/")])
    onpage_run(c)
    assert "keyword-stuffed-slug" not in _keys(c)


def test_seven_words_quiet_eight_words_flagged():
    quiet = _page("https://junkreliefsquad.com/best-junk-removal-services-in-san-francisco/")
    loud = _page("https://junkreliefsquad.com/best-professional-junk-removal-services-in-san-francisco/")
    c = _ctx([quiet, loud])
    onpage_run(c)
    issue = _issue(c, "keyword-stuffed-slug")
    assert issue["pages"] == [loud["url"]]
    assert "8 words" in issue["evidence"][loud["url"]]


def test_long_slug_flagged_by_length_even_with_few_words():
    url = "https://junkreliefsquad.com/supercalifragilisticexpialidocious-junk-removal-services-guide/"
    c = _ctx([_page(url)])
    onpage_run(c)
    assert "keyword-stuffed-slug" in _keys(c)
    assert "5 words" in _issue(c, "keyword-stuffed-slug")["evidence"][url]


def test_only_last_segment_counts():
    # Deep path with long parents but a short final slug stays quiet.
    c = _ctx([_page("https://junkreliefsquad.com/blog/moving-services/san-francisco/local-movers/")])
    onpage_run(c)
    assert "keyword-stuffed-slug" not in _keys(c)


def test_only_stuffed_pages_listed():
    c = _ctx([_page(JR12_URL),
              _page("https://junkreliefsquad.com/water-softener-cost/")])
    onpage_run(c)
    assert _issue(c, "keyword-stuffed-slug")["pages"] == [JR12_URL]
