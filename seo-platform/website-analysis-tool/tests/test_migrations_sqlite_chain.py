"""Tests for round 34: the full migration chain runs on fresh SQLite.

Round 33 found that `alembic upgrade head` on a fresh SQLite DB failed
at migration f3a8b2c7d1e5, which uses Postgres-only md5() in expression
indexes. Two fixes make the chain work (Postgres behaviour unchanged):

- db/migrations/env.py registers a deterministic Python md5() on SQLite
  connections, mirroring Postgres md5(text), so the expression indexes
  run unchanged. (deterministic=True is required: SQLite only allows
  deterministic functions in index expressions.)
- f3a8b2c7d1e5 skips its two ALTER TABLE ... CONSTRAINT statements on
  SQLite, which has no DROP/ADD CONSTRAINT; the original (crawl_id, url)
  unique index stays in place there (SQLite has no 2704-byte btree
  limit, so it cannot break inserts) and the downgrade skips re-adding
  a constraint that was never dropped.
- env.py also registers now(): five migrations default created_at /
  started_at / fetched_at to sa.text('now()'), which SQLite accepts in
  DDL but cannot evaluate, so the first INSERT into a migration-built
  SQLite DB failed with "no such function: now()". The DDL-only chain
  completes without it, but the migrated DB is unusable for inserts
  without it; the row-insert test below caught it.

No live Postgres, Celery or crawl: everything runs against temp-file
SQLite DBs through the real `alembic` CLI.
"""
import hashlib
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytest.importorskip("alembic")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, event, inspect, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from db.models import Crawl, Page, Site  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HEAD = "b7c4e2a91f05"  # head moved by the linking migration (rounds tree)

EXPECTED_TABLES = {
    "sites", "crawls", "gsc_data", "issues", "links", "psi_results",
    "sitemap_urls", "templates", "pages", "page_html", "root_causes",
    "ai_reviews", "nap_listings", "progress_logs",
}


def _alembic(*args, db_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}")
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def _upgrade_fresh(db_path):
    r = _alembic("upgrade", "head", db_path=db_path)
    assert r.returncode == 0, r.stderr
    return db_path


def _register_md5(conn):
    """Same shape as env.py: deterministic md5(text) for SQLite."""
    conn.create_function(
        "md5", 1,
        lambda v: None if v is None else hashlib.md5(
            v if isinstance(v, bytes) else str(v).encode("utf-8")).hexdigest(),
        deterministic=True,
    )


def _register_now(conn):
    """Same shape as env.py: now() for SQLite (non-deterministic)."""
    conn.create_function(
        "now", 0,
        lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
    )


def _sqlite_engine(db_path):
    """Engine on a migration-built SQLite DB, with env.py's functions.

    env.py registers md5()/now() only on alembic's own connections; any
    other connection to the migrated DB needs the same registration to
    evaluate the DDL defaults and md5() expressions.
    """
    eng = create_engine(f"sqlite:///{db_path}")

    def _on_connect(dbapi_conn, _record):
        _register_md5(dbapi_conn)
        _register_now(dbapi_conn)

    event.listen(eng, "connect", _on_connect)
    return eng


@pytest.mark.skipif(os.environ.get("SKIP_DB_TESTS") == "1", reason="DB tests disabled")
def test_full_chain_upgrade_head_on_fresh_sqlite(tmp_path):
    db_path = tmp_path / "chain.db"
    _upgrade_fresh(db_path)
    r = _alembic("current", db_path=db_path)
    assert HEAD in r.stdout
    r = _alembic("heads", db_path=db_path)
    assert r.stdout.strip().split()[0] == HEAD  # still a single head
    eng = _sqlite_engine(db_path)
    assert EXPECTED_TABLES <= set(inspect(eng).get_table_names())
    idx_sql = {row[0]: row[1] for row in eng.connect().execute(
        text("SELECT name, sql FROM sqlite_master "
             "WHERE type = 'index' AND tbl_name IN ('links', 'pages')"))}
    assert "md5(to_url)" in (idx_sql["ix_links_crawl_to"] or "")
    assert "md5(from_url)" in (idx_sql["ix_links_crawl_from"] or "")
    assert "md5(url)" in (idx_sql["uq_pages_crawl_url_md5"] or "")
    # The original (crawl_id, url) unique index was never dropped on
    # SQLite (no DROP CONSTRAINT), so it is still there alongside the
    # md5 unique index.
    assert "sqlite_autoindex_pages_1" in idx_sql


@pytest.mark.skipif(os.environ.get("SKIP_DB_TESTS") == "1", reason="DB tests disabled")
def test_md5_indexes_work_on_sqlite(tmp_path):
    db_path = tmp_path / "chain.db"
    _upgrade_fresh(db_path)
    raw = sqlite3.connect(str(db_path))
    _register_md5(raw)
    assert raw.execute("SELECT md5('abc')").fetchone()[0] == (
        "900150983cd24fb0d6963f7d28e17f72")  # same value as Postgres md5()
    eng = _sqlite_engine(db_path)
    maker = sessionmaker(bind=eng)
    s = maker()
    try:
        s.add(Site(domain="example.com", start_url="https://example.com/",
                   settings={}))
        s.commit()
        s.add(Crawl(site_id=1, status="done", options={}, stats={},
                    progress=[]))
        s.commit()
        page = dict(crawl_id=1, url="https://example.com/a", source="crawl",
                    indexable=True, h1=[], headings=[], schema_types=[],
                    images=[], hreflang=[], inlinks=0, outlinks=0)
        s.add(Page(**page))
        s.commit()
        s.add(Page(**page))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()
        # The md5 expression index is actually used for md5(url) lookups.
        digest = hashlib.md5(b"https://example.com/a").hexdigest()
        plan = raw.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM pages WHERE crawl_id = 1 "
            "AND md5(url) = ?", (digest,)).fetchall()
        assert any("uq_pages_crawl_url_md5" in str(row) for row in plan)
    finally:
        s.close()


@pytest.mark.skipif(os.environ.get("SKIP_DB_TESTS") == "1", reason="DB tests disabled")
def test_full_chain_downgrade_base_and_reupgrade_on_fresh_sqlite(tmp_path):
    db_path = tmp_path / "chain.db"
    _upgrade_fresh(db_path)
    r = _alembic("downgrade", "base", db_path=db_path)
    assert r.returncode == 0, r.stderr
    eng = _sqlite_engine(db_path)
    assert set(inspect(eng).get_table_names()) == {"alembic_version"}
    assert eng.connect().execute(
        text("SELECT version_num FROM alembic_version")).fetchall() == []
    # A full downgrade leaves the DB in a state the chain can climb again.
    _upgrade_fresh(db_path)
    r = _alembic("current", db_path=db_path)
    assert HEAD in r.stdout
