"""Edge case 9: PSI quota error mid-run.

The design (pipeline.py): PageSpeed is fetched page by page for the top
``psi_pages`` pages. A success is appended to ``psi`` and stored as a
PsiResult row; a failure is recorded as ``{"url": ..., "error": ...}``
and logged. Only a quota / API-key / 429 failure stops the PSI loop
(``break``) — further calls would fail the same way — while any other
failure lets the loop continue to the next page. Either way the audit
carries on to GSC, checks and save, so earlier PSI results are kept and
the crawl still finishes ``done``.

These tests drive the real run_pipeline with crawl_site stubbed to seed
four indexable pages and pipeline.pagespeed mocked: the first pages
return PSI data, a later page hits the quota error, and the test proves
PSI stopped there (the remaining page is never attempted), the earlier
results are persisted and still feed the performance checks, and the
audit completes without crashing. No live API calls, no real key.
"""
import hashlib
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db.session as db_session  # noqa: E402
import pipeline  # noqa: E402
from db.models import Base, Crawl, Issue, Page, ProgressLog, PsiResult, Site  # noqa: E402
from integrations import pagespeed as psi_mod  # noqa: E402

for _tbl in Base.metadata.tables.values():
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

HOME = "https://example.com/"
ABOUT = "https://example.com/about"
SERVICES = "https://example.com/services"
CONTACT = "https://example.com/contact"
URLS = [HOME, ABOUT, SERVICES, CONTACT]
OPTS = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
        "respect_robots": False, "rendering": "raw",
        "render_count": 0, "mobile_count": 0,
        "psi_pages": 4, "gsc_inspect": 0}

QUOTA_ERROR = ("PageSpeed API 429: Quota exceeded for quota metric 'Queries' "
               "and limit 'Queries per day' of service 'pagespeedonline.googleapis.com'")


def _psi_result(url, field):
    return {"url": url, "strategy": "mobile", "field": field,
            "origin_field": None,
            "lab": {"score": 80, "metrics": [], "opportunities": [], "lcp_element": ""}}


POOR_FIELD = {"overall": "POOR", "origin_fallback": False, "metrics": [
    {"metric": "LCP", "p75": 5200, "unit": "ms", "category": "SLOW", "good": 2500, "poor": 4000}]}
AVG_FIELD = {"overall": "NEEDS_IMPROVEMENT", "origin_fallback": False, "metrics": [
    {"metric": "FCP", "p75": 2200, "unit": "ms", "category": "AVERAGE", "good": 1800, "poor": 3000}]}


@pytest.fixture
def sqlite_db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _md5(dbapi_conn, _rec):
        dbapi_conn.create_function("md5", 1, lambda v: hashlib.md5(str(v).encode()).hexdigest())

    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(db_session, "SessionLocal", maker)
    s = maker()
    site = Site(domain="example.com", start_url=HOME)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="queued", options=dict(OPTS), stats={}, progress=[])
    s.add(crawl)
    s.commit()
    cid = crawl.id
    s.close()
    return maker, cid


def _seed_pages(maker, crawl_id):
    """Four indexable HTML pages. Depth order is the PSI order: home,
    about, services, contact."""
    s = maker()
    for i, (url, depth, inlinks) in enumerate(
            [(HOME, 0, 10), (ABOUT, 1, 5), (SERVICES, 2, 3), (CONTACT, 3, 1)]):
        s.add(Page(crawl_id=crawl_id, url=url, source="crawl", depth=depth,
                   status=200, content_type="text/html", indexable=True,
                   index_reason="", title=f"Page {i}", h1=[f"Page {i}"],
                   word_count=500, inlinks=inlinks, outlinks=0))
    s.commit()
    s.close()


def _stub_crawl_site(monkeypatch, maker, crawl_id):
    async def _fake_crawl(cid):
        _seed_pages(maker, cid)
        return {"crawl_id": cid, "domain": "example.com", "origin": "https://example.com",
                "cancelled": False}

    monkeypatch.setattr(pipeline, "crawl_site", _fake_crawl)


def _run(maker, cid, monkeypatch, fake_pagespeed):
    _stub_crawl_site(monkeypatch, maker, cid)
    calls = []
    monkeypatch.setattr(pipeline, "pagespeed", fake_pagespeed(calls))
    return calls, pipeline.run_pipeline(cid)


def _rows(maker, cid):
    s = maker()
    psi_rows = s.scalars(select(PsiResult).where(PsiResult.crawl_id == cid)).all()
    crawl = s.get(Crawl, cid)
    issues = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == cid))}
    # P3-07: log lines live in the append-only progress_logs table now,
    # not in the stored Crawl.progress list.
    msgs = [r.message for r in s.scalars(select(ProgressLog).where(ProgressLog.crawl_id == cid).order_by(ProgressLog.id))]
    s.close()
    return psi_rows, crawl, issues, msgs


def test_psi_quota_mid_run_stops_and_keeps_earlier_results(sqlite_db, monkeypatch):
    """Quota error on the 3rd of 4 pages: PSI stops (contact is never
    attempted), the two earlier results are persisted and still drive
    the performance checks, and the audit finishes done."""
    maker, cid = sqlite_db

    def _fake(calls):
        def _pagespeed(url, strategy="mobile"):
            calls.append(url)
            if url == HOME:
                return _psi_result(url, POOR_FIELD)
            if url == ABOUT:
                return _psi_result(url, AVG_FIELD)
            raise RuntimeError(QUOTA_ERROR)
        return _pagespeed

    calls, result = _run(maker, cid, monkeypatch, _fake)
    assert result["crawl_id"] == cid
    # PSI stopped at the quota error: contact was never attempted.
    assert calls == [HOME, ABOUT, SERVICES]
    psi_rows, crawl, issues, msgs = _rows(maker, cid)
    assert crawl.status == "done"
    assert crawl.error is None
    assert crawl.finished_at is not None
    # Earlier results kept: both successes persisted as PsiResult rows.
    assert [r.url for r in psi_rows] == [HOME, ABOUT]
    assert psi_rows[0].data["field"]["metrics"][0]["category"] == "SLOW"
    # ... and they still feed the checks (the error entry is skipped by
    # the performance module, not treated as data).
    assert "cwv-poor" in issues
    assert HOME in issues["cwv-poor"].pages
    assert "cwv-avg" in issues
    assert ABOUT in issues["cwv-avg"].pages
    assert any("PageSpeed failed" in m for m in msgs)


def test_psi_non_quota_failure_does_not_stop_later_pages(sqlite_db, monkeypatch):
    """A non-quota PSI failure (500) is not a stop condition: the loop
    continues, later pages are still fetched and their results kept."""
    maker, cid = sqlite_db

    def _fake(calls):
        def _pagespeed(url, strategy="mobile"):
            calls.append(url)
            if url == ABOUT:
                raise RuntimeError("PageSpeed API 500: Internal error")
            return _psi_result(url, AVG_FIELD)
        return _pagespeed

    calls, result = _run(maker, cid, monkeypatch, _fake)
    assert result["crawl_id"] == cid
    assert calls == URLS
    psi_rows, crawl, issues, _msgs = _rows(maker, cid)
    assert crawl.status == "done"
    assert crawl.error is None
    assert [r.url for r in psi_rows] == [HOME, SERVICES, CONTACT]
    assert "cwv-avg" in issues
    assert set(issues["cwv-avg"].pages) == {HOME, SERVICES, CONTACT}


def test_pagespeed_429_raises_quota_error(monkeypatch):
    """The error string the pipeline's stop condition relies on: a 429
    from the PageSpeed API surfaces as a RuntimeError whose message
    contains 'quota', so the pipeline's ``break`` triggers on it."""

    class _Resp:
        status_code = 429

        def json(self):
            return {"error": {"message": "Quota exceeded for quota metric 'Queries'"}}

    monkeypatch.setattr(psi_mod.httpx, "get", lambda *a, **kw: _Resp())
    with pytest.raises(RuntimeError, match="Quota exceeded") as exc:
        psi_mod.pagespeed(HOME, "mobile")
    assert "quota" in str(exc.value).lower()
