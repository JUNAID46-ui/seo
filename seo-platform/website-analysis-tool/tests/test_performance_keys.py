"""Tests for stable performance issue keys (P2-03).

CWV / lab issue keys used to embed the full page URL (cwv-poor-{url}),
so the crawl diff reported the same problem as "fixed" + "new" whenever
the URL changed, and root-cause grouping by key could not group CWV
issues. Keys are now stable (cwv-poor / cwv-avg / lab-slow) with the URL
kept in pages / detail / evidence, as every other check does.

Run: SKIP_DB_TESTS=1 pytest tests/test_performance_keys.py -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.main import _diff  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.performance import run as performance_run  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402

# SQLite cannot index on md5() (non-deterministic function in an index
# expression), so the md5 expression indexes — a Postgres-only detail of
# the pages/links tables — are dropped before the tables are created.
# Same pattern as tests/test_ai_review_api.py.
for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


def _metric(name, category, p75=5200, unit="ms", good=2500):
    return {"metric": name, "category": category, "p75": p75, "unit": unit, "good": good}


def _psi_row(url, metrics, lab=None, strategy="mobile"):
    return {"url": url, "strategy": strategy,
            "field": {"metrics": metrics} if metrics is not None else None,
            "lab": lab or {}}


def _ctx(psi):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="example.co.uk", start_url="https://example.co.uk/", cms=None),
               pages=[], by_url={}, html=[], indexable=[],
               sitemap=set(), sitemap_files={}, templates=[], links=[], psi=psi)


def _keys(c):
    return [i["key"] for i in c.issues]


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- stable keys ----------
def test_same_cwv_problem_two_urls_one_merged_row():
    # P2-03 follow-up: several poor pages in one crawl used to emit one
    # same-key row each; now they merge into a single cwv-poor row.
    psi = [_psi_row("https://example.co.uk/a/", [_metric("LCP", "SLOW")]),
           _psi_row("https://example.co.uk/b/", [_metric("LCP", "SLOW")])]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-poor"]
    issue = _issue(c, "cwv-poor")
    assert issue["pages"] == ["https://example.co.uk/a/", "https://example.co.uk/b/"]


def test_three_poor_pages_one_row_keeps_per_page_detail():
    psi = [_psi_row("https://example.co.uk/a/", [_metric("LCP", "SLOW")]),
           _psi_row("https://example.co.uk/b/", [_metric("CLS", "SLOW", p75=0.35, unit="", good=0.1)]),
           _psi_row("https://example.co.uk/c/", [_metric("LCP", "SLOW"), _metric("INP", "SLOW", p75=600, unit="ms", good=200)])]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-poor"]
    issue = _issue(c, "cwv-poor")
    assert issue["pages"] == ["https://example.co.uk/a/", "https://example.co.uk/b/", "https://example.co.uk/c/"]
    for url in issue["pages"]:
        assert url in issue["detail"]
        assert url in issue["evidence"]
    assert "LCP p75 5200ms" in issue["evidence"]["https://example.co.uk/a/"]
    assert "CLS p75 0.35" in issue["evidence"]["https://example.co.uk/b/"]
    assert "INP p75 600ms" in issue["evidence"]["https://example.co.uk/c/"]
    assert "LCP" in issue["title"] and "CLS" in issue["title"] and "INP" in issue["title"]


def test_same_url_two_strategies_keeps_both_readings():
    psi = [_psi_row("https://example.co.uk/a/", [_metric("LCP", "SLOW")], strategy="mobile"),
           _psi_row("https://example.co.uk/a/", [_metric("LCP", "SLOW", p75=3100)], strategy="desktop")]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-poor"]
    issue = _issue(c, "cwv-poor")
    assert issue["pages"] == ["https://example.co.uk/a/"]
    assert "(mobile)" in issue["evidence"]["https://example.co.uk/a/"]
    assert "(desktop)" in issue["evidence"]["https://example.co.uk/a/"]
    assert "5200ms" in issue["evidence"]["https://example.co.uk/a/"]
    assert "3100ms" in issue["evidence"]["https://example.co.uk/a/"]


def test_mixed_poor_and_average_one_row_per_key():
    psi = [_psi_row("https://example.co.uk/a/", [_metric("LCP", "SLOW")]),
           _psi_row("https://example.co.uk/b/", [_metric("LCP", "SLOW")]),
           _psi_row("https://example.co.uk/c/", [_metric("CLS", "AVERAGE", p75=0.2, unit="", good=0.1)]),
           _psi_row("https://example.co.uk/d/", [_metric("INP", "AVERAGE", p75=300, unit="ms", good=200)])]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-poor", "cwv-avg"]
    assert _issue(c, "cwv-poor")["pages"] == ["https://example.co.uk/a/", "https://example.co.uk/b/"]
    assert _issue(c, "cwv-avg")["pages"] == ["https://example.co.uk/c/", "https://example.co.uk/d/"]


def test_lab_slow_pages_merged():
    psi = [_psi_row("https://example.co.uk/a/", None, lab={"score": 30, "metrics": [{"title": "LCP", "value": "4.1 s"}], "opportunities": []}),
           _psi_row("https://example.co.uk/b/", None, lab={"score": 20, "metrics": [{"title": "LCP", "value": "6.2 s"}], "opportunities": []})]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["lab-slow"]
    issue = _issue(c, "lab-slow")
    assert issue["pages"] == ["https://example.co.uk/a/", "https://example.co.uk/b/"]
    assert "https://example.co.uk/a/" in issue["detail"] and "https://example.co.uk/b/" in issue["detail"]
    assert "Lab score 30" in issue["evidence"]["https://example.co.uk/a/"]
    assert "Lab score 20" in issue["evidence"]["https://example.co.uk/b/"]
    assert issue["title"].startswith("Lab performance score 20")


def test_cwv_avg_and_lab_slow_keys_are_stable():
    psi = [_psi_row("https://example.co.uk/a/", [_metric("LCP", "AVERAGE")]),
           _psi_row("https://example.co.uk/b/", None, lab={"score": 30, "metrics": [], "opportunities": []})]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-avg", "lab-slow"]


def test_keys_contain_no_url():
    psi = [_psi_row("https://example.co.uk/some/page/", [_metric("LCP", "SLOW")]),
           _psi_row("https://example.co.uk/other/", [_metric("CLS", "AVERAGE")]),
           _psi_row("https://example.co.uk/third/", None, lab={"score": 20, "metrics": [], "opportunities": []})]
    c = _ctx(psi)
    performance_run(c)
    assert _keys(c) == ["cwv-poor", "cwv-avg", "lab-slow"]
    for k in _keys(c):
        assert "http" not in k and "example.co.uk" not in k


def test_url_still_in_pages_detail_and_evidence():
    url = "https://example.co.uk/a/"
    c = _ctx([_psi_row(url, [_metric("LCP", "SLOW")])])
    performance_run(c)
    assert _keys(c) == ["cwv-poor"]
    issue = _issue(c, "cwv-poor")
    assert issue["pages"] == [url]
    assert url in issue["detail"]
    # Evidence is URL-keyed (the shape the dashboard's per-URL Evidence
    # column reads): the page's CWV values, not the raw field dict.
    assert "LCP p75 5200ms" in issue["evidence"][url]
    assert "good is under 2500ms" in issue["evidence"][url]


# ---------- crawl diff ----------
@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="example.co.uk", start_url="https://example.co.uk/")
    s.add(site)
    s.flush()
    yield s, site.id
    s.close()


def _add_issue(s, crawl_id, key, title, pages):
    s.add(Issue(crawl_id=crawl_id, key=key, module="Performance", title=title,
                detail="d", fix="f", severity="high", impact=4, effort=4,
                confidence="Confirmed", source="CrUX field data (page)",
                pages=pages, priority=1.0, category="Strategic"))
    s.flush()


def test_diff_no_fixed_or_new_when_only_url_changes(session):
    s, site_id = session
    old = Crawl(site_id=site_id, status="done", stats={})
    s.add(old)
    s.flush()
    _add_issue(s, old.id, "cwv-poor", "Core Web Vitals poor for real users: LCP (mobile)",
               ["https://example.co.uk/old-page/"])
    new = Crawl(site_id=site_id, status="done", stats={})
    s.add(new)
    s.flush()
    _add_issue(s, new.id, "cwv-poor", "Core Web Vitals poor for real users: LCP (mobile)",
               ["https://example.co.uk/new-page/"])
    diff = _diff(s, new)
    assert diff["previous_crawl"] == old.id
    assert diff["fixed"] == []
    assert diff["new"] == []


def test_diff_merged_row_is_one_entry_with_page_counts(session):
    # Same key, merged row = one diff entry, not N: growing from 1 poor
    # page to 3 is a "changed" page count, not fixed + new.
    s, site_id = session
    old = Crawl(site_id=site_id, status="done", stats={})
    s.add(old)
    s.flush()
    _add_issue(s, old.id, "cwv-poor", "Core Web Vitals poor for real users on 1 page: LCP (mobile)",
               ["https://example.co.uk/a/"])
    new = Crawl(site_id=site_id, status="done", stats={})
    s.add(new)
    s.flush()
    _add_issue(s, new.id, "cwv-poor", "Core Web Vitals poor for real users on 3 pages: LCP (mobile)",
               ["https://example.co.uk/a/", "https://example.co.uk/b/", "https://example.co.uk/c/"])
    diff = _diff(s, new)
    assert diff["previous_crawl"] == old.id
    assert diff["fixed"] == []
    assert diff["new"] == []
    assert diff["changed"] == [{"title": "Core Web Vitals poor for real users on 3 pages: LCP (mobile)",
                                "before": 1, "after": 3}]


def test_diff_still_reports_a_genuinely_new_issue(session):
    s, site_id = session
    old = Crawl(site_id=site_id, status="done", stats={})
    s.add(old)
    s.flush()
    _add_issue(s, old.id, "cwv-poor", "Core Web Vitals poor for real users: LCP (mobile)",
               ["https://example.co.uk/a/"])
    new = Crawl(site_id=site_id, status="done", stats={})
    s.add(new)
    s.flush()
    _add_issue(s, new.id, "cwv-poor", "Core Web Vitals poor for real users: LCP (mobile)",
               ["https://example.co.uk/a/"])
    _add_issue(s, new.id, "slow-ttfb", "Slow server response (median 1200 ms across 10 pages)",
               ["https://example.co.uk/a/"])
    diff = _diff(s, new)
    assert diff["fixed"] == []
    assert diff["new"] == ["Slow server response (median 1200 ms across 10 pages)"]
