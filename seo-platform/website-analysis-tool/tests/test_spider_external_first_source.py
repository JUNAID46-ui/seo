"""Spider /external first_source determinism (P3-14).

first_source was next(iter(a["inlinks"])) — a["inlinks"] is a set of
source page URLs, so its iteration order varies per process (Python
string hash randomisation) and the same crawl could report a different
"first" source on each request. The fix defines first_source as the
lexicographically smallest source URL. Tests seed the same external
links in different insertion orders and call the endpoint repeatedly,
asserting first_source is identical every time and is the expected
minimum. Tests use TestClient + in-memory SQLite (same pattern as
tests/test_spider_limits.py); no live Postgres or crawl.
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
# Deliberately not in lexicographic order: insertion order must not leak
# into first_source.
SOURCES = [
    "https://example.com/zebra/",
    "https://example.com/apple/",
    "https://example.com/mango/",
    "https://example.com/banana/",
]
EXPECTED_FIRST = min(SOURCES)  # https://example.com/apple/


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


def _seed_links(s, crawl_id, sources, target=TARGET):
    s.add_all([Link(crawl_id=crawl_id, from_url=frm, to_url=target,
                    anchor="link", internal=False, nofollow=False)
               for frm in sources])
    s.commit()


def _external(c, crawl_id):
    r = c.get(f"/api/crawls/{crawl_id}/spider/external")
    assert r.status_code == 200, r.text
    body = r.json()
    # Paginated envelope (same as /pages and /images): rows/total/limit/offset.
    assert body["limit"] == 100 and body["offset"] == 0
    return body["rows"]


def _row_for(body, url):
    rows = [row for row in body if row["url"] == url]
    assert len(rows) == 1, body
    return rows[0]


def test_first_source_is_lexicographically_smallest(client):
    c, s, crawl_id = client
    _seed_links(s, crawl_id, SOURCES)
    row = _row_for(_external(c, crawl_id), TARGET)
    assert row["inlinks"] == len(SOURCES)
    assert row["first_source"] == EXPECTED_FIRST


def test_first_source_same_regardless_of_insertion_order(client):
    c, s, crawl_id = client
    # Same links, seeded in the opposite order in a second crawl.
    _seed_links(s, crawl_id, SOURCES)
    crawl2 = Crawl(site_id=1, status="done", stats={})
    s.add(crawl2)
    s.flush()
    _seed_links(s, crawl2.id, list(reversed(SOURCES)))
    first_a = _row_for(_external(c, crawl_id), TARGET)["first_source"]
    first_b = _row_for(_external(c, crawl2.id), TARGET)["first_source"]
    assert first_a == first_b == EXPECTED_FIRST


def test_first_source_stable_across_repeated_calls(client):
    c, s, crawl_id = client
    _seed_links(s, crawl_id, SOURCES)
    seen = {_row_for(_external(c, crawl_id), TARGET)["first_source"]
            for _ in range(20)}
    assert seen == {EXPECTED_FIRST}


def test_single_source_is_itself_first_source(client):
    c, s, crawl_id = client
    _seed_links(s, crawl_id, ["https://example.com/only/"])
    row = _row_for(_external(c, crawl_id), TARGET)
    assert row["inlinks"] == 1
    assert row["first_source"] == "https://example.com/only/"


def test_missing_crawl_404(client):
    c, _, _ = client
    assert c.get("/api/crawls/9999/spider/external").status_code == 404
