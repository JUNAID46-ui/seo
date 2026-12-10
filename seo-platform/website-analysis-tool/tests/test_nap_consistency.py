"""Tests for NAP consistency against Google listings. Run: pytest -q

The Google APIs are always faked: no key and no network are needed.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402
from checks.context import Ctx  # noqa: E402
from db.models import Base, NapListing, Site  # noqa: E402
from integrations import google_listings as gl  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402

DOMAIN = "packboxes.co.uk"
HOME = f"https://{DOMAIN}/"
CONTACT = f"https://{DOMAIN}/contact/"


def _page(url, name="PackBoxes", address="12 Box Lane, Manchester M1 1AA",
          phones=None, hours=None, title=None):
    return {"url": url, "title": title or f"Contact | {name}", "template_id": None,
            "og": {"og:site_name": name},
            "nap": {"phones": phones or ["020 7946 0958"], "tel_links": [], "phones_uk": [],
                    "addresses": [address] if address else [], "cities": ["Manchester, M1"],
                    "hours": hours or ["Mon-Fri 9am-5pm"], "emails": [], "emails_text": [],
                    "schema": {"names": [name]}}}


def _ctx(pages, listing, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(id=1, domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[], nap_listing=listing)


def _keys(c):
    return {i["key"] for i in c.issues}


def _listing(**over):
    base = {"status": "found", "searched": "PackBoxes Manchester",
            "sources": ["google_places"],
            "name": "PackBoxes", "address": "12 Box Lane, Manchester M1 1AA",
            "phone": "+44 20 7946 0958", "website": "https://packboxes.co.uk/",
            "hours": ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM",
                      "Wednesday: 9:00 AM – 5:00 PM", "Thursday: 9:00 AM – 5:00 PM",
                      "Friday: 9:00 AM – 5:00 PM", "Saturday: Closed", "Sunday: Closed"],
            "matched_business": {"name": "PackBoxes", "place_id": "ChIJpackboxes"},
            "alternatives": []}
    base.update(over)
    return base


# ---------- comparison helpers ----------
def test_names_match_tolerates_ltd_and_case():
    assert nap.names_match("PackBoxes Ltd", "packboxes")
    assert nap.names_match("PackBoxes", "PackBoxes UK")
    assert not nap.names_match("PackBoxes", "BoxMasters")


def test_addresses_match_on_postcode_not_street_words():
    assert nap.addresses_match("12 Box Lane, Manchester M1 1AA", "12 Box Ln, Manchester M1 1AA")
    assert not nap.addresses_match("12 Box Lane, Manchester M1 1AA", "12 Box Lane, Manchester M2 2BB")
    assert nap.addresses_match("12 Box Lane, Manchester", "12 Box Lane, Manchester") is not False


def test_phones_match_on_last_ten_digits():
    assert nap.phones_match("02079460958", "+44 20 7946 0958")
    assert not nap.phones_match("02079460958", "+44 20 7946 0959")


def test_hours_parser_spots_a_differing_day():
    diff = nap.hours_mismatch_days(["Mon-Fri 9am-5pm"],
                                   ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 6:00 PM"])
    assert diff and diff[0].startswith("Tuesday:")
    assert nap.hours_mismatch_days(["Mon-Fri 9am-5pm"],
                                   ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM"]) == []


# ---------- check: mismatches ----------
def test_name_mismatch_shows_both_values():
    c = _ctx([_page(HOME), _page(CONTACT)], _listing(name="PackBoxes Ltd UK"))
    nap.run(c)
    assert "nap-name-mismatch" not in _keys(c)  # "Ltd UK" is a suffix, not a mismatch
    c = _ctx([_page(HOME), _page(CONTACT)], _listing(name="BoxMasters"))
    nap.run(c)
    assert "nap-name-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-name-mismatch"][0]
    assert issue["evidence"]["Site"] == "PackBoxes" and issue["evidence"]["Google"] == "BoxMasters"
    assert issue["evidence"]["Source"] == "Google Places"


def test_address_mismatch_shows_both_values():
    c = _ctx([_page(HOME)], _listing(address="99 Other Road, Leeds LS1 1AA"))
    nap.run(c)
    assert "nap-address-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-address-mismatch"][0]
    assert "12 Box Lane" in issue["evidence"]["Site"] and "99 Other Road" in issue["evidence"]["Google"]


def test_phone_mismatch_flagged():
    c = _ctx([_page(HOME)], _listing(phone="+44 20 7946 0959"))
    nap.run(c)
    assert "nap-phone-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-phone-mismatch"][0]
    assert HOME in issue["pages"]  # the page the site's number appears on


def test_website_mismatch_flagged():
    c = _ctx([_page(HOME)], _listing(website="https://packboxes-old.co.uk/"))
    nap.run(c)
    assert "nap-website-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-website-mismatch"][0]
    assert issue["evidence"]["Site"] == DOMAIN


def test_hours_mismatch_flagged_with_differing_day():
    c = _ctx([_page(HOME)], _listing(hours=["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 6:00 PM",
                                            "Wednesday: 9:00 AM – 5:00 PM", "Thursday: 9:00 AM – 5:00 PM",
                                            "Friday: 9:00 AM – 5:00 PM"]))
    nap.run(c)
    assert "nap-hours-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-hours-mismatch"][0]
    assert "Tuesday" in issue["detail"]


def test_missing_site_address_flagged_as_mismatch():
    c = _ctx([_page(HOME, address="")], _listing())
    nap.run(c)
    assert "nap-address-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-address-mismatch"][0]
    assert issue["evidence"]["Site"] == "not shown on the site"


def test_full_match_is_quiet():
    c = _ctx([_page(HOME), _page(CONTACT)], _listing())
    nap.run(c)
    assert _keys(c) == set()


def test_no_key_skip_is_quiet():
    c = _ctx([_page(HOME)], {"status": "skipped_no_key"})
    nap.run(c)
    assert _keys(c) == set()
    c = _ctx([_page(HOME)], {"status": "unavailable", "error": "Places API 403"})
    nap.run(c)
    assert _keys(c) == set()


def test_not_found_is_informational_not_a_mismatch():
    c = _ctx([_page(HOME)], {"status": "not_found", "searched": "PackBoxes Manchester", "sources": []})
    nap.run(c)
    assert _keys(c) == {"nap-not-on-google"}
    issue = c.issues[0]
    assert issue["confidence"] == "Needs manual check"
    assert "Google Business Profile" in issue["fix"]


def test_ambiguous_match_shows_matched_business_and_alternatives():
    c = _ctx([_page(HOME)], _listing(status="ambiguous", name="BoxMasters",
                                     matched_business={"name": "BoxMasters", "place_id": "ChIJboxmasters"},
                                     alternatives=[{"name": "PackBoxes"}, {"name": "BoxMasters Ltd"}]))
    nap.run(c)
    assert "nap-name-mismatch" in _keys(c)
    issue = [i for i in c.issues if i["key"] == "nap-name-mismatch"][0]
    assert issue["evidence"]["Matched business"] == "BoxMasters"
    assert "PackBoxes" in issue["evidence"]["Other listings found"]


def test_root_cause_groups_mismatches():
    c = _ctx([_page(HOME)], _listing(name="BoxMasters", phone="+44 20 7946 0959"))
    nap.run(c)
    e = Engine(c, c.issues)
    e.nap_consistency()
    causes = e.causes
    assert {x["key"] for x in causes} == {"nap-inconsistent"}
    assert set(causes[0]["issue_keys"]) == {"nap-name-mismatch", "nap-phone-mismatch"}


def test_root_cause_groups_entity_confusion():
    # Two brand names on the site's own pages, no Google disagreement:
    # the site's most common name still matches the listing, so no
    # nap-*-mismatch fires — only entity-confusion, grouped under its
    # own cause, not under nap-inconsistent.
    c = _ctx([_page(HOME), _page(CONTACT, name="BoxMasters")], _listing())
    nap.run(c)
    assert "entity-confusion" in _keys(c)
    assert not _keys(c) & {"nap-name-mismatch", "nap-address-mismatch", "nap-phone-mismatch",
                           "nap-hours-mismatch", "nap-website-mismatch"}
    e = Engine(c, c.issues)
    e.nap_consistency()
    e.entity_confusion()
    causes = e.causes
    assert {x["key"] for x in causes} == {"entity-inconsistent"}
    assert set(causes[0]["issue_keys"]) == {"entity-confusion"}
    assert "BoxMasters" in causes[0]["evidence"][0]["Variants on the site"]
    assert "Google Business Profile" not in " ".join(causes[0]["fix_steps"])


def test_root_cause_entity_confusion_stays_quiet_when_consistent():
    c = _ctx([_page(HOME), _page(CONTACT)], _listing())
    nap.run(c)
    e = Engine(c, c.issues)
    e.entity_confusion()
    assert e.causes == []


# ---------- lookup: mocked Google APIs ----------
KG_OK = {"itemListElement": [{"result": {"name": "PackBoxes", "url": "https://packboxes.co.uk/",
                                        "description": "Packaging supplier"}}]}
PLACES_OK = {"places": [{"id": "ChIJpackboxes", "displayName": {"text": "PackBoxes"},
                         "formattedAddress": "12 Box Lane, Manchester M1 1AA",
                         "internationalPhoneNumber": "+44 20 7946 0958",
                         "websiteUri": "https://packboxes.co.uk/",
                         "regularOpeningHours": {"weekdayDescriptions": ["Monday: 9:00 AM – 5:00 PM"]},
                         "googleMapsUri": "https://maps.google.com/?cid=1"}]}


def _fake_fetch(kg=None, places=None, status=200):
    calls = []

    def fetch(method, url, headers=None, params=None, json_body=None, timeout=20):
        calls.append(url)
        if "kgsearch" in url:
            return status, (kg if kg is not None else KG_OK)
        return status, (places if places is not None else PLACES_OK)

    fetch.calls = calls
    return fetch


@pytest.fixture
def memdb():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[Site.__table__, NapListing.__table__])
    Session = sessionmaker(bind=engine)
    s = Session()
    s.add(Site(id=1, domain=DOMAIN, start_url=HOME))
    s.commit()
    yield s
    s.close()


def _real_ctx():
    pages = [_page(HOME), _page(CONTACT)]
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(id=1, domain=DOMAIN, start_url=HOME, cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def test_lookup_merges_kg_and_places(memdb):
    fetch = _fake_fetch()
    listing = gl.get_listing(memdb, _real_ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "found"
    assert listing["name"] == "PackBoxes"
    assert listing["address"] == "12 Box Lane, Manchester M1 1AA"
    assert listing["phone"] == "+44 20 7946 0958"
    assert listing["website"] == "https://packboxes.co.uk/"
    assert listing["sources"] == ["google_places", "knowledge_graph"]
    assert len(fetch.calls) == 2  # one KG + one Places call


def test_lookup_no_key_never_calls_google():
    fetch = _fake_fetch()
    listing = gl.get_listing(SimpleNamespace(get=lambda m, i: None), _real_ctx(),
                             key="", fetcher=fetch)
    assert listing["status"] == "skipped_no_key"
    assert fetch.calls == []


def test_lookup_not_found_when_both_apis_empty(memdb):
    fetch = _fake_fetch(kg={"itemListElement": []}, places={"places": []})
    listing = gl.get_listing(memdb, _real_ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "not_found"


def test_lookup_api_error_is_unavailable_not_cached(memdb):
    fetch = _fake_fetch(status=403)
    listing = gl.get_listing(memdb, _real_ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "unavailable"
    assert memdb.get(NapListing, 1) is None  # errors are never cached
    fetch2 = _fake_fetch()  # a second call tries Google again
    listing2 = gl.get_listing(memdb, _real_ctx(), key="test-key", fetcher=fetch2)
    assert listing2["status"] == "found"
    assert len(fetch2.calls) == 2


def test_lookup_caches_by_domain(memdb):
    fetch = _fake_fetch()
    ctx = _real_ctx()
    first = gl.get_listing(memdb, ctx, key="test-key", fetcher=fetch)
    memdb.commit()
    assert first["status"] == "found"
    assert len(fetch.calls) == 2
    fetch2 = _fake_fetch()
    second = gl.get_listing(memdb, ctx, key="test-key", fetcher=fetch2)
    assert second["status"] == "found" and second["name"] == "PackBoxes"
    assert fetch2.calls == []  # cache hit: Google not called again


def test_lookup_refetches_after_ttl(memdb):
    fetch = _fake_fetch()
    ctx = _real_ctx()
    gl.get_listing(memdb, ctx, key="test-key", fetcher=fetch)
    memdb.commit()
    row = memdb.get(NapListing, 1)
    row.fetched_at = datetime.now(timezone.utc) - timedelta(days=31)
    memdb.commit()
    fetch2 = _fake_fetch()
    gl.get_listing(memdb, ctx, key="test-key", fetcher=fetch2)
    assert len(fetch2.calls) == 2  # stale cache: Google called again


def test_lookup_ambiguous_when_other_businesses_match(memdb):
    places = {"places": [PLACES_OK["places"][0],
                         {"id": "ChIJother", "displayName": {"text": "BoxMasters"},
                          "formattedAddress": "1 Other St, Leeds LS1 1AA"}]}
    fetch = _fake_fetch(places=places)
    listing = gl.get_listing(memdb, _real_ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "ambiguous"
    assert listing["matched_business"]["name"] == "PackBoxes"
    assert listing["alternatives"][0]["name"] == "BoxMasters"


def test_identity_from_ctx_prefers_og_site_name():
    ctx = _real_ctx()
    name, city = gl.identity_from_ctx(ctx)
    assert name == "PackBoxes" and city == "Manchester"
    ctx2 = _real_ctx()
    for p in ctx2.html:
        p["og"] = {}
        p["title"] = "Boxes and packaging"
        p["nap"]["schema"] = {"names": []}
    name2, _ = gl.identity_from_ctx(ctx2)
    assert name2 == "Packboxes"  # falls back to the domain
