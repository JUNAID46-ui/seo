"""P2-22: a NAP "not_found" must not be cached for 30 days.

Decision (see integrations/google_listings.py): not_found is NEVER
cached — it holds no reusable data and costs only two Google calls to
re-check, so caching it would only risk a month of stale "not on
Google" findings for a business that creates a profile the day after
a crawl. Successful listings stay cached for 30 days, and force=True
bypasses the cache read and refreshes the stored row on success.

The Google APIs are always faked: no key and no network are needed.
Run: pytest tests/test_p2_22_nap_not_found_cache.py -q
"""
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from db.models import Base, NapListing, Site  # noqa: E402
from integrations import google_listings as gl  # noqa: E402

DOMAIN = "packboxes.co.uk"
HOME = f"https://{DOMAIN}/"

KG_OK = {"itemListElement": [{"result": {"name": "PackBoxes", "url": "https://packboxes.co.uk/",
                                        "description": "Packaging supplier"}}]}
PLACES_OK = {"places": [{"id": "ChIJpackboxes", "displayName": {"text": "PackBoxes"},
                         "formattedAddress": "12 Box Lane, Manchester M1 1AA",
                         "internationalPhoneNumber": "+44 20 7946 0958",
                         "websiteUri": "https://packboxes.co.uk/",
                         "regularOpeningHours": {"weekdayDescriptions": ["Monday: 9:00 AM – 5:00 PM"]},
                         "googleMapsUri": "https://maps.google.com/?cid=1"}]}
EMPTY = {"itemListElement": [], "places": []}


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


def _ctx():
    page = {"url": HOME, "title": "Contact | PackBoxes", "template_id": None,
            "og": {"og:site_name": "PackBoxes"},
            "nap": {"phones": ["020 7946 0958"], "tel_links": [], "phones_uk": [],
                    "addresses": ["12 Box Lane, Manchester M1 1AA"], "cities": ["Manchester, M1"],
                    "hours": ["Mon-Fri 9am-5pm"], "emails": [], "emails_text": [],
                    "schema": {"names": ["PackBoxes"]}}}
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(id=1, domain=DOMAIN, start_url=HOME, cms=None),
               pages=[page], by_url={HOME: page}, html=[page], indexable=[page],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _store_row(memdb, data):
    memdb.add(NapListing(site_id=1, domain=DOMAIN, data=data,
                         fetched_at=datetime.now(timezone.utc)))
    memdb.commit()


def test_not_found_is_not_stored(memdb):
    fetch = _fake_fetch(kg={"itemListElement": []}, places={"places": []})
    listing = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "not_found"
    assert memdb.get(NapListing, 1) is None  # no row at all, not a 30-day one


def test_second_call_rechecks_after_not_found(memdb):
    # Business creates its Google profile the day after the crawl: the
    # next crawl must find it instead of replaying the old not_found.
    empty = _fake_fetch(kg={"itemListElement": []}, places={"places": []})
    assert gl.get_listing(memdb, _ctx(), key="test-key", fetcher=empty)["status"] == "not_found"
    assert len(empty.calls) == 2
    found = _fake_fetch()
    listing = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=found)
    assert listing["status"] == "found" and listing["name"] == "PackBoxes"
    assert len(found.calls) == 2  # Google called again, not a cached miss
    assert memdb.get(NapListing, 1).data["status"] == "found"  # the hit IS stored


def test_legacy_cached_not_found_is_ignored(memdb):
    # A row stored by an older version (30-day TTL) must not be a hit.
    _store_row(memdb, {"status": "not_found", "searched": "PackBoxes Manchester", "sources": []})
    fetch = _fake_fetch()
    listing = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch)
    assert listing["status"] == "found"
    assert len(fetch.calls) == 2  # stale not_found ignored, Google re-checked


def test_force_bypasses_cached_not_found(memdb):
    _store_row(memdb, {"status": "not_found", "searched": "PackBoxes Manchester", "sources": []})
    fetch = _fake_fetch()
    listing = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch, force=True)
    assert listing["status"] == "found"
    assert len(fetch.calls) == 2
    assert memdb.get(NapListing, 1).data["status"] == "found"  # row refreshed


def test_force_bypasses_cached_success_and_refreshes_it(memdb):
    first = _fake_fetch()
    assert gl.get_listing(memdb, _ctx(), key="test-key", fetcher=first)["status"] == "found"
    memdb.commit()
    renamed = dict(PLACES_OK)
    renamed["places"] = [dict(PLACES_OK["places"][0], displayName={"text": "PackBoxes Ltd"})]
    fetch = _fake_fetch(places=renamed)
    listing = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch, force=True)
    assert listing["status"] == "found" and listing["name"] == "PackBoxes Ltd"
    assert len(fetch.calls) == 2  # cache bypassed, Google re-checked
    assert memdb.get(NapListing, 1).data["name"] == "PackBoxes Ltd"  # stored row refreshed


def test_success_still_cached_for_30_days(memdb):
    fetch = _fake_fetch()
    first = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch)
    memdb.commit()
    assert first["status"] == "found" and len(fetch.calls) == 2
    fetch2 = _fake_fetch()
    second = gl.get_listing(memdb, _ctx(), key="test-key", fetcher=fetch2)
    assert second["status"] == "found" and second["name"] == "PackBoxes"
    assert fetch2.calls == []  # cache hit: Google not called again
    assert memdb.get(NapListing, 1) is not None
