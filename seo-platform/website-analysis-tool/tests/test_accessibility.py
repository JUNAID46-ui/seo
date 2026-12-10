"""Tests for the accessibility checks (P2-14).

Three new issues, all static (no rendering, no browser session):
missing / invalid lang, form fields with no label, buttons with no
accessible name. Missing image alt text and skipped heading levels
are NOT re-tested here — img-alt and heading-skip already cover them
in checks/onpage, and an empty alt="" stays quiet there as a
decorative image.

Run: SKIP_DB_TESTS=1 pytest tests/test_accessibility.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the data the checks read is what a real crawl would
record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.accessibility import run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

URL = "https://packboxes.co.uk/contact/"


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


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _html(lang='lang="en"', body=""):
    return f'<html {lang}><head><title>Contact</title></head><body><main><h1>Contact</h1>{body}</main></body></html>'


# ---------- extraction: form labels ----------
GOOD_FORM = """
<form action="/contact/submit" method="post">
  <label for="name">Your name</label><input type="text" id="name" name="name">
  <label>Email <input type="email" name="email"></label>
  <label for="msg">Message</label><textarea id="msg" name="message"></textarea>
  <label for="country">Country</label><select id="country" name="country"><option>UK</option></select>
  <input type="checkbox" id="consent" name="consent" aria-label="I agree to the privacy policy">
  <input type="hidden" name="token" value="abc">
  <button type="submit">Send</button>
</form>"""

BAD_FORM = """
<form action="/quote" method="post">
  <input type="text" name="name" placeholder="Your name">
  <input type="email" name="email">
  <textarea name="message"></textarea>
  <input type="hidden" name="token" value="abc">
  <input type="submit" value="Get a quote">
</form>"""


def test_extractor_records_unlabeled_inputs():
    p = parse_page(_html(body=BAD_FORM), URL)
    assert p["res"]["forms_detail"][0]["unlabeled"] == [
        "input[name=name] (type=text)", "input[name=email] (type=email)", "textarea[name=message]"]
    # A placeholder alone is not a label, but hidden + submit inputs
    # never need one, so they stay out of the list.


def test_extractor_quiet_for_labelled_form():
    p = parse_page(_html(body=GOOD_FORM), URL)
    assert p["res"]["forms_detail"][0]["unlabeled"] == []
    # for=, wrapping <label>, aria-label all count; hidden is skipped.


def test_extractor_records_unnamed_buttons():
    html = _html(body="""<button type="button" class="menu-toggle"></button>
        <button aria-label="Search"><svg></svg></button>
        <button><img src="/x.png" alt="Basket"></button>
        <button>Menu</button>
        <input type="submit">
        <input type="image" src="/go.png">
        <input type="submit" value="Go">""")
    p = parse_page(html, URL)
    assert p["res"]["unnamed_buttons"] == ["button[type=button]", "input[type=submit]", "input[type=image]"]
    # aria-label, img alt inside the button and visible text all name it.


def test_extractor_quiet_when_buttons_named():
    p = parse_page(_html(body='<button aria-label="Close">X</button><input type="submit" value="Send">'), URL)
    assert p["res"]["unnamed_buttons"] == []


# ---------- lang ----------
def test_page_missing_lang_flagged():
    c = _ctx([_page(URL, _html(lang=""))])
    run(c)
    assert _keys(c) == {"a11y-lang"}
    assert _issue(c, "a11y-lang")["evidence"]["pages missing lang"] == [URL]


def test_page_with_valid_lang_quiet():
    for lang in ('lang="en"', 'lang="en-GB"', 'lang="ur"'):
        c = _ctx([_page(URL, _html(lang=lang))])
        run(c)
        assert "a11y-lang" not in _keys(c)


def test_page_with_invalid_lang_flagged():
    c = _ctx([_page(URL, _html(lang='lang="english"'))])
    run(c)
    assert _keys(c) == {"a11y-lang"}
    assert _issue(c, "a11y-lang")["evidence"]["pages with an invalid lang"] == [URL]


# ---------- form labels ----------
def test_unlabeled_fields_flagged():
    c = _ctx([_page(URL, _html(body=BAD_FORM))])
    run(c)
    assert _keys(c) == {"a11y-form-labels"}
    ev = _issue(c, "a11y-form-labels")["evidence"]["fields"][0]
    assert ev["Page"] == URL and ev["Count"] == 3
    assert "input[name=name]" in ev["Unlabelled fields"]


def test_labelled_form_quiet():
    c = _ctx([_page(URL, _html(body=GOOD_FORM))])
    run(c)
    assert _keys(c) == set()


# ---------- buttons ----------
def test_unnamed_buttons_flagged():
    c = _ctx([_page(URL, _html(body='<button type="button" class="menu-toggle"></button>'))])
    run(c)
    assert _keys(c) == {"a11y-button-names"}
    assert _issue(c, "a11y-button-names")["evidence"]["buttons"][0]["Count"] == 1


def test_named_buttons_quiet():
    c = _ctx([_page(URL, _html(body='<button>Menu</button><input type="submit" value="Send">'))])
    run(c)
    assert _keys(c) == set()


# ---------- old crawls without the new res keys stay quiet ----------
def test_old_crawl_without_new_keys_quiet():
    p = _page(URL, _html(body=GOOD_FORM))
    p["res"] = {"forms": 1, "forms_detail": [{"action": "https://packboxes.co.uk/contact/submit"}]}
    c = _ctx([p])
    run(c)
    assert _keys(c) == set()
