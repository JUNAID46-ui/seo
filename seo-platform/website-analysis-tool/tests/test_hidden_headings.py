"""Tests for the hidden-headings check (B-N26, JR-07).

Every page on junkreliefsquad.com carries leftover hidden headings from
an unused popup: "Inactive" (H2) and "Cleaning Proccess". They are
invisible to visitors but present in the DOM and counted as headings.
The check extends the existing hidden-content detection in
checks/site_quality._footers to headings: it is a new issue key
(hidden-headings), not a second hidden-content check. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.site_quality import _footers, run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


# Unused popup, hidden with display:none on the wrapper (JR-07 as found).
POPUP_INACTIVE = _html("""
<main><h1>Junk Removal</h1><p>We haul junk away.</p></main>
<div class="popup" style="display: none"><h2>Inactive</h2><p>Popup content.</p></div>
""")

# Same popup, hidden with aria-hidden, carrying the second JR-07 heading.
POPUP_CLEANING = _html("""
<main><h1>Junk Removal</h1><p>We haul junk away.</p></main>
<div class="popup" aria-hidden="true"><h3>Cleaning Proccess</h3><p>Popup content.</p></div>
""")

# The heading itself is hidden, not its container.
HEADING_ITSELF_HIDDEN = _html("""
<main><h1>Junk Removal</h1><h2 hidden>Inactive</h2><p>We haul junk away.</p></main>
""")

VISIBLE_ONLY = _html("""
<main><h1>Junk Removal</h1><h2>Our Services</h2><p>We haul junk away.</p></main>
""")

# Visible H2 plus a hidden non-heading div: the div is not a heading, so
# this check stays quiet (hidden divs belong to hidden-content, and this
# one is not a main block either, so hidden-content stays quiet too).
VISIBLE_H2_HIDDEN_DIV = _html("""
<main><h1>Junk Removal</h1><h2>Our Services</h2><p>We haul junk away.</p></main>
<div style="display: none"><p>Some hidden paragraph, not a heading.</p></div>
""")


def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain="junkreliefsquad.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _hidden_heads(page):
    return [h for h in page["heads"] if h.get("hidden")]


# ---------- extraction ----------
def test_hidden_popup_heading_records_hiding_mechanism():
    p = parse_page(POPUP_INACTIVE, "https://junkreliefsquad.com/")
    hidden = _hidden_heads(p)
    assert len(hidden) == 1
    assert hidden[0]["l"] == 2 and hidden[0]["t"] == "Inactive"
    assert hidden[0]["hidden"] == "display:none"
    assert all(h.get("hidden") is None for h in p["heads"] if h is not hidden[0])


def test_aria_hidden_popup_heading_and_heading_itself_hidden():
    p = parse_page(POPUP_CLEANING, "https://junkreliefsquad.com/")
    hidden = _hidden_heads(p)
    assert len(hidden) == 1 and hidden[0]["t"] == "Cleaning Proccess"
    assert hidden[0]["hidden"] == "aria-hidden"
    p2 = parse_page(HEADING_ITSELF_HIDDEN, "https://junkreliefsquad.com/")
    hidden2 = _hidden_heads(p2)
    assert len(hidden2) == 1 and hidden2[0]["t"] == "Inactive"
    assert hidden2[0]["hidden"] == "hidden attribute"


def test_visible_headings_record_no_hiding():
    p = parse_page(VISIBLE_ONLY, "https://junkreliefsquad.com/")
    assert p["heads"] and _hidden_heads(p) == []


# ---------- check ----------
def test_hidden_inactive_h2_flagged_with_text_level_and_mechanism():
    c = _ctx([_page("https://junkreliefsquad.com/", POPUP_INACTIVE)])
    _footers(c)
    assert "hidden-headings" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "hidden-headings")
    row = issue["evidence"]["headings"][0]
    assert row["Heading"] == "Inactive" and row["Level"] == "H2"
    assert row["Hidden by"] == "display:none"
    assert issue["pages"] == ["https://junkreliefsquad.com/"]


def test_hidden_cleaning_proccess_heading_flagged():
    c = _ctx([_page("https://junkreliefsquad.com/", POPUP_CLEANING)])
    _footers(c)
    assert "hidden-headings" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "hidden-headings")
    assert issue["evidence"]["headings"][0]["Heading"] == "Cleaning Proccess"
    assert issue["evidence"]["headings"][0]["Level"] == "H3"


def test_heading_itself_hidden_flagged():
    c = _ctx([_page("https://junkreliefsquad.com/", HEADING_ITSELF_HIDDEN)])
    _footers(c)
    assert "hidden-headings" in _keys(c)


def test_visible_headings_only_quiet():
    c = _ctx([_page("https://junkreliefsquad.com/", VISIBLE_ONLY)])
    _footers(c)
    assert _keys(c) == set()


def test_visible_h2_with_hidden_non_heading_div_quiet_for_this_check():
    c = _ctx([_page("https://junkreliefsquad.com/", VISIBLE_H2_HIDDEN_DIV)])
    _footers(c)
    assert "hidden-headings" not in _keys(c)
    assert _keys(c) == set()  # the hidden div is not a main block either


def test_site_quality_run_reports_hidden_headings():
    pages = [_page("https://junkreliefsquad.com/", POPUP_INACTIVE),
             _page("https://junkreliefsquad.com/about/", VISIBLE_ONLY)]
    c = _ctx(pages)
    site_quality_run(c)
    assert "hidden-headings" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "hidden-headings")
    assert issue["pages"] == ["https://junkreliefsquad.com/"]


def test_hidden_headings_survive_missing_data():
    c = _ctx([{"url": "https://junkreliefsquad.com/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    _footers(c)  # must not raise on a page with no heads key
    assert _keys(c) == set()
