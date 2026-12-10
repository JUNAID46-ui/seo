"""AI review endpoint tests (TestClient + in-memory SQLite).

The model is always faked: no key and no network are needed. SQLite cannot
index on md5() (non-deterministic function in an index expression), so the
md5 expression indexes — a Postgres-only detail of the pages/links tables —
are dropped from the metadata before the tables are created. Nothing else
about the schema changes.
"""
import hashlib
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

GOOD_REVIEW = {
    "summary": "The site is in decent shape, but **40 of 94 images are broken**.",
    "findings": [
        {"title": "Broken product images", "evidence_url": "https://packboxes.co.uk/",
         "evidence_fact": "40 of 94 images return 404",
         "business_impact": "Visitors see broken image icons and leave without enquiring.",
         "why_it_matters": "Product photos are how buyers judge a box supplier.",
         "fix": "Re-upload the 40 missing files to the same paths in the media library.",
         "priority": "critical"},
        {"title": "Invented problem", "evidence_url": "https://not-a-real-site.example/secret/",
         "evidence_fact": "made up", "business_impact": "x", "why_it_matters": "x", "fix": "x",
         "priority": "high"},
    ],
    "roadmap": [{"action": "Re-upload the missing images", "why_first": "Visible on every product page"}],
}


@pytest.fixture
def client(monkeypatch):
    # StaticPool + check_same_thread=False: the TestClient serves requests
    # on another thread, but the in-memory database must be the same one.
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
    crawl = Crawl(site_id=site.id, status="done", stats={"health": 72})
    s.add(crawl)
    s.flush()
    s.add_all([
        Page(crawl_id=crawl.id, url="https://packboxes.co.uk/", status=200, content_type="text/html",
             response_ms=900, inlinks=12, indexable=True, title="PackBoxes",
             images=[{"src": "https://packboxes.co.uk/a.jpg", "alt": None}],
             nap={"phones": ["01234 567890"], "emails": ["info@competitor.com"]}),
        Page(crawl_id=crawl.id, url="https://packboxes.co.uk/products/", status=200,
             content_type="text/html", response_ms=2400, inlinks=8, indexable=True, title="Products"),
        Page(crawl_id=crawl.id, url="https://packboxes.co.uk/gone/", status=404,
             content_type="text/html", response_ms=300, inlinks=5, indexable=False,
             index_reason="Not found", title="Gone"),
    ])
    s.add(Issue(crawl_id=crawl.id, key="img-broken", module="Images",
                title="40 images return an error or do not load (40 of 94 checked)",
                detail="40 of 94 unique images failed to load.", fix="Re-upload the missing files.",
                severity="high", impact=3, effort=2, confidence="Confirmed", source="check",
                pages=["https://packboxes.co.uk/"],
                evidence={"broken": 40, "checked": 94, "images": [{"Image": "https://packboxes.co.uk/a.jpg", "Problem": "HTTP 404", "Pages": 1}]},
                priority=1.0, category="Critical"))
    running = Crawl(site_id=site.id, status="running", stats={})
    s.add(running)
    s.commit()
    app = FastAPI()
    app.include_router(ai_review.router)
    app.dependency_overrides[ai_review.db] = lambda: s
    monkeypatch.setattr(ai_review.settings, "ai_api_key", "k")
    return TestClient(app), s, crawl.id, running.id


def _fake_model(calls):
    """Stands in for httpx.post (same call shape: url, json=, headers=, timeout=)."""
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(GOOD_REVIEW)}}]}

    def post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        return Resp()

    return post


def test_get_missing_crawl_404(client):
    c, _, _, _ = client
    assert c.get("/api/ai/review/9999").status_code == 404


def test_get_no_review_yet_returns_none(client):
    c, _, crawl_id, _ = client
    r = c.get(f"/api/ai/review/{crawl_id}")
    assert r.status_code == 200 and r.json()["status"] == "none"


def test_post_missing_crawl_404(client):
    c, _, _, _ = client
    assert c.post("/api/ai/review/9999", json={"refresh": False}).status_code == 404


def test_post_running_crawl_409(client):
    c, _, _, running_id = client
    assert c.post(f"/api/ai/review/{running_id}", json={"refresh": False}).status_code == 409


def test_post_generates_validates_and_caches(client, monkeypatch):
    c, s, crawl_id, _ = client
    calls = []
    monkeypatch.setattr(ai_review.httpx, "post", _fake_model(calls))
    r = c.post(f"/api/ai/review/{crawl_id}", json={"refresh": False})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == ai_review.AI_REVIEW_STATUS_READY and body["model"] == "gemini-3.6-flash"
    assert [f["title"] for f in body["findings"]] == ["Broken product images"]
    assert body["dropped_unverified"] == 1  # the invented-URL finding was dropped
    assert body["roadmap"][0]["action"] == "Re-upload the missing images"
    assert body["prompt_chars"] > 0 and body["created_at"]
    assert len(calls) == 1
    # second POST without refresh: stored review, no new model call
    r2 = c.post(f"/api/ai/review/{crawl_id}", json={"refresh": False})
    assert r2.json() == body and len(calls) == 1
    # GET returns the same stored review
    assert c.get(f"/api/ai/review/{crawl_id}").json() == body
    # refresh re-calls the model
    c.post(f"/api/ai/review/{crawl_id}", json={"refresh": True})
    assert len(calls) == 2


def test_post_model_failure_is_unavailable_and_rules_untouched(client, monkeypatch):
    c, s, crawl_id, _ = client
    issues_before = s.query(Issue).count()

    def boom(url, **kw):
        raise RuntimeError("503 overloaded")

    monkeypatch.setattr(ai_review.httpx, "post", boom)
    r = c.post(f"/api/ai/review/{crawl_id}", json={"refresh": False})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == ai_review.AI_REVIEW_STATUS_UNAVAILABLE and body["findings"] == []
    assert "unaffected" in (body["error"] or "")
    assert s.query(Issue).count() == issues_before  # the rules report was not touched


def test_post_without_key_is_unavailable(client, monkeypatch):
    c, _, crawl_id, _ = client
    monkeypatch.setattr(ai_review.settings, "ai_api_key", "")
    r = c.post(f"/api/ai/review/{crawl_id}", json={"refresh": False})
    assert r.json()["status"] == ai_review.AI_REVIEW_STATUS_UNAVAILABLE
    assert "AI key" in (r.json()["error"] or "")
