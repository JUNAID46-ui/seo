"""P3-11: automatic retention — the cleanup_old_crawls Celery task.

Opt-in only: settings.retention_days defaults to 0 (disabled) and the task
then deletes nothing. When enabled it deletes finished crawls (done /
failed / cancelled) whose finished_at is older than N days, oldest first,
at most CLEANUP_BATCH_SIZE per run. Running / queued crawls are never
touched, and neither is a finished crawl with no finished_at, however old
it looks. The child-table deletes are the same explicit list as DELETE
/api/crawls/{id} (all 10 crawl-keyed tables); nap_listings is keyed by
site_id, a shared cache, and survives.

The task function is called directly (.run, as in test_p3_13_celery_retry)
against in-memory SQLite with db.session.session_scope patched to the
test session. No live Postgres, Celery, Redis or crawl.
"""
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.models import (AiReview, Base, Crawl, GscData, Issue, Link, NapListing,  # noqa: E402
                       Page, PageHtml, PsiResult, RootCause, Site, SitemapUrl, Template)
from worker.tasks import CLEANUP_BATCH_SIZE, cleanup_old_crawls  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

CHILD_MODELS = (Page, PageHtml, Issue, RootCause, Link, Template, SitemapUrl, PsiResult, GscData, AiReview)


def _days_ago(n):
    return datetime.now(timezone.utc) - timedelta(days=n)


def _seed_child_rows(s, crawl_id):
    """One row in every crawl-keyed table for the given crawl."""
    s.add(Page(crawl_id=crawl_id, url="https://example.com/p0/", status=200))
    s.add(PageHtml(crawl_id=crawl_id, url="https://example.com/p0/", html=b"<html/>"))
    s.add(Issue(crawl_id=crawl_id, key="iss-0", module="m", title="t", detail="d", fix="f",
                severity="high", impact=1, effort=1, confidence="high", source="s", priority=1.0,
                category="c"))
    s.add(RootCause(crawl_id=crawl_id, key="rc", title="t", summary="s", mechanism="m",
                    impact=1, effort=1, confidence="high", rank=1.0))
    s.add(Link(crawl_id=crawl_id, from_url="https://example.com/", to_url="https://example.com/p0/",
               internal=True))
    s.add(Template(crawl_id=crawl_id, name="t", pattern="/p/", page_count=1,
                   sample_url="https://example.com/p0/"))
    s.add(SitemapUrl(crawl_id=crawl_id, url="https://example.com/p0/",
                     sitemap="https://example.com/sitemap.xml"))
    s.add(PsiResult(crawl_id=crawl_id, url="https://example.com/", strategy="desktop", data={}))
    s.add(GscData(crawl_id=crawl_id, kind="summary", data={}))
    s.add(AiReview(crawl_id=crawl_id, status="ready", model="m", review={}))


def _engine_and_session(monkeypatch):
    """In-memory SQLite; patch db.session.session_scope to yield the session."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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


def _count(s, model, crawl_id):
    return s.scalar(select(func.count()).select_from(model).where(model.crawl_id == crawl_id))


def _seed_mixed(s):
    """One site + one crawl of each kind the task must treat differently."""
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    s.add(NapListing(site_id=site.id, domain="example.com", data={"status": "found"}))
    crawls = {
        "old_done": Crawl(site_id=site.id, status="done", finished_at=_days_ago(40)),
        "old_failed": Crawl(site_id=site.id, status="failed", finished_at=_days_ago(45)),
        "old_cancelled": Crawl(site_id=site.id, status="cancelled", finished_at=_days_ago(50)),
        "recent_done": Crawl(site_id=site.id, status="done", finished_at=_days_ago(5)),
        # Old finished_at but still running: status, not age, decides.
        "running": Crawl(site_id=site.id, status="running", finished_at=_days_ago(40)),
        # Finished but no finish timestamp: never swept, however old it looks.
        "no_finished_at": Crawl(site_id=site.id, status="done", finished_at=None),
    }
    s.add_all(crawls.values())
    s.commit()
    ids = {k: c.id for k, c in crawls.items()}
    for key in ("old_done", "recent_done", "running"):
        _seed_child_rows(s, ids[key])
    s.commit()
    return site.id, ids


def test_deletes_old_finished_keeps_rest(monkeypatch):
    s = _engine_and_session(monkeypatch)
    site_id, ids = _seed_mixed(s)
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": 3, "kept": 1, "skipped_no_finished_at": 1}
    for key in ("old_done", "old_failed", "old_cancelled"):
        assert s.get(Crawl, ids[key]) is None, key
    for model in CHILD_MODELS:
        assert _count(s, model, ids["old_done"]) == 0, model.__tablename__
    for key in ("recent_done", "running", "no_finished_at"):
        assert s.get(Crawl, ids[key]) is not None, key
    for model in CHILD_MODELS:
        assert _count(s, model, ids["recent_done"]) == 1, model.__tablename__
        assert _count(s, model, ids["running"]) == 1, model.__tablename__
    # The site and its shared Google listing cache survive.
    assert s.get(Site, site_id) is not None
    assert s.get(NapListing, site_id) is not None


def test_disabled_deletes_nothing(monkeypatch):
    s = _engine_and_session(monkeypatch)
    _site_id, ids = _seed_mixed(s)
    assert cleanup_old_crawls.run(retention_days=0) == {
        "deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    assert cleanup_old_crawls.run(retention_days=-5) == {
        "deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    assert s.get(Crawl, ids["old_done"]) is not None


def test_default_retention_is_disabled(monkeypatch):
    """No argument means settings.retention_days, which defaults to 0."""
    s = _engine_and_session(monkeypatch)
    _site_id, ids = _seed_mixed(s)
    assert cleanup_old_crawls.run() == {"deleted": 0, "kept": 0, "skipped_no_finished_at": 0}
    assert s.get(Crawl, ids["old_done"]) is not None


def test_batch_cap_deletes_oldest_first(monkeypatch):
    s = _engine_and_session(monkeypatch)
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    # 55 old finished crawls, finished 31..85 days ago (newest first in id order).
    made = [Crawl(site_id=site.id, status="done", finished_at=_days_ago(31 + i))
            for i in range(55)]
    s.add_all(made)
    s.commit()
    ids = [c.id for c in made]
    assert cleanup_old_crawls.run(retention_days=30) == {
        "deleted": CLEANUP_BATCH_SIZE, "kept": 55 - CLEANUP_BATCH_SIZE,
        "skipped_no_finished_at": 0}
    assert CLEANUP_BATCH_SIZE == 50
    remaining = sorted(c.id for c in s.scalars(select(Crawl)).all())
    # The 5 survivors are the 5 newest (finished 31..35 days ago); the
    # oldest 50 are gone.
    assert remaining == ids[:5]
