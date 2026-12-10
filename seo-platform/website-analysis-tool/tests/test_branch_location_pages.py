"""Tests for branch location pages (B-N46, audit BF-02).

Belle Femme lists four or five branches (Jumeirah, Bay Square,
Arabian Ranches 2, SLS Business Bay, Bel Homme) but has a dedicated
page for none of them. The check takes the branch list from the
site's own NAP addresses and flags each branch with no location
page; a branch with a page, a single-branch business, and a site
with no branch list all stay quiet.

Two layers: UK branches run through the real crawler extraction
(parse_page), so the footer addresses the check reads are the ones a
real crawl would record; the Dubai areas and the Google-listing
branches use hand-built nap dicts, because at the time the extractor
only captured US/UK postal addresses and a Dubai address has neither
a US ZIP nor a UK postcode. P2-32 (round 20) taught the extractor
international addresses, so the Dubai end-to-end case now also runs
through parse_page in tests/test_nap_intl_addresses.py; the
hand-built cases here stay as regression cover for the check itself.
Never a live crawl or a live API call.

Run: SKIP_DB_TESTS=1 pytest tests/test_branch_location_pages.py -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "bellefemme.example"
HOME = f"https://{DOMAIN}/"
CONTACT = f"https://{DOMAIN}/contact/"
BIRM = "12 High Street, Birmingham B1 1AA"
LEEDS = "45 Park Lane, Leeds LS1 1AA"
NO_KEY = {"status": "skipped_no_key"}


def _page(url, title, h1, h2=None, footer=""):
    html = (f"<html><head><title>{title}</title></head><body>"
            f"<main><h1>{h1}</h1>"
            + (f"<h2>{h2}</h2>" if h2 else "")
            + "</main>" + footer + "</body></html>")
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


def _branch_issue(c):
    return [i for i in c.issues if i["key"] == "branch-no-location-page"][0]


# ---------- through the real extractor: UK branches ----------
def test_one_branch_missing_flags_naming_it():
    # No Google key: the branch check runs on the site's own NAP.
    footer = _footer(BIRM, LEEDS)
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome to Belle Femme", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer),
             _page(f"https://{DOMAIN}/locations/birmingham/", "Birmingham Salon | Belle Femme",
                   "Our Birmingham Salon", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = _branch_issue(c)
    assert issue["title"] == "1 of 2 branches has no dedicated location page"
    assert LEEDS in issue["detail"] and "Leeds" in issue["detail"]
    assert issue["evidence"]["branches_listed"] == 2
    assert issue["evidence"]["branches_with_pages"] == ["Birmingham"]
    missing = issue["evidence"]["missing"]
    assert len(missing) == 1 and missing[0]["branch"] == LEEDS and missing[0]["area"] == "Leeds"
    assert missing[0]["source"] == "site" and missing[0]["listed_on_pages"] == 3
    assert issue["module"] == "Local SEO" and issue["impact"] == 2 and issue["effort"] == 2


def test_all_branches_covered_quiet():
    footer = _footer(BIRM, LEEDS)
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome", footer=footer),
             _page(f"https://{DOMAIN}/locations/birmingham/", "Birmingham Salon", "Our Birmingham Salon", footer=footer),
             _page(f"https://{DOMAIN}/locations/leeds/", "Leeds Salon", "Our Leeds Salon", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)


def test_location_page_for_a_different_city_does_not_cover():
    footer = _footer(BIRM, LEEDS)
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer),
             _page(f"https://{DOMAIN}/locations/manchester/", "Manchester Salon", "Our Manchester Salon", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = _branch_issue(c)
    assert issue["title"] == "2 of 2 branches have no dedicated location page"
    assert BIRM in issue["detail"] and LEEDS in issue["detail"]
    assert issue["evidence"]["branches_with_pages"] == []


def test_homepage_naming_the_area_does_not_cover():
    # The homepage is the business's main page, not a branch page.
    footer = _footer(BIRM, LEEDS)
    pages = [_page(HOME, "Belle Femme Birmingham and Leeds", "Belle Femme Birmingham and Leeds", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    assert _branch_issue(c)["title"] == "2 of 2 branches have no dedicated location page"


def test_blog_page_naming_the_area_does_not_cover():
    footer = _footer(BIRM, LEEDS)
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome", footer=footer),
             _page(f"https://{DOMAIN}/locations/birmingham/", "Birmingham Salon", "Our Birmingham Salon", footer=footer),
             _page(f"https://{DOMAIN}/blog/birmingham-guide/", "Visiting Birmingham", "Visiting Birmingham", footer=footer),
             _page(f"https://{DOMAIN}/blog/leeds-guide/", "Visiting Leeds", "Visiting Leeds", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    # The Leeds blog post is not a location page for the Leeds branch.
    assert "branch-no-location-page" in _keys(c)
    assert _branch_issue(c)["evidence"]["missing"][0]["area"] == "Leeds"


def test_single_branch_quiet():
    footer = _footer(BIRM)
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)


def test_no_branch_list_quiet():
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome",
                   footer="<footer><p>Call us on 0121 496 0000.</p></footer>"),
             _page(CONTACT, "Contact | Belle Femme", "Contact us")]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)


def test_same_postcode_is_one_branch():
    # Two spellings of one address (same postcode) are one branch,
    # not two — so a single-branch business stays quiet.
    footer = _footer(BIRM, "12A High Street, Birmingham B1 1AA")
    pages = [_page(HOME, "Belle Femme | Salons", "Welcome", footer=footer),
             _page(CONTACT, "Contact | Belle Femme", "Contact us", footer=footer)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)


# ---------- area derivation ----------
def test_branch_areas():
    assert nap._branch_areas("Shop 12, Jumeirah Beach Road, Jumeirah, Dubai") == [
        "Jumeirah Beach Road", "Jumeirah"]
    assert nap._branch_areas("Shop 5, Bay Square, Business Bay, Dubai") == [
        "Bay Square", "Business Bay"]
    assert nap._branch_areas("Shop 8, Arabian Ranches 2, Dubai") == ["Arabian Ranches 2"]
    assert nap._branch_areas("Shop 2, SLS Business Bay, Dubai") == ["SLS Business Bay"]
    assert nap._branch_areas(BIRM) == ["Birmingham"]
    assert nap._branch_areas("123 Main St, Tucson, AZ 85701") == ["Tucson"]
    assert nap._branch_areas("12 High Street") == []


# ---------- Dubai branches (BF-02), hand-built nap dicts ----------
JUM = "Shop 12, Jumeirah Beach Road, Jumeirah, Dubai"
BAY = "Shop 5, Bay Square, Business Bay, Dubai"
RANCHES = "Shop 8, Arabian Ranches 2, Dubai"
SLS = "Shop 2, SLS Business Bay, Dubai"
MARINA = "Shop 3, Dubai Marina, Dubai"
DUBAI_ALL = [JUM, BAY, RANCHES, SLS, MARINA]


def _nap_page(url, title, h1, addresses, heads=None):
    return {"url": url, "title": title, "template_id": None,
            "status": 200, "content_type": "text/html", "indexable": True,
            "og": {"og:site_name": "Belle Femme"},
            "nap": {"phones": [], "tel_links": [], "phones_uk": [],
                    "addresses": addresses, "cities": [], "hours": [],
                    "emails": [], "emails_text": [], "schema": {"names": ["Belle Femme"]}},
            "h1": [h1] if h1 else [],
            "heads": heads or []}


def test_belle_femme_dubai_areas():
    pages = [_nap_page(HOME, "Belle Femme | Salons in Dubai", "Welcome to Belle Femme", DUBAI_ALL),
             _nap_page(CONTACT, "Contact | Belle Femme", "Contact us", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/", "Our Locations | Belle Femme", "Our Locations", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/jumeirah/", "Belle Femme Jumeirah", "Jumeirah Salon", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/bay-square/", "Bay Square Salon", "Bay Square", DUBAI_ALL)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = _branch_issue(c)
    assert issue["title"] == "3 of 5 branches have no dedicated location page"
    missing_areas = {m["area"] for m in issue["evidence"]["missing"]}
    assert missing_areas == {"Arabian Ranches 2", "SLS Business Bay", "Dubai Marina"}
    assert issue["evidence"]["branches_with_pages"] == ["Jumeirah", "Bay Square"]
    for addr in (RANCHES, SLS, MARINA):
        assert addr in issue["detail"]
    # The generic /locations/ index does not count as a location page.
    assert "Our Locations" not in issue["detail"]


def test_belle_femme_all_branches_covered_quiet():
    pages = [_nap_page(HOME, "Belle Femme | Salons in Dubai", "Welcome", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/jumeirah/", "Jumeirah", "Jumeirah", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/bay-square/", "Bay Square", "Bay Square", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/arabian-ranches-2/", "Arabian Ranches 2", "Arabian Ranches 2", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/sls-business-bay/", "SLS Business Bay", "SLS Business Bay", DUBAI_ALL),
             _nap_page(f"https://{DOMAIN}/locations/dubai-marina/", "Dubai Marina", "Dubai Marina", DUBAI_ALL)]
    c = _ctx(pages)
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)


# ---------- Google listing as a branch source ----------
def _listing(**over):
    base = {"status": "found", "searched": "Belle Femme Birmingham",
            "sources": ["google_places"], "name": "Belle Femme",
            "address": "12 High Street, Birmingham B1 1AA",
            "phone": "+44 121 496 0000", "website": f"https://{DOMAIN}/",
            "hours": ["Monday: 9:00 AM – 5:00 PM"], "matched_business": {"name": "Belle Femme"},
            "alternatives": []}
    base.update(over)
    return base


def test_google_listing_branch_flagged():
    pages = [_nap_page(HOME, "Belle Femme | Salons", "Welcome", [BIRM, LEEDS]),
             _nap_page(f"https://{DOMAIN}/locations/birmingham/", "Birmingham Salon", "Our Birmingham Salon", [BIRM, LEEDS])]
    c = _ctx(pages, _listing(address="8 Deansgate, Manchester M3 4AA"))
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = _branch_issue(c)
    assert issue["title"] == "2 of 3 branches have no dedicated location page"
    missing = issue["evidence"]["missing"]
    assert {m["area"] for m in missing} == {"Leeds", "Manchester"}
    google_row = [m for m in missing if m["area"] == "Manchester"][0]
    assert google_row["source"] == "Google listing" and google_row["listed_on_pages"] == 0
    assert "listed on Google" in issue["detail"]


def test_google_address_same_town_not_a_branch():
    # Google lists a different building in a town the site already
    # covers: that is a NAP mismatch, not a second branch there.
    pages = [_nap_page(HOME, "Belle Femme | Salons", "Welcome", [BIRM, LEEDS]),
             _nap_page(f"https://{DOMAIN}/locations/birmingham/", "Birmingham Salon", "Our Birmingham Salon", [BIRM, LEEDS])]
    c = _ctx(pages, _listing(address="99 Other Road, Birmingham B1 2BB"))
    nap.run(c)
    assert "branch-no-location-page" in _keys(c)
    issue = _branch_issue(c)
    assert issue["title"] == "1 of 2 branches has no dedicated location page"
    assert [m["area"] for m in issue["evidence"]["missing"]] == ["Leeds"]


def test_single_branch_with_different_google_address_quiet():
    # One branch on the site and a different address on Google is a
    # NAP mismatch (nap-address-mismatch), never a missing branch page.
    pages = [_nap_page(HOME, "Belle Femme | Salons", "Welcome", [BIRM])]
    c = _ctx(pages, _listing(address=LEEDS))
    nap.run(c)
    assert "branch-no-location-page" not in _keys(c)
    assert "nap-address-mismatch" in _keys(c)
