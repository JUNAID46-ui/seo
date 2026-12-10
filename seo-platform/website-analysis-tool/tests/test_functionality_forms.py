"""Tests for the form functionality checks (presence + action only).

No form is ever submitted here and no live crawl is made: every test
uses synthetic HTML or a fake crawl context. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import functionality  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


# ---------- extraction ----------
GOOD_HTML = """<html><head><title>Contact</title></head><body>
<form action="/contact/submit" method="post">
  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <textarea name="message"></textarea>
  <button type="submit">Send</button>
</form>
<form action="https://packboxes.co.uk/quote" method="GET">
  <input type="text" name="q">
  <input type="submit" value="Go">
</form>
</body></html>"""


def test_resources_collects_form_detail():
    tree = HTMLParser(GOOD_HTML)
    res = extract.resources(tree, "https://packboxes.co.uk/contact/", GOOD_HTML)
    assert res["forms"] == 2
    f1, f2 = res["forms_detail"]
    assert f1["action"] == "https://packboxes.co.uk/contact/submit"
    assert f1["method"] == "post"
    assert f1["submit"] is True
    assert f1["inputs"] == 3 and f1["required"] == 2
    assert f2["action"] == "https://packboxes.co.uk/quote"
    assert f2["method"] == "get"  # method is lowercased
    assert f2["submit"] is True


BAD_HTML = """<html><head><title>Bad forms</title></head><body>
<form><input type="text" name="a"><button>Send</button></form>
<form action="javascript:void(0)"><input type="text" name="b"><input type="submit"></form>
<form action="mailto:sales@packboxes.co.uk"><input type="text" name="c"><button type="button">Send</button></form>
<form action="/search"><input type="text" name="q"></form>
</body></html>"""


def test_resources_records_missing_javascript_and_mailto_actions():
    tree = HTMLParser(BAD_HTML)
    res = extract.resources(tree, "https://packboxes.co.uk/", BAD_HTML)
    assert res["forms"] == 4
    f1, f2, f3, f4 = res["forms_detail"]
    assert f1["action"] == "" and f1["submit"] is True  # bare <button> submits
    assert f2["action"].lower().startswith("javascript:") and f2["submit"] is True
    assert f3["action"] == "mailto:sales@packboxes.co.uk" and f3["submit"] is False  # type=button is not submit
    assert f4["action"] == "https://packboxes.co.uk/search" and f4["submit"] is False


def test_resources_caps_detail_but_not_count():
    html = "<html><body>" + "".join(f'<form action="/f{i}"><input type="submit"></form>' for i in range(25)) + "</body></html>"
    tree = HTMLParser(html)
    res = extract.resources(tree, "https://packboxes.co.uk/", html)
    assert res["forms"] == 25
    assert len(res["forms_detail"]) == extract.FORMS_DETAIL_CAP


def test_parse_page_keeps_forms_detail():
    p = parse_page(GOOD_HTML, "https://packboxes.co.uk/contact/")
    assert len(p["res"]["forms_detail"]) == 2
    assert p["res"]["forms_detail"][0]["action"] == "https://packboxes.co.uk/contact/submit"


# ---------- fake crawl context ----------
def _page(url, forms_detail=None, status=200, res=None):
    return {"url": url, "status": status, "content_type": "text/html", "indexable": True, "depth": 1,
            "res": res if res is not None else {"forms": len(forms_detail or []), "forms_detail": forms_detail or []}}


def _ctx(pages, domain="packboxes.co.uk"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html, indexable=html,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


GOOD_FORM = {"action": "https://packboxes.co.uk/contact/submit", "method": "post", "submit": True, "inputs": 2, "required": 1}


# ---------- form-without-action ----------
def test_without_action_fires_on_missing_and_javascript():
    pages = [_page("https://packboxes.co.uk/contact/", [
        {"action": "", "method": "post", "submit": True, "inputs": 1, "required": 0},
        {"action": "javascript:void(0)", "method": "get", "submit": True, "inputs": 1, "required": 0}])]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-without-action" in _keys(c)
    assert "form-action-off-site" not in _keys(c)  # javascript: is not off-site
    assert "form-action-404" not in _keys(c)


def test_without_action_quiet_on_good_form():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [GOOD_FORM])])
    functionality.run(c)
    assert "form-without-action" not in _keys(c)


# ---------- form-action-off-site ----------
def test_off_site_action_is_a_warning_not_an_error():
    pages = [_page("https://packboxes.co.uk/", [
        {"action": "https://forms.example.com/submit", "method": "post", "submit": True, "inputs": 1, "required": 0}])]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-action-off-site" in _keys(c)
    assert _issue(c, "form-action-off-site")["impact"] == 2  # low severity = warning


def test_off_site_quiet_for_own_domain_and_subdomain():
    pages = [_page("https://packboxes.co.uk/", [
        {"action": "https://packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0},
        {"action": "https://forms.packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0},
        {"action": "https://www.packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0}])]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-action-off-site" not in _keys(c)


# ---------- form-without-submit ----------
def test_without_submit_fires_and_is_likely_not_confirmed():
    pages = [_page("https://packboxes.co.uk/search/", [
        {"action": "https://packboxes.co.uk/search", "method": "get", "submit": False, "inputs": 1, "required": 0}])]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-without-submit" in _keys(c)
    # A static check cannot see Enter-key or JavaScript submission.
    assert _issue(c, "form-without-submit")["confidence"] == "Likely"


def test_without_submit_quiet_for_submit_input_and_bare_button():
    pages = [_page("https://packboxes.co.uk/", [
        {"action": "https://packboxes.co.uk/a", "method": "post", "submit": True, "inputs": 1, "required": 0},
        dict(GOOD_FORM, action="https://packboxes.co.uk/b")])]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-without-submit" not in _keys(c)


# ---------- form-action-404 ----------
def test_action_404_fires_only_when_action_was_crawled_and_failed():
    form = {"action": "https://packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0}
    pages = [_page("https://packboxes.co.uk/contact/", [form]),
             _page("https://packboxes.co.uk/submit", status=500, res={"forms": 0, "forms_detail": []})]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-action-404" in _keys(c)
    assert _issue(c, "form-action-404")["evidence"]["forms"][0]["Action returns"] == 500


def test_action_404_quiet_when_action_never_crawled():
    form = {"action": "https://packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0}
    c = _ctx([_page("https://packboxes.co.uk/contact/", [form])])
    functionality.run(c)
    assert "form-action-404" not in _keys(c)


def test_action_404_quiet_when_action_returns_200():
    form = {"action": "https://packboxes.co.uk/submit", "method": "post", "submit": True, "inputs": 1, "required": 0}
    pages = [_page("https://packboxes.co.uk/contact/", [form]),
             _page("https://packboxes.co.uk/submit", status=200, res={"forms": 0, "forms_detail": []})]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-action-404" not in _keys(c)


def test_action_404_matches_trailing_slash_variant():
    form = {"action": "https://packboxes.co.uk/submit/", "method": "post", "submit": True, "inputs": 1, "required": 0}
    pages = [_page("https://packboxes.co.uk/contact/", [form]),
             _page("https://packboxes.co.uk/submit", status=404, res={"forms": 0, "forms_detail": []})]
    c = _ctx(pages)
    functionality.run(c)
    assert "form-action-404" in _keys(c)


# ---------- old data and clean sites ----------
def test_pages_without_forms_detail_are_skipped_silently():
    pages = [_page("https://packboxes.co.uk/", res={"forms": 2})]
    c = _ctx(pages)
    functionality.run(c)
    assert c.issues == []


def test_clean_site_stays_quiet():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [GOOD_FORM])])
    functionality.run(c)
    assert c.issues == []
