"""Spider /external anchor determinism on ties (P3-14 follow-up, round 31).

anchor was Counter.most_common(1) over the anchor texts of an external
URL's inlinks; on a tie (two texts with the same highest count) the
winner depends on insertion order, so the same crawl could report a
different anchor on each run. The fix defines the anchor as the
lexicographically smallest text among those tied at the highest count.
Tests seed the same links in opposite insertion orders and call the
endpoint repeatedly, asserting the anchor is identical every time and
is the expected minimum. Tests use TestClient + in-memory SQLite (same
pattern as tests/test_spider_external_first_source.py); no live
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

TARGET = "https://external.example/page"
SOURCE = "https://example.com/page/"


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


def _seed_links(s, crawl_id, anchors, target=TARGET):
    # One inlink per anchor occurrence, from distinct source pages so
    # each occurrence is a separate Link row.
    s.add_all([Link(crawl_id=crawl_id, from_url=f"{SOURCE}{i}/", to_url=target,
                    anchor=anchor, internal=False, nofollow=False)
               for i, anchor in enumerate(anchors)])
    s.commit()


def _external(c, crawl_id):
    r = c.get(f"/api/crawls/{crawl_id}/spider/external")
    assert r.status_code == 200, r.text
    return r.json()["rows"]


def _row_for(body, url):
    rows = [row for row in body if row["url"] == url]
    assert len(rows) == 1, body
    return rows[0]


def test_tied_anchors_pick_lexicographically_smallest(client):
    c, s, crawl_id = client
    # "zebra" and "apple" tied at 2 each; "mango" trails at 1.
    _seed_links(s, crawl_id, ["zebra", "apple", "zebra", "apple", "mango"])
    row = _row_for(_external(c, crawl_id), TARGET)
    assert row["anchor"] == "apple"


def test_tied_anchor_same_regardless_of_insertion_order(client):
    c, s, crawl_id = client
    _seed_links(s, crawl_id, ["zebra", "apple", "zebra", "apple"])
    crawl2 = Crawl(site_id=1, status="done", stats={})
    s.add(crawl2)
    s.flush()
    _seed_links(s, crawl2.id, ["apple", "zebra", "apple", "zebra"])
    anchor_a = _row_for(_external(c, crawl_id), TARGET)["anchor"]
    anchor_b = _row_for(_external(c, crawl2.id), TARGET)["anchor"]
    assert anchor_a == anchor_b == "apple"


def test_tied_anchor_stable_across_repeated_calls(client):
    c, s, crawl_id = client
    _seed_links(s, crawl_id, ["zebra", "apple", "zebra", "apple"])
    seen = {_row_for(_external(c, crawl_id), TARGET)["anchor"]
            for _ in range(20)}
    assert seen == {"apple"}


def test_single_most_common_anchor_still_wins(client):
    c, s, crawl_id = client
    # No tie: "zebra" (3) beats "apple" (1) despite sorting after it.
    _seed_links(s, crawl_id, ["zebra", "apple", "zebra", "zebra"])
    row = _row_for(_external(c, crawl_id), TARGET)
    assert row["anchor"] == "zebra"


def test_empty_anchors_still_report_empty_string(client):
    c, s, crawl_id = client
    # Empty/None anchors are not counted (same as before); with no
    # counted anchor the field is "".
    _seed_links(s, crawl_id, ["", "", None])
    row = _row_for(_external(c, crawl_id), TARGET)
    assert row["anchor"] == ""
