"""Edge case 8: GSC property missing / service-account file unreadable.

The audit must continue, the GSC section must be absent, and nothing may
crash. This was already the design in pipeline.py — the service-account
load is wrapped in its own try/except (``sa = None`` on failure) and the
property lookup / analytics / inspection block is wrapped in a second
one (``gsc`` stays None on failure) — so these tests are regressions
proving that design holds for every failure mode, not a fix.

Failure modes covered:
  * service-account file missing (FileNotFoundError)
  * service-account file unreadable (a directory path / IsADirectoryError)
  * service-account file malformed JSON (JSONDecodeError)
  * service account valid but no GSC property shared with it
    (match_property returns None)
  * Search Analytics call fails after the property matched (e.g. 403)
  * property lookup itself fails (e.g. auth failure)

Each pipeline test drives the real run_pipeline with a stubbed crawl
(404-only start page, the established pattern from test_empty_crawl.py)
and asserts the same baseline outcome as a crawl with no GSC configured
at all: status done, the 3 non-GSC issues, no GscData rows, no
GSC-sourced issue, and a log line saying GSC was skipped.

No live HTTP, browser or Postgres: Google calls are mocked or never
reached, the DB is in-memory SQLite, and no real credentials are used
(the inline service-account JSON below is a fake address with no key).
"""
import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db.session as db_session  # noqa: E402
from config import settings  # noqa: E402
from db.models import Base, Crawl, GscData, Issue, Link, Page, ProgressLog, Site  # noqa: E402
from integrations import gsc as gsc_api  # noqa: E402
from pipeline import run_pipeline  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

START = "https://example.com/"
OPTS = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
        "respect_robots": False, "rendering": "raw",
        "render_count": 0, "mobile_count": 0,
        "psi_pages": 0, "gsc_inspect": 0}

# Fake service-account JSON: a plausible client_email, no real key, and
# never used for a real Google call (match_property / search_analytics
# are mocked in the tests that set it).
FAKE_SA_JSON = json.dumps({"client_email": "wat-test@example.iam.gserviceaccount.com",
                           "private_key": "not-a-real-key"})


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
    """In-memory SQLite wired into db.session.SessionLocal (same pattern
    as test_empty_crawl.py). Returns (maker, crawl_id)."""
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


def _stub_crawl_site(monkeypatch, maker, crawl_id):
    """run_pipeline's crawl step, with the engine's save already done:
    seeds the one 404 start page and returns the info dict."""
    async def _fake_crawl(cid):
        s = maker()
        s.add(Page(crawl_id=cid, url=START, source="crawl", depth=0, status=404,
                   content_type="", indexable=False, index_reason="HTTP 404"))
        s.commit()
        s.close()
        return {"crawl_id": cid, "domain": "example.com", "origin": "https://example.com",
                "cancelled": False}

    monkeypatch.setattr("pipeline.crawl_site", _fake_crawl)
    # Verification re-checks the error URLs: same fake client, no network.
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeHttpClient())


def _assert_audit_continued_without_gsc(maker, cid, result, log_fragment):
    """Shared assertions for every failure mode: the audit finished as
    done with exactly the non-GSC baseline, and no GSC data survived."""
    assert result == {"crawl_id": cid, "issues": 3}
    s = maker()
    c = s.get(Crawl, cid)
    assert c.status == "done"
    assert c.error is None
    issues = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == cid))}
    assert set(issues) == {"crawl-coverage", "broken-internal", "sitemap-missing"}
    assert not any("Google Search Console" in (i.source or "") or "GSC" in (i.source or "")
                   for i in issues.values())
    assert s.scalar(select(func.count()).select_from(GscData).where(GscData.crawl_id == cid)) == 0
    # P3-07: log lines live in the append-only progress_logs table now,
    # not in the stored Crawl.progress list.
    msgs = [r.message for r in s.scalars(select(ProgressLog).where(ProgressLog.crawl_id == cid).order_by(ProgressLog.id))]
    assert any(log_fragment in m for m in msgs), msgs
    s.close()


# ---------- unit: load_service_account ----------

def test_load_service_account_none_and_empty_returns_none():
    assert gsc_api.load_service_account(None) is None
    assert gsc_api.load_service_account("") is None
    assert gsc_api.load_service_account("   ") is None


def test_load_service_account_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        gsc_api.load_service_account("/nonexistent/gsc-service-account.json")


def test_load_service_account_directory_raises(tmp_path):
    # A directory is not readable as a key file, whatever the permissions.
    with pytest.raises(IsADirectoryError):
        gsc_api.load_service_account(str(tmp_path))


def test_load_service_account_malformed_json_raises(tmp_path):
    bad = tmp_path / "gsc.json"
    bad.write_text("{not valid json")
    with pytest.raises(json.JSONDecodeError):
        gsc_api.load_service_account(str(bad))


def test_load_service_account_inline_json_and_file(tmp_path):
    assert gsc_api.load_service_account(FAKE_SA_JSON)["client_email"] == \
        "wat-test@example.iam.gserviceaccount.com"
    key_file = tmp_path / "gsc.json"
    key_file.write_text(FAKE_SA_JSON)
    assert gsc_api.load_service_account(str(key_file))["client_email"] == \
        "wat-test@example.iam.gserviceaccount.com"


# ---------- unit: match_property ----------

def test_match_property_returns_none_when_no_property_matches(monkeypatch):
    monkeypatch.setattr(gsc_api, "_call", lambda sa, url, body=None: {
        "siteEntry": [{"siteUrl": "sc-domain:other.com"},
                      {"siteUrl": "https://www.other.com/"}]})
    assert gsc_api.match_property({"client_email": "x"}, "example.com") is None


def test_match_property_prefers_sc_domain(monkeypatch):
    monkeypatch.setattr(gsc_api, "_call", lambda sa, url, body=None: {
        "siteEntry": [{"siteUrl": "https://example.com/"},
                      {"siteUrl": "sc-domain:example.com"}]})
    assert gsc_api.match_property({"client_email": "x"}, "example.com") == "sc-domain:example.com"


# ---------- pipeline: every failure mode keeps the audit going ----------

def test_pipeline_missing_service_account_file_continues(sqlite_db, monkeypatch):
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    monkeypatch.setattr(settings, "gsc_service_account", "/nonexistent/gsc-service-account.json")
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC key could not be read")


def test_pipeline_unreadable_service_account_file_continues(sqlite_db, monkeypatch, tmp_path):
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    monkeypatch.setattr(settings, "gsc_service_account", str(tmp_path))
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC key could not be read")


def test_pipeline_malformed_service_account_json_continues(sqlite_db, monkeypatch, tmp_path):
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    bad = tmp_path / "gsc.json"
    bad.write_text("{not valid json")
    monkeypatch.setattr(settings, "gsc_service_account", str(bad))
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC key could not be read")


def test_pipeline_missing_gsc_property_continues(sqlite_db, monkeypatch):
    """Valid key, but no GSC property is shared with the service account:
    match_property returns None, the pipeline logs 'GSC skipped' and the
    audit continues with no GSC section. search_analytics must never run."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    monkeypatch.setattr(settings, "gsc_service_account", FAKE_SA_JSON)
    monkeypatch.setattr(gsc_api, "match_property", lambda sa, domain: None)

    def _no_analytics(sa, prop, days=90):
        raise AssertionError("search_analytics must not run without a property")

    monkeypatch.setattr(gsc_api, "search_analytics", _no_analytics)
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC skipped: No GSC property")


def test_pipeline_search_analytics_failure_continues(sqlite_db, monkeypatch):
    """Property matched, then the analytics call fails (e.g. 403 on a
    property the account lost access to): same outcome, no crash."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    monkeypatch.setattr(settings, "gsc_service_account", FAKE_SA_JSON)
    monkeypatch.setattr(gsc_api, "match_property", lambda sa, domain: "sc-domain:example.com")
    monkeypatch.setattr(gsc_api, "search_analytics",
                        lambda sa, prop, days=90: (_ for _ in ()).throw(
                            RuntimeError("GSC 403: the caller does not have permission")))
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC skipped: GSC 403")


def test_pipeline_gsc_property_lookup_failure_continues(sqlite_db, monkeypatch):
    """The property lookup itself fails (e.g. auth/token failure talking
    to Google): the audit still continues with no GSC section."""
    maker, cid = sqlite_db
    _stub_crawl_site(monkeypatch, maker, cid)
    monkeypatch.setattr(settings, "gsc_service_account", FAKE_SA_JSON)
    monkeypatch.setattr(gsc_api, "match_property",
                        lambda sa, domain: (_ for _ in ()).throw(
                            RuntimeError("GSC auth failed: invalid_grant")))
    result = run_pipeline(cid)
    _assert_audit_continued_without_gsc(maker, cid, result, "GSC skipped: GSC auth failed")
