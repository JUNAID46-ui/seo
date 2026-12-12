"""Edge case 1: empty crawl (0 pages).

Verified 2026-12-03 by driving the real pipeline with a mocked HTTP client
where every URL 404s (start URL included): the crawl phase saves exactly
the one 404 start page and returns, and the post-crawl stages finish with
status done. The true 0-page state (no Page rows at all) is exercised the
same way, with crawl_site stubbed to save nothing — the engine itself
always records at least the start URL, so a 0-row crawl reaches the
downstream stages only through deletion or a stub, but every consumer of
that state (health, report data, PDF render, chat, summary) must still
hold.

One correction to the edge case as written: an empty crawl does NOT score
health 100 with 0 issues. The indexability check deliberately reports
crawl-coverage (critical: "Only 0 pages could be reached by following
links") plus sitemap-missing, so a true empty crawl is health 69 and a
404-only crawl is health 57. That is the correct behaviour — awarding 100
to a site that returned nothing would contradict the report's own critical
finding — so the tests assert those real numbers, not 100. The one genuine
defect found was the crawl-coverage wording: with no HTML homepage fetched
it claimed "The homepage has 0 internal links", which is fixed here to say
no page could be fetched at all.

No live HTTP, browser or Postgres: the HTTP client is faked, the DB is
in-memory SQLite, and the one real Chromium render is the local
Playwright binary. The crawl_site save uses a fake session (established
pattern in test_crawl_cancel.py) because its inlink/outlink UPDATE is
Postgres-only SQL (``UPDATE pages p SET ...``), which SQLite rejects.
"""
import hashlib
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db.session as db_session  # noqa: E402
from api import chat as api_chat  # noqa: E402
from api import main as api_main  # noqa: E402
from crawler import engine  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402
from pipeline import run_pipeline  # noqa: E402
from reports import paperform as paperform_report  # noqa: E402
from reports.pdf import render_html, render_pdf, report_data  # noqa: E402
from scoring.priority import health  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

START = "https://example.com/"
OPTS = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
        "respect_robots": False, "rendering": "raw",
        "render_count": 0, "mobile_count": 0,
        "psi_pages": 0, "gsc_inspect": 0}


class _FakeResponse:
    def __init__(self, url, status=200, text=""):
        self.url = url
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = {"content-type": "text/html"} if status == 200 else {}
        self.extensions = {}

    def __str__(self):
        return self.url


class _FakeHttpClient:
    """Every URL 404s: start URL, robots.txt, sitemaps, probes and the
    verification re-checks."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        return _FakeResponse(str(url), 404, "")

    async def head(self, url, **kw):
        return _FakeResponse(str(url), 404, "")


@pytest.fixture
def sqlite_db(monkeypatch):
    """In-memory SQLite wired into db.session.SessionLocal, so every
    module's session_scope() uses it. Returns (maker, site, crawl)."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _md5(dbapi_conn, _rec):
        dbapi_conn.create_function("md5", 1, lambda v: hashlib.md5(str(v).encode()).hexdigest())

    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(db_session, "SessionLocal", maker)
    s = maker()
    site = Site(domain="example.com", start_url=START)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="queued", options=dict(OPTS), stats={}, progress=[])
    s.add(crawl)
    s.commit()
    cid = crawl.id
    s.close()
    return maker, cid


def _seed_404_page(maker, crawl_id):
    """The Page row the engine saves for an all-404 site: only the start
    URL, status 404, nothing HTML."""
    s = maker()
    s.add(Page(crawl_id=crawl_id, url=START, source="crawl", depth=0, status=404,
               content_type="", indexable=False, index_reason="HTTP 404"))
    s.commit()
    s.close()


def _stub_crawl_site(monkeypatch, maker, crawl_id, seed):
    """run_pipeline's crawl step, with the engine's save already done:
    seeds ``seed`` Page rows (0 for the true empty crawl) and returns the
    info dict crawl_site returns."""
    async def _fake_crawl(cid):
        if seed:
            _seed_404_page(maker, cid)
        return {"crawl_id": cid, "domain": "example.com", "origin": "https://example.com",
                "cancelled": False}

    monkeypatch.setattr("pipeline.crawl_site", _fake_crawl)
    # Verification re-checks the error URLs: same fake client, no network.
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeHttpClient())


# ---------- crawl phase: real crawl_site, fake session + fake HTTP ----------

class _FakeCrawl:
    def __init__(self):
        self.id = 1
        self.site_id = 1
        self.status = "queued"
        self.options = dict(OPTS)
        self.stats = {}
        self.progress = []
        self.error = None
        self.finished_at = None


class _FakeSite:
    id = 1
    start_url = START
    domain = "example.com"


class _FakeSession:
    def __init__(self):
        self.crawl = _FakeCrawl()
        self.site = _FakeSite()
        self.executed = []

    def get(self, model, pk):
        return self.crawl if model is Crawl else self.site

    def execute(self, stmt, params=None):
        self.executed.append((stmt, params))
        return None

    def scalar(self, stmt):
        return None

    def add(self, obj):
        pass


def _fake_scope(session):
    @contextmanager
    def scope():
        yield session
    return scope


def _saved_page_rows(session):
    rows = []
    for _stmt, params in session.executed:
        if isinstance(params, list):
            rows.extend(r for r in params if isinstance(r, dict) and "status" in r and "url" in r)
    return rows


def test_crawl_site_404_start_saves_only_the_start_page(monkeypatch):
    import asyncio

    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient())
    session = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    result = asyncio.run(engine.crawl_site(1))
    assert result["cancelled"] is False
    assert result["domain"] == "example.com"
    saved = _saved_page_rows(session)
    assert [r["url"] for r in saved] == [START]
    assert saved[0]["status"] == 404
    assert session.crawl.stats["fetched"] == 1
    assert session.crawl.stats["html_pages"] == 0


# ---------- pipeline: real run_pipeline, 404-only and true-empty ----------

def test_pipeline_404_only_crawl_finishes_done_with_real_findings(sqlite_db, monkeypatch):
    """Start URL 404s: the pipeline still finishes as done, and it says so
    plainly — crawl-coverage (critical) + the 4xx start URL + no sitemap —
    instead of awarding a clean bill of health to a site that returned
    nothing. Health 57 = 100 - 25 (crawl-coverage, impact 5) - 12
    (broken-internal, impact 4) - 6 (sitemap-missing, impact 3)."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid, seed=True)
    assert run_pipeline(cid) == {"crawl_id": cid, "issues": 3}
    s = maker()
    c = s.get(Crawl, cid)
    assert c.status == "done"
    assert c.error is None
    assert c.stats["health"] == 57
    assert c.stats["counts"] == {"Critical": 1, "Quick win": 2, "Strategic": 0, "Nice to have": 0}
    assert s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == cid)) == 1
    issues = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == cid))}
    assert set(issues) == {"crawl-coverage", "broken-internal", "sitemap-missing"}
    # The 404 start page is not an HTML homepage, so the coverage finding
    # must not claim "the homepage has 0 internal links".
    assert issues["crawl-coverage"].detail.startswith("No page could be fetched at all")
    assert "start URL is correct" in issues["crawl-coverage"].fix
    s.close()


def test_pipeline_true_empty_crawl_finishes_done_with_real_findings(sqlite_db, monkeypatch):
    """True empty crawl (no Page rows at all): done, with crawl-coverage
    (critical) + sitemap-missing. Health 69 = 100 - 25 - 6. An empty crawl
    is not a healthy site — nothing could be reached — so health is not
    100, and the report says why instead of staying silent."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid, seed=False)
    assert run_pipeline(cid) == {"crawl_id": cid, "issues": 2}
    s = maker()
    c = s.get(Crawl, cid)
    assert c.status == "done"
    assert c.error is None
    assert c.stats["health"] == 69
    assert c.stats["counts"] == {"Critical": 1, "Quick win": 1, "Strategic": 0, "Nice to have": 0}
    assert s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == cid)) == 0
    issues = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == cid))}
    assert set(issues) == {"crawl-coverage", "sitemap-missing"}
    assert issues["crawl-coverage"].detail.startswith("No page could be fetched at all")
    s.close()


def test_health_is_100_with_no_issues_and_no_pages():
    assert health([], 0) == 100
    assert health([], 10) == 100


# ---------- report: data, HTML, designed sections, real PDF render ----------

@pytest.fixture
def done_empty_crawl(sqlite_db, monkeypatch):
    """A finished empty crawl produced by the real pipeline (no Page rows):
    status done, health 69, crawl-coverage + sitemap-missing."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid, seed=False)
    assert run_pipeline(cid) == {"crawl_id": cid, "issues": 2}
    return maker, cid


def test_report_data_for_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    data = report_data(s, cid)
    assert data["totals"] == {"crawled": 0, "pages": 0, "indexable": 0, "errors": 0, "redirects": 0, "sitemap": 0}
    assert data["health"] == 69
    assert [i.key for i in data["issues"]] == ["crawl-coverage", "sitemap-missing"]
    assert data["causes"] == []
    assert render_html(s, cid)
    s.close()


def test_designed_report_sections_for_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    _meta, sections = paperform_report.build_sections(s, cid)
    assert [x["heading"] for x in sections] == [
        "Summary", "Site health at a glance", "The things to fix first",
        "Action plan", "Appendix: affected URLs"]
    assert "We crawled **0 URLs**" in sections[0]["body"]
    assert "69 | Health score | out of 100" in sections[0]["body"]
    s.close()


def test_pdf_renders_for_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    pdf_bytes = render_pdf(render_html(s, cid), "example.com")
    assert pdf_bytes[:8] == b"%PDF-1.4"
    assert len(pdf_bytes) > 1000
    s.close()


# ---------- chat: answers "no pages crawled", never crashes ----------

def test_chat_answers_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    d = api_chat.CrawlData(s, cid)
    assert d.digest()["urls_crawled"] == 0
    answer, _sources = api_chat.rule_answer(d, "give me a summary")
    assert "URLs crawled: 0" in answer
    assert "Health score: 69/100" in answer
    assert "Problems: 2" in answer
    answer, _sources = api_chat.rule_answer(d, "what should I fix first?")
    assert "Only 0 pages could be reached by following links" in answer
    answer, _sources = api_chat.rule_answer(d, "which pages return 404?")
    assert answer == "No URL in this crawl returned a 4xx status."
    answer, _sources = api_chat.rule_answer(d, "what are the root causes?")
    assert answer == "No root causes were found for this crawl."
    assert api_chat.rule_one_line(d) == ("example.com has a health score of 69/100, 2 problems across 0 pages, "
                                         "and the biggest issue is Only 0 pages could be reached by following links.")
    s.close()


def test_chat_endpoint_for_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    app = FastAPI()
    app.include_router(api_chat.router)
    app.dependency_overrides[api_chat.db] = lambda: s
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post(f"/api/crawls/{cid}/chat",
                    json={"messages": [{"role": "user", "content": "give me a summary"}]})
    assert r.status_code == 200
    assert r.json()["mode"] == "rules"
    assert "URLs crawled: 0" in r.json()["answer"]
    s.close()


# ---------- crawl summary endpoint: all-zero totals, no crash ----------

def test_crawl_summary_for_empty_crawl(done_empty_crawl):
    maker, cid = done_empty_crawl
    s = maker()
    app = FastAPI()
    app.add_api_route("/api/crawls/{crawl_id}", api_main.crawl_summary, methods=["GET"])
    app.dependency_overrides[api_main.db] = lambda: s
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get(f"/api/crawls/{cid}")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "done"
    assert body["totals"] == {"crawled": 0, "pages": 0, "indexable": 0, "redirects": 0,
                              "errors": 0, "sitemap": 0, "templates": 0}
    assert body["stats"]["health"] == 69
    assert body["overview"] == {"status_classes": {"2": 0, "3": 0, "4": 0, "5": 0},
                                "max_depth": 0, "depth_hist": [0], "median_ms": None,
                                "non_indexable": []}
    s.close()
