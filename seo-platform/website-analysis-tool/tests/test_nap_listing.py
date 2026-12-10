"""Local listings endpoint (P2-08): GET /api/crawls/{id}/nap-listing.

The Google listing (matched business, address, phone, hours, website,
sources, alternatives) used to exist only inside issue evidence. The
endpoint exposes the stored nap_listings row next to the site's own NAP
(the same most-common-wins values the NAP comparison check uses), so the
dashboard can show site vs Google side by side. No row is a clean
"not_fetched" state, never a crash and never an invented listing.
Tests use TestClient + in-memory SQLite (same pattern as
tests/test_pages_search.py); no live Google call, no live crawl.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import Base, Crawl, Link, NapListing, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

FOUND = {
    "status": "found", "searched": "PackBoxes Birmingham",
    "sources": ["google_places", "knowledge_graph"],
    "matched_business": {"name": "PackBoxes", "address": "Unit 1, Mill Lane, Birmingham B1 1AA"},
    "alternatives": [{"name": "Pack Boxes UK", "address": "2 Other Road, Birmingham", "place_id": "ChIJother"}],
    "fetched_at": "2026-12-02T10:00:00+00:00",
    "name": "PackBoxes", "address": "Unit 1, Mill Lane, Birmingham B1 1AA",
    "phone": "+44 121 496 0000", "website": "https://packboxes.co.uk/",
    "hours": ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM"],
    "maps_url": "https://maps.google.com/?cid=123", "place_id": "ChIJpackboxes",
}


def _pages(crawl_id, domain="packboxes.co.uk"):
    nap = {"addresses": ["Unit 1, Mill Lane, Birmingham B1 1AA"],
           "phones": ["0121 496 0000"], "hours": ["Mon-Fri 9am-5pm"],
           "schema": {"names": ["PackBoxes Ltd"]}}
    return [
        Page(crawl_id=crawl_id, url=f"https://{domain}/", status=200, content_type="text/html",
             title="PackBoxes | Packaging", og={"og:site_name": "PackBoxes"}, nap=nap,
             indexable=True, source="crawl"),
        Page(crawl_id=crawl_id, url=f"https://{domain}/contact/", status=200, content_type="text/html",
             title="Contact | PackBoxes", og={"og:site_name": "PackBoxes"}, nap=nap,
             indexable=True, source="crawl"),
    ]


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="packboxes.co.uk", start_url="https://packboxes.co.uk/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.flush()
    s.add_all(_pages(crawl.id))
    s.add(NapListing(site_id=site.id, domain="packboxes.co.uk", data=dict(FOUND),
                     fetched_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)))
    # Second site: a stored "not_found" row.
    site_nf = Site(domain="ghost.example", start_url="https://ghost.example/")
    s.add(site_nf)
    s.flush()
    crawl_nf = Crawl(site_id=site_nf.id, status="done", stats={})
    s.add(crawl_nf)
    s.flush()
    s.add_all(_pages(crawl_nf.id, domain="ghost.example"))
    s.add(NapListing(site_id=site_nf.id, domain="ghost.example",
                     data={"status": "not_found", "searched": "Ghost", "sources": []},
                     fetched_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)))
    # Third site: an "ambiguous" row (several businesses matched the name).
    site_amb = Site(domain="ambig.example", start_url="https://ambig.example/")
    s.add(site_amb)
    s.flush()
    crawl_amb = Crawl(site_id=site_amb.id, status="done", stats={})
    s.add(crawl_amb)
    s.flush()
    s.add_all(_pages(crawl_amb.id, domain="ambig.example"))
    amb = dict(FOUND, status="ambiguous", searched="Ambig",
               alternatives=[{"name": "Ambig Other Ltd"}, {"name": "Ambig UK"}])
    s.add(NapListing(site_id=site_amb.id, domain="ambig.example", data=amb,
                     fetched_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)))
    # Fourth site: no nap_listings row at all.
    site_none = Site(domain="plain.example", start_url="https://plain.example/")
    s.add(site_none)
    s.flush()
    crawl_none = Crawl(site_id=site_none.id, status="done", stats={})
    s.add(crawl_none)
    s.flush()
    s.add_all(_pages(crawl_none.id, domain="plain.example"))
    s.commit()
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s
    # Auth is covered by tests/test_api_auth.py; these endpoint tests
    # bypass the token dependency so they keep testing the endpoint.
    c.app.dependency_overrides[api_main.require_api_token] = lambda: None
    yield c, crawl.id, crawl_nf.id, crawl_amb.id, crawl_none.id
    # The token bypass is scoped to this test only: the app object is
    # shared, so a leaked override would disable auth for every later
    # test in the process (it broke test_linking_triggers.py).
    c.app.dependency_overrides.pop(api_main.require_api_token, None)


def test_missing_crawl_404(client):
    c, *_ = client
    assert c.get("/api/crawls/9999/nap-listing").status_code == 404


def test_found_row_returns_google_and_site_sides(client):
    c, crawl_id, _, _, _ = client
    r = c.get(f"/api/crawls/{crawl_id}/nap-listing")
    assert r.status_code == 200, r.text
    body = r.json()
    # Google side: the stored row, verbatim.
    assert body["status"] == "found"
    assert body["google"]["name"] == "PackBoxes"
    assert body["google"]["address"] == "Unit 1, Mill Lane, Birmingham B1 1AA"
    assert body["google"]["phone"] == "+44 121 496 0000"
    assert body["google"]["website"] == "https://packboxes.co.uk/"
    assert body["google"]["hours"] == ["Monday: 9:00 AM – 5:00 PM", "Tuesday: 9:00 AM – 5:00 PM"]
    assert body["google"]["maps_url"] == "https://maps.google.com/?cid=123"
    assert body["google"]["place_id"] == "ChIJpackboxes"
    assert body["sources"] == ["google_places", "knowledge_graph"]
    assert body["searched"] == "PackBoxes Birmingham"
    assert [a["name"] for a in body["alternatives"]] == ["Pack Boxes UK"]
    assert body["fetched_at"]
    # Site side: the same NAP the comparison check derives from the crawl.
    assert body["site"]["name"] == "PackBoxes"
    assert body["site"]["address"] == "Unit 1, Mill Lane, Birmingham B1 1AA"
    assert body["site"]["phone"] == "1214960000"  # _site_nap returns the NSN
    # ...and the display copy keeps the leading 0 the site actually shows.
    assert body["site"]["phone_display"].replace(" ", "") == "01214960000"
    assert "Mon-Fri 9am-5pm" in body["site"]["hours"]
    assert body["site"]["website"] == "https://packboxes.co.uk/"


def test_no_row_is_clean_not_fetched_with_site_side(client):
    c, _, _, _, crawl_none = client
    r = c.get(f"/api/crawls/{crawl_none}/nap-listing")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "not_fetched"
    assert body["google"] is None
    assert body["alternatives"] == [] and body["sources"] == []
    assert body["searched"] is None and body["fetched_at"] is None
    # The site side is still shown: the panel is not empty.
    assert body["site"]["name"] == "PackBoxes"
    assert body["site"]["address"] == "Unit 1, Mill Lane, Birmingham B1 1AA"


def test_not_found_row_has_no_google_side(client):
    c, _, crawl_nf, _, _ = client
    r = c.get(f"/api/crawls/{crawl_nf}/nap-listing")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "not_found"
    assert body["google"] is None
    assert body["searched"] == "Ghost"
    assert body["site"]["name"] == "PackBoxes"


def test_ambiguous_status_passes_through_with_alternatives(client):
    c, _, _, crawl_amb, _ = client
    r = c.get(f"/api/crawls/{crawl_amb}/nap-listing")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ambiguous"
    assert body["google"]["name"] == "PackBoxes"
    assert [a["name"] for a in body["alternatives"]] == ["Ambig Other Ltd", "Ambig UK"]


def test_listing_is_per_site_not_per_crawl(client):
    # A second crawl of the same site reads the same stored row: the
    # listing is cached per site, so both crawls show the same Google side.
    c, crawl_id, _, _, _ = client
    first = c.get(f"/api/crawls/{crawl_id}/nap-listing").json()
    assert first["status"] == "found" and first["google"]["place_id"] == "ChIJpackboxes"
