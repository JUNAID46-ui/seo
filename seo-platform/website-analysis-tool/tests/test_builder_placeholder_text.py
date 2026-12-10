"""Tests for builder placeholder text (B-N41, extends B-N9). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.extract import SHARED_BLOCK_KIND  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "bellefemmeme.com"


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


# Real case: Belle Femme audit BF-06, Themify popup sample copy live on
# the Contact page.
THEMIFY = _html("""<main><h1>Contact</h1><p>Thank you for using Themify Popup. This is a sample pop up.</p></main>""")
YOUR_CONTENT = _html("""<main><h1>Services</h1><p>Your content goes here.</p></main>""")
ADD_TEXT = _html("""<main><h1>About</h1><p>Add your text here.</p></main>""")
ADD_HEADING_TEXT = _html("""<main><h1>About</h1><p>Add Your Heading Text Here</p></main>""")
SAMPLE_HEADING = _html("""<main><h1>Sample Heading</h1><p>Real copy about our salon.</p></main>""")
CLICK_EDIT = _html("""<main><h1>Services</h1><p>Click here to edit.</p></main>""")
SAMPLE_TEXT = _html("""<main><h1>Services</h1><p>This is a sample text.</p></main>""")
EXAMPLE_PAGE = _html("""<main><h1>Sample Page</h1><p>This is an example page.</p></main>""")
REPLACE_TEXT = _html("""<main><h1>Services</h1><p>Replace this text with your own.</p></main>""")
# Real UI copy, not a builder leftover: the edit instruction names its
# target, so it must stay quiet.
EDIT_PROFILE = _html("""<main><h1>Account</h1><p>Click here to edit your profile.</p></main>""")
CLEAN = _html("""<main><h1>Facials</h1><p>Our signature facial uses gentle steam and a deep cleanse, tailored to your skin.</p></main>""")
# No regression: lorem still flags.
LOREM = _html("""<main><h1>Services</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>""")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=DOMAIN, start_url=f"https://{DOMAIN}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _placeholder_flags(html):
    return [f for f in parse_page(html, f"https://{DOMAIN}/")["flags"]
            if f["kind"] == "Placeholder text"]


# ---------- extraction ----------
def test_themify_sample_popup_flagged():
    flags = _placeholder_flags(THEMIFY)
    assert any("Themify" in f["match"] for f in flags)
    assert any("sample pop up" in f["match"].lower() for f in flags)


def test_builder_phrases_flagged():
    assert any("Your content goes here" in f["match"] for f in _placeholder_flags(YOUR_CONTENT))
    assert any("Add your text here" in f["match"] for f in _placeholder_flags(ADD_TEXT))
    assert any("Add Your Heading Text Here" in f["match"] for f in _placeholder_flags(ADD_HEADING_TEXT))
    assert any("Sample Heading" in f["match"] for f in _placeholder_flags(SAMPLE_HEADING))
    assert any("Click here to edit" in f["match"] for f in _placeholder_flags(CLICK_EDIT))
    assert any("sample text" in f["match"].lower() for f in _placeholder_flags(SAMPLE_TEXT))
    assert any("example page" in f["match"].lower() for f in _placeholder_flags(EXAMPLE_PAGE))
    assert any("Replace this text with your own" in f["match"] for f in _placeholder_flags(REPLACE_TEXT))


def test_edit_instruction_with_target_not_flagged():
    assert _placeholder_flags(EDIT_PROFILE) == []


def test_clean_page_quiet_and_lorem_still_flagged():
    # B-N33 records every distinct repeatable sentence as a "Content
    # block" flag (a cross-page signature, not a leak), so a clean page
    # carries those flags and no placeholder/leak kind at all.
    assert all(f["kind"] == SHARED_BLOCK_KIND
               for f in parse_page(CLEAN, f"https://{DOMAIN}/")["flags"])
    flags = parse_page(LOREM, f"https://{DOMAIN}/")["flags"]
    assert any(f["kind"] == "Lorem ipsum filler text" for f in flags)


# ---------- check: existing placeholder-content issue, no new check ----------
def test_themify_page_flagged_with_marker_in_evidence():
    c = _ctx([_page(f"https://{DOMAIN}/contact/", THEMIFY)])
    onpage_run(c)
    assert "placeholder-content" in _keys(c)
    issue = _issue(c, "placeholder-content")
    assert issue["pages"] == [f"https://{DOMAIN}/contact/"]
    assert "Themify" in issue["evidence"][f"https://{DOMAIN}/contact/"]
    assert issue["key"] == "placeholder-content"


def test_builder_pages_flagged_together():
    c = _ctx([_page(f"https://{DOMAIN}/services/", YOUR_CONTENT),
              _page(f"https://{DOMAIN}/about/", ADD_TEXT),
              _page(f"https://{DOMAIN}/", CLICK_EDIT)])
    onpage_run(c)
    issue = _issue(c, "placeholder-content")
    assert set(issue["pages"]) == {f"https://{DOMAIN}/services/",
                                   f"https://{DOMAIN}/about/",
                                   f"https://{DOMAIN}/"}


def test_clean_page_quiet_at_check_level():
    c = _ctx([_page(f"https://{DOMAIN}/facials/", CLEAN),
              _page(f"https://{DOMAIN}/account/", EDIT_PROFILE)])
    onpage_run(c)
    assert "placeholder-content" not in _keys(c)
