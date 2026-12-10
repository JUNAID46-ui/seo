"""Tests for the Areas Served mismatch check (B-N27).

Johna's audit of junkreliefsquad.com (JR-10) found the menu listing
Berkeley, Oakland, Walnut Creek, Alameda, San Francisco while the
homepage claimed San Jose, Concord, Hayward, Palo Alto — and those
city pages were not in the menu.

Run: SKIP_DB_TESTS=1 pytest tests/test_areas_served_mismatch.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the headings, NAP data and link zones the check reads
are the ones a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import navigation  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "junkreliefsquad.com"
HOME = f"https://{DOMAIN}/"
BERKELEY = f"https://{DOMAIN}/berkeley/"
OAKLAND = f"https://{DOMAIN}/oakland/"
WALNUT_CREEK = f"https://{DOMAIN}/walnut-creek/"
ALAMEDA = f"https://{DOMAIN}/alameda/"
SAN_FRANCISCO = f"https://{DOMAIN}/san-francisco/"
SAN_JOSE = f"https://{DOMAIN}/san-jose/"
CONCORD = f"https://{DOMAIN}/concord/"
HAYWARD = f"https://{DOMAIN}/hayward/"
PALO_ALTO = f"https://{DOMAIN}/palo-alto/"
ABOUT = f"https://{DOMAIN}/about/"

MENU_JR10 = [
    (BERKELEY, "Berkeley"), (OAKLAND, "Oakland"),
    (WALNUT_CREEK, "Walnut Creek"), (ALAMEDA, "Alameda"),
    (SAN_FRANCISCO, "San Francisco"),
]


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


def _home(h1, h2=None, title="Junk Relief Squad | Junk Removal in the Bay Area",
          footer=""):
    return _page(HOME, title, h1, h2, footer)


def _link(from_url, to_url, zone="nav", anchor="link"):
    return {"from_url": from_url, "to_url": to_url, "anchor": anchor,
            "internal": True, "nofollow": False, "zone": zone}


def _menu_links(entries):
    return [_link(HOME, HOME, anchor="Home")] + [
        _link(HOME, url, anchor=label) for url, label in entries]


def _ctx(pages, links):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=DOMAIN, start_url=HOME, cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=links)


def _run(pages, links):
    c = _ctx(pages, links)
    navigation.run(c)
    return c


def _issue(c, key="areas-served-mismatch"):
    found = [i for i in c.issues if i["key"] == key]
    return found[0] if found else None


# ---------- JR-10: the evidence case ----------
def test_jr10_homepage_claims_four_areas_missing_from_menu():
    # Menu lists Berkeley, Oakland, Walnut Creek, Alameda, San
    # Francisco; the homepage claims San Jose, Concord, Hayward,
    # Palo Alto; no service pages exist for the claimed cities.
    home = _home("Junk Removal in San Jose, Concord, Hayward and Palo Alto")
    c = _run([home], _menu_links(MENU_JR10))
    issue = _issue(c)
    assert issue is not None
    assert issue["module"] == "Navigation"
    assert issue["confidence"] == "Confirmed"
    assert issue["title"] == "Homepage claims 4 service areas that are not in the main menu"
    assert issue["pages"] == [HOME]
    assert set(issue["evidence"]) == {"menu_areas", "homepage_claims", "missing"}
    assert issue["evidence"]["menu_areas"] == [
        "Berkeley", "Oakland", "Walnut Creek", "Alameda", "San Francisco"]
    assert issue["evidence"]["homepage_claims"] == [
        "San Jose", "Concord", "Hayward", "Palo Alto"]
    missing = issue["evidence"]["missing"]
    assert [r["city"] for r in missing] == ["San Jose", "Concord", "Hayward", "Palo Alto"]
    assert all(r["service_page"] is None for r in missing)
    assert all(r["status"] == "no service page found" for r in missing)
    assert "San Jose" in issue["detail"] and "Palo Alto" in issue["detail"]
    assert "no service page was found at all" in issue["detail"]


def test_claimed_areas_in_a_main_zone_h2_flag_too():
    # The claim does not have to be the H1: a main-zone "Areas We
    # Serve" H2 naming cities is a homepage claim as well.
    home = _home("Junk Removal Done Right",
                 h2="Proudly Serving San Jose and Concord")
    c = _run([home], _menu_links(MENU_JR10))
    issue = _issue(c)
    assert issue is not None
    assert [r["city"] for r in issue["evidence"]["missing"]] == ["San Jose", "Concord"]


# ---------- the flagged case, with a page ----------
def test_claimed_area_with_service_page_but_no_menu_entry_still_flags():
    # Decided explicitly (see navigation.py): a city page that exists
    # but is not in the menu is still the JR-10 finding — the fix is
    # "give those pages internal links". The evidence says the page
    # exists instead of claiming it is missing. This also covers the
    # home-city guard's scope: San Jose is the most-mentioned city in
    # slugs + headings here, so the frequency fallback would call it
    # home — but with no NAP address or listing, the check must still
    # flag it, because the fallback is a guess.
    home = _home("Junk Removal in San Jose")
    san_jose = _page(SAN_JOSE, "San Jose Junk Removal | Junk Relief Squad",
                     "Junk Removal in San Jose")
    menu = [(BERKELEY, "Berkeley"), (OAKLAND, "Oakland")]
    c = _run([home, san_jose], _menu_links(menu))
    issue = _issue(c)
    assert issue is not None
    assert issue["title"] == "Homepage claims 1 service area that is not in the main menu"
    missing = issue["evidence"]["missing"]
    assert missing == [{"city": "San Jose", "service_page": SAN_JOSE,
                        "status": "page exists but is not in the menu"}]
    assert issue["pages"] == [HOME, SAN_JOSE]
    assert "a page already exists" in issue["detail"]


def test_claimed_area_with_service_page_and_menu_entry_stays_quiet():
    home = _home("Junk Removal in San Jose")
    san_jose = _page(SAN_JOSE, "San Jose Junk Removal | Junk Relief Squad",
                     "Junk Removal in San Jose")
    menu = [(BERKELEY, "Berkeley"), (SAN_JOSE, "San Jose")]
    c = _run([home, san_jose], _menu_links(menu))
    assert _issue(c) is None


# ---------- quiet cases ----------
def test_matching_sets_stay_quiet():
    # Homepage claims only areas already in the menu; the menu may
    # list extra areas the homepage does not repeat.
    home = _home("Junk Removal in San Jose and Concord")
    menu = [(SAN_JOSE, "San Jose"), (CONCORD, "Concord"),
            (BERKELEY, "Berkeley")]
    c = _run([home], _menu_links(menu))
    assert _issue(c) is None


def test_no_area_claims_anywhere_stays_quiet():
    home = _home("Junk Removal Done Right")
    c = _run([home], _menu_links(MENU_JR10))
    assert _issue(c) is None


def test_menu_area_from_url_slug_counts():
    # A menu item labelled "Service Areas" that points at /san-jose/
    # still names San Jose — the area comes from the slug, not the label.
    home = _home("Junk Removal in San Jose")
    menu = [(SAN_JOSE, "Service Areas"), (BERKELEY, "Berkeley")]
    c = _run([home], _menu_links(menu))
    assert _issue(c) is None


def test_home_city_claim_stays_quiet():
    # The homepage itself is the home city's landing page, so claiming
    # it needs no menu entry and no city page. The home city comes
    # from the NAP address in the footer — a strong source.
    footer = "<footer>123 Main St, Tucson, AZ 85701 | (800) 749-8706</footer>"
    home = _home("Junk Removal in Tucson",
                 title="Junk Removal in Tucson | Junk Relief Squad",
                 footer=footer)
    menu = [(BERKELEY, "Berkeley")]
    c = _run([home], _menu_links(menu))
    assert _issue(c) is None


def test_blog_post_about_a_claimed_city_is_not_a_service_page():
    # A blog post about San Jose is not a service page for it, so the
    # evidence must still say no service page was found.
    home = _home("Junk Removal in San Jose")
    blog = _page(f"https://{DOMAIN}/blog/san-jose-moving-tips/",
                 "San Jose Moving Tips | Junk Relief Squad",
                 "What San Jose homeowners should know")
    c = _run([home, blog], _menu_links([(BERKELEY, "Berkeley")]))
    issue = _issue(c)
    assert issue is not None
    assert issue["evidence"]["missing"] == [
        {"city": "San Jose", "service_page": None,
         "status": "no service page found"}]


def test_no_homepage_in_crawl_stays_quiet():
    # The homepage was not crawled, so there is no claim to judge.
    about = _page(ABOUT, "About | Junk Relief Squad", "About Us")
    links = [_link(ABOUT, ABOUT, anchor="About"),
             _link(ABOUT, BERKELEY, anchor="Berkeley")]
    c = _run([about], links)
    assert _issue(c) is None
