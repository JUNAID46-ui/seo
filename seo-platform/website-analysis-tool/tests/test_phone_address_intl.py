"""Tests for international phones + UK addresses (P1-01, P1-02). Run: pytest -q

Synthetic data only: no live crawls, no live API calls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import contact, nap_consistency as nap  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler import extract  # noqa: E402
from selectolax.parser import HTMLParser  # noqa: E402


# ---------- US phone validation (P1-01) ----------
def test_us_phone_validation():
    assert contact.us_valid(contact.us_nsn("14155550132"))  # +1 415 555 0132
    assert contact.us_valid(contact.us_nsn("4155550132"))   # 415, the evidence case
    assert contact.us_valid(contact.us_nsn("6175550148"))   # 617, the other evidence case
    assert contact.us_valid(contact.us_nsn("8005550132"))   # toll-free
    assert not contact.us_valid(contact.us_nsn("415555013"))    # too short
    assert not contact.us_valid(contact.us_nsn("41555501322"))  # too long
    assert not contact.us_valid(contact.us_nsn("1555550132"))   # area code cannot start 1
    assert not contact.us_valid(contact.us_nsn("4151550132"))   # exchange cannot start 1
    assert not contact.us_valid(contact.us_nsn("4444444444"))   # placeholder run


def test_us_number_fails_uk_validation_but_is_still_a_real_number():
    assert not contact.uk_valid(contact.uk_nsn("4155550132"))  # 4 never starts a UK number
    assert not contact.uk_valid(contact.uk_nsn("6175550148"))  # 6 neither
    assert contact._phone_key("4155550132") == ("US", "4155550132")
    assert contact._phone_key("02079460958") == ("UK", "2079460958")


def test_uk_validation_unchanged():
    assert contact.uk_valid(contact.uk_nsn("02079460958"))
    assert contact.uk_valid(contact.uk_nsn("07700900123"))
    assert not contact.uk_valid(contact.uk_nsn("06001234567"))


# ---------- fake crawl context ----------
def _page(url, nap_data=None):
    return {"url": url, "nap": nap_data or {}, "images": [], "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True}


def _ctx(pages, links=None, domain="example.com", listing=None):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links or [], nap_listing=listing)


def _keys(c):
    return {i["key"] for i in c.issues}


US_NAP = {"phones": ["(415) 555-0132"], "tel_links": ["4155550132"], "phones_uk": [],
          "addresses": ["1600 Amphitheatre Parkway, Mountain View, CA 94043"],
          "cities": ["Mountain View, CA"], "states": ["CA"], "hours": [], "emails": [], "emails_text": []}


# ---------- country detection (P1-01) ----------
def test_detect_country_from_schema_country():
    us = _page("https://example.com/", {**US_NAP, "schema": {"address_country": "US"}})
    assert contact.detect_country(_ctx([us], domain="packboxes.co.uk")) == "US"
    uk = _page("https://example.com/", {"phones_uk": ["020 7946 0958"], "schema": {"address_country": "UK"}})
    assert contact.detect_country(_ctx([uk], domain="example.com")) == "UK"


def test_detect_country_from_addresses():
    uk = _page("https://example.com/", {"addresses": ["12 High Street, Birmingham B1 1AA"]})
    assert contact.detect_country(_ctx([uk])) == "UK"
    us = _page("https://example.com/", dict(US_NAP))
    assert contact.detect_country(_ctx([us])) == "US"


def test_detect_country_from_tld_and_phones_then_fallback():
    assert contact.detect_country(_ctx([_page("https://packboxes.co.uk/")], domain="packboxes.co.uk")) == "UK"
    assert contact.detect_country(_ctx([_page("https://example.us/")], domain="example.us")) == "US"
    us_phones = _page("https://example.com/", {"phones": ["(415) 555-0132"], "tel_links": ["4155550132"]})
    assert contact.detect_country(_ctx([us_phones])) == "US"
    assert contact.detect_country(_ctx([_page("https://example.com/")])) == "UK"  # fallback: main market


# ---------- US business: no false phone-invalid, main phone found (P1-01) ----------
def test_us_business_valid_numbers_not_flagged():
    c = _ctx([_page("https://example.com/", dict(US_NAP)),
              _page("https://example.com/contact/", dict(US_NAP))])
    contact.run(c)
    assert "phone-invalid" not in _keys(c)


def test_us_business_main_phone_is_the_us_number():
    c = _ctx([_page("https://example.com/", dict(US_NAP)),
              _page("https://example.com/contact/", dict(US_NAP))])
    assert contact._main_phone(c) == "4155550132"


def test_us_business_genuinely_bad_number_still_flagged():
    bad = dict(US_NAP, phones=[], tel_links=["415555013"])  # 9 digits, too short
    c = _ctx([_page("https://example.com/", bad)])
    contact.run(c)
    assert "phone-invalid" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "phone-invalid"][0]
    assert "US numbers" in issue["title"]
    assert issue["evidence"]["phones"][0]["Problem"] == "too short"


def test_us_business_uk_office_number_not_flagged():
    both = dict(US_NAP, phones_uk=["020 7946 0958"])
    c = _ctx([_page("https://example.com/", both)])
    contact.run(c)
    assert "phone-invalid" not in _keys(c)


def test_uk_business_behaviour_unchanged():
    good = _page("https://packboxes.co.uk/", {"phones": [], "tel_links": ["2079460958"], "phones_uk": ["020 7946 0958"]})
    c = _ctx([good], domain="packboxes.co.uk")
    contact.run(c)
    assert "phone-invalid" not in _keys(c)
    bad = _page("https://packboxes.co.uk/contact/", {"phones": [], "tel_links": ["207946095"], "phones_uk": ["020 7946 095"]})
    c = _ctx([good, bad], domain="packboxes.co.uk")
    contact.run(c)
    assert "phone-invalid" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "phone-invalid"][0]
    assert "UK numbers" in issue["title"]


def test_whatsapp_us_number_matches_main_phone():
    links = [{"to_url": "https://wa.me/14155550132", "from_url": "https://example.com/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx([_page("https://example.com/", dict(US_NAP))], links)
    contact.run(c)
    assert "whatsapp-mismatch" not in _keys(c)
    assert "phone-invalid" not in _keys(c)


def test_whatsapp_us_number_mismatch_flagged():
    links = [{"to_url": "https://wa.me/14155559999", "from_url": "https://example.com/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx([_page("https://example.com/", dict(US_NAP))], links)
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)


# ---------- UK address extraction (P1-02) ----------
UK_HTML = """<html><head><title>Contact</title></head><body>
<footer>PackBoxes Ltd, 12 High Street, Birmingham B1 1AA. Call 0121 496 0000.</footer>
</body></html>"""

US_HTML = """<html><head><title>Contact</title></head><body>
<footer>Acme Inc, 1600 Amphitheatre Parkway, Mountain View, CA 94043. Call (415) 555-0132.</footer>
</body></html>"""


def _nap_of(html):
    tree = HTMLParser(html)
    return extract.nap(tree.body.text(separator=" "), tree)


def test_nap_extracts_uk_address_with_postcode():
    n = _nap_of(UK_HTML)
    assert "12 High Street, Birmingham B1 1AA" in n["addresses"]
    assert "Birmingham" in n["cities"]


def test_nap_extracts_us_address_unchanged():
    n = _nap_of(US_HTML)
    # US extraction is untouched by this change (same regex, same join):
    # only assert the address is still found, with the whitespace
    # normalised, rather than enshrining its exact punctuation.
    norm = [" ".join(a.split()) for a in n["addresses"]]
    assert "1600 Amphitheatre Parkway Mountain View CA 94043" in norm
    assert "Mountain View, CA" in n["cities"]
    assert n["states"] == ["CA"]


def test_nap_uk_address_variants():
    n = _nap_of("<html><body><p>Unit 5, Apex Business Park, 27 Station Road, Leeds LS1 4DY</p></body></html>")
    assert "27 Station Road, Leeds LS1 4DY" in n["addresses"]
    n = _nap_of("<html><body><p>Our London office: SW1A 1AA is the postcode for 10 Downing Street, London SW1A 1AA</p></body></html>")
    assert "10 Downing Street, London SW1A 1AA" in n["addresses"]
    n = _nap_of("<html><body><p>We deliver across B1 1AA and B2 2BB every day.</p></body></html>")
    assert n["addresses"] == []  # a bare postcode with no street is not an address


def test_schema_address_country_extracted():
    html = """<html><head><script type="application/ld+json">
    {"@type": "LocalBusiness", "name": "PackBoxes",
     "address": {"@type": "PostalAddress", "addressCountry": "GB"}}
    </script></head><body></body></html>"""
    tree = HTMLParser(html)
    assert extract.schema_info(tree)["address_country"] == "UK"
    html_us = html.replace('"GB"', '"US"')
    assert extract.schema_info(HTMLParser(html_us))["address_country"] == "US"
    html_none = html.replace(', "addressCountry": "GB"', "")
    assert extract.schema_info(HTMLParser(html_none))["address_country"] == ""


# ---------- NAP address comparison uses the UK address (P1-02) ----------
def _listing(**over):
    base = {"status": "found", "searched": "PackBoxes Birmingham", "sources": ["google_places"],
            "name": "PackBoxes", "address": "12 High Street, Birmingham B1 1AA",
            "phone": "+44 121 496 0000", "website": "https://packboxes.co.uk/",
            "hours": [], "matched_business": {"name": "PackBoxes"}, "alternatives": []}
    base.update(over)
    return base


def _nap_page(url, address, phones=None):
    return {"url": url, "title": "Contact | PackBoxes", "template_id": None,
            "og": {"og:site_name": "PackBoxes"},
            "nap": {"phones": phones or ["0121 496 0000"], "tel_links": [], "phones_uk": ["0121 496 0000"],
                    "addresses": [address] if address else [], "cities": ["Birmingham"],
                    "hours": [], "emails": [], "emails_text": [],
                    "schema": {"names": ["PackBoxes"]}}}


def test_site_nap_uses_uk_address():
    c = _ctx([_nap_page("https://packboxes.co.uk/", "12 High Street, Birmingham B1 1AA")],
             domain="packboxes.co.uk", listing=_listing())
    assert nap._site_nap(c)["address"] == "12 High Street, Birmingham B1 1AA"


def test_nap_address_mismatch_shows_uk_site_address():
    c = _ctx([_nap_page("https://packboxes.co.uk/", "12 High Street, Birmingham B1 1AA")],
             domain="packboxes.co.uk", listing=_listing(address="99 Other Road, Leeds LS1 1AA"))
    nap.run(c)
    assert "nap-address-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-address-mismatch"][0]
    assert "12 High Street" in issue["evidence"]["Site"]
    assert "99 Other Road" in issue["evidence"]["Google"]


def test_nap_address_match_on_postcode_is_quiet():
    c = _ctx([_nap_page("https://packboxes.co.uk/", "12 High St, Birmingham B1 1AA")],
             domain="packboxes.co.uk", listing=_listing())
    nap.run(c)
    assert "nap-address-mismatch" not in _keys(c)


def test_nap_phone_mismatch_pages_found_for_us_number():
    listing = _listing(phone="+1 415-555-0199", address="1600 Amphitheatre Parkway, Mountain View, CA 94043")
    page = {"url": "https://example.com/", "title": "Contact | Acme", "template_id": None,
            "og": {"og:site_name": "Acme"},
            "nap": {"phones": ["(415) 555-0132"], "tel_links": ["4155550132"], "phones_uk": [],
                    "addresses": ["1600 Amphitheatre Parkway, Mountain View, CA 94043"],
                    "cities": ["Mountain View, CA"], "states": ["CA"],
                    "hours": [], "emails": [], "emails_text": [], "schema": {"names": ["Acme"]}}}
    c = _ctx([page], domain="example.com", listing=listing)
    nap.run(c)
    assert "nap-phone-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-phone-mismatch"][0]
    assert "https://example.com/" in issue["pages"]
    assert "nap-address-mismatch" not in _keys(c)
