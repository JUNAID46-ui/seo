"""P3-11 (round 35): Celery beat schedule for cleanup_old_crawls.

The schedule entry lives in worker/tasks.py (celery_app.conf.beat_schedule)
and runs the task once a day at 03:00 UTC; docker-compose.yml runs it via
the wat-beat service. The schedule must be harmless with the default
config: retention_days defaults to 0 (disabled), so the task deletes
nothing even when old finished crawls exist. And wiring the schedule must
not change the task's behaviour — with retention_days=30 the same old
finished crawls are still deleted.

No live broker, Celery, Redis or crawl: the schedule is read off
celery_app.conf, and the task function is called directly (.run) against
in-memory SQLite with db.session.session_scope patched to the test
session, as in tests/test_retention_cleanup.py.

Round 50: this file is now self-contained — it registers the SQLite
md5() shim on its own engine (the way tests/test_long_url_inspect.py
does) instead of relying on another test module discarding the md5
expression indexes from the shared table metadata at import time.
Before round 50 it failed 2 of 3 when run alone (CREATE INDEX
ix_links_crawl_to needs md5()) while passing in the full suite; the
round-50 alone-vs-suite sweep caught it alongside
test_retention_cleanup_statuses.py.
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
from worker.tasks import celery_app, cleanup_old_crawls  # noqa: E402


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


def _seed_old_finished(s):
    """One site + two old finished crawls (40 and 45 days ago)."""
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawls = [
        Crawl(site_id=site.id, status="done",
              finished_at=datetime.now(timezone.utc) - timedelta(days=40)),
        Crawl(site_id=site.id, status="failed",
              finished_at=datetime.now(timezone.utc) - timedelta(days=45)),
    ]
    s.add_all(crawls)
    s.commit()
    return [c.id for c in crawls]


def test_beat_schedule_entry_exists():
    schedule = celery_app.conf.beat_schedule
    assert "cleanup-old-crawls-daily" in schedule
    entry = schedule["cleanup-old-crawls-daily"]
    assert entry["task"] == "cleanup_old_crawls"
    crontab = entry["schedule"]
    assert crontab.hour == {3}
    assert crontab.minute == {0}


def test_beat_schedule_default_deletes_nothing(monkeypatch):
    """Default settings (retention_days=0) delete nothing, old crawls included."""
    s = _engine_and_session(monkeypatch)
    ids = _seed_old_finished(s)
    assert cleanup_old_crawls.run() == {"deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    for crawl_id in ids:
        assert s.get(Crawl, crawl_id) is not None


def test_beat_schedule_does_not_change_task_behaviour(monkeypatch):
    """The schedule wiring leaves the task alone: retention 30 still deletes."""
    s = _engine_and_session(monkeypatch)
    ids = _seed_old_finished(s)
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": 2, "kept": 0, "skipped_no_finished_at": 0}
    for crawl_id in ids:
        assert s.get(Crawl, crawl_id) is None
