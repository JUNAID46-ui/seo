"""P3-13: crawl_site retries once on transient DB/Redis errors.

Policy (worker/tasks.py): max_retries=1, countdown=60s, only SQLAlchemy
OperationalError / InterfaceError / TimeoutError and redis RedisError.
Everything else (ValueError, IntegrityError, RuntimeError, ...) propagates
at once with no retry. A retry restarts run_pipeline() from scratch, so
when Page rows are already saved the partial crawl is cleaned up first
(_cleanup_partial_crawl: the same 10 child tables the DELETE endpoint
deletes, crawl row reset to queued with a cleared error, finished_at
None, progress empty and stats cleared to the model default {}. Round
34 changed every stats write from a merge to a full replacement (engine
crawl save, pipeline success path, CrawlBlocked handler), so the retry
re-populates stats from scratch on every path and no first-attempt key
survives. The shared per-site nap_listings cache is kept) and only then
is the retry requested.
When the cleanup itself fails the original error is re-raised with no
retry, so a half-cleaned crawl is never retried.

Everything is mocked or in-memory SQLite: no live Postgres, Redis, broker
or crawl. run_pipeline is faked except in the final-failure test, which
drives the real run_pipeline against SQLite to prove the crawl still ends
"failed" with its error recorded after the retry is exhausted.
"""
import asyncio
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from celery.exceptions import MaxRetriesExceededError, Retry
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as SqlalchemyTimeoutError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pipeline  # noqa: E402
import db.session as db_session  # noqa: E402
from crawler import engine  # noqa: E402
from crawler.engine import CrawlBlocked  # noqa: E402
from db.models import (AiReview, Base, Crawl, GscData, Issue, Link, NapListing, Page, PageHtml, ProgressLog, PsiResult,  # noqa: E402
                       RootCause, Site, SitemapUrl, Template)
from worker.tasks import (MAX_RETRIES, RETRY_COUNTDOWN_S, TRANSIENT_ERRORS, _cleanup_partial_crawl,  # noqa: E402
                          crawl_task)

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


def _op_error():
    return OperationalError("SELECT 1", None, Exception("connection refused"))


def _transient_errors():
    return [
        _op_error(),
        InterfaceError("SELECT 1", None, Exception("connection already closed")),
        SqlalchemyTimeoutError("SELECT 1", None, Exception("query timed out")),
        RedisError("Connection refused"),
        RedisConnectionError("Error connecting"),
    ]


class _RetryRecorder:
    """Stand-in for Task.retry: records the call, then raises like Celery."""

    def __init__(self, raise_as=Retry):
        self.calls = []
        self.raise_as = raise_as

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise self.raise_as("retry requested")


def _patch(monkeypatch, run_fake, pages_saved=False, recorder=None, cleanup=None):
    monkeypatch.setattr(pipeline, "run_pipeline", run_fake)
    monkeypatch.setattr("worker.tasks._pages_saved", lambda cid: pages_saved)
    if cleanup is None:
        cleanup = lambda cid: True
    monkeypatch.setattr("worker.tasks._cleanup_partial_crawl", cleanup)
    recorder = recorder or _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)
    return recorder


# ---------- policy constants ----------

def test_policy_is_one_retry_after_60s():
    assert MAX_RETRIES == 1
    assert RETRY_COUNTDOWN_S == 60
    assert crawl_task.max_retries == 1
    assert crawl_task.default_retry_delay == 60
    for exc_type in (OperationalError, InterfaceError, SqlalchemyTimeoutError, RedisError):
        assert issubclass(exc_type, TRANSIENT_ERRORS)
    # IntegrityError is a DBAPIError, not a transient error: a duplicate-key
    # failure (e.g. re-inserting saved pages) must never be retried.
    assert not issubclass(IntegrityError, TRANSIENT_ERRORS)


# ---------- transient errors retry once ----------

@pytest.mark.parametrize("err", _transient_errors())
def test_transient_error_requests_one_retry(monkeypatch, err):
    def boom(cid):
        raise err

    recorder = _patch(monkeypatch, boom)
    with pytest.raises(Retry):
        crawl_task.run(7)
    assert len(recorder.calls) == 1
    _, kwargs = recorder.calls[0]
    assert kwargs["countdown"] == 60
    assert kwargs["max_retries"] == 1
    assert kwargs["exc"] is err


def test_transient_once_then_succeeds_on_redelivery(monkeypatch):
    """First delivery raises transiently (retry requested); the redelivery
    after the countdown succeeds — the retry is what saves the crawl."""
    calls = {"n": 0}

    def flaky(cid):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _op_error()
        return {"crawl_id": cid, "issues": 3}

    recorder = _patch(monkeypatch, flaky)
    with pytest.raises(Retry):
        crawl_task.run(7)
    assert crawl_task.run(7) == {"crawl_id": 7, "issues": 3}
    assert len(recorder.calls) == 1


# ---------- non-transient errors never retry ----------

@pytest.mark.parametrize("err", [
    ValueError("bad option"),
    IntegrityError("INSERT INTO pages", None, Exception("duplicate key value violates unique constraint")),
    RuntimeError("genuinely bad crawl"),
])
def test_non_transient_error_never_retries(monkeypatch, err):
    def boom(cid):
        raise err

    recorder = _patch(monkeypatch, boom)
    with pytest.raises(type(err)):
        crawl_task.run(7)
    assert recorder.calls == []


# ---------- restart after the page save: clean up, then retry ----------

def test_retry_after_pages_saved_cleans_up_first(monkeypatch):
    """A transient error after the page save is now retried: the partial
    crawl is cleaned up first, so the restart runs on a clean slate
    instead of re-inserting Page rows onto the unique index."""
    calls = []
    recorder = _patch(monkeypatch, lambda cid: (_ for _ in ()).throw(_op_error()), pages_saved=True,
                      cleanup=lambda cid: calls.append(cid) or True)
    with pytest.raises(Retry):
        crawl_task.run(7)
    assert calls == [7]
    assert len(recorder.calls) == 1
    _, kwargs = recorder.calls[0]
    assert kwargs["countdown"] == 60
    assert kwargs["max_retries"] == 1


def test_cleanup_failure_re_raises_original_no_retry(monkeypatch):
    """When the cleanup itself fails the partial rows stay, so the
    original transient error is re-raised with no retry — a half-cleaned
    crawl is never retried."""
    recorder = _patch(monkeypatch, lambda cid: (_ for _ in ()).throw(_op_error()), pages_saved=True,
                      cleanup=lambda cid: False)
    with pytest.raises(OperationalError):
        crawl_task.run(7)
    assert recorder.calls == []


def test_non_transient_error_with_pages_saved_never_cleans_up_or_retries(monkeypatch):
    """A non-transient error never reaches the cleanup or the retry path,
    even when pages were already saved."""
    calls = []
    recorder = _patch(monkeypatch, lambda cid: (_ for _ in ()).throw(ValueError("bad option")), pages_saved=True,
                      cleanup=lambda cid: calls.append(cid) or True)
    with pytest.raises(ValueError):
        crawl_task.run(7)
    assert calls == []
    assert recorder.calls == []


def test_cleanup_db_failure_re_raises_original(monkeypatch):
    """The real _cleanup_partial_crawl against a dead DB returns False
    (its session never opens), so the original error is re-raised with
    no retry. The guard is patched True here because the real guard
    would fail open to False on the same dead DB and never reach it."""
    monkeypatch.setattr(pipeline, "run_pipeline", lambda cid: (_ for _ in ()).throw(_op_error()))
    monkeypatch.setattr("worker.tasks._pages_saved", lambda cid: True)
    monkeypatch.setattr("db.session.session_scope", lambda: (_ for _ in ()).throw(_op_error()))
    recorder = _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)
    with pytest.raises(OperationalError):
        crawl_task.run(7)
    assert recorder.calls == []


def test_guard_error_fails_open(monkeypatch):
    """If the _pages_saved check itself fails (DB still down), the retry
    is still requested: the guard is advisory and the retry is bounded.
    The real guard is exercised here (not patched over): its own DB
    access is what fails, and its try/except fails open to False."""
    def _dead():
        raise _op_error()

    monkeypatch.setattr(pipeline, "run_pipeline", lambda cid: (_ for _ in ()).throw(_op_error()))
    monkeypatch.setattr("db.session.session_scope", _dead)
    recorder = _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)
    with pytest.raises(Retry):
        crawl_task.run(7)
    assert len(recorder.calls) == 1


def test_cleanup_deletes_partial_crawl_and_resets_row(monkeypatch):
    """End to end with the real _pages_saved and _cleanup_partial_crawl
    against SQLite: a failed crawl with a Page, PageHtml, Link,
    SitemapUrl, Issue, RootCause, Template, PsiResult, GscData and
    AiReview row, plus a cached per-site Google listing. The transient
    error requests the retry; every child row is gone, the crawl row is
    back to queued with a cleared error, and the shared nap_listings
    cache survives (a re-crawl must not pay for Google twice)."""
    maker, crawl_id = _sqlite_crawl()
    s = maker()
    crawl = s.get(Crawl, crawl_id)
    crawl.status = "failed"
    crawl.error = "connection refused (simulated late blip)"
    crawl.finished_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    crawl.progress = [{"t": "2026-01-01T00:00:00+00:00", "msg": "first attempt line"}]
    crawl.stats = {"fetched": 5, "blocked": True}
    s.add(Page(crawl_id=crawl_id, url="https://example.com/", status=200, indexable=True))
    s.add(PageHtml(crawl_id=crawl_id, url="https://example.com/", html=b"<html/>"))
    s.add(Link(crawl_id=crawl_id, from_url="https://example.com/", to_url="https://example.com/about", internal=True))
    s.add(SitemapUrl(crawl_id=crawl_id, url="https://example.com/", sitemap="https://example.com/sitemap.xml"))
    s.add(Issue(crawl_id=crawl_id, key="x", module="M", title="t", detail="d", fix="f", severity="low", impact=1,
                effort=1, confidence="High", source="s", pages=[], templates={}, evidence={}, priority=1.0,
                category="Nice to have"))
    s.add(RootCause(crawl_id=crawl_id, key="r", title="t", summary="s", mechanism="m", fix_steps=[], evidence=[],
                    issue_keys=[], pages_affected=1, impact=1, effort=1, confidence="High", rank=1.0))
    s.add(Template(crawl_id=crawl_id, name="Home", pattern="/*", page_count=1, sample_url="https://example.com/"))
    s.add(PsiResult(crawl_id=crawl_id, url="https://example.com/", strategy="mobile", data={}))
    s.add(GscData(crawl_id=crawl_id, kind="summary", data={}))
    s.add(AiReview(crawl_id=crawl_id, status="ready", review={}))
    s.add(NapListing(site_id=crawl.site_id, domain="example.com", data={"status": "found"}))
    s.commit()
    site_id = crawl.site_id
    s.close()

    @contextmanager
    def _scope():
        sess = maker()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    monkeypatch.setattr(pipeline, "run_pipeline", lambda cid: (_ for _ in ()).throw(_op_error()))
    monkeypatch.setattr("db.session.session_scope", _scope)
    recorder = _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)
    with pytest.raises(Retry):
        crawl_task.run(crawl_id)
    assert len(recorder.calls) == 1

    s = maker()
    for model in (Page, PageHtml, Link, SitemapUrl, Issue, RootCause, Template, PsiResult, GscData, AiReview):
        assert s.scalar(select(func.count()).select_from(model).where(model.crawl_id == crawl_id)) == 0
    row = s.get(Crawl, crawl_id)
    assert row.status == "queued"
    assert row.error is None
    assert row.finished_at is None
    assert row.progress == []
    # Round 34: stats IS cleared now (model default {}) — every stats
    # write is a full replacement, so the retry re-populates stats from
    # scratch and no first-attempt key survives the cleanup.
    assert row.stats == {}
    assert s.get(NapListing, site_id) is not None
    s.close()


# ---------- pass-through: no exception, no retry ----------

@pytest.mark.parametrize("result", [
    {"crawl_id": 7, "issues": 3},
    {"crawl_id": 7, "cancelled": True},
    {"crawl_id": 7, "blocked": True},
])
def test_success_cancelled_and_blocked_pass_through(monkeypatch, result):
    recorder = _patch(monkeypatch, lambda cid: result)
    assert crawl_task.run(7) == result
    assert recorder.calls == []


# ---------- final failure: status handling unchanged ----------

def _sqlite_crawl():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    s = maker()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="queued", options={}, stats={}, progress=[])
    s.add(crawl)
    s.commit()
    crawl_id = crawl.id
    s.close()
    return maker, crawl_id


def test_final_failure_status_unchanged(monkeypatch):
    """Real run_pipeline against SQLite, crawl_site stubbed to raise a
    transient DB error. First delivery requests the retry; the redelivery
    (retries exhausted) propagates MaxRetriesExceededError — and the crawl
    row is still marked failed with the original error, exactly as before
    the retry policy existed."""
    maker, crawl_id = _sqlite_crawl()

    @contextmanager
    def _scope():
        sess = maker()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    async def _boom(cid):
        raise _op_error()

    monkeypatch.setattr(pipeline, "crawl_site", _boom)
    monkeypatch.setattr(pipeline, "session_scope", _scope)
    monkeypatch.setattr(pipeline, "log_progress", lambda cid, msg: None)
    monkeypatch.setattr("worker.tasks._pages_saved", lambda cid: False)
    recorder = _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)

    with pytest.raises(Retry):
        crawl_task.run(crawl_id)
    assert len(recorder.calls) == 1

    # Redelivery with retries exhausted: Celery raises instead of queueing.
    recorder.raise_as = MaxRetriesExceededError
    with pytest.raises(MaxRetriesExceededError):
        crawl_task.run(crawl_id)

    s = maker()
    row = s.get(Crawl, crawl_id)
    assert row.status == "failed"
    assert "refused" in (row.error or "")
    s.close()


# ---------- round 33: cleanup resets finished_at and progress ----------

FIRST_ATTEMPT_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _scope_for(maker):
    @contextmanager
    def _scope():
        sess = maker()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    return _scope


def _sqlite_failed_crawl():
    """SQLite crawl left by a failed first attempt: status failed with a
    finished_at timestamp, first-attempt progress lines and stats, and
    one saved Page row so the real _pages_saved guard is True."""
    maker, crawl_id = _sqlite_crawl()
    s = maker()
    row = s.get(Crawl, crawl_id)
    row.status = "failed"
    row.error = "first attempt failed (simulated)"
    row.finished_at = FIRST_ATTEMPT_AT
    row.progress = [{"t": "2026-01-01T00:00:00+00:00", "msg": "first attempt line"}]
    # "attempt1_only" is a key only the first attempt ever wrote: it
    # must not survive the cleanup or any second-attempt stats write.
    row.stats = {"fetched": 5, "blocked": True, "attempt1_only": "stale"}
    # P3-07: the first attempt's lines live in the append-only table now,
    # so the cleanup must delete those rows too, not just the stored list.
    s.add(ProgressLog(crawl_id=crawl_id, message="first attempt line"))
    s.add(Page(crawl_id=crawl_id, url="https://example.com/", status=200, indexable=True))
    s.commit()
    s.close()
    return maker, crawl_id


def _first_delivery_transient(monkeypatch, maker, crawl_id):
    """First delivery of a crawl whose first attempt already failed:
    the real run_pipeline (crawl_site stubbed to raise a transient DB
    error) marks it failed again, then crawl_task cleans up the partial
    crawl and requests the one retry. Returns the recorder."""
    scope = _scope_for(maker)

    async def _boom(cid):
        raise _op_error()

    monkeypatch.setattr(pipeline, "crawl_site", _boom)
    monkeypatch.setattr(pipeline, "session_scope", scope)
    monkeypatch.setattr("db.session.session_scope", scope)
    monkeypatch.setattr(pipeline, "log_progress", lambda cid, msg: None)
    recorder = _RetryRecorder()
    monkeypatch.setattr(crawl_task, "retry", recorder)
    with pytest.raises(Retry):
        crawl_task.run(crawl_id)
    assert len(recorder.calls) == 1

    s = maker()
    row = s.get(Crawl, crawl_id)
    assert row.status == "queued"
    assert row.error is None
    assert row.finished_at is None
    assert row.progress == []
    # Round 34: the cleanup clears stats too, so the retry starts with
    # no first-attempt keys at all.
    assert row.stats == {}
    assert s.scalar(select(func.count()).select_from(ProgressLog).where(ProgressLog.crawl_id == crawl_id)) == 0
    s.close()
    return recorder


def test_retry_that_fails_again_leaves_no_stale_finished_at(monkeypatch):
    """Round-33 gap: the cleanup resets only status and error, so a
    retry that is itself cancelled or blocked would leave the first
    attempt's finished_at behind. First delivery: transient error after
    the page save, cleanup runs, row is queued with finished_at None
    and progress empty. Redelivery: run_pipeline fails again, this
    time non-transiently — the row shows the second attempt's fresh
    timestamp, never the first attempt's (2026-01-01)."""
    maker, crawl_id = _sqlite_failed_crawl()
    recorder = _first_delivery_transient(monkeypatch, maker, crawl_id)

    async def _boom_again(cid):
        raise ValueError("second attempt blew up")

    monkeypatch.setattr(pipeline, "crawl_site", _boom_again)
    with pytest.raises(ValueError):
        crawl_task.run(crawl_id)
    # Non-transient: no second retry was requested.
    assert len(recorder.calls) == 1

    s = maker()
    row = s.get(Crawl, crawl_id)
    assert row.status == "failed"
    assert "second attempt" in (row.error or "")
    assert row.finished_at is not None
    # SQLite returns DateTime(timezone=True) values naive, so compare
    # against the naive first-attempt timestamp.
    assert row.finished_at != FIRST_ATTEMPT_AT.replace(tzinfo=None)
    assert row.finished_at > FIRST_ATTEMPT_AT.replace(tzinfo=None)
    assert row.progress == []
    # Round 34: the failed retry leaves no attempt-1 stats behind — the
    # cleanup cleared them, and the generic-failure path writes no stats
    # at all, so the second failure writes only what it knows (nothing).
    assert row.stats == {}
    # No stale progress-log rows either: the cleanup deleted the first
    # attempt's line and the failed second attempt wrote none.
    assert s.scalar(select(func.count()).select_from(ProgressLog).where(ProgressLog.crawl_id == crawl_id)) == 0
    s.close()


def test_blocked_retry_leaves_no_stale_finished_at(monkeypatch):
    """Same gap, blocked second attempt: the redelivery hits a
    CrawlBlocked instead of a transient error, so run_pipeline marks
    the crawl failed with its own fresh finished_at — the first
    attempt's timestamp must not survive. Round 34: the blocked
    handler now replaces stats with only {"blocked": True} (every
    CrawlBlocked raise happens before the engine save, so the attempt
    contributes no other stats key), so the first attempt's fetched
    count and attempt1_only key are gone too — the known round-33
    stats limit is fixed, not just documented."""
    maker, crawl_id = _sqlite_failed_crawl()
    recorder = _first_delivery_transient(monkeypatch, maker, crawl_id)

    async def _blocked(cid):
        raise CrawlBlocked("Blocked by ExampleWAF: challenge page")

    monkeypatch.setattr(pipeline, "crawl_site", _blocked)
    assert crawl_task.run(crawl_id) == {"crawl_id": crawl_id, "blocked": True}
    assert len(recorder.calls) == 1

    s = maker()
    row = s.get(Crawl, crawl_id)
    assert row.status == "failed"
    assert "ExampleWAF" in (row.error or "")
    assert row.finished_at is not None
    assert row.finished_at != FIRST_ATTEMPT_AT.replace(tzinfo=None)
    assert row.finished_at > FIRST_ATTEMPT_AT.replace(tzinfo=None)
    assert row.progress == []
    assert s.scalar(select(func.count()).select_from(ProgressLog).where(ProgressLog.crawl_id == crawl_id)) == 0
    assert row.stats == {"blocked": True}
    s.close()


# ---------- round 34: stats merges are full replacements ----------

# Fake HTTP client + fake session harness for driving the real
# crawl_site (same pattern as test_empty_crawl.py): every URL 404s, so
# the crawl saves only the start page; the save's Postgres-only inlink
# UPDATE runs against a recording fake session instead of SQLite.
_START = "https://example.com/"
_OPTS_404 = {"max_pages": 10, "concurrency": 1, "delay_ms": 0,
             "respect_robots": False, "rendering": "raw",
             "render_count": 0, "mobile_count": 0,
             "psi_pages": 0, "gsc_inspect": 0}


class _FakeResponse404:
    def __init__(self, url, status=404, text=""):
        self.url = url
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = {}
        self.extensions = {}

    def __str__(self):
        return self.url


class _FakeHttpClient404:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        return _FakeResponse404(str(url))

    async def head(self, url, **kw):
        return _FakeResponse404(str(url))


class _FakeCrawl34:
    def __init__(self, stats):
        self.id = 1
        self.site_id = 1
        self.status = "queued"
        self.options = dict(_OPTS_404)
        self.stats = stats
        self.progress = []
        self.error = None
        self.finished_at = None


class _FakeSite34:
    id = 1
    start_url = _START
    domain = "example.com"


class _FakeSession34:
    def __init__(self, crawl):
        self.crawl = crawl
        self.site = _FakeSite34()

    def get(self, model, pk):
        return self.crawl if model is Crawl else self.site

    def execute(self, stmt, params=None):
        return None

    def scalar(self, stmt):
        return None

    def add(self, obj):
        pass


def test_engine_save_replaces_stats_not_merges(monkeypatch):
    """Round 34, engine.py save: the crawl row already carries a
    blocked first attempt's stats (fetched, blocked, health and a key
    only that attempt wrote). The real crawl_site with the fake
    all-404 client saves a fresh dict with exactly the six crawl keys
    — no first-attempt key survives the save."""
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: _FakeHttpClient404())
    fake = _FakeCrawl34({"fetched": 99, "blocked": True, "health": 12, "attempt1_only": "stale"})

    @contextmanager
    def _scope():
        yield _FakeSession34(fake)

    monkeypatch.setattr(engine, "session_scope", _scope)
    result = asyncio.run(engine.crawl_site(1))
    assert result["cancelled"] is False
    assert set(fake.stats) == {"fetched", "probes", "cms", "mode", "blocked_pages", "html_pages"}
    assert fake.stats["fetched"] == 1
    assert fake.stats["html_pages"] == 0
    assert fake.stats["mode"] == "raw"
    assert fake.stats["blocked_pages"] == 0
    assert "blocked" not in fake.stats
    assert "attempt1_only" not in fake.stats
    assert "health" not in fake.stats


def test_blocked_first_attempt_then_successful_retry_has_no_blocked_stats(monkeypatch):
    """Round 34, the concrete round-33 stale key end to end: attempt 1
    left stats {"fetched": 5, "blocked": True, "attempt1_only": ...}
    and a saved Page; the first delivery fails transiently (cleanup
    clears stats), and the redelivery runs the real run_pipeline to
    "done". The retry's crawl save writes fresh engine stats and the
    success path writes a complete fresh dict — "blocked" and the
    attempt-1-only key are gone, and every expected key is present."""
    maker, crawl_id = _sqlite_failed_crawl()
    recorder = _first_delivery_transient(monkeypatch, maker, crawl_id)

    async def _fake_crawl(cid):
        # Stand-in for the real crawl_site: seeds the one 404 start page
        # and writes exactly the fresh engine-save dict (the engine save
        # itself is covered by test_engine_save_replaces_stats_not_merges).
        s = maker()
        s.add(Page(crawl_id=cid, url=_START, source="crawl", depth=0, status=404,
                   content_type="", indexable=False, index_reason="HTTP 404"))
        c = s.get(Crawl, cid)
        c.stats = {"fetched": 1, "probes": {"preferred": _START}, "cms": None,
                   "mode": "raw", "blocked_pages": 0, "html_pages": 0}
        s.commit()
        s.close()
        return {"crawl_id": cid, "domain": "example.com", "origin": "https://example.com",
                "cancelled": False}

    monkeypatch.setattr(pipeline, "crawl_site", _fake_crawl)
    # Verification imports session_scope directly (scoring/verification.py),
    # so the patched pipeline/db.session session_scope closures do not
    # reach it — point the underlying SessionLocal at the SQLite maker
    # instead (same pattern as test_empty_crawl.py's sqlite_db fixture),
    # so every module's session_scope() uses SQLite, never Postgres.
    monkeypatch.setattr(db_session, "SessionLocal", maker)
    # Verification re-checks the error URLs: same fake client, no network.
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeHttpClient404())
    assert crawl_task.run(crawl_id) == {"crawl_id": crawl_id, "issues": 3}
    assert len(recorder.calls) == 1  # no second retry was requested

    s = maker()
    row = s.get(Crawl, crawl_id)
    assert row.status == "done"
    assert row.error is None
    # Complete fresh dict: the six crawl keys plus the four analysis keys.
    assert set(row.stats) == {"fetched", "probes", "cms", "mode", "blocked_pages", "html_pages",
                              "counts", "health", "root_causes", "gsc_inspections_skipped"}
    assert row.stats["fetched"] == 1
    assert row.stats["probes"] == {"preferred": _START}
    assert row.stats["cms"] is None
    assert row.stats["mode"] == "raw"
    assert row.stats["blocked_pages"] == 0
    assert row.stats["html_pages"] == 0
    # Same 404-only findings as test_empty_crawl.py (crawl-coverage,
    # broken-internal, sitemap-missing).
    assert row.stats["counts"] == {"Critical": 1, "Quick win": 2, "Strategic": 0, "Nice to have": 0}
    assert row.stats["health"] == 57
    assert isinstance(row.stats["root_causes"], int)
    assert row.stats["gsc_inspections_skipped"] == 0
    # The round-33 stale key, and the key only attempt 1 ever wrote.
    assert "blocked" not in row.stats
    assert "attempt1_only" not in row.stats
    s.close()
