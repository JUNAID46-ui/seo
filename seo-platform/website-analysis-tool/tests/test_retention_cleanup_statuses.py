"""Round 44: crawl-status cleanup gap — verify-first.

The flagged gap was that an unknown crawl status is never cleaned up by
CLEANUP_STATUSES. Enumeration of every writer of Crawl.status (done before
writing any code) shows no such value can arise:

- api/main.py:649  create crawl            -> "queued"
- crawler/engine.py:455  crawl starts      -> "running"
- pipeline.py:174  success                 -> "done" (+ finished_at)
- pipeline.py:182  CrawlBlocked            -> "failed" (+ finished_at)
- pipeline.py:196  generic failure         -> "failed" (+ finished_at)
- crawler/engine.py:796  cancelled in run  -> "cancelled" (+ finished_at)
- api/main.py:736  cancel endpoint         -> "cancelled" (+ finished_at)
- worker/tasks.py:140  retry reset         -> "queued" (finished_at cleared)

That is exactly the documented set in db/models.py:29 (queued, running,
done, failed, cancelled). No migration ever altered the status domain
(initial schema d2d166168923 creates it as plain String(20), no CHECK
constraint, no later ALTER), so old rows written before the cleanup
existed carry one of the same five values. CLEANUP_STATUSES covers all
three terminal statuses; the two excluded ones (queued, running) are
active by design — deleting them would pull rows out from under the
worker, and DELETE /api/crawls/{id} refuses them with 409 for the same
reason. So there is no gap to fix, and no production code changes in
this round: these tests pin the current behaviour instead.

One genuine adjacent limit, recorded not built: a worker killed mid-run
(OOM, SIGKILL, task_time_limit) leaves a "running" row with no
finished_at that the retention task never reaps, because no heartbeat
or stale-running detection exists in the tree. Telling a dead worker
from a legitimately long crawl (up to the 6h task_time_limit) needs that
detection, so it is a separate item, not a minimal fix here.

Same harness as test_retention_cleanup.py: the task function is called
directly (.run) against in-memory SQLite with db.session.session_scope
patched to the test session. No live Postgres, Celery, Redis or crawl.

Round 50: this file is now self-contained — it registers the SQLite
md5() shim on its own engine (the way tests/test_long_url_inspect.py
does) instead of relying on another test module discarding the md5
expression indexes from the shared table metadata at import time.
Before round 50 it failed 3 of 4 when run alone (CREATE INDEX
ix_links_crawl_to needs md5()) while passing in the full suite.
"""
import hashlib
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.models import Base, Crawl, Site  # noqa: E402
from worker.tasks import CLEANUP_STATUSES, cleanup_old_crawls  # noqa: E402

# Every status value any code path in the tree can write (see module
# docstring for the writer list). If a new status is ever introduced,
# this test must be updated deliberately — that is the point of the pin.
REACHABLE_STATUSES = {"queued", "running", "done", "failed", "cancelled"}
TERMINAL_STATUSES = {"done", "failed", "cancelled"}
ACTIVE_STATUSES = {"queued", "running"}


def _days_ago(n):
    return datetime.now(timezone.utc) - timedelta(days=n)


def _md5(value):
    # SQLite shim for Postgres md5(text): hex digest of the UTF-8 bytes.
    # Needed at create_all time: db/models.py defines expression indexes
    # on md5(url), and SQLite requires the function to exist when the
    # index is created.
    if value is None:
        return None
    if isinstance(value, bytes):
        return hashlib.md5(value).hexdigest()
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def _engine_and_session(monkeypatch):
    """In-memory SQLite; patch db.session.session_scope to yield the session."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _funcs(dbapi_conn, _rec):
        # deterministic=True, as in db/migrations/env.py: SQLite refuses
        # a non-deterministic function in an index expression, and this
        # file creates the md5(url) expression indexes (unlike
        # test_long_url_inspect.py, which discards them and only needs
        # md5() for queries).
        dbapi_conn.create_function("md5", 1, _md5, deterministic=True)

    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    s = maker()

    @contextmanager
    def _scope():
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise

    monkeypatch.setattr("db.session.session_scope", _scope)
    return s


def _seed_site_and_crawls(s, specs):
    """One site + one crawl per (key, status, finished_at) spec."""
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawls = {key: Crawl(site_id=site.id, status=status, finished_at=finished_at)
              for key, (status, finished_at) in specs.items()}
    s.add_all(crawls.values())
    s.commit()
    return {k: c.id for k, c in crawls.items()}


def test_cleanup_statuses_cover_all_terminal_statuses():
    """CLEANUP_STATUSES is exactly the terminal statuses, nothing else."""
    assert set(CLEANUP_STATUSES) == TERMINAL_STATUSES
    assert set(CLEANUP_STATUSES) & ACTIVE_STATUSES == set()
    assert TERMINAL_STATUSES | ACTIVE_STATUSES == REACHABLE_STATUSES


def test_every_reachable_status_treated_correctly(monkeypatch):
    """One old crawl per reachable status: terminal ones are deleted,
    active ones are kept, however old they are."""
    s = _engine_and_session(monkeypatch)
    ids = _seed_site_and_crawls(s, {
        "done": ("done", _days_ago(40)),
        "failed": ("failed", _days_ago(40)),
        "cancelled": ("cancelled", _days_ago(40)),
        # Active statuses: old started_at, no finished_at (the realistic shape).
        "queued": ("queued", None),
        "running": ("running", None),
    })
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": 3, "kept": 0, "skipped_no_finished_at": 0}
    for key in ("done", "failed", "cancelled"):
        assert s.get(Crawl, ids[key]) is None, key
    for key in ("queued", "running"):
        assert s.get(Crawl, ids[key]) is not None, key


def test_unknown_status_is_never_deleted(monkeypatch):
    """Fail-safe pin: a status value no code path writes (seeded directly
    to simulate a hypothetical future/legacy value) is left alone by the
    task, not swept. The task deletes only statuses it recognises, and
    the enumeration above shows no such value is reachable today."""
    s = _engine_and_session(monkeypatch)
    ids = _seed_site_and_crawls(s, {
        "mystery": ("mystery", _days_ago(400)),
        "old_done": ("done", _days_ago(40)),
    })
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": 1, "kept": 0, "skipped_no_finished_at": 0}
    assert s.get(Crawl, ids["mystery"]) is not None
    assert s.scalar(select(Crawl.status).where(Crawl.id == ids["mystery"])) == "mystery"
    assert s.get(Crawl, ids["old_done"]) is None


def test_old_running_crawl_never_deleted(monkeypatch):
    """Known limit, pinned not fixed: a crawl stuck in "running" for 400
    days (e.g. the worker was killed mid-run, so the pipeline failure
    handler never ran) is never deleted by retention, because "running"
    is an active status and the tree has no heartbeat or stale-running
    detection to tell a dead worker from a legitimately long crawl (up
    to the 6h task_time_limit). Deleting it here would risk pulling rows
    out from under a live worker, so the task leaves it alone."""
    s = _engine_and_session(monkeypatch)
    ids = _seed_site_and_crawls(s, {
        "zombie_running": ("running", None),
        "zombie_queued": ("queued", None),
    })
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    assert s.get(Crawl, ids["zombie_running"]) is not None
    assert s.get(Crawl, ids["zombie_queued"]) is not None
