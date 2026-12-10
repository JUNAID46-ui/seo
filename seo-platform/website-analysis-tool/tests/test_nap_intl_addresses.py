"""Tests for international (non-US/UK) address extraction (P2-32).

The NAP extractor only captured US postal addresses and UK addresses
(street + town + postcode), so a Dubai address such as "Shop 12,
Jumeirah Beach Road, Jumeirah, Dubai" left nap["addresses"] empty and
the B-N46 branch-no-location-page check stayed quiet on a real Belle
Femme crawl — even though the check itself handles Dubai areas. The
international shape is an additional pattern, not a rewrite: the US
and UK patterns are untouched, and a bare sentence with commas must
never become an address.

Synthetic data only: no live crawls, no live API calls.

Run: SKIP_DB_TESTS=1 pytest tests/test_nap_intl_addresses.py -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402
from checks.content_integrity import _city_from_address  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler import extract  # noqa: E402
from crawler.parse import parse_page  # noqa: E402
from selectolax.parser import HTMLParser  # noqa: E402

DOMAIN = "bellefemme.example"
HOME = f"https://{DOMAIN}/"
CONTACT = f"https://{DOMAIN}/contact/"
NO_KEY = {"status": "skipped_no_key"}

JUM = "Shop 12, Jumeirah Beach Road, Jumeirah, Dubai"
BAY = "Shop 5, Bay Square, Business Bay, Dubai"
RANCHES = "Shop 8, Arabian Ranches 2, Dubai"
SLS = "Shop 2, SLS Business Bay, Dubai"
MARINA = "Shop 3, Dubai Marina, Dubai"
DUBAI_ALL = [JUM, BAY, RANCHES, SLS, MARINA]


def _nap_of(html):
    tree = HTMLParser(html)
    return extract.nap(tree.body.text(separator=" "), tree)


# ---------- Dubai-style addresses are captured ----------
def test_nap_extracts_dubai_addresses_with_areas():
    html = ("<html><body><footer><p>Visit us: " + " and ".join(DUBAI_ALL)
            + ".</p></footer></body></html>")
    n = _nap_of(html)
    for addr in DUBAI_ALL:
        assert addr in n["addresses"]
    assert "Dubai" in n["cities"]


def test_nap_extracts_dubai_address_variants():
    # No numbered unit: the street word is what pins it.
    n = _nap_of("<html><body><p>Find us at Jumeirah Beach Road, Jumeirah, Dubai.</p></body></html>")
    assert "Jumeirah Beach Road, Jumeirah, Dubai" in n["addresses"]
    # No street word: the numbered unit is what pins it.
    n = _nap_of("<html><body><p>Find us at Shop 12, Jumeirah, Dubai.</p></body></html>")
    assert "Shop 12, Jumeirah, Dubai" in n["addresses"]
    # A trailing country is not part of the address.
    n = _nap_of("<html><body><p>Shop 12, Jumeirah Beach Road, Jumeirah, Dubai, United Arab Emirates</p></body></html>")
    assert JUM in n["addresses"]
    assert "United Arab Emirates" not in " ".join(n["addresses"])


# ---------- US / UK extraction is unchanged ----------
US_HTML = """<html><head><title>Contact</title></head><body>
<footer>Acme Inc, 1600 Amphitheatre Parkway, Mountain View, CA 94043. Call (415) 555-0132.</footer>
</body></html>"""

UK_HTML = """<html><head><title>Contact</title></head><body>
<footer>PackBoxes Ltd, 12 High Street, Birmingham B1 1AA. Call 0121 496 0000.</footer>
</body></html>"""


def test_nap_us_address_unchanged_no_intl_duplicate():
    n = _nap_of(US_HTML)
    norm = [" ".join(a.split()) for a in n["addresses"]]
    assert norm == ["1600 Amphitheatre Parkway Mountain View CA 94043"]
    assert "Mountain View, CA" in n["cities"]
    assert n["states"] == ["CA"]


def test_nap_uk_address_unchanged():
    n = _nap_of(UK_HTML)
    assert n["addresses"] == ["12 High Street, Birmingham B1 1AA"]
    assert "Birmingham" in n["cities"]


def test_nap_uk_unit_address_is_not_also_an_intl_address():
    # The international shape could match the front of this UK
    # address ("Unit 5, Apex Business Park, 27 Station Road,
    # Leeds"); the UK pattern already has the whole address, so the
    # prefix must not appear as a second, truncated address.
    n = _nap_of("<html><body><p>Unit 5, Apex Business Park, 27 Station Road, Leeds LS1 4DY</p></body></html>")
    assert n["addresses"] == ["27 Station Road, Leeds LS1 4DY"]


# ---------- a bare sentence with commas is not an address ----------
def test_bare_sentences_are_not_addresses():
    cases = [
        "<html><body><p>We offer facials, massages, manicures, and pedicures in Dubai every day.</p></body></html>",
        "<html><body><p>Come Visit Us, Jumeirah, Dubai</p></body></html>",
        "<html><body><p>Our Services, Facials, Massages, Dubai</p></body></html>",
        "<html><body><p>Facials, Massages, Nails, Waxing, Dubai</p></body></html>",
        "<html><body><p>We deliver across B1 1AA and B2 2BB every day.</p></body></html>",
    ]
    for html in cases:
        assert _nap_of(html)["addresses"] == [], html


# ---------- city derivation uses the new addresses ----------
def test_city_from_address_dubai():
    assert _city_from_address(JUM) == "Dubai"
    assert _city_from_address(BAY) == "Dubai"
    assert _city_from_address(RANCHES) == "Dubai"
    assert _city_from_address("Shop 12, Jumeirah Beach Road, Jumeirah, Dubai, United Arab Emirates") == "Dubai"
    # US / UK behaviour is unchanged.
    assert _city_from_address("123 Main St, Tucson, AZ 85701") == "Tucson"
    assert _city_from_address("12 High Street, Birmingham B1 1AA") == "Birmingham"
    assert _city_from_address("12 High Street") == ""


def test_branch_areas_dubai_with_city_known():
    # _city_from_address now returns "Dubai", but the shared top-level
    # city is still not a branch area: the round-19 expectations hold.
    assert nap._branch_areas(JUM) == ["Jumeirah Beach Road", "Jumeirah"]
    assert nap._branch_areas(BAY) == ["Bay Square", "Business Bay"]
    assert nap._branch_areas(RANCHES) == ["Arabian Ranches 2"]
    assert nap._branch_areas(SLS) == ["SLS Business Bay"]
    assert nap._branch_areas(MARINA) == ["Dubai Marina"]
    assert nap._branch_areas("Shop 12, Jumeirah Beach Road, Jumeirah, Dubai, United Arab Emirates") == [
        "Jumeirah Beach Road", "Jumeirah"]
    assert nap._branch_areas("12 High Street, Birmingham B1 1AA") == ["Birmingham"]
    assert nap._branch_areas("123 Main St, Tucson, AZ 85701") == ["Tucson"]


# ---------- Belle Femme 5-branch scenario, end to end ----------
def _page(url, title, h1, footer=""):
    html = (f"<html><head><title>{title}</title></head><body>"
            f"<main><h1>{h1}</h1></main>" + footer + "</body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 0 if url == HOME else 1, "status": 200,
              "content_type": "text/html", "indexable": True,
              "index_reason": "", "headers": {}, "inlinks": 2, "source": "crawl"})
    return p


def _footer(*addresses):
    return "<footer><p>Visit us: " + " and ".join(addresses) + ".</p></footer>"


def _ctx(pages, listing=None):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=DOMAIN, start_url=HOME, cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[],
               nap_listing=listing if listing is not None else NO_KEY)


def _keys(c):
    return {i["key"] for i in c.issues}


def test_belle_femme_five_branches_end_to_end():
    # The footer addresses go through the real extractor (parse_page),
    # not hand-built nap dicts: on a real crawl these are the
    # addresses the check would see.
    footer = _footer(*DUBAI_ALL)
    pages = [_page(HOME, "Belle Femme | Salons in Dubai", "Welcome to Belle Femme", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer),
             _page(f"https://{DOMAIN}/locations/", "Our Locations | Belle Femme", "Our Locations", footer=footer),
             _page(f"https://{DOMAIN}/locations/jumeirah/", "Belle Femme Jumeirah", "Jumeirah Salon", footer=footer),
             _page(f"https://{DOMAIN}/locations/bay-square/", "Bay Square Salon", "Bay Square", footer=footer)]
    # The extractor really did capture all five branches.
    assert pages[0]["nap"]["addresses"] == sorted(DUBAI_ALL)
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "branch-no-location-page"][0]
    assert issue["title"] == "3 of 5 branches have no dedicated location page"
    missing_areas = {m["area"] for m in issue["evidence"]["missing"]}
    assert missing_areas == {"Arabian Ranches 2", "SLS Business Bay", "Dubai Marina"}
    assert issue["evidence"]["branches_with_pages"] == ["Jumeirah", "Bay Square"]
    for addr in (RANCHES, SLS, MARINA):
        assert addr in issue["detail"]


def test_belle_femme_all_branches_covered_end_to_end_quiet():
    footer = _footer(*DUBAI_ALL)
    pages = [_page(HOME, "Belle Femme | Salons in Dubai", "Welcome", footer=footer),
             _page(f"https://{DOMAIN}/locations/jumeirah/", "Jumeirah", "Jumeirah", footer=footer),
             _page(f"https://{DOMAIN}/locations/bay-square/", "Bay Square", "Bay Square", footer=footer),
             _page(f"https://{DOMAIN}/locations/arabian-ranches-2/", "Arabian Ranches 2", "Arabian Ranches 2", footer=footer),
             _page(f"https://{DOMAIN}/locations/sls-business-bay/", "SLS Business Bay", "SLS Business Bay", footer=footer),
             _page(f"https://{DOMAIN}/locations/dubai-marina/", "Dubai Marina", "Dubai Marina", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)
