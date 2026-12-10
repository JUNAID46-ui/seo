"""Tests for the duplicate / hidden footer checks. Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.site_quality import _footers, run as site_quality_run  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


TWO_FOOTERS = _html("""
<main><h1>Boxes</h1><p>Custom retail boxes made to order.</p></main>
<footer><p>PackBoxes Ltd, Unit 4, Trading Estate. <a href="/contact/">Contact</a></p></footer>
<footer><p>Copyright 2026 PackBoxes. <a href="/privacy/">Privacy</a></p></footer>
""")

IDENTICAL_FOOTERS = _html("""
<main><h1>Boxes</h1></main>
<footer><p>PackBoxes Ltd, Unit 4, Trading Estate.</p></footer>
<footer><p>PackBoxes Ltd, Unit 4, Trading Estate.</p></footer>
""")

NESTED_FOOTER = _html("""
<main><h1>Boxes</h1></main>
<footer><div class="site-footer"><p>PackBoxes Ltd, Unit 4.</p></div></footer>
""")

HOOK_FOOTERS = _html("""
<main><h1>Boxes</h1></main>
<div class="site-footer"><p>PackBoxes Ltd, Unit 4.</p></div>
<div role="contentinfo"><p>Copyright 2026 PackBoxes.</p></div>
""")

ELEMENTOR_FOOTER = _html("""
<main><h1>Boxes</h1></main>
<div id="elementor-location-footer"><p>PackBoxes Ltd, Unit 4.</p></div>
""")

HIDDEN_DISPLAY = _html("""
<main><h1>Boxes</h1></main>
<footer><p>PackBoxes Ltd, Unit 4.</p></footer>
<footer style="display: none"><p>Old footer. <a href="/a/">A</a> <a href="/b/">B</a> <a href="/c/">C</a></p></footer>
""")

HIDDEN_ATTRIBUTE = _html("""
<main><h1>Boxes</h1></main>
<footer hidden><p>PackBoxes Ltd, Unit 4.</p></footer>
""")

HIDDEN_ARIA = _html("""
<main><h1>Boxes</h1></main>
<footer aria-hidden="true"><p>PackBoxes Ltd, Unit 4.</p></footer>
""")

HIDDEN_ANCESTOR = _html("""
<main><h1>Boxes</h1></main>
<div style="display:none"><footer><p>PackBoxes Ltd, Unit 4.</p></footer></div>
""")

HIDDEN_MAIN = _html("""
<main style="visibility:hidden"><h1>Boxes</h1><p>""" + "Custom retail boxes made to order. " * 20 + """</p></main>
<footer><p>PackBoxes Ltd, Unit 4.</p></footer>
""")

VISIBLE_MAIN = _html("""
<main><h1>Boxes</h1><p>Custom retail boxes made to order.</p></main>
<footer><p>PackBoxes Ltd, Unit 4.</p></footer>
""")

SINGLE_FOOTER = _html("""
<main><h1>Boxes</h1></main>
<footer><p>PackBoxes Ltd, Unit 4, Trading Estate. <a href="/contact/">Contact</a></p></footer>
""")

EMPTY_FOOTER = _html("""
<main><h1>Boxes</h1></main>
<footer></footer>
""")


# ---------- extraction ----------
def test_two_footers_counted():
    fs = parse_page(TWO_FOOTERS, "https://packboxes.co.uk/")["footers"]
    assert len(fs) == 2
    assert fs[0]["hidden"] is None and fs[1]["hidden"] is None
    assert "PackBoxes Ltd" in fs[0]["text"] and "Copyright 2026" in fs[1]["text"]


def test_identical_footers_still_count_twice():
    fs = parse_page(IDENTICAL_FOOTERS, "https://packboxes.co.uk/")["footers"]
    assert len(fs) == 2  # rendered twice is itself the bug


def test_nested_footer_counts_once():
    fs = parse_page(NESTED_FOOTER, "https://packboxes.co.uk/")["footers"]
    assert len(fs) == 1


def test_class_role_and_elementor_hooks_count_as_footers():
    assert len(parse_page(HOOK_FOOTERS, "https://packboxes.co.uk/")["footers"]) == 2
    fs = parse_page(ELEMENTOR_FOOTER, "https://packboxes.co.uk/")["footers"]
    assert len(fs) == 1 and "elementor-location-footer" in fs[0]["hook"]


def test_hidden_footer_mechanisms_detected():
    fs = parse_page(HIDDEN_DISPLAY, "https://packboxes.co.uk/")["footers"]
    assert len(fs) == 2
    assert fs[1]["hidden"] == "display:none" and fs[1]["links"] == 3
    assert parse_page(HIDDEN_ATTRIBUTE, "https://packboxes.co.uk/")["footers"][0]["hidden"] == "hidden attribute"
    assert parse_page(HIDDEN_ARIA, "https://packboxes.co.uk/")["footers"][0]["hidden"] == "aria-hidden"
    assert parse_page(HIDDEN_ANCESTOR, "https://packboxes.co.uk/")["footers"][0]["hidden"] == "display:none"


def test_hidden_main_block_detected_but_visible_main_is_not():
    blocks = parse_page(HIDDEN_MAIN, "https://packboxes.co.uk/")["hidden_blocks"]
    assert len(blocks) == 1 and blocks[0]["hidden"] == "visibility:hidden" and blocks[0]["chars"] >= 300
    assert parse_page(VISIBLE_MAIN, "https://packboxes.co.uk/")["hidden_blocks"] == []


def test_single_visible_footer_is_quiet_and_empty_footer_does_not_count():
    p = parse_page(SINGLE_FOOTER, "https://packboxes.co.uk/")
    assert len(p["footers"]) == 1 and p["footers"][0]["hidden"] is None
    assert parse_page(EMPTY_FOOTER, "https://packboxes.co.uk/")["footers"] == []


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain="packboxes.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


# ---------- checks ----------
def test_duplicate_footer_flagged_and_single_footer_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", TWO_FOOTERS)])
    _footers(c)
    assert "duplicate-footer" in _keys(c)
    assert c.issues[0]["evidence"]["pages"][0]["Footers"] == 2
    c2 = _ctx([_page("https://packboxes.co.uk/", SINGLE_FOOTER)])
    _footers(c2)
    assert _keys(c2) == set()


def test_hidden_footer_flagged_with_hidden_link_count():
    c = _ctx([_page("https://packboxes.co.uk/", HIDDEN_DISPLAY)])
    _footers(c)
    assert "hidden-footer" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "hidden-footer")
    assert "3 links" in issue["detail"]
    assert issue["evidence"]["footers"][0]["Hidden by"] == "display:none"


def test_hidden_content_flagged_but_visible_main_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HIDDEN_MAIN)])
    _footers(c)
    assert "hidden-content" in _keys(c)
    c2 = _ctx([_page("https://packboxes.co.uk/", VISIBLE_MAIN)])
    _footers(c2)
    assert _keys(c2) == set()


def test_site_quality_run_reports_duplicate_footer():
    pages = [_page("https://packboxes.co.uk/", TWO_FOOTERS), _page("https://packboxes.co.uk/about/", SINGLE_FOOTER)]
    c = _ctx(pages)
    site_quality_run(c)
    assert "duplicate-footer" in _keys(c)


def test_footer_checks_survive_missing_data():
    c = _ctx([{"url": "https://packboxes.co.uk/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    _footers(c)  # must not raise
    assert _keys(c) == set()


# ---------- root causes ----------
def _engine(issues):
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[], site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def test_template_chrome_root_cause_groups_footer_issues():
    issues = [
        {"key": "duplicate-footer", "impact": 2, "pages": ["https://packboxes.co.uk/"],
         "title": "1 page has more than one footer",
         "evidence": {"pages": [{"Page": "https://packboxes.co.uk/", "Footers": 2}]}},
        {"key": "hidden-footer", "impact": 2, "pages": ["https://packboxes.co.uk/"],
         "title": "1 footer is hidden on 1 page",
         "evidence": {"footers": [{"Page": "https://packboxes.co.uk/", "Hidden by": "display:none"}]}},
    ]
    e = _engine(issues)
    e.template_chrome()  # the detector alone: full run() needs ctx.indexable, as in test_contact_checks.py
    assert [c["key"] for c in e.causes] == ["template-chrome"]
    assert set(e.causes[0]["issue_keys"]) == {"duplicate-footer", "hidden-footer"}
