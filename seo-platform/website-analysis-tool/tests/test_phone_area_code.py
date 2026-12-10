"""Tests for the B-N54 phone area code vs business city check
(from Angela Morris, AM-05): phone (951) 323-5342 on a Palm Desert
site, while 951 covers Riverside County and Palm Desert uses 760.

The check is verify-only, low severity: area codes are often kept
after a move, so it never asserts a mismatch as fact.

Run: SKIP_DB_TESTS=1 pytest tests/test_phone_area_code.py -q
Synthetic HTML only, no live calls or crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import contact  # noqa: E402
from checks.context import Ctx  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402


DOMAIN = "angelamorris.com"


def _page(url, nap=None):
    return {"url": url, "nap": nap or {}, "images": [], "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True}


def _ctx(pages, links=None, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links or [])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key="phone-area-code-city"):
    return next(i for i in c.issues if i["key"] == key)


def _us_page(phone, address="123 Main St, Palm Desert, CA 92260"):
    nap = {"phones": [phone], "tel_links": [contact.digits_of(phone)],
           "addresses": [address], "states": ["CA"]}
    return _page(f"https://{DOMAIN}/", nap)


# ---------- AM-05: 951 vs Palm Desert flags, verify-only ----------
def test_951_vs_palm_desert_flags_verify_only():
    c = _ctx([_us_page("(951) 323-5342")])
    contact.run(c)
    assert "phone-area-code-city" in _keys(c)
    issue = _issue(c)
    assert issue["impact"] == 1  # low severity
    assert issue["confidence"] == "Likely"  # a prompt to check, not a confirmed fault
    assert "verify" in issue["title"].lower()
    assert "verify" in issue["detail"].lower()
    assert "kept after a move" in issue["detail"]
    assert "Verify" in issue["fix"]
    assert "951" in issue["title"] and "Palm Desert" in issue["title"]
    assert issue["evidence"]["phones"][0]["Area code"] == "951"
    assert "Riverside" in issue["evidence"]["phones"][0]["Area code covers"]
    assert issue["evidence"]["phones"][0]["Business city"] == "Palm Desert"


# ---------- matching area code stays quiet ----------
def test_matching_area_code_quiet():
    c = _ctx([_us_page("(760) 555-0100")])
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


def test_matching_area_code_other_city_in_code_quiet():
    # 951 covers Riverside too: a Riverside business with a 951 number is fine.
    c = _ctx([_us_page("(951) 555-0100", "456 Main St, Riverside, CA 92501")])
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


# ---------- unknown area code stays quiet rather than guessing ----------
def test_unknown_area_code_quiet():
    # 516 (Nassau County, NY) has no mapping entry: valid NANP number,
    # but the check must not guess what it covers.
    assert "516" not in contact.AREA_CODE_CITIES
    c = _ctx([_us_page("(516) 555-0132")])
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


# ---------- non-NANP phone stays quiet ----------
def test_non_nanp_phone_quiet():
    # A US-addressed site whose only phone is a UK number: no NANP
    # area code to compare, so nothing to say.
    nap = {"phones_uk": ["020 7946 0958"], "tel_links": ["2079460958"],
           "addresses": ["123 Main St, Palm Desert, CA 92260"], "states": ["CA"]}
    c = _ctx([_page(f"https://{DOMAIN}/", nap)])
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


# ---------- no business city stays quiet ----------
def test_no_business_city_quiet():
    nap = {"phones": ["(951) 323-5342"], "tel_links": ["9513235342"], "states": ["CA"]}
    c = _ctx([_page(f"https://{DOMAIN}/", nap)])
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


# ---------- a +1 tel: link is unambiguously NANP ----------
def test_plus_one_tel_link_only_still_flags():
    # No visible US-shaped number, only tel:+19513235342: the +1
    # country code makes it a NANP number, so the check still runs.
    nap = {"phones": [], "tel_links": ["+19513235342"],
           "addresses": ["123 Main St, Palm Desert, CA 92260"], "states": ["CA"]}
    c = _ctx([_page(f"https://{DOMAIN}/", nap)])
    contact.run(c)
    assert "phone-area-code-city" in _keys(c)


# ---------- non-US site stays quiet ----------
def test_uk_site_quiet():
    nap = {"phones": ["(951) 323-5342"], "tel_links": ["9513235342"],
           "phones_uk": ["020 7946 0958"],
           "addresses": ["12 High Street, Birmingham B1 1AA"]}
    c = _ctx([_page("https://packboxes.co.uk/", nap)], domain="packboxes.co.uk")
    contact.run(c)
    assert "phone-area-code-city" not in _keys(c)


# ---------- root cause grouping ----------
def test_area_code_city_groups_under_contact_integrity():
    issues = [{"key": "phone-area-code-city", "impact": 1, "pages": [f"https://{DOMAIN}/"],
               "evidence": {"phones": [{"Phone": "(951) 323-5342", "Area code": "951",
                                       "Area code covers": "Riverside", "Business city": "Palm Desert"}]}}]
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[], site=SimpleNamespace(cms="WordPress"))
    e = Engine(ctx, issues)
    e.contact_integrity()
    assert [c["key"] for c in e.causes] == ["contact-integrity"]
    assert e.causes[0]["issue_keys"] == ["phone-area-code-city"]
