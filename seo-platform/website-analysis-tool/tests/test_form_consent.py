"""Tests for the form consent / spam-protection checks (B-N21).

Johna's packboxes.co.uk audit found quote and contact forms with no
consent checkbox, privacy link, CAPTCHA or honeypot, and file uploads
with no visible validation. These checks read only the static HTML
facts the crawler collects — no form is ever submitted here and no
live crawl is made: every test uses synthetic HTML or a fake crawl
context. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import functionality  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler import extract  # noqa: E402


# ---------- extraction ----------
CONTACT_HTML = """<html><head><title>Contact</title></head><body>
<form id="contact-form" action="/contact/submit" method="post">
  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <input type="tel" name="phone">
  <textarea name="message"></textarea>
  <button type="submit">Send</button>
</form>
</body></html>"""


def test_resources_collects_consent_facts_for_bare_contact_form():
    tree = HTMLParser(CONTACT_HTML)
    res = extract.resources(tree, "https://packboxes.co.uk/contact/", CONTACT_HTML)
    (f,) = res["forms_detail"]
    assert f["ident"] == "contact-form"
    assert f["has_textarea"] is True
    assert f["has_email_phone"] is True
    assert f["has_password"] is False
    assert f["has_search_input"] is False
    assert f["has_file"] is False
    assert f["has_consent"] is False
    assert f["has_privacy_link"] is False
    assert f["has_captcha"] is False
    assert f["has_honeypot"] is False


def test_resources_sees_consent_checkbox_and_privacy_link():
    html = """<html><body>
    <form id="quote-form" action="/quote" method="post">
      <input type="email" name="email">
      <textarea name="details"></textarea>
      <label><input type="checkbox" name="consent" required> I agree to the privacy policy</label>
      <a href="/privacy-policy">Privacy Policy</a>
      <button type="submit">Get a quote</button>
    </form></body></html>"""
    tree = HTMLParser(html)
    res = extract.resources(tree, "https://packboxes.co.uk/get-a-quote/", html)
    (f,) = res["forms_detail"]
    assert f["has_consent"] is True
    assert f["has_privacy_link"] is True


def test_resources_sees_recaptcha_and_honeypot():
    html = """<html><body>
    <form id="contact-form" action="/contact" method="post">
      <input type="email" name="email">
      <textarea name="message"></textarea>
      <input type="text" name="honeypot" style="display:none">
      <div class="g-recaptcha" data-sitekey="6Lc_example"></div>
      <button type="submit">Send</button>
    </form></body></html>"""
    tree = HTMLParser(html)
    res = extract.resources(tree, "https://packboxes.co.uk/contact/", html)
    (f,) = res["forms_detail"]
    assert f["has_captcha"] is True
    assert f["has_honeypot"] is True


def test_resources_sees_file_accept_and_validation_note():
    html = """<html><body>
    <form id="quote-form" action="/quote" method="post" enctype="multipart/form-data">
      <input type="email" name="email">
      <input type="file" name="artwork" accept=".pdf,.jpg,.png">
      <button type="submit">Send</button>
    </form>
    <form id="artwork-form" action="/upload" method="post" enctype="multipart/form-data">
      <input type="email" name="email">
      <input type="file" name="artwork">
      <p>PDF or JPG only, max 10MB</p>
      <button type="submit">Send</button>
    </form></body></html>"""
    tree = HTMLParser(html)
    res = extract.resources(tree, "https://packboxes.co.uk/get-a-quote/", html)
    f1, f2 = res["forms_detail"]
    assert f1["has_file"] is True and f1["file_has_accept"] is True and f1["file_has_note"] is False
    assert f2["has_file"] is True and f2["file_has_accept"] is False and f2["file_has_note"] is True


def test_resources_bare_file_input_has_no_validation():
    html = """<html><body>
    <form id="quote-form" action="/quote" method="post" enctype="multipart/form-data">
      <input type="email" name="email">
      <input type="file" name="artwork">
      <button type="submit">Send</button>
    </form></body></html>"""
    tree = HTMLParser(html)
    res = extract.resources(tree, "https://packboxes.co.uk/get-a-quote/", html)
    (f,) = res["forms_detail"]
    assert f["has_file"] is True
    assert f["file_has_accept"] is False and f["file_has_note"] is False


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


def _form(**over):
    """A quote/contact form with no consent, privacy link, CAPTCHA or honeypot."""
    d = {"action": "https://packboxes.co.uk/contact/submit", "method": "post", "submit": True,
         "inputs": 3, "required": 2, "ident": "contact-form",
         "has_textarea": True, "has_email_phone": True, "has_password": False,
         "has_search_input": False, "has_file": False, "file_has_accept": False,
         "file_has_note": False, "has_consent": False, "has_privacy_link": False,
         "has_captcha": False, "has_honeypot": False}
    d.update(over)
    return d


NEW_KEYS = {"form-no-consent", "form-no-spam-protection", "form-upload-no-validation"}


# ---------- form-no-consent ----------
def test_bare_contact_form_flagged_for_consent_and_spam():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [_form()])])
    functionality.run(c)
    assert "form-no-consent" in _keys(c)
    assert "form-no-spam-protection" in _keys(c)
    issue = _issue(c, "form-no-consent")
    assert issue["impact"] == 3
    assert issue["evidence"]["forms"][0]["Page"] == "https://packboxes.co.uk/contact/"
    assert issue["evidence"]["forms"][0]["Action"] == "https://packboxes.co.uk/contact/submit"


def test_contact_form_with_consent_checkbox_is_quiet_for_consent():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [_form(has_consent=True)])])
    functionality.run(c)
    assert "form-no-consent" not in _keys(c)


def test_contact_form_with_privacy_link_is_quiet_for_consent():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [_form(has_privacy_link=True)])])
    functionality.run(c)
    assert "form-no-consent" not in _keys(c)


def test_quote_form_flagged_by_action_and_textarea_alone():
    # No id/class/name, no email field: the action + textarea are enough.
    form = _form(ident="", has_email_phone=False,
                 action="https://packboxes.co.uk/get-a-quote")
    c = _ctx([_page("https://packboxes.co.uk/get-a-quote/", [form])])
    functionality.run(c)
    assert "form-no-consent" in _keys(c)


# ---------- form-no-spam-protection ----------
def test_contact_form_with_captcha_is_quiet_for_spam():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [_form(has_captcha=True)])])
    functionality.run(c)
    assert "form-no-spam-protection" not in _keys(c)


def test_contact_form_with_honeypot_is_quiet_for_spam():
    c = _ctx([_page("https://packboxes.co.uk/contact/", [_form(has_honeypot=True)])])
    functionality.run(c)
    assert "form-no-spam-protection" not in _keys(c)


# ---------- form-upload-no-validation ----------
def test_file_input_without_accept_or_note_is_flagged():
    form = _form(has_file=True)
    c = _ctx([_page("https://packboxes.co.uk/get-a-quote/", [form])])
    functionality.run(c)
    assert "form-upload-no-validation" in _keys(c)
    assert _issue(c, "form-upload-no-validation")["impact"] == 2


def test_file_input_with_accept_is_quiet():
    form = _form(has_file=True, file_has_accept=True)
    c = _ctx([_page("https://packboxes.co.uk/get-a-quote/", [form])])
    functionality.run(c)
    assert "form-upload-no-validation" not in _keys(c)


def test_file_input_with_validation_note_is_quiet():
    form = _form(has_file=True, file_has_note=True)
    c = _ctx([_page("https://packboxes.co.uk/get-a-quote/", [form])])
    functionality.run(c)
    assert "form-upload-no-validation" not in _keys(c)


# ---------- forms that must stay quiet ----------
def test_login_form_is_quiet():
    form = _form(ident="login-form", has_textarea=False, has_password=True,
                 action="https://packboxes.co.uk/login")
    c = _ctx([_page("https://packboxes.co.uk/login/", [form])])
    functionality.run(c)
    assert not (NEW_KEYS & _keys(c))


def test_search_form_is_quiet():
    form = _form(ident="search-form", has_textarea=False, has_email_phone=False,
                 has_search_input=True, action="https://packboxes.co.uk/search")
    c = _ctx([_page("https://packboxes.co.uk/search/", [form])])
    functionality.run(c)
    assert not (NEW_KEYS & _keys(c))


def test_other_form_with_generic_fields_is_quiet():
    form = _form(ident="", has_textarea=False, has_email_phone=False,
                 action="https://packboxes.co.uk/submit")
    c = _ctx([_page("https://packboxes.co.uk/some-page/", [form])])
    functionality.run(c)
    assert not (NEW_KEYS & _keys(c))


def test_fully_protected_contact_form_stays_quiet():
    form = _form(has_consent=True, has_privacy_link=True, has_captcha=True)
    c = _ctx([_page("https://packboxes.co.uk/contact/", [form])])
    functionality.run(c)
    assert c.issues == []


# ---------- old data ----------
def test_forms_without_consent_facts_are_skipped_silently():
    old = {"action": "https://packboxes.co.uk/contact/submit", "method": "post",
           "submit": True, "inputs": 3, "required": 2}
    c = _ctx([_page("https://packboxes.co.uk/contact/", [old])])
    functionality.run(c)
    assert not (NEW_KEYS & _keys(c))
