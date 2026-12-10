"""Tests for the contact integrity and broken image checks. Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import contact  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import _img_broken, _probe_images  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402


# ---------- UK phone validation ----------
def test_uk_phone_validation():
    assert contact.uk_valid(contact.uk_nsn("442079460958"))  # +44 20 7946 0958
    assert contact.uk_valid(contact.uk_nsn("02079460958"))   # 020 7946 0958
    assert contact.uk_valid(contact.uk_nsn("07700900123"))   # mobile
    assert contact.uk_valid(contact.uk_nsn("08001234567"))   # freephone
    assert contact.uk_valid(contact.uk_nsn("2079460958"))    # tel: link, last 10 digits
    assert not contact.uk_valid(contact.uk_nsn("0207946095"))   # too short
    assert not contact.uk_valid(contact.uk_nsn("0770090012345"))  # too long
    assert not contact.uk_valid(contact.uk_nsn("06001234567"))    # 06 is not a UK prefix
    assert not contact.uk_valid(contact.uk_nsn("07777777777"))    # placeholder number
    assert contact.uk_nsn("0770090012") == "770090012"  # too short, but the NSN
    assert contact.uk_nsn("0207946095") == "207946095"  # trunk 0 + 9 digits: same number as tel:207946095


def test_invalid_reason_names_the_problem():
    assert contact._invalid_reason("0207946095") == "too short"
    assert contact._invalid_reason("020794609581") == "too long"
    assert contact._invalid_reason("06001234567") == "not a valid UK number"


# ---------- extraction: mailto cap, plain text emails, UK candidates ----------
CONTACT_HTML = """<html><head><title>Contact</title></head><body>
<p>Call 020 7946 0958 or 07700 900123. Our old number 020 7946 095 was wrong.</p>
<p>Write to sales@competitor.co.uk or hello@packboxes.co.uk for a quote.</p>
<p><a href="mailto:one@a.com">1</a><a href="mailto:two@b.com">2</a><a href="mailto:three@c.com">3</a>
<a href="mailto:four@d.com">4</a><a href="mailto:five@e.com">5</a></p>
</body></html>"""


def test_nap_extracts_uk_candidates_plain_text_emails_and_all_mailtos():
    tree = HTMLParser(CONTACT_HTML)
    n = extract.nap(tree.body.text(separator=" "), tree)
    assert len(n["emails"]) == 5  # the old [:4] cap is gone
    assert "sales@competitor.co.uk" in n["emails_text"] and "hello@packboxes.co.uk" in n["emails_text"]
    uk = [contact.digits_of(x) for x in n["phones_uk"]]
    assert "02079460958" in uk and "07700900123" in uk and "0207946095" in uk


def test_parse_page_keeps_nap_fields():
    p = parse_page(CONTACT_HTML, "https://packboxes.co.uk/contact/")
    assert "sales@competitor.co.uk" in p["nap"]["emails_text"]
    assert p["nap"]["phones_uk"]


# ---------- fake crawl context ----------
def _page(url, nap=None, images=None):
    return {"url": url, "nap": nap or {}, "images": images or [], "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True}


def _ctx(pages, links=None, domain="packboxes.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links or [])


def _keys(c):
    return {i["key"] for i in c.issues}


# ---------- foreign emails ----------
def test_foreign_emails_flags_competitor_not_own_domain():
    pages = [_page("https://packboxes.co.uk/", {"emails": ["sales@competitor.co.uk"], "emails_text": ["info@packboxes.co.uk", "help@mail.packboxes.co.uk"]})]
    c = _ctx(pages)
    contact.run(c)
    assert "foreign-emails" in _keys(c)
    row = c.issues[0]["evidence"]["emails"]
    assert [r["Email"] for r in row] == ["sales@competitor.co.uk"]


def test_foreign_emails_quiet_when_only_own_domain():
    pages = [_page("https://packboxes.co.uk/", {"emails": ["info@packboxes.co.uk"], "emails_text": []})]
    c = _ctx(pages)
    contact.run(c)
    assert "foreign-emails" not in _keys(c)


# ---------- invalid phone ----------
def test_phone_invalid_flags_bad_tel_link_but_not_good_number():
    good = _page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"]})
    bad = _page("https://packboxes.co.uk/contact/", {"phones": [], "tel_links": ["207946095"], "phones_uk": ["020 7946 095"]})
    c = _ctx([good, bad])
    contact.run(c)
    assert "phone-invalid" in _keys(c)
    assert c.issues[0]["confidence"] == "Confirmed"  # the bad number is in a tel: link


def test_phone_invalid_quiet_for_valid_numbers():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"], "phones_uk": ["020 7946 0958"]})]
    c = _ctx(pages)
    contact.run(c)
    assert "phone-invalid" not in _keys(c)


# ---------- WhatsApp ----------
def test_whatsapp_mismatch_when_number_differs_from_main_phone():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"]})]
    links = [{"to_url": "https://wa.me/447700900999", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links)
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)


def test_whatsapp_ok_when_it_matches_main_phone():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"]})]
    links = [{"to_url": "https://wa.me/442079460958", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"},
             {"to_url": "https://api.whatsapp.com/send?phone=442079460958", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links)
    contact.run(c)
    assert "whatsapp-mismatch" not in _keys(c)


def test_whatsapp_invalid_number_flagged():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"]})]
    links = [{"to_url": "https://wa.me/44123", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links)
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)


# ---------- broken images (mocked HTTP, no network) ----------
def _transport():
    def handler(request):
        url = str(request.url)
        if "missing.jpg" in url:
            return httpx.Response(404)
        if "gone.png" in url:
            return httpx.Response(410)
        if "nohead.jpg" in url:
            return httpx.Response(405) if request.method == "HEAD" else httpx.Response(200)
        return httpx.Response(200)
    return httpx.MockTransport(handler)


def test_probe_images_marks_404_broken_and_200_ok():
    out = _probe_images(["https://packboxes.co.uk/missing.jpg", "https://packboxes.co.uk/ok.jpg",
                         "https://packboxes.co.uk/nohead.jpg", "data:image/png;base64,xx", ""], transport=_transport())
    assert out["https://packboxes.co.uk/missing.jpg"][0] is False
    assert out["https://packboxes.co.uk/missing.jpg"][1] == "HTTP 404"
    assert out["https://packboxes.co.uk/ok.jpg"][0] is True
    assert out["https://packboxes.co.uk/nohead.jpg"][0] is True  # HEAD refused, GET worked
    assert "data:image/png;base64,xx" not in out and "" not in out


def test_img_broken_check_reports_count_and_pages():
    pages = [_page("https://packboxes.co.uk/a", images=[{"src": "https://packboxes.co.uk/missing.jpg", "alt": "x"}, {"src": "https://packboxes.co.uk/ok.jpg", "alt": "y"}]),
             _page("https://packboxes.co.uk/b", images=[{"src": "https://packboxes.co.uk/missing.jpg", "alt": "x"}, {"src": "https://packboxes.co.uk/gone.png", "alt": "z"}])]
    c = _ctx(pages)
    _img_broken(c, transport=_transport())
    assert len(c.issues) == 1 and c.issues[0]["key"] == "img-broken"
    assert "2 of 3" in c.issues[0]["title"]
    assert c.issues[0]["evidence"]["images"][0]["Problem"] in ("HTTP 404", "HTTP 410")


def test_img_broken_quiet_when_all_images_load():
    pages = [_page("https://packboxes.co.uk/a", images=[{"src": "https://packboxes.co.uk/ok.jpg", "alt": "y"}])]
    c = _ctx(pages)
    _img_broken(c, transport=_transport())
    assert c.issues == []


# ---------- one failing check must not break the others ----------
def test_contact_checks_survive_missing_nap_data():
    pages = [_page("https://packboxes.co.uk/", nap=None)]
    c = _ctx(pages, [{"to_url": "https://wa.me/not-a-number", "from_url": "https://packboxes.co.uk/"}])
    contact.run(c)  # must not raise
    assert "foreign-emails" not in _keys(c)


# ---------- root causes ----------
def _engine(issues):
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[], site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def test_contact_integrity_root_cause_groups_the_three_issues():
    issues = [
        {"key": "foreign-emails", "impact": 3, "pages": ["https://packboxes.co.uk/"], "evidence": {"emails": [{"Email": "sales@competitor.co.uk"}]}},
        {"key": "phone-invalid", "impact": 3, "pages": ["https://packboxes.co.uk/contact/"], "evidence": {"phones": [{"Number": "020 7946 095"}]}},
        {"key": "whatsapp-mismatch", "impact": 3, "pages": ["https://packboxes.co.uk/"], "evidence": {"numbers": [{"WhatsApp number": "+447700900999"}]}},
    ]
    e = _engine(issues)
    e.contact_integrity()
    assert [c["key"] for c in e.causes] == ["contact-integrity"]
    assert set(e.causes[0]["issue_keys"]) == {"foreign-emails", "phone-invalid", "whatsapp-mismatch"}


def test_broken_images_root_cause():
    issues = [{"key": "img-broken", "impact": 3, "pages": ["https://packboxes.co.uk/a", "https://packboxes.co.uk/b"],
               "evidence": {"images": [{"Image": "https://packboxes.co.uk/missing.jpg", "Problem": "HTTP 404"}]}}]
    e = _engine(issues)
    e.broken_images()
    assert [c["key"] for c in e.causes] == ["broken-images"]
    assert e.causes[0]["issue_keys"] == ["img-broken"]


def test_root_causes_skip_missing_issue_keys():
    e = _engine([{"key": "img-alt", "impact": 2, "pages": ["https://packboxes.co.uk/"], "evidence": {}}])
    e.contact_integrity()
    e.broken_images()
    assert e.causes == []
