"""Round 31 follow-up to round 29 edge case E4: finished_at on every
run_pipeline exit path.

Round 29 fixed the CrawlBlocked handler, which never set finished_at,
and noted the generic `except Exception` handler had the same gap.
This file pins all four exit paths of run_pipeline:

- done: finished_at set (was already correct)
- blocked (CrawlBlocked): finished_at set (round 29 fix, regression)
- generic failure (any other exception): finished_at set (this round)
- cancelled: run_pipeline returns early and does not touch the row,
  because whoever marked it cancelled already set finished_at — the
  cancel endpoint (api/main.py) for a queued crawl, the engine save
  (crawler/engine.py) for a mid-crawl cancel. Asserted here so a
  future change to either side is caught.

All failures are mocked; no live crawl, API call or Postgres.
"""
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pipeline  # noqa: E402
from crawler.engine import CrawlBlocked  # noqa: E402
from db.models import Base, Crawl, Site  # noqa: E402

for _tbl in Base.metadata.tables.values():
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


@pytest.fixture
def sqlite_crawl():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    s = maker()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="queued",
                  options={"psi_pages": 0},
                  stats={}, progress=[])
    s.add(crawl)
    s.commit()
    crawl_id = crawl.id
    s.close()
    return maker, crawl_id


def _patch(monkeypatch, maker, crawl_site):
    @contextmanager
    def scope():
        sess = maker()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    monkeypatch.setattr(pipeline, "session_scope", scope)
    monkeypatch.setattr(pipeline, "log_progress", lambda cid, msg: None)
    monkeypatch.setattr(pipeline, "crawl_site", crawl_site)


def _row(maker, crawl_id):
    s = maker()
    row = s.get(Crawl, crawl_id)
    s.close()
    return row


async def _boom(cid):
    raise RuntimeError("boom: database went away")


def test_generic_failure_marks_failed_with_finished_at(monkeypatch, sqlite_crawl):
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker, _boom)

    with pytest.raises(RuntimeError, match="boom"):
        pipeline.run_pipeline(crawl_id)

    row = _row(maker, crawl_id)
    assert row.status == "failed"
    assert "boom" in (row.error or "")
    assert row.finished_at is not None


async def _blocked(cid):
    raise CrawlBlocked("blocked by Cloudflare challenge page")


def test_blocked_failure_still_sets_finished_at(monkeypatch, sqlite_crawl):
    """Regression for the round-29 E4 fix on the CrawlBlocked handler."""
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker, _blocked)

    result = pipeline.run_pipeline(crawl_id)
    assert result == {"crawl_id": crawl_id, "blocked": True}

    row = _row(maker, crawl_id)
    assert row.status == "failed"
    assert row.finished_at is not None
    assert (row.stats or {}).get("blocked") is True


async def _ok_crawl(cid):
    return {"domain": "example.com", "origin": "https://example.com",
            "cancelled": False}


def test_done_path_still_sets_finished_at(monkeypatch, sqlite_crawl):
    """Regression: the done path already set finished_at; the analysis
    stages are stubbed out, only the pipeline's own bookkeeping runs."""
    maker, crawl_id = sqlite_crawl
    _patch(monkeypatch, maker, _ok_crawl)
    monkeypatch.setattr(pipeline, "verify", lambda cid, log: {})
    monkeypatch.setattr(pipeline, "build_templates", lambda s, cid: None)
    monkeypatch.setattr(pipeline, "score", lambda issues, ctx: [])
    monkeypatch.setattr(pipeline, "find_root_causes", lambda ctx, issues: [])
    monkeypatch.setattr(pipeline, "CHECK_MODULES", [])
    monkeypatch.setattr(pipeline.context, "load",
                        lambda s, cid, verification=None, gsc=None, psi=None:
                        SimpleNamespace(issues=[], stats={}, links=[]))
    monkeypatch.setattr(pipeline.google_listings, "get_listing",
                        lambda s, ctx, log=None, force=False: {"status": "unavailable"})
    monkeypatch.setattr(pipeline.gsc_api, "load_service_account", lambda path: None)

    result = pipeline.run_pipeline(crawl_id)
    assert result == {"crawl_id": crawl_id, "issues": 0}

    row = _row(maker, crawl_id)
    assert row.status == "done"
    assert row.finished_at is not None


async def _cancelled_crawl(cid):
    return {"crawl_id": cid, "cancelled": True}


def test_cancelled_path_keeps_finished_at_set_by_canceller(monkeypatch, sqlite_crawl):
    """The cancel endpoint / engine save sets finished_at when marking
    a crawl cancelled; run_pipeline must return early without clearing
    it (or the status)."""
    maker, crawl_id = sqlite_crawl
    cancelled_at = datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc)
    s = maker()
    row = s.get(Crawl, crawl_id)
    row.status = "cancelled"
    row.finished_at = cancelled_at
    s.commit()
    s.close()
    _patch(monkeypatch, maker, _cancelled_crawl)

    result = pipeline.run_pipeline(crawl_id)
    assert result == {"crawl_id": crawl_id, "cancelled": True}

    row = _row(maker, crawl_id)
    assert row.status == "cancelled"
    # SQLite strips tzinfo on round-trip; compare the naive value.
    assert row.finished_at == cancelled_at.replace(tzinfo=None)
