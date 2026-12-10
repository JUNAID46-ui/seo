"""Tests for the h1-position check (B-N10). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


def _words(n: int) -> str:
    return " ".join(["packaging"] * n)


# Real case: packboxes.co.uk audit PB-06 -- the real H1 ("Welcome to Pack
# Boxes UK") sits near the bottom after the FAQ intro, while the hero line
# is not an H1. 800 words of intro plus FAQ H2s before the H1.
_FAQ = "".join(
    f"<h2>Frequently asked question number {i}</h2><p>{_words(40)}</p>"
    for i in range(1, 6)
)
LATE_800 = _html(f"""<main><p>{_words(600)}</p>{_FAQ}<h1>Welcome to Pack Boxes UK</h1>
<p>We make bespoke packaging for retailers across the UK.</p></main>""")
# H1 as the first heading: quiet.
FIRST_H1 = _html("""<main><h1>Custom boxes</h1><p>We make bespoke packaging for retailers across the UK, printed in full colour.</p>
<h2>Why choose us</h2><p>Fast turnaround and low minimums.</p></main>""")
# Hero line as plain text, H1 late after a long intro: flagged.
HERO_PLAIN_LATE = _html(f"""<main><p class="hero">Custom Boxes Made For Your Brand</p><p>{_words(400)}</p>
<h1>Welcome to Pack Boxes UK</h1><p>Real content starts here.</p></main>""")
# No H1 at all: not this issue (h1-missing owns it).
NO_H1 = _html("""<main><h2>Our boxes</h2><p>We make bespoke packaging for retailers across the UK.</p></main>""")
# Short intro and a single H2 before the H1: below both thresholds, quiet.
SHORT_INTRO = _html(f"""<main><p>{_words(50)}</p><h2>Getting started</h2><p>{_words(10)}</p>
<h1>Custom boxes</h1><p>Real content starts here.</p></main>""")
# Five short H2s before the H1, few words: flagged by the heading count.
MANY_HEADINGS = _html("""<main><h2>Section one</h2><p>Short text.</p><h2>Section two</h2><p>Short text.</p>
<h2>Section three</h2><p>Short text.</p><h2>Section four</h2><p>Short text.</p>
<h2>Section five</h2><p>Short text.</p><h1>Custom boxes</h1><p>Real content starts here.</p></main>""")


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


# ---------- extraction: words-before is stored per heading ----------
def test_headings_store_words_before_h1():
    h = extract.headings(HTMLParser(_html(
        """<main><p>Ten words here now please count them all ok</p><h1>Real H1</h1></main>""")))
    assert h[0]["l"] == 1 and h[0]["w"] == 9


def test_headings_words_before_excludes_chrome_and_scripts():
    h = extract.headings(HTMLParser(_html(
        f"""<nav><p>{_words(50)}</p></nav><main><p>Ten words here now please count them all ok</p>
        <script>var a = "one two three four five six seven eight";</script>
        <h2>Section title here</h2><p>Five more words here now</p><h1>Real H1</h1></main>""")))
    # 50 nav words + 8 script words do not count; the H2's own 3 words do.
    assert [x["l"] for x in h] == [2, 1]
    assert h[0]["w"] == 9
    assert h[1]["w"] == 9 + 3 + 5


# ---------- check ----------
def test_h1_after_800_words_flagged_with_position_in_evidence():
    c = _ctx([_page("https://packboxes.co.uk/", LATE_800)])
    onpage_run(c)
    assert "h1-position" in _keys(c)
    issue = _issue(c, "h1-position")
    assert issue["pages"] == ["https://packboxes.co.uk/"]
    ev = issue["evidence"]["https://packboxes.co.uk/"]
    assert "Welcome to Pack Boxes UK" in ev
    assert "825 words" in ev and "5 headings before it" in ev
    # Stable key: the issue key itself never embeds a URL.
    assert issue["key"] == "h1-position"


def test_h1_first_heading_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", FIRST_H1)])
    onpage_run(c)
    assert "h1-position" not in _keys(c)


def test_hero_plain_text_with_late_h1_flagged():
    c = _ctx([_page("https://packboxes.co.uk/", HERO_PLAIN_LATE)])
    onpage_run(c)
    assert "h1-position" in _keys(c)
    assert "Welcome to Pack Boxes UK" in _issue(c, "h1-position")["evidence"]["https://packboxes.co.uk/"]


def test_no_h1_quiet_for_this_issue():
    c = _ctx([_page("https://packboxes.co.uk/", NO_H1)])
    onpage_run(c)
    assert "h1-position" not in _keys(c)
    assert "h1-missing" in _keys(c)


def test_short_intro_with_one_h2_before_h1_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", SHORT_INTRO)])
    onpage_run(c)
    assert "h1-position" not in _keys(c)


def test_five_headings_before_h1_flagged_by_heading_count():
    c = _ctx([_page("https://packboxes.co.uk/", MANY_HEADINGS)])
    onpage_run(c)
    assert "h1-position" in _keys(c)
    assert "5 headings before it" in _issue(c, "h1-position")["evidence"]["https://packboxes.co.uk/"]


def test_old_crawl_without_words_before_falls_back_to_heading_count():
    late = _page("https://packboxes.co.uk/", MANY_HEADINGS)
    for h in late["heads"]:
        h.pop("w", None)
    early = _page("https://packboxes.co.uk/early/", SHORT_INTRO)
    for h in early["heads"]:
        h.pop("w", None)
    c = _ctx([late, early])
    onpage_run(c)
    issue = _issue(c, "h1-position")
    assert issue["pages"] == ["https://packboxes.co.uk/"]
