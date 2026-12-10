"""Spider /external and /sitemaps pagination (P2-05 follow-up, round 28).

Round 5 paginated /pages and /images; round 23 wired the dashboard to
them. /external returned a bare list and /sitemaps returned every URL
under "urls", so a crawl with a huge external-link or sitemap set still
fetched it all in one response. Both now take limit/offset (default
limit 100, max 5000, same bounds as /pages) and return the same
{"rows", "total", "limit", "offset"} envelope; /sitemaps keeps its
small "files" list whole. The row shapes are unchanged; /external rows
are sorted by URL and /sitemaps rows by SitemapUrl.id so pages are
stable. Tests use TestClient + in-memory SQLite (same pattern as
tests/test_spider_pagination.py); no live Postgres or crawl.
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
from db.models import Base, Crawl, Link, Page, Site, SitemapUrl  # noqa: E402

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
    crawl = Crawl(site_id=site.id, status="done",
                  stats={"probes": {"sitemap_files": ["https://example.com/sitemap.xml"]}})
    s.add(crawl)
    s.flush()
    # Internal pages p0..p249, each linking out to one distinct external
    # URL; every 5th link is nofollow. Even external URLs were checked
    # during the crawl (Page source "external", status 200), odd ones were
    # not, so "checked" is exercised both ways.
    s.add_all([
        Page(crawl_id=crawl.id, url=f"https://example.com/p{i}/", status=200,
             content_type="text/html", indexable=True, title=f"Page {i}")
        for i in range(N)
    ])
    s.add_all([
        Link(crawl_id=crawl.id, from_url=f"https://example.com/p{i}/",
             to_url=f"https://external.example/x{i}/", anchor=f"link {i}",
             internal=False, nofollow=(i % 5 == 0))
        for i in range(N)
    ])
    s.add_all([
        Page(crawl_id=crawl.id, url=f"https://external.example/x{i}/", status=200,
             source="external", indexable=False)
        for i in range(0, N, 2)
    ])
    # Sitemap URLs s0..s249 in one sitemap file; even ones were crawled
    # (source "crawl", indexable), odd ones were never fetched.
    s.add_all([
        SitemapUrl(crawl_id=crawl.id, url=f"https://example.com/s{i}/",
                   sitemap="https://example.com/sitemap.xml")
        for i in range(N)
    ])
    s.add_all([
        Page(crawl_id=crawl.id, url=f"https://example.com/s{i}/", status=200,
             content_type="text/html", source="crawl", indexable=True, inlinks=i)
        for i in range(0, N, 2)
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


def test_external_default_limit_applies(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "external")
    assert body["limit"] == 100 and body["offset"] == 0
    assert body["total"] == N
    assert len(body["rows"]) == 100  # default limit, not all 250 rows


def test_external_limit_offset_slice_correctly(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "external", limit=50, offset=100)
    assert body["total"] == N and body["limit"] == 50 and body["offset"] == 100
    assert len(body["rows"]) == 50
    # Rows are sorted by URL (lexicographic): x100..x144 sit at 100..149.
    expected = sorted(f"https://external.example/x{i}/" for i in range(N))[100:150]
    assert [r["url"] for r in body["rows"]] == expected
    # No overlap with the first page, and the tail is reachable too.
    first = _get(c, crawl_id, "external", limit=100, offset=0)
    last = _get(c, crawl_id, "external", limit=100, offset=150)
    assert len(last["rows"]) == 100
    assert {r["url"] for r in first["rows"]} & {r["url"] for r in body["rows"]} == set()
    assert {r["url"] for r in first["rows"]} | {r["url"] for r in body["rows"]} | {r["url"] for r in last["rows"]} == \
        {f"https://external.example/x{i}/" for i in range(N)}


def test_external_offset_beyond_total_returns_empty(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "external", limit=100, offset=300)
    assert body["total"] == N and body["rows"] == []


def test_external_row_shape_unchanged(client):
    c, _, crawl_id = client
    rows = _get(c, crawl_id, "external", limit=500)["rows"]
    checked = next(r for r in rows if r["url"] == "https://external.example/x0/")
    assert checked["status"] == 200 and checked["checked"] is True
    assert checked["redirect"] is None and checked["inlinks"] == 1
    assert checked["first_source"] == "https://example.com/p0/"
    assert checked["anchor"] == "link 0" and checked["nofollow"] == 1
    unchecked = next(r for r in rows if r["url"] == "https://external.example/x1/")
    assert unchecked["status"] is None and unchecked["checked"] is False
    assert unchecked["anchor"] == "link 1" and unchecked["nofollow"] == 0


def test_sitemaps_default_limit_applies(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "sitemaps")
    assert body["limit"] == 100 and body["offset"] == 0
    assert body["total"] == N
    assert len(body["rows"]) == 100  # default limit, not all 250 rows
    # The sitemap file list is small and stays whole, not paginated.
    assert body["files"] == ["https://example.com/sitemap.xml"]


def test_sitemaps_limit_offset_slice_correctly(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "sitemaps", limit=50, offset=200)
    assert body["total"] == N and body["limit"] == 50 and body["offset"] == 200
    assert len(body["rows"]) == 50
    # Rows are ordered by SitemapUrl.id, i.e. insertion order: s200..s249.
    assert [r["url"] for r in body["rows"]] == [f"https://example.com/s{i}/" for i in range(200, N)]
    first = _get(c, crawl_id, "sitemaps", limit=100, offset=0)
    mid = _get(c, crawl_id, "sitemaps", limit=100, offset=100)
    assert {r["url"] for r in first["rows"]} & {r["url"] for r in mid["rows"]} == set()
    assert {r["url"] for r in first["rows"]} & {r["url"] for r in body["rows"]} == set()
    assert len({r["url"] for r in first["rows"]} | {r["url"] for r in mid["rows"]} | {r["url"] for r in body["rows"]}) == N


def test_sitemaps_offset_beyond_total_returns_empty(client):
    c, _, crawl_id = client
    body = _get(c, crawl_id, "sitemaps", limit=100, offset=300)
    assert body["total"] == N and body["rows"] == [] and body["files"] == ["https://example.com/sitemap.xml"]


def test_sitemaps_row_shape_unchanged(client):
    c, _, crawl_id = client
    rows = _get(c, crawl_id, "sitemaps", limit=500)["rows"]
    fetched = next(r for r in rows if r["url"] == "https://example.com/s10/")
    assert fetched["sitemap"] == "https://example.com/sitemap.xml"
    assert fetched["status"] == 200 and fetched["indexable"] is True
    assert fetched["linked"] is True and fetched["inlinks"] == 10
    unfetched = next(r for r in rows if r["url"] == "https://example.com/s11/")
    assert unfetched["status"] is None and unfetched["indexable"] is False
    assert unfetched["index_reason"] == "Not fetched"
    assert unfetched["linked"] is False and unfetched["inlinks"] == 0


def test_missing_crawl_404(client):
    c, _, _ = client
    assert c.get("/api/crawls/9999/spider/external").status_code == 404
    assert c.get("/api/crawls/9999/spider/sitemaps").status_code == 404
