"""Tests for the review-badge-target check (B-N25): review badges
linking to a different business's Google Maps listing.

Johna's audit of junkreliefsquad.com (JR-02) found every 4.9 Google
reviews badge on the site links to a Google Maps listing called "Joy
of Cleaning" in Florida, and the badges disagree about the count:
30+ on the homepage, 25 on city pages, 480 on the reviews page.

The linked business name is resolved from the link itself — the Maps
URL path/query, or the badge text — and compared with the site's own
business name (og:site_name, same source B-N16 uses). A link that
names no business stays quiet: the Maps page is never fetched.

Run: SKIP_DB_TESTS=1 pytest tests/test_review_badge_target.py -q
Synthetic page dicts and link rows only, never a live crawl or a live
Google call. The Google listing is faked as skipped, so only the
no-key checks (entity confusion, badge target) can fire.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402
from checks.context import Ctx  # noqa: E402

DOMAIN = "junkreliefsquad.com"
HOME = f"https://{DOMAIN}/"
CITY = f"https://{DOMAIN}/junk-removal-oakland/"
REVIEWS = f"https://{DOMAIN}/reviews/"

JOY_URL = "https://www.google.com/maps/place/Joy+of+Cleaning/@27.9506,-82.4572,17z"
OWN_URL = "https://www.google.com/maps/place/Junk+Relief+Squad/@37.8044,-122.2711,17z"


def _page(url, name="Junk Relief Squad"):
    return {"url": url, "title": f"Page | {name}", "template_id": None,
            "og": {"og:site_name": name},
            "nap": {"phones": ["(800) 749-8706"], "tel_links": [], "phones_uk": [],
                    "addresses": [], "cities": [], "hours": [],
                    "emails": [], "emails_text": [],
                    "schema": {"names": [name]}}}


def _link(from_url, to_url, anchor):
    return {"from_url": from_url, "to_url": to_url, "anchor": anchor,
            "internal": False, "nofollow": False, "zone": "footer"}


def _ctx(pages, links, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(id=1, domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links,
               nap_listing={"status": "skipped_no_key"})


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- flagged: the JR-02 case ----------
def test_joy_of_cleaning_badge_flagged_with_both_names_and_count_disagreement():
    c = _ctx([_page(HOME), _page(CITY), _page(REVIEWS)],
             [_link(HOME, JOY_URL, "4.9 stars (30+ Google reviews)"),
              _link(CITY, JOY_URL, "4.9 stars based on 25 Google reviews"),
              _link(REVIEWS, JOY_URL, "480 Google reviews")])
    nap.run(c)
    assert _keys(c) == {"review-badge-wrong-business"}
    issue = _issue(c, "review-badge-wrong-business")
    assert issue["evidence"]["Site business"] == "Junk Relief Squad"
    assert "Joy of Cleaning" in issue["evidence"]["Linked business"]
    assert "Junk Relief Squad" in issue["detail"]
    assert "Joy of Cleaning" in issue["detail"]
    # The count disagreement is supporting evidence from the crawl data.
    assert "30+" in issue["detail"] and "25" in issue["detail"] and "480" in issue["detail"]
    assert set(issue["pages"]) == {HOME, CITY, REVIEWS}


def test_business_named_in_search_query_flagged():
    c = _ctx([_page(HOME)],
             [_link(HOME, "https://www.google.com/maps/search/?api=1&query=Joy+of+Cleaning",
                    "Read our Google reviews")])
    nap.run(c)
    assert _keys(c) == {"review-badge-wrong-business"}
    assert "Joy of Cleaning" in _issue(c, "review-badge-wrong-business")["evidence"]["Linked business"]


def test_business_named_only_in_badge_text_flagged():
    # A short link carries no name in the URL, but the badge text does.
    c = _ctx([_page(HOME)],
             [_link(HOME, "https://maps.app.goo.gl/abc123XYZ",
                    "Joy of Cleaning reviews on Google")])
    nap.run(c)
    assert _keys(c) == {"review-badge-wrong-business"}
    assert "Joy of Cleaning" in _issue(c, "review-badge-wrong-business")["evidence"]["Linked business"]


def test_single_count_is_not_called_a_disagreement():
    c = _ctx([_page(HOME), _page(CITY)],
             [_link(HOME, JOY_URL, "4.9 stars (30+ Google reviews)"),
              _link(CITY, JOY_URL, "4.9 stars (30+ Google reviews)")])
    nap.run(c)
    assert _keys(c) == {"review-badge-wrong-business"}
    assert "different review counts" not in _issue(c, "review-badge-wrong-business")["detail"]


# ---------- quiet ----------
def test_badge_to_own_business_quiet():
    c = _ctx([_page(HOME), _page(CITY)],
             [_link(HOME, OWN_URL, "4.9 stars (30+ Google reviews)"),
              _link(CITY, OWN_URL, "4.9 stars based on 25 Google reviews")])
    nap.run(c)
    assert _keys(c) == set()


def test_variant_and_short_form_of_own_business_quiet():
    # The site presents itself as "Junk Relief Squad LLC"; the badge
    # links to the short form and to the LLC spelling — same business
    # under the B-N18 variant rule (names_match: substring + 0.85).
    c = _ctx([_page(HOME, name="Junk Relief Squad LLC"), _page(CITY, name="Junk Relief Squad LLC")],
             [_link(HOME, OWN_URL, "4.9 Google reviews"),
              _link(CITY, "https://www.google.com/maps/place/Junk+Relief+Squad+LLC/@37.8,-122.2,17z",
                    "Google reviews")])
    nap.run(c)
    assert _keys(c) == set()


def test_badge_link_with_no_business_name_quiet():
    # A short link with no name in the URL and no name in the badge
    # text: stay quiet — the Maps page is never fetched to resolve it.
    c = _ctx([_page(HOME)],
             [_link(HOME, "https://maps.app.goo.gl/abc123XYZ", "4.9 Google reviews")])
    nap.run(c)
    assert _keys(c) == set()


def test_plain_maps_link_without_review_signal_quiet():
    # "Find us on Google Maps" is a directions link, not a review
    # badge — even when it points at another business's listing.
    c = _ctx([_page(HOME)],
             [_link(HOME, JOY_URL, "Find us on Google Maps")])
    nap.run(c)
    assert _keys(c) == set()


def test_non_maps_review_link_quiet():
    c = _ctx([_page(HOME)],
             [_link(HOME, "https://www.trustpilot.com/review/junkreliefsquad.com",
                    "4.9 stars (30+ reviews)")])
    nap.run(c)
    assert _keys(c) == set()


def test_sentence_badge_text_is_not_a_business_name():
    # "Check out our reviews" leaves no business name once the badge
    # words are stripped — it must not be flagged as a business
    # called "Check out".
    c = _ctx([_page(HOME)],
             [_link(HOME, "https://maps.app.goo.gl/abc123XYZ",
                    "Check out our reviews on Google")])
    nap.run(c)
    assert _keys(c) == set()


def test_check_survives_missing_data():
    c = _ctx([{"url": HOME, "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}], [])
    nap.run(c)  # must not raise
    assert _keys(c) == set()
