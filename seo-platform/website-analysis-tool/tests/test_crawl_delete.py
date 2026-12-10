"""Tests for P3-11: delete a crawl and all its rows.

DELETE /api/crawls/{id} removes the crawl plus every table keyed by
crawl_id — pages, page_html (the big disk user), issues, root causes,
links, templates, sitemap URLs, PSI/GSC results and the stored AI
review — so old crawls stop growing the disk forever. A missing crawl
is 404; a queued or running crawl is refused with 409 so its rows are
never pulled out from under the worker (cancel it first, then delete).
The site's cached Google listing (nap_listings) is keyed by site, not
crawl, and is shared across re-crawls, so deleting a crawl keeps it.

Endpoint tests use TestClient + in-memory SQLite (same pattern as
test_crawl_cancel.py). No live Postgres, Celery or crawl.
"""
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import (AiReview, Base, Crawl, GscData, Issue, Link, NapListing,  # noqa: E402
                       Page, PageHtml, ProgressLog, PsiResult, RootCause, Site, SitemapUrl, Template)

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

CHILD_MODELS = (Page, PageHtml, Issue, RootCause, Link, Template, SitemapUrl, PsiResult, GscData, AiReview, ProgressLog)


def _seed_crawl_rows(s, crawl_id, n=2):
    """One or two rows in every crawl-keyed table for the given crawl."""
    s.add_all([Page(crawl_id=crawl_id, url=f"https://example.com/p{i}/", status=200) for i in range(n)])
    s.add_all([PageHtml(crawl_id=crawl_id, url=f"https://example.com/p{i}/", html=b"<html/>") for i in range(n)])
    s.add_all([Issue(crawl_id=crawl_id, key=f"iss-{i}", module="m", title="t", detail="d", fix="f",
                     severity="high", impact=1, effort=1, confidence="high", source="s", priority=1.0,
                     category="c") for i in range(n)])
    s.add(RootCause(crawl_id=crawl_id, key="rc", title="t", summary="s", mechanism="m",
                    impact=1, effort=1, confidence="high", rank=1.0))
    s.add_all([Link(crawl_id=crawl_id, from_url="https://example.com/", to_url=f"https://example.com/p{i}/",
                    internal=True) for i in range(n)])
    s.add(Template(crawl_id=crawl_id, name="t", pattern="/p/", page_count=n,
                   sample_url="https://example.com/p0/"))
    s.add(SitemapUrl(crawl_id=crawl_id, url="https://example.com/p0/", sitemap="https://example.com/sitemap.xml"))
    s.add(PsiResult(crawl_id=crawl_id, url="https://example.com/", strategy="desktop", data={}))
    s.add(GscData(crawl_id=crawl_id, kind="summary", data={}))
    s.add(AiReview(crawl_id=crawl_id, status="ready", model="m", review={}))
    s.add_all([ProgressLog(crawl_id=crawl_id, message=f"line {i}") for i in range(n)])


@pytest.fixture
def api_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    # The shared per-site Google listing cache: must survive a crawl delete.
    s.add(NapListing(site_id=site.id, domain="example.com", data={"status": "found"}))
    done = Crawl(site_id=site.id, status="done", stats={}, progress=[])
    running = Crawl(site_id=site.id, status="running", stats={}, progress=[])
    queued = Crawl(site_id=site.id, status="queued", stats={}, progress=[])
    failed = Crawl(site_id=site.id, status="failed", stats={}, progress=[])
    s.add_all([done, running, queued, failed])
    s.commit()
    _seed_crawl_rows(s, done.id)
    _seed_crawl_rows(s, running.id)
    s.commit()
    app = FastAPI()
    app.add_api_route("/api/crawls/{crawl_id}", api_main.delete_crawl, methods=["DELETE"])
    app.dependency_overrides[api_main.db] = lambda: s
    return TestClient(app), s, {"done": done.id, "running": running.id, "queued": queued.id,
                                "failed": failed.id, "site": site.id}


def _count(s, model, crawl_id):
    return s.scalar(select(func.count()).select_from(model).where(model.crawl_id == crawl_id))


def test_delete_done_crawl_removes_crawl_and_all_dependent_rows(api_client):
    client, s, ids = api_client
    r = client.request("DELETE", f"/api/crawls/{ids['done']}")
    assert r.status_code == 200
    assert r.json() == {"id": ids["done"], "status": "deleted"}
    assert s.get(Crawl, ids["done"]) is None
    for model in CHILD_MODELS:
        assert _count(s, model, ids["done"]) == 0, model.__tablename__
    # The other crawl's rows are untouched.
    assert _count(s, Page, ids["running"]) == 2
    assert _count(s, PageHtml, ids["running"]) == 2
    assert _count(s, Issue, ids["running"]) == 2
    # The site and its shared Google listing cache survive.
    assert s.get(Site, ids["site"]) is not None
    assert s.get(NapListing, ids["site"]) is not None


def test_delete_failed_crawl_is_allowed(api_client):
    client, s, ids = api_client
    r = client.request("DELETE", f"/api/crawls/{ids['failed']}")
    assert r.status_code == 200
    assert s.get(Crawl, ids["failed"]) is None


def test_delete_missing_crawl_is_404(api_client):
    client, _s, _ids = api_client
    assert client.request("DELETE", "/api/crawls/99999").status_code == 404


def test_delete_running_crawl_is_409_and_keeps_rows(api_client):
    client, s, ids = api_client
    r = client.request("DELETE", f"/api/crawls/{ids['running']}")
    assert r.status_code == 409
    assert s.get(Crawl, ids["running"]) is not None
    assert _count(s, Page, ids["running"]) == 2
    assert _count(s, PageHtml, ids["running"]) == 2


def test_delete_queued_crawl_is_409(api_client):
    client, s, ids = api_client
    assert client.request("DELETE", f"/api/crawls/{ids['queued']}").status_code == 409
    assert s.get(Crawl, ids["queued"]) is not None


def test_delete_twice_second_is_404(api_client):
    client, _s, ids = api_client
    assert client.request("DELETE", f"/api/crawls/{ids['done']}").status_code == 200
    assert client.request("DELETE", f"/api/crawls/{ids['done']}").status_code == 404
