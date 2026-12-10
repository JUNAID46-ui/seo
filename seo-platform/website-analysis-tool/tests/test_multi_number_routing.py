"""Tests for the multi-number contact routing check (B-N44, Belle Femme BF-03).

Run: pytest tests/test_multi_number_routing.py -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

from selectolax.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import contact  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402

JUMEIRAH = "971562394782"  # Belle Femme Jumeirah WhatsApp, 056 239 4782
MARINA = "971501234567"    # a second branch number, 050 123 4567
DOWNTOWN = "971551112222"  # a third branch number, 055 111 2222


# ---------- extraction: header_tel ----------
HEADER_HTML = """<html><body>
<header><a href="tel:+442079460958">Call us</a></header>
<div role="banner"><a href="tel:+442079460999">Call us too</a></div>
<main><a href="tel:+442079460111">Call the branch</a></main>
<footer><a href="tel:+442079460222">Call the office</a></footer>
</body></html>"""


def test_nap_captures_only_header_tel_links():
    tree = HTMLParser(HEADER_HTML)
    n = extract.nap(tree.body.text(separator=" "), tree)
    assert sorted(n["header_tel"]) == ["442079460958", "442079460999"]


def test_parse_page_keeps_header_tel():
    p = parse_page(HEADER_HTML, "https://packboxes.co.uk/")
    assert sorted(p["nap"]["header_tel"]) == ["442079460958", "442079460999"]


def test_nap_header_tel_empty_without_header_links():
    tree = HTMLParser("<html><body><main><a href='tel:+442079460111'>x</a></main></body></html>")
    assert extract.nap(tree.body.text(separator=" "), tree)["header_tel"] == []


# ---------- fake crawl context ----------
def _page(url, nap=None):
    return {"url": url, "nap": nap or {}, "images": [], "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True}


def _ctx(pages, links=None, domain="bellefemmeme.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links or [])


def _keys(c):
    return {i["key"] for i in c.issues}


def _routing(c):
    return next(i for i in c.issues if i["key"] == "multi-number-routing")


# ---------- the Belle Femme pattern: flag ----------
def test_flags_header_cta_pointing_to_one_of_three_numbers():
    pages = [
        _page("https://bellefemmeme.com/", {"phones_uk": ["056 239 4782"], "header_tel": [JUMEIRAH]}),
        _page("https://bellefemmeme.com/marina/", {"phones_uk": ["050 123 4567"]}),
        _page("https://bellefemmeme.com/downtown/", {"phones_uk": ["055 111 2222"]}),
    ]
    links = [
        {"to_url": f"https://wa.me/{MARINA}", "from_url": "https://bellefemmeme.com/marina/", "anchor": "WhatsApp", "internal": False, "nofollow": False, "zone": "footer"},
        {"to_url": f"https://wa.me/{DOWNTOWN}", "from_url": "https://bellefemmeme.com/downtown/", "anchor": "WhatsApp", "internal": False, "nofollow": False, "zone": "main"},
    ]
    c = _ctx(pages, links)
    contact.run(c)
    assert "multi-number-routing" in _keys(c)
    issue = _routing(c)
    assert "3 distinct" in issue["title"] and "...4782" in issue["title"]
    rows = issue["evidence"]["numbers"]
    assert len(rows) == 3
    header_rows = [r for r in rows if r["Header CTA"] == "yes"]
    assert len(header_rows) == 1 and header_rows[0]["Number"].endswith("4782")
    other_rows = [r for r in rows if r["Header CTA"] == "no"]
    assert len(other_rows) == 2
    # where the other numbers appear: a page per row, and the issue pages cover all three
    assert {r["Example page"] for r in other_rows} == {"/marina/", "/downtown/"}
    assert set(issue["pages"]) == {p["url"] for p in pages}
    assert issue["module"] == "Local SEO" and issue["impact"] == 3 and issue["effort"] == 1


def test_flags_header_whatsapp_cta_pointing_to_one_number():
    pages = [
        _page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"]}),
        _page("https://packboxes.co.uk/depot/", {"phones": ["(207) 946-0999"], "tel_links": ["2079460999"]}),
    ]
    links = [
        {"to_url": "https://wa.me/442079460958", "from_url": "https://packboxes.co.uk/", "anchor": "Book", "internal": False, "nofollow": False, "zone": "header"},
        {"to_url": "https://wa.me/442079460999", "from_url": "https://packboxes.co.uk/depot/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"},
    ]
    c = _ctx(pages, links, domain="packboxes.co.uk")
    contact.run(c)
    assert "multi-number-routing" in _keys(c)
    rows = _routing(c)["evidence"]["numbers"]
    assert [r["Header CTA"] for r in rows] == ["yes", "no"]


# ---------- quiet cases ----------
def test_quiet_single_number_in_every_form():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(020) 7946-0958"], "tel_links": ["2079460958"],
                                                "phones_uk": ["020 7946 0958"], "header_tel": ["442079460958"]})]
    links = [{"to_url": "https://wa.me/442079460958", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links, domain="packboxes.co.uk")
    contact.run(c)
    assert c.issues == []  # +44 / 0-trunk / tel: last-10 / wa.me are one number


def test_quiet_header_cta_rotates_and_covers_all_numbers():
    pages = [
        _page("https://bellefemmeme.com/jumeirah/", {"phones_uk": ["056 239 4782"], "header_tel": [JUMEIRAH]}),
        _page("https://bellefemmeme.com/marina/", {"phones_uk": ["050 123 4567"], "header_tel": [MARINA]}),
    ]
    c = _ctx(pages)
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


def test_quiet_two_numbers_but_no_header_cta():
    pages = [
        _page("https://bellefemmeme.com/", {"phones_uk": ["056 239 4782"]}),
        _page("https://bellefemmeme.com/marina/", {"phones_uk": ["050 123 4567"]}),
    ]
    links = [{"to_url": f"https://wa.me/{MARINA}", "from_url": "https://bellefemmeme.com/marina/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links)
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


def test_quiet_header_covers_a_subset_only_when_it_is_the_only_number():
    # Header dials the one number the site has; a second *invalid* run of digits is not a number.
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"], "header_tel": ["442079460958"]})]
    links = [{"to_url": "https://wa.me/44123", "from_url": "https://packboxes.co.uk/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links, domain="packboxes.co.uk")
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


# ---------- normalisation ----------
def test_uae_national_and_international_forms_count_as_one():
    pages = [_page("https://bellefemmeme.com/", {"phones_uk": ["056 239 4782"]})]
    links = [{"to_url": f"https://wa.me/{JUMEIRAH}", "from_url": "https://bellefemmeme.com/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links)
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


def test_uae_two_distinct_numbers_flag():
    pages = [
        _page("https://bellefemmeme.com/", {"phones_uk": ["056 239 4782"], "header_tel": [JUMEIRAH]}),
        _page("https://bellefemmeme.com/marina/", {"phones_uk": ["050 123 4567"]}),
    ]
    c = _ctx(pages)
    contact.run(c)
    assert "multi-number-routing" in _keys(c)
    assert len(_routing(c)["evidence"]["numbers"]) == 2


def test_us_forms_count_as_one():
    # 415 is not a UK-shaped area code, so this number is unambiguously US.
    pages = [_page("https://example.com/", {"phones": ["(415) 555-0132"], "tel_links": ["4155550132"], "header_tel": ["14155550132"]})]
    links = [{"to_url": "https://wa.me/14155550132", "from_url": "https://example.com/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links, domain="example.com")
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


def test_us_plus_one_and_bare_forms_count_as_one():
    # 212 is also a UK-shaped 10 digits, so +1 212 ... and bare 212 ...
    # must still be one number for routing even though _phone_key
    # countries them differently; only the routing key is asserted here.
    pages = [_page("https://example.com/", {"phones": ["(212) 555-0132"], "tel_links": ["2125550132"], "header_tel": ["12125550132"]})]
    links = [{"to_url": "https://wa.me/12125550132", "from_url": "https://example.com/", "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}]
    c = _ctx(pages, links, domain="example.com")
    contact.run(c)
    assert "multi-number-routing" not in _keys(c)


# ---------- root cause grouping ----------
def test_root_cause_groups_routing_with_contact_issues():
    issues = [{"key": "multi-number-routing", "impact": 3, "pages": ["https://bellefemmeme.com/"],
               "evidence": {"numbers": [{"Number": "056 239 4782", "Header CTA": "yes", "Pages": 1}]}}]
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[], site=SimpleNamespace(cms="WordPress"))
    e = Engine(ctx, issues)
    e.contact_integrity()
    assert [c["key"] for c in e.causes] == ["contact-integrity"]
    assert e.causes[0]["issue_keys"] == ["multi-number-routing"]
