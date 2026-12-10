"""Spider /pages and /images pagination (P2-05).

The old endpoints returned every row in one response — a 5,000-page crawl
meant 5,000 full page rows in a single JSON payload. Both endpoints now take
limit/offset (default limit 100, max 5000, same bounds as the main
/api/crawls/{id}/pages endpoint) and return {"rows", "total", "limit",
"offset"}; the row shape itself is unchanged. Tests use TestClient +
in-memory SQLite (same pattern as tests/test_ai_review_api.py); no live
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

N = 250  # multi-hundred-row set, above the 100-row default limit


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
    # One distinct image per page, so /images also has N distinct rows.
    # Every 10th page reuses img0.jpg, so aggregation is exercised too
    # (img0.jpg appears on 25 pages: its own + 24 repeats).
    s.add_all([
        Page(crawl_id=crawl.id, url=f"https://example.com/p{i}/", status=200,
             content_type="text/html", response_ms=100 + i, inlinks=i,
             indexable=True, title=f"Page {i}",
             images=[{"src": "https://example.com/img0.jpg" if i % 10 == 0
                      else f"https://example.com/img{i}.jpg",
                      "alt": f"alt {i}", "w": 100, "h": 100}])
        for i in range(N)
    ])
    s.commit()
    app = FastAPI()
    app.include_router(spider.router)
    app.dependency_overrides[spider.db] = lambda: s
    return TestClient(app), s, crawl.id


def _get(c, crawl_id, endpoint, **params):
    r = c.get(f"/api/crawls/{crawl_id}/spider/{endpoint}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_pages_default_limit_applies(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "pages")
    assert body["limit"] == 100 and body["offset"] == 0
    assert body["total"] == N
    assert len(body["rows"]) == 100  # default limit, not all 250 rows


def test_pages_limit_offset_slice_correctly(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "pages", limit=50, offset=100)
    assert body["total"] == N and body["limit"] == 50 and body["offset"] == 100
    assert len(body["rows"]) == 50
    # Rows are ordered by Page.id, i.e. insertion order: p100..p149.
    assert [r["url"] for r in body["rows"]] == [f"https://example.com/p{i}/" for i in range(100, 150)]
    # No overlap with the first page, and the tail is reachable too.
    first = _get(c, crawl_id, "pages", limit=100, offset=0)
    last = _get(c, crawl_id, "pages", limit=100, offset=150)
    assert len(last["rows"]) == 100
    assert {r["url"] for r in first["rows"]} & {r["url"] for r in body["rows"]} == set()
    assert {r["url"] for r in first["rows"]} | {r["url"] for r in body["rows"]} | {r["url"] for r in last["rows"]} == \
        {f"https://example.com/p{i}/" for i in range(N)}


def test_pages_offset_beyond_total_returns_empty(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "pages", limit=100, offset=300)
    assert body["total"] == N and body["rows"] == []


def test_pages_row_shape_unchanged(client):
    c, _, crawl_id = client
    row = _get(c, crawl_id, "pages", limit=1)["rows"][0]
    assert row["url"] == "https://example.com/p0/"
    assert row["status"] == 200 and row["title"] == "Page 0"
    assert row["title_len"] == 6 and row["images"] == 1
    assert row["template"] is None and row["canonical"] == "none"


def test_images_default_limit_and_total(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "images")
    assert body["limit"] == 100 and body["offset"] == 0
    # 250 pages but img0.jpg repeats, so 226 distinct images.
    assert body["total"] == 226
    assert len(body["rows"]) == 100
    img0 = next(r for r in _get(c, crawl_id, "images", limit=500)["rows"] if r["src"] == "https://example.com/img0.jpg")
    assert img0["pages"] == 25 and img0["first_page"] == "https://example.com/p0/"


def test_images_limit_offset_slice_correctly(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "images", limit=50, offset=200)
    assert body["total"] == 226 and body["limit"] == 50 and body["offset"] == 200
    assert len(body["rows"]) == 26  # only 26 distinct images remain
    first = _get(c, crawl_id, "images", limit=100, offset=0)
    mid = _get(c, crawl_id, "images", limit=100, offset=100)
    assert {r["src"] for r in first["rows"]} & {r["src"] for r in mid["rows"]} == set()
    assert {r["src"] for r in first["rows"]} & {r["src"] for r in body["rows"]} == set()
    assert len({r["src"] for r in first["rows"]} | {r["src"] for r in mid["rows"]} | {r["src"] for r in body["rows"]}) == 226


def test_images_row_shape_unchanged(client):
    c, _, crawl_id = client
    row = _get(c, crawl_id, "images", limit=1)["rows"][0]
    assert row["src"] == "https://example.com/img0.jpg"
    assert row["alt"] == "alt 0" and row["file"] == "img0.jpg"
    assert row["pages"] == 25 and row["missing_alt"] == 0


def test_missing_crawl_404(client):
    c, _, _ = client
    assert c.get("/api/crawls/9999/spider/pages").status_code == 404
    assert c.get("/api/crawls/9999/spider/images").status_code == 404
