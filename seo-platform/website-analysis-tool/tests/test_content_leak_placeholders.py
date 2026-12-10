"""Tests for the content-leak / placeholder-content split (P2-25). Run: pytest -q

Since round 7 the placeholder-content check in onpage owns the two
placeholder flag kinds ("Lorem ipsum filler text", "Placeholder text").
content-leak in site_quality must exclude them, so a lorem page is
reported once (under placeholder-content) and a real shortcode leak
still appears under content-leak. Mocks / synthetic data only.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from checks.site_quality import run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


LOREM = _html("""<main><h1>Custom boxes</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>""")
DUMMY = _html("""<main><h1>Menu</h1><p>This is dummy text for the new section.</p></main>""")
SHORTCODE = _html("""<main><h1>Contact</h1><p>Call us: [contact-form-7 id="123"]</p></main>""")
# One page carrying both a real shortcode leak and placeholder copy.
BOTH = _html("""<main><h1>Contact</h1><p>[contact-form-7 id="123"] Lorem ipsum dolor sit amet. This is dummy text.</p></main>""")
# A template placeholder ([Your Company Address]) is NOT one of the two
# kinds placeholder-content owns, so it stays with content-leak.
TEMPLATE_PLACEHOLDER = _html("""<main><h1>Contact</h1><p>Our address: [Your Company Address]</p></main>""")
CLEAN = _html("""<main><h1>Custom boxes</h1><p>We make bespoke packaging for retailers across the UK, printed in full colour.</p></main>""")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="packboxes.co.uk"):
    # start_url "" keeps _probe_exposed a no-op: these tests never make
    # real requests.
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url="", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _run_both(pages):
    c = _ctx(pages)
    onpage_run(c)
    site_quality_run(c)
    return c


# ---------- the split ----------
def test_lorem_page_only_under_placeholder_content():
    c = _run_both([_page("https://packboxes.co.uk/", LOREM)])
    assert "placeholder-content" in _keys(c)
    assert "content-leak" not in _keys(c)
    assert _issue(c, "placeholder-content")["pages"] == ["https://packboxes.co.uk/"]


def test_dummy_text_page_only_under_placeholder_content():
    c = _run_both([_page("https://packboxes.co.uk/", DUMMY)])
    assert "placeholder-content" in _keys(c)
    assert "content-leak" not in _keys(c)


def test_shortcode_leak_still_under_content_leak():
    c = _run_both([_page("https://packboxes.co.uk/", SHORTCODE)])
    assert "content-leak" in _keys(c)
    assert "placeholder-content" not in _keys(c)
    issue = _issue(c, "content-leak")
    assert issue["pages"] == ["https://packboxes.co.uk/"]
    assert "[contact-form-7" in issue["evidence"]["https://packboxes.co.uk/"]
    # The fix must be the shortcode advice, not placeholder advice.
    assert "Activate the plugin" in issue["fix"]


def test_page_with_both_split_across_the_two_issues():
    c = _run_both([_page("https://packboxes.co.uk/", BOTH)])
    assert "content-leak" in _keys(c)
    assert "placeholder-content" in _keys(c)
    leak = _issue(c, "content-leak")
    ph = _issue(c, "placeholder-content")
    assert leak["pages"] == ["https://packboxes.co.uk/"]
    assert ph["pages"] == ["https://packboxes.co.uk/"]
    # content-leak carries only the shortcode match, never the lorem one.
    assert "[contact-form-7" in leak["evidence"]["https://packboxes.co.uk/"]
    assert "Lorem ipsum" not in leak["evidence"]["https://packboxes.co.uk/"]
    assert "dummy text" not in leak["evidence"]["https://packboxes.co.uk/"]
    # placeholder-content carries the lorem match, never the shortcode.
    assert "Lorem ipsum" in ph["evidence"]["https://packboxes.co.uk/"]
    assert "[contact-form-7" not in ph["evidence"]["https://packboxes.co.uk/"]
    # The lorem flag is counted once, not once per issue.
    assert "Lorem ipsum filler text" not in leak["detail"]
    assert "Placeholder text" not in leak["detail"]


def test_template_placeholder_still_under_content_leak():
    c = _run_both([_page("https://packboxes.co.uk/", TEMPLATE_PLACEHOLDER)])
    assert "content-leak" in _keys(c)
    assert "placeholder-content" not in _keys(c)
    assert "[Your Company Address]" in _issue(c, "content-leak")["evidence"]["https://packboxes.co.uk/"]


def test_clean_page_quiet_under_both():
    c = _run_both([_page("https://packboxes.co.uk/", CLEAN)])
    assert "content-leak" not in _keys(c)
    assert "placeholder-content" not in _keys(c)
