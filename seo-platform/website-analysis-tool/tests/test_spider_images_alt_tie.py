"""Spider /images alt determinism on ties (P3-14 follow-up, round 32).

alt was Counter.most_common(1) over the alt texts of an image's uses
across pages; on a tie (two texts with the same highest count) the
winner depends on insertion order, so the same crawl could report a
different alt on each run. The fix defines the alt as the
lexicographically smallest text among those tied at the highest count
(same rule as the /external anchor, round 31). Tests seed the same
image on several pages in opposite insertion orders and call the
endpoint repeatedly, asserting the alt is identical every time and
is the expected minimum. Tests use TestClient + in-memory SQLite (same
pattern as tests/test_spider_external_anchor_tie.py); no live
Postgres or crawl.
"""
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import spider  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

SRC = "https://example.com/img.jpg"
PAGE = "https://example.com/page/"


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.flush()
    app = FastAPI()
    app.include_router(spider.router)
    app.dependency_overrides[spider.db] = lambda: s
    return TestClient(app), s, crawl.id


def _seed_pages(s, crawl_id, alts, src=SRC):
    # One page per alt occurrence, so each occurrence is a separate
    # use of the same image src.
    s.add_all([Page(crawl_id=crawl_id, url=f"{PAGE}{i}/", status=200,
                    content_type="text/html", indexable=True,
                    images=[{"src": src, "alt": alt, "w": 100, "h": 100}])
               for i, alt in enumerate(alts)])
    s.commit()


def _images(c, crawl_id):
    r = c.get(f"/api/crawls/{crawl_id}/spider/images")
    assert r.status_code == 200, r.text
    return r.json()["rows"]


def _row_for(body, src):
    rows = [row for row in body if row["src"] == src]
    assert len(rows) == 1, body
    return rows[0]


def test_tied_alts_pick_lexicographically_smallest(client):
    c, s, crawl_id = client
    # "zebra" and "apple" tied at 2 each; "mango" trails at 1.
    _seed_pages(s, crawl_id, ["zebra", "apple", "zebra", "apple", "mango"])
    row = _row_for(_images(c, crawl_id), SRC)
    assert row["alt"] == "apple"


def test_tied_alt_same_regardless_of_insertion_order(client):
    c, s, crawl_id = client
    _seed_pages(s, crawl_id, ["zebra", "apple", "zebra", "apple"])
    crawl2 = Crawl(site_id=1, status="done", stats={})
    s.add(crawl2)
    s.flush()
    _seed_pages(s, crawl2.id, ["apple", "zebra", "apple", "zebra"])
    alt_a = _row_for(_images(c, crawl_id), SRC)["alt"]
    alt_b = _row_for(_images(c, crawl2.id), SRC)["alt"]
    assert alt_a == alt_b == "apple"


def test_tied_alt_stable_across_repeated_calls(client):
    c, s, crawl_id = client
    _seed_pages(s, crawl_id, ["zebra", "apple", "zebra", "apple"])
    seen = {_row_for(_images(c, crawl_id), SRC)["alt"]
            for _ in range(20)}
    assert seen == {"apple"}


def test_single_most_common_alt_still_wins(client):
    c, s, crawl_id = client
    # No tie: "zebra" (3) beats "apple" (1) despite sorting after it.
    _seed_pages(s, crawl_id, ["zebra", "apple", "zebra", "zebra"])
    row = _row_for(_images(c, crawl_id), SRC)
    assert row["alt"] == "zebra"


def test_missing_alts_still_report_none(client):
    c, s, crawl_id = client
    # None alts are not counted (same as before); with no counted alt
    # the field is None and every use counts as missing_alt.
    _seed_pages(s, crawl_id, [None, None])
    row = _row_for(_images(c, crawl_id), SRC)
    assert row["alt"] is None
    assert row["missing_alt"] == 2


def test_empty_string_alt_still_counts(client):
    c, s, crawl_id = client
    # An empty-string alt is a real alt value (not None), so it is
    # counted and reported as before; alt_len is 0.
    _seed_pages(s, crawl_id, ["", ""])
    row = _row_for(_images(c, crawl_id), SRC)
    assert row["alt"] == ""
    assert row["alt_len"] == 0
    assert row["missing_alt"] == 0
