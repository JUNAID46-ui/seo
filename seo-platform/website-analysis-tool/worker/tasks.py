"""Celery app and background jobs. Start a worker with:  celery -A worker.tasks worker -l info"""
import sys
from pathlib import Path

from celery import Celery
from celery.schedules import crontab
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as SqlalchemyTimeoutError

# Make the project root importable inside prefork worker processes
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import settings

celery_app = Celery("wat", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_always_eager=settings.celery_eager,
    task_acks_late=True,
    worker_prefetch_multiplier=1,     # one crawl per worker process at a time
    task_time_limit=6 * 3600,
)

# P3-11 (round 35): Celery beat schedule for the retention task. Runs once
# a day at 03:00 UTC — a quiet hour (no audits are normally running then,
# and the task is cheap anyway: at most CLEANUP_BATCH_SIZE crawls per run).
# Safe by default: cleanup_old_crawls no-ops while settings.retention_days
# is 0, so the schedule deletes nothing until Johna opts in with
# RETENTION_DAYS in .env. The beat process runs as its own service
# (wat-beat in docker-compose.yml); the manual trigger still works
# (celery -A worker.tasks call cleanup_old_crawls).
celery_app.conf.beat_schedule = {
    "cleanup-old-crawls-daily": {
        "task": "cleanup_old_crawls",
        "schedule": crontab(hour=3, minute=0),
    },
    # Round 51: weekly (or daily / monthly) crawls set per site on the
    # dashboard's Automation view. Cheap when nothing is due.
    "run-due-schedules": {
        "task": "run_due_schedules",
        "schedule": crontab(minute="*/15"),
    },
}

# P3-13: retry policy for crawl_site — one retry, 60s later, on transient
# DB/Redis connection errors only. Deliberately NOT sqlalchemy.exc.DBAPIError:
# that is the base class of IntegrityError too, and a duplicate-key error
# must never be retried. Programming errors, bad crawls and CrawlBlocked
# (which returns a dict instead of raising) are not retried either.
# A retry RESTARTS run_pipeline() from scratch (it does not resume), so a
# transient error after the page save first cleans up the partial crawl
# (_cleanup_partial_crawl) and resets it to queued — the restart then runs
# on a clean slate instead of hitting the uq_pages_crawl_url_md5 unique
# index or duplicating PsiResult / SitemapUrl rows.
TRANSIENT_ERRORS = (OperationalError, InterfaceError, SqlalchemyTimeoutError, RedisError)
MAX_RETRIES = 1
RETRY_COUNTDOWN_S = 60

# P3-11: automatic retention. cleanup_old_crawls deletes finished crawls
# (done / failed / cancelled) whose finished_at is older than
# settings.retention_days. Opt-in only: retention_days defaults to 0
# (disabled) and the task then deletes nothing. Since round 35 it runs
# once a day at 03:00 UTC on a Celery beat schedule (beat_schedule above,
# wat-beat service in docker-compose.yml), and still only when called by
# hand when beat is not running, e.g.:
#   celery -A worker.tasks call cleanup_old_crawls
#   celery -A worker.tasks call cleanup_old_crawls --kwargs='{"retention_days": 30}'
# or from Python: cleanup_old_crawls.delay() / .delay(retention_days=30).
# The child-table deletes are the same explicit list as DELETE
# /api/crawls/{id} in api/main.py (all 10 crawl-keyed tables); nap_listings
# is keyed by site_id, a shared 30-day cache, and is deliberately NOT
# deleted. A crawl with no finished_at is never swept, however old it
# looks, so a stuck-looking row is never deleted by mistake. At most
# CLEANUP_BATCH_SIZE crawls are deleted per run, oldest first, so one run
# cannot stall the worker on a huge table.
CLEANUP_BATCH_SIZE = 50
CLEANUP_STATUSES = ("done", "failed", "cancelled")


def _pages_saved(crawl_id: int) -> bool:
    """True when the crawl already stored Page rows.

    A retry restarts run_pipeline() from scratch (it does not resume):
    crawl_site() re-fetches the whole site and bulk-inserts Page rows,
    which hit the uq_pages_crawl_url_md5 unique index when rows for this
    crawl already exist. So when this is True the caller first cleans up
    the partial crawl (_cleanup_partial_crawl) and only then retries.
    A transient error before the save (the save itself is one transaction
    and rolls back) leaves no Page rows and is safe to retry as-is. Any
    error while checking fails open (False): the retry is bounded to one
    attempt, and a retry that does hit the unique index fails with
    IntegrityError, which is not itself retried.
    """
    try:
        from sqlalchemy import func, select

        from db.models import Page
        from db.session import session_scope

        with session_scope() as s:
            return s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id)) > 0
    except Exception:  # noqa: BLE001 - advisory check; a dead DB must not block the retry
        return False


def _cleanup_partial_crawl(crawl_id: int) -> bool:
    """Delete a partial crawl's child rows and reset it to queued.

    Same 11 child tables, in the same explicit-delete style, as the
    DELETE endpoint in api/main.py (delete_crawl) — pages, page_html,
    issues, root causes, links, templates, sitemap URLs, PSI/GSC results,
    the stored AI review and the progress log rows. The site's cached Google listing
    (nap_listings) is keyed by site, not crawl, and shared across
    re-crawls, so it is deliberately NOT deleted. The crawl row itself
    is kept and reset to status "queued" with a cleared error, no
    finished_at, an empty progress list and empty stats, so the retry
    restarts run_pipeline() on a clean slate (crawl_site sets it back to
    "running" when the retry runs) and a retry that is itself cancelled
    or blocked never leaves the failed attempt's timestamp, progress
    lines or stats behind. Clearing stats became safe in round 34, when
    every stats write changed from a merge to a full replacement: the
    engine crawl save and the pipeline success path each write a
    complete fresh dict for the current attempt, the CrawlBlocked
    handler writes only {"blocked": True}, and the generic-failure path
    writes no stats at all — so the retry re-populates stats from
    scratch on every path and a twice-failed crawl shows no
    first-attempt keys. Deletes + reset commit in one session: on any
    failure the session rolls back and this returns False, so the caller
    re-raises the original error with no retry — a half-cleaned crawl
    must never be retried.
    """
    try:
        from sqlalchemy import delete

        from db.models import (
            AiReview, Crawl, GscData, Issue, Link, Page, PageHtml,
            ProgressLog, PsiResult, RootCause, SitemapUrl, Template,
        )
        from db.session import session_scope

        with session_scope() as s:
            crawl = s.get(Crawl, crawl_id)
            if crawl is None:
                return False
            for model in (Page, PageHtml, Issue, RootCause, Link, Template, SitemapUrl, PsiResult, GscData, AiReview, ProgressLog):
                s.execute(delete(model).where(model.crawl_id == crawl_id))
            crawl.status = "queued"
            crawl.error = None
            crawl.finished_at = None
            crawl.progress = []
            crawl.stats = {}  # model default; see docstring (round 34)
        return True
    except Exception:  # noqa: BLE001 - cleanup failure means no retry; the original error is re-raised instead
        return False


@celery_app.task(bind=True, name="crawl_site", max_retries=MAX_RETRIES, default_retry_delay=RETRY_COUNTDOWN_S)
def crawl_task(self, crawl_id: int):
    from pipeline import run_pipeline
    try:
        result = run_pipeline(crawl_id)
        _send_alerts(crawl_id)
        return result
    except TRANSIENT_ERRORS as exc:
        # run_pipeline() already marked the crawl "failed" before raising.
        # When Page rows are already saved the retry would restart onto
        # them, so clean up the partial crawl first and reset it to
        # queued; the retry then restarts on a clean slate, and crawl_site
        # sets it back to "running" and to "done" on success. When the
        # cleanup itself fails the partial rows stay, so re-raise the
        # original error with no retry instead. After the retries are
        # exhausted self.retry() raises MaxRetriesExceededError instead of
        # re-queueing, and that propagates like any other final failure.
        if _pages_saved(crawl_id) and not _cleanup_partial_crawl(crawl_id):
            raise
        raise self.retry(exc=exc, countdown=RETRY_COUNTDOWN_S, max_retries=MAX_RETRIES)


def _send_alerts(crawl_id: int) -> None:
    """Email / WhatsApp alert after a finished crawl (api/alerts.py).
    Never raises: an alert problem must not fail or retry the crawl."""
    try:
        from api.alerts import after_crawl
        from db.session import SessionLocal

        with SessionLocal() as s:
            after_crawl(s, crawl_id)
    except Exception:  # noqa: BLE001
        pass


@celery_app.task(name="run_due_schedules")
def run_due_schedules():
    from api.automation import run_due
    from db.session import SessionLocal

    with SessionLocal() as s:
        return {"queued": run_due(s)}


@celery_app.task(name="cleanup_old_crawls")
def cleanup_old_crawls(retention_days=None):
    """Delete finished crawls older than ``retention_days`` (P3-11).

    ``retention_days`` defaults to ``settings.retention_days``; 0 or
    negative means disabled and the task deletes nothing. Only crawls in
    status done / failed / cancelled with a ``finished_at`` older than the
    cutoff are deleted, oldest first, at most CLEANUP_BATCH_SIZE per run.
    Running / queued crawls are never touched, and neither is a finished
    crawl with no ``finished_at``. Returns {"deleted", "kept",
    "skipped_no_finished_at"}: kept counts finished crawls left behind —
    too recent, or past the batch cap this run.
    """
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import delete, select

    from db.models import (AiReview, Crawl, GscData, Issue, Link, Page, PageHtml, PsiResult,
                           RootCause, SitemapUrl, Template)
    from db.session import session_scope

    days = settings.retention_days if retention_days is None else retention_days
    if days <= 0:
        return {"deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    # Same explicit child-table list as DELETE /api/crawls/{id}; nap_listings
    # is keyed by site_id (shared cache), not crawl_id, so it is not here.
    child_tables = (Page, PageHtml, Issue, RootCause, Link, Template, SitemapUrl, PsiResult,
                    GscData, AiReview)
    with session_scope() as s:
        finished = s.scalars(select(Crawl).where(Crawl.status.in_(CLEANUP_STATUSES))).all()
        skipped = [c for c in finished if c.finished_at is None]
        # finished_at is stored timezone-aware (pipeline writes UTC), but
        # SQLite returns it naive, so normalise per row instead of comparing
        # the raw value against the aware cutoff.
        def _finished_at(c):
            ft = c.finished_at
            return ft if ft.tzinfo is not None else ft.replace(tzinfo=timezone.utc)
        eligible = sorted((c for c in finished if c.finished_at is not None and _finished_at(c) < cutoff),
                          key=_finished_at)
        batch = eligible[:CLEANUP_BATCH_SIZE]
        for c in batch:
            for model in child_tables:
                s.execute(delete(model).where(model.crawl_id == c.id))
            s.delete(c)
        return {"deleted": len(batch),
                "kept": len(finished) - len(batch) - len(skipped),
                "skipped_no_finished_at": len(skipped)}


# Round 36 (P3-12 follow-up): tiny probe task for /api/health. The
# round-35 control.ping only proves a worker process answers pings —
# a worker stuck inside a long task still answers, and the ping says
# nothing about the result backend. health() dispatches this task and
# waits for its result, which proves a worker consumed the task and
# the backend stored the result. No DB, no crawl, no side effects, so
# it is safe to run on every health call. Returns {"ok": True, "ts":
# <utc iso>}; the timestamp lets a caller tell a fresh result from a
# stale one.
@celery_app.task(name="health_probe")
def health_probe():
    from datetime import datetime, timezone

    return {"ok": True, "ts": datetime.now(timezone.utc).isoformat()}
