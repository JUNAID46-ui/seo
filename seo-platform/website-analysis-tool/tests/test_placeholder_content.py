"""Tests for the placeholder-content check (B-N9). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


# Real case: packboxes.co.uk audit PB-05, "Loream Ipsum" blocks in the mega menu.
LOREM = _html("""<main><h1>Custom boxes</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>""")
LOREAM_TYPO = _html("""<main><h1>Custom boxes</h1><p>Loream Ipsum is simply dummy text of the printing industry.</p></main>""")
LOREAM_BARE = _html("""<main><h1>Menu</h1><p>Loream</p></main>""")
LOREMIPSUM = _html("""<main><h1>Menu</h1><p>Loremipsum dolor sit amet.</p></main>""")
DUMMY_TEXT = _html("""<main><h1>Menu</h1><p>This is dummy text for the new section.</p></main>""")
PLACEHOLDER_TEXT = _html("""<main><h1>Menu</h1><p>Placeholder text goes here for now.</p></main>""")
CLEAN = _html("""<main><h1>Custom boxes</h1><p>We make bespoke packaging for retailers across the UK, printed in full colour.</p></main>""")
# Marker words only in an attribute value: not visible text, must stay quiet.
ATTR_ONLY = _html("""<main><h1>Custom boxes</h1><p>Real copy about our boxes.</p><img src="/a.jpg" alt="Lorem ipsum"></main>""")
# Marker words only inside code samples: documentation, not live copy.
CODE_BLOCK = _html("""<main><h1>Docs</h1><p>Use the class below:</p><pre><code>Lorem ipsum dolor sit amet</code></pre></main>""")
CODE_INLINE = _html("""<main><h1>Docs</h1><p>Replace <code>lorem</code> with your own text.</p></main>""")
# Lorem in a real paragraph AND in a code sample: the paragraph still flags.
MIXED = _html("""<main><h1>Docs</h1><p>Lorem ipsum dolor sit amet.</p><pre><code>Lorem ipsum</code></pre></main>""")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="packboxes.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- extraction: markers are found on visible text ----------
def test_lorem_ipsum_flagged_in_visible_text():
    flags = parse_page(LOREM, "https://packboxes.co.uk/")["flags"]
    assert any(f["kind"] == "Lorem ipsum filler text" and "Lorem ipsum" in f["match"] for f in flags)


def test_loream_typo_flagged():
    flags = parse_page(LOREAM_TYPO, "https://packboxes.co.uk/")["flags"]
    assert any("Loream" in f["match"] for f in flags)
    assert any(f["kind"] == "Lorem ipsum filler text" for f in parse_page(LOREAM_BARE, "https://packboxes.co.uk/")["flags"])


def test_loremipsum_and_dummy_text_flagged():
    assert any(f["kind"] == "Lorem ipsum filler text" for f in parse_page(LOREMIPSUM, "https://packboxes.co.uk/")["flags"])
    flags = parse_page(DUMMY_TEXT, "https://packboxes.co.uk/")["flags"]
    assert any(f["kind"] == "Placeholder text" and "dummy text" in f["match"] for f in flags)
    assert any(f["kind"] == "Placeholder text" for f in parse_page(PLACEHOLDER_TEXT, "https://packboxes.co.uk/")["flags"])


def test_attribute_value_and_code_samples_not_flagged():
    assert parse_page(ATTR_ONLY, "https://packboxes.co.uk/")["flags"] == []
    assert parse_page(CODE_BLOCK, "https://packboxes.co.uk/")["flags"] == []
    assert parse_page(CODE_INLINE, "https://packboxes.co.uk/")["flags"] == []


# ---------- check ----------
def test_lorem_page_flagged_with_marker_in_evidence():
    c = _ctx([_page("https://packboxes.co.uk/", LOREM)])
    onpage_run(c)
    assert "placeholder-content" in _keys(c)
    issue = _issue(c, "placeholder-content")
    assert issue["pages"] == ["https://packboxes.co.uk/"]
    assert "Lorem ipsum" in issue["evidence"]["https://packboxes.co.uk/"]
    # Stable key: the issue key itself never embeds a URL.
    assert issue["key"] == "placeholder-content"


def test_loream_typo_pages_flagged():
    c = _ctx([_page("https://packboxes.co.uk/", LOREAM_TYPO),
              _page("https://packboxes.co.uk/menu/", LOREAM_BARE)])
    onpage_run(c)
    issue = _issue(c, "placeholder-content")
    assert set(issue["pages"]) == {"https://packboxes.co.uk/", "https://packboxes.co.uk/menu/"}
    assert "Loream" in issue["evidence"]["https://packboxes.co.uk/"]
    assert "Loream" in issue["evidence"]["https://packboxes.co.uk/menu/"]


def test_clean_page_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", CLEAN)])
    onpage_run(c)
    assert "placeholder-content" not in _keys(c)


def test_attribute_and_code_only_pages_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", ATTR_ONLY),
              _page("https://packboxes.co.uk/docs/", CODE_BLOCK),
              _page("https://packboxes.co.uk/docs2/", CODE_INLINE)])
    onpage_run(c)
    assert "placeholder-content" not in _keys(c)


def test_mixed_page_still_flagged_by_its_real_paragraph():
    c = _ctx([_page("https://packboxes.co.uk/docs/", MIXED)])
    onpage_run(c)
    assert "placeholder-content" in _keys(c)
