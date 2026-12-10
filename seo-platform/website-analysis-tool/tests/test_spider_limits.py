"""Spider custom-search limits (P0-05): byte cap + batched scan.

The old endpoint decompressed every PageHtml row up to limit=50,000 in one
request — a 5,000-page crawl at ~100 KB/page is ~500 MB in memory. The fix
reads rows in batches of 500 and stops once 50 MB of decompressed HTML has
been searched, reporting how many pages were skipped so the caller knows the
result is partial. Tests use TestClient + in-memory SQLite (same pattern as
tests/test_ai_review_api.py); no live Postgres or crawl.
"""
import sys
import zlib
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import spider  # noqa: E402
from api.spider import CUSTOM_SEARCH_BATCH, MAX_CUSTOM_SEARCH_BYTES  # noqa: E402
from db.models import Base, Crawl, Link, Page, PageHtml, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

# One ~100 KB page: the size class the audit warned about (5,000 of these
# decompress to ~500 MB). Repeated filler compresses well, so seeding
# thousands of rows stays cheap.
BIG_HTML = ("<html><head><title>t</title></head><body>" + "x" * 99_900
            + "needle</body></html>")
assert 99_000 < len(BIG_HTML) < 101_000

SMALL_HTML = "<html><body>needle here</body></html>"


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


def _seed(s, crawl_id, n, html):
    blob = zlib.compress(html.encode())
    s.add_all([PageHtml(crawl_id=crawl_id,
                        url=f"https://example.com/p{i}/", html=blob) for i in range(n)])
    s.commit()


def _search(c, crawl_id, **over):
    body = {"kind": "search", "mode": "contains", "query": "needle", "scope": "html"}
    body.update(over)
    r = c.post(f"/api/crawls/{crawl_id}/spider/custom", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_small_set_returns_everything(client):
    c, s, crawl_id = client
    _seed(s, crawl_id, 3, SMALL_HTML)
    body = _search(c, crawl_id)
    assert body["scanned"] == 3
    assert body["total"] == 3
    assert body["skipped"] == 0
    assert body["partial"] is False
    assert body["bytes_scanned"] == 3 * len(SMALL_HTML)
    assert body["byte_cap"] == MAX_CUSTOM_SEARCH_BYTES
    assert len(body["rows"]) == 3  # every page contains "needle"


def test_large_set_stops_at_byte_cap_and_reports_skipped(client):
    c, s, crawl_id = client
    _seed(s, crawl_id, 2000, BIG_HTML)  # 2000 x ~100 KB = ~200 MB raw
    body = _search(c, crawl_id)
    # Within the cap (the scan stops before the row that would exceed it).
    assert body["bytes_scanned"] <= MAX_CUSTOM_SEARCH_BYTES
    # The cap was actually hit, not just the end of the data.
    assert body["bytes_scanned"] + len(BIG_HTML) > MAX_CUSTOM_SEARCH_BYTES
    assert body["scanned"] == body["bytes_scanned"] // len(BIG_HTML)
    assert body["scanned"] < 2000
    assert body["total"] == 2000
    assert body["skipped"] == 2000 - body["scanned"]
    assert body["partial"] is True
    # Only the scanned pages could match.
    assert len(body["rows"]) == body["scanned"]
    # Batched scan: at most one batch beyond the cap's worth of rows.
    assert body["scanned"] < MAX_CUSTOM_SEARCH_BYTES // len(BIG_HTML) + CUSTOM_SEARCH_BATCH


def test_limit_still_bounds_the_scan(client):
    c, s, crawl_id = client
    _seed(s, crawl_id, 1200, SMALL_HTML)
    body = _search(c, crawl_id, limit=100)
    assert body["scanned"] == 100
    assert body["total"] == 1200  # caller can see more pages exist
    assert body["skipped"] == 0  # nothing skipped by the byte cap
    assert body["partial"] is False
    assert len(body["rows"]) == 100


def test_extract_mode_also_respects_byte_cap(client):
    c, s, crawl_id = client
    _seed(s, crawl_id, 2000, BIG_HTML)
    r = c.post(f"/api/crawls/{crawl_id}/spider/custom",
               json={"kind": "extract", "mode": "css", "query": "title",
                     "scope": "html"})
    assert r.status_code == 200
    body = r.json()
    assert body["bytes_scanned"] <= MAX_CUSTOM_SEARCH_BYTES
    assert body["partial"] is True
    assert body["skipped"] == 2000 - body["scanned"]
    assert len(body["rows"]) == body["scanned"]


def test_missing_crawl_404(client):
    c, _, _ = client
    assert c.post("/api/crawls/9999/spider/custom",
                  json={"kind": "search", "mode": "contains", "query": "needle"}).status_code == 404
