"""Tests for the off-market content check (B-N49, rule part only).

Evidence: shelbydesigngroup.com (SD-07) — a Palm Desert
interior-design business with around 20 bathroom posts targeting
Beverly Hills (plus one Menlo Park), around 19 kitchen posts
targeting Los Angeles, and several posts chasing celebrity/trivia
searches (celebrities in Quinta do Lago, Portugal). The LLM-review
half of B-N49 (trivia drift) lives in api/ai_review.py and is a
separate round-19 worker; this file covers the deterministic rule:
city/country tokens in post titles vs the service-area cities.

The service area is the union of the machinery already in the tree:
business_city(c) (home city) and the B-N27 menu/homepage area sets
from checks/navigation.py — no third area detector is built here.

Run: SKIP_DB_TESTS=1 pytest tests/test_off_market_content.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the NAP data, headings and link zones the check reads
are the ones a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import (  # noqa: E402
    _find_cities, _find_countries, _off_market_content_check, run)
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "shelbydesigngroup.com"
HOME = f"https://{DOMAIN}/"
BH_POST = f"https://{DOMAIN}/bathroom-design-in-beverly-hills/"
LA_POST = f"https://{DOMAIN}/kitchen-remodel-in-los-angeles/"
MENLO_POST = f"https://{DOMAIN}/bathroom-design-in-menlo-park/"
PORTUGAL_POST = f"https://{DOMAIN}/blog/celebrities-in-quinta-do-lago-portugal/"

# The Palm Desert NAP block, as it appears in the site footer.
FOOTER = ("<footer>Shelby Design Group, 123 El Paseo, "
          "Palm Desert, CA 92260 | (760) 555-0100</footer>")

# Second fixture: a business whose home city IS a gazetteer city, so
# the home-city exemption is proved by a city the check can actually
# see (Palm Desert is not in the gazetteer, so a Palm Desert post
# would stay quiet for the wrong reason). Menu lists San Francisco,
# homepage claims San Jose.
DOMAIN2 = "suncitydesign.com"
HOME2 = f"https://{DOMAIN2}/"
SF_POST = f"https://{DOMAIN2}/kitchen-design-in-san-francisco/"
SJ_POST = f"https://{DOMAIN2}/bathroom-design-in-san-jose/"
TUCSON_POST = f"https://{DOMAIN2}/bathroom-design-in-tucson/"
LA_POST2 = f"https://{DOMAIN2}/kitchen-remodel-in-los-angeles/"
FOOTER2 = ("<footer>Sun City Design, 123 E Speedway Blvd, "
           "Tucson, AZ 85712 | (520) 555-0100</footer>")


def _page(url, title, footer=FOOTER, h1=None):
    html = (f"<html><head><title>{title}</title></head><body>"
            f"<main><h1>{h1 or title}</h1></main>{footer}</body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 0 if url in (HOME, HOME2) else 1,
              "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _link(from_url, to_url, zone="nav", anchor="link"):
    return {"from_url": from_url, "to_url": to_url, "anchor": anchor,
            "internal": True, "nofollow": False, "zone": zone}


def _menu_links(home, entries):
    return [_link(home, home, anchor="Home")] + [
        _link(home, url, anchor=label) for url, label in entries]


def _ctx(pages, links):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=DOMAIN, start_url=HOME, cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=links)


def _check(pages, links):
    c = _ctx(pages, links)
    _off_market_content_check(c)
    return c


def _issue(c, key="off-market-content"):
    found = [i for i in c.issues if i["key"] == key]
    return found[0] if found else None


def _shelby_home():
    return _page(HOME, "Shelby Design Group | Luxury Interior Design in Palm Desert")


def _shelby_menu():
    return _menu_links(HOME, [
        (f"https://{DOMAIN}/palm-desert/", "Palm Desert"),
        (f"https://{DOMAIN}/indio/", "Indio"),
        (f"https://{DOMAIN}/services/", "Services"),
    ])


# ---------- SD-07: the evidence cases ----------
def test_sd07_beverly_hills_and_los_angeles_posts_flag():
    home = _shelby_home()
    bh = _page(BH_POST, "Bathroom Design in Beverly Hills | Shelby Design Group")
    la = _page(LA_POST, "Kitchen Remodel in Los Angeles | Shelby Design Group")
    c = _check([home, bh, la], _shelby_menu())
    issue = _issue(c)
    assert issue is not None
    assert issue["module"] == "Content"
    assert issue["impact"] == 3
    assert issue["title"] == "2 pages target cities or countries outside the service area"
    assert issue["pages"] == [BH_POST, LA_POST]
    assert issue["evidence"][BH_POST] == "title names Beverly Hills; URL also names Beverly Hills"
    assert issue["evidence"][LA_POST] == "title names Los Angeles; URL also names Los Angeles"
    assert "Beverly Hills" in issue["detail"] and "Los Angeles" in issue["detail"]
    assert "Palm Desert" in issue["detail"]


def test_sd07_menlo_park_post_flags():
    home = _shelby_home()
    post = _page(MENLO_POST, "Bathroom Design in Menlo Park | Shelby Design Group")
    c = _check([home, post], _shelby_menu())
    issue = _issue(c)
    assert issue is not None
    assert issue["title"] == "1 page targets a city or country outside the service area"
    assert issue["pages"] == [MENLO_POST]
    assert "Menlo Park" in issue["evidence"][MENLO_POST]


def test_sd07_portugal_trivia_post_flags():
    # "Quinta do Lago" itself is not in any gazetteer — the detectable
    # token is the country, Portugal.
    home = _shelby_home()
    post = _page(PORTUGAL_POST, "Celebrities in Quinta do Lago, Portugal | Shelby Design Group")
    c = _check([home, post], _shelby_menu())
    issue = _issue(c)
    assert issue is not None
    assert issue["pages"] == [PORTUGAL_POST]
    assert issue["evidence"][PORTUGAL_POST] == "title names Portugal; URL also names Portugal"


# ---------- quiet cases: the service area never flags ----------
def test_home_city_post_stays_quiet():
    # Tucson is a gazetteer city AND the home city (NAP footer), so
    # this proves the exemption — the post is quiet because Tucson is
    # home, not because the check cannot see Tucson.
    home = _page(HOME2, "Sun City Design | Interior Design in Tucson",
                 footer=FOOTER2, h1="Interior Design in San Jose and Tucson")
    post = _page(TUCSON_POST, "Bathroom Design in Tucson | Sun City Design",
                 footer=FOOTER2)
    links = _menu_links(HOME2, [(f"https://{DOMAIN2}/san-francisco/", "San Francisco")])
    assert _issue(_check([home, post], links)) is None


def test_menu_area_post_stays_quiet():
    # San Francisco is in the main menu, so it is a service area.
    home = _page(HOME2, "Sun City Design | Interior Design in Tucson",
                 footer=FOOTER2, h1="Interior Design in San Jose and Tucson")
    post = _page(SF_POST, "Kitchen Design in San Francisco | Sun City Design",
                 footer=FOOTER2)
    links = _menu_links(HOME2, [(f"https://{DOMAIN2}/san-francisco/", "San Francisco")])
    assert _issue(_check([home, post], links)) is None


def test_homepage_claimed_area_post_stays_quiet():
    # San Jose is claimed on the homepage H1, so it is a service area.
    home = _page(HOME2, "Sun City Design | Interior Design in Tucson",
                 footer=FOOTER2, h1="Interior Design in San Jose and Tucson")
    post = _page(SJ_POST, "Bathroom Design in San Jose | Sun City Design",
                 footer=FOOTER2)
    links = _menu_links(HOME2, [(f"https://{DOMAIN2}/san-francisco/", "San Francisco")])
    assert _issue(_check([home, post], links)) is None


def test_off_market_post_flags_beside_served_ones():
    # Served posts (home city, menu area, homepage claim) stay quiet
    # in the same crawl where the off-market post flags — only the
    # Los Angeles page is listed.
    home = _page(HOME2, "Sun City Design | Interior Design in Tucson",
                 footer=FOOTER2, h1="Interior Design in San Jose and Tucson")
    tucson = _page(TUCSON_POST, "Bathroom Design in Tucson | Sun City Design",
                   footer=FOOTER2)
    sf = _page(SF_POST, "Kitchen Design in San Francisco | Sun City Design",
               footer=FOOTER2)
    sj = _page(SJ_POST, "Bathroom Design in San Jose | Sun City Design",
               footer=FOOTER2)
    la = _page(LA_POST2, "Kitchen Remodel in Los Angeles | Sun City Design",
               footer=FOOTER2)
    links = _menu_links(HOME2, [(f"https://{DOMAIN2}/san-francisco/", "San Francisco")])
    c = _check([home, tucson, sf, sj, la], links)
    issue = _issue(c)
    assert issue is not None
    assert issue["pages"] == [LA_POST2]


def test_home_country_post_stays_quiet():
    # "America" is the site's own country (US, from the CA address),
    # so a post naming it is not off-market.
    home = _shelby_home()
    post = _page(f"https://{DOMAIN}/blog/best-interior-design-in-america/",
                 "Best Interior Design in America | Shelby Design Group")
    assert _issue(_check([home, post], _shelby_menu())) is None


def test_no_place_token_stays_quiet():
    home = _shelby_home()
    post = _page(f"https://{DOMAIN}/blog/small-bathroom-ideas/",
                 "Small Bathroom Ideas That Work | Shelby Design Group")
    assert _issue(_check([home, post], _shelby_menu())) is None


# ---------- guards: word boundaries and the title trigger ----------
def test_los_inside_close_stays_quiet():
    # "Los" inside "Close" is not Los Angeles: the gazetteer match is
    # on word boundaries, and "Los Angeles" needs both words.
    home = _shelby_home()
    post = _page(f"https://{DOMAIN}/blog/how-to-close-a-bathroom-deal/",
                 "How to Close a Bathroom Deal in Winter | Shelby Design Group")
    assert _issue(_check([home, post], _shelby_menu())) is None
    assert _find_cities("How to Close a Bathroom Deal in Winter") == []


def test_new_yorker_is_not_new_york():
    home = _shelby_home()
    post = _page(f"https://{DOMAIN}/blog/new-yorker-style-bathrooms/",
                 "New Yorker Style Bathrooms | Shelby Design Group")
    assert _issue(_check([home, post], _shelby_menu())) is None
    assert _find_cities("New Yorker Style Bathrooms") == []


def test_slug_alone_does_not_flag():
    # The title is the trigger and the slug only corroborates: a slug
    # naming Beverly Hills under a title with no place in it stays
    # quiet here (left to the AI review), by design.
    home = _shelby_home()
    post = _page(BH_POST, "Bathroom Ideas for Small Spaces | Shelby Design Group")
    assert _issue(_check([home, post], _shelby_menu())) is None


def test_homepage_naming_a_place_does_not_flag():
    # The homepage title is the site's identity; its area claims are
    # B-N27's job, not this check's — a homepage naming Portugal does
    # not flag as off-market content.
    home = _page(HOME, "Interior Design Trends from Portugal | Shelby Design Group")
    assert _issue(_check([home], _shelby_menu())) is None


def test_no_service_area_stays_quiet():
    # No NAP, no menu, no homepage claims: nothing says what the
    # business serves, so even a Los Angeles title is not judged —
    # every place token would be a guess.
    post = _page(LA_POST, "Kitchen Remodel in Los Angeles | Shelby Design Group",
                 footer="")
    assert _issue(_check([post], [])) is None


# ---------- gazetteer ----------
def test_gazetteer_knows_the_sd07_cities_and_portugal():
    assert _find_cities("Bathroom Design in Beverly Hills") == ["Beverly Hills"]
    assert _find_cities("Bathroom Design in Menlo Park") == ["Menlo Park"]
    assert _find_countries("Celebrities in Quinta do Lago, Portugal") == ["Portugal"]
    assert _find_countries("Best Interior Design in America") == ["America"]


# ---------- wiring ----------
def test_run_wires_off_market_content():
    home = _shelby_home()
    bh = _page(BH_POST, "Bathroom Design in Beverly Hills | Shelby Design Group")
    c = _ctx([home, bh], _shelby_menu())
    run(c)
    assert _issue(c) is not None
    assert _issue(c)["key"] == "off-market-content"
