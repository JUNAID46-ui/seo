"""Tests for round 35: list a site's crawls for the crawl-history panel.

GET /api/sites/{site_id}/crawls returns the site's crawls newest first
in the same {"rows", "total", "limit", "offset"} envelope as the spider
endpoints, each row carrying id, status, started_at, finished_at and the
health score from stats when present. A missing site is 404. The sites
list only carries each site's latest crawl, so without this endpoint
older crawls had no dashboard delete path.

Endpoint tests use TestClient + in-memory SQLite (same pattern as
test_crawl_delete.py). No live Postgres, Celery or crawl.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

# SQLite has no md5() function: drop the md5 expression indexes before
# create_all, same guard as test_crawl_delete.py.
for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


@pytest.fixture
def api_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    other = Site(domain="other.com", start_url="https://other.com/")
    s.add_all([site, other])
    s.flush()
    # Three crawls for example.com, one for other.com. Distinct
    # started_at values so "newest first" is about the endpoint's
    # ordering, not insertion order alone.
    crawls = []
    for i, (status, health) in enumerate([("done", 82), ("failed", None), ("done", 35)]):
        c = Crawl(site_id=site.id, status=status,
                  stats={"health": health} if health is not None else {},
                  progress=[],
                  started_at=datetime(2026, 12, 1 + i, 10, 0, tzinfo=timezone.utc),
                  finished_at=datetime(2026, 12, 1 + i, 10, 5, tzinfo=timezone.utc))
        s.add(c)
        crawls.append(c)
    s.add(Crawl(site_id=other.id, status="done", stats={"health": 90}, progress=[]))
    s.commit()
    app = FastAPI()
    app.add_api_route("/api/sites/{site_id}/crawls", api_main.site_crawls, methods=["GET"])
    app.dependency_overrides[api_main.db] = lambda: s
    return TestClient(app), s, {"site": site.id, "other": other.id,
                                "crawls": [c.id for c in crawls]}


def test_lists_newest_first_with_health_and_finished_at(api_client):
    client, _s, ids = api_client
    r = client.get(f"/api/sites/{ids['site']}/crawls")
    assert r.status_code == 200
    d = r.json()
    assert d["total"] == 3
    assert d["limit"] == 100
    assert d["offset"] == 0
    # Newest first: the last-seeded crawl (health 35) comes first.
    assert [row["id"] for row in d["rows"]] == list(reversed(ids["crawls"]))
    first, middle, last = d["rows"]
    assert first["status"] == "done" and first["health"] == 35
    assert first["started_at"].startswith("2026-12-03")
    assert first["finished_at"].startswith("2026-12-03")
    # A crawl with no health in stats reports null, not a made-up score.
    assert middle["status"] == "failed" and middle["health"] is None
    assert last["health"] == 82
    # Only this site's crawls: the other site's crawl is not listed.
    assert all(row["id"] in ids["crawls"] for row in d["rows"])


def test_limit_and_offset_page_through_the_list(api_client):
    client, _s, ids = api_client
    page1 = client.get(f"/api/sites/{ids['site']}/crawls", params={"limit": 2, "offset": 0}).json()
    assert [row["id"] for row in page1["rows"]] == list(reversed(ids["crawls"]))[:2]
    assert page1["total"] == 3 and page1["limit"] == 2 and page1["offset"] == 0
    page2 = client.get(f"/api/sites/{ids['site']}/crawls", params={"limit": 2, "offset": 2}).json()
    assert [row["id"] for row in page2["rows"]] == [ids["crawls"][0]]
    assert page2["total"] == 3 and page2["offset"] == 2
    assert client.get(f"/api/sites/{ids['site']}/crawls", params={"offset": 3}).json()["rows"] == []


def test_limit_above_max_is_rejected(api_client):
    client, _s, ids = api_client
    assert client.get(f"/api/sites/{ids['site']}/crawls", params={"limit": 5001}).status_code == 422


def test_missing_site_is_404(api_client):
    client, _s, _ids = api_client
    r = client.get("/api/sites/99999/crawls")
    assert r.status_code == 404
    assert r.json()["detail"] == "Site not found"


def test_site_with_no_crawls_returns_empty_list(api_client):
    client, s, ids = api_client
    empty = Site(domain="empty.com", start_url="https://empty.com/")
    s.add(empty)
    s.commit()
    r = client.get(f"/api/sites/{empty.id}/crawls")
    assert r.status_code == 200
    assert r.json() == {"rows": [], "total": 0, "limit": 100, "offset": 0}
