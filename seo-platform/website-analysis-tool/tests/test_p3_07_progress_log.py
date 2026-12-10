"""Tests for P3-07 (round 33): log_progress lost updates, real fix.

The old mechanism read-modify-wrote the whole Crawl.progress JSON list
in a fresh session per line, so two concurrent writers could lost-update
(last writer wins — proved in round 26: 3 kept out of 4). log_progress
now does one INSERT per line into the append-only progress_logs table,
which cannot drop another writer's line; the /progress endpoint assembles
the same {"t", "msg"} list the dashboard already renders, with the old
stored Crawl.progress list first for crawls written before the table.

Concurrency tests use the real log_progress against a temp-file SQLite
DB (one session per call, same as the real session_scope). No live
Postgres, Celery or crawl.
"""
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from crawler import engine  # noqa: E402
from db.models import Base, Crawl, Link, Page, ProgressLog, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

ROOT = Path(__file__).resolve().parent.parent
NEW_REVISION = "b7c4e2a91f05"  # head moved by the linking migration (rounds tree)
PREVIOUS_HEAD = "9f2c41a7b8d0"


@contextmanager
def _scope(session_factory):
    """Same commit/rollback/close shape as db.session.session_scope."""
    s = session_factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def _make_crawl(session_factory):
    with _scope(session_factory) as s:
        site = Site(domain="example.com", start_url="https://example.com/")
        s.add(site)
        s.flush()
        crawl = Crawl(site_id=site.id, status="running", stats={}, progress=[])
        s.add(crawl)
        s.commit()
        return crawl.id


# ---------- the fix: concurrent writers keep every line ----------

def test_concurrent_log_progress_keeps_all_lines(tmp_path, monkeypatch):
    db_path = tmp_path / "conc.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30, "check_same_thread": False})
    Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    crawl_id = _make_crawl(factory)
    monkeypatch.setattr(engine, "session_scope", lambda: _scope(factory))

    n_threads, n_lines = 2, 25
    start = threading.Barrier(n_threads)

    def write(prefix):
        start.wait()
        for i in range(n_lines):
            engine.log_progress(crawl_id, f"{prefix}-{i}")

    threads = [threading.Thread(target=write, args=(f"t{k}",)) for k in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with _scope(factory) as s:
        lines = api_main._progress_lines(s, s.get(Crawl, crawl_id))
    msgs = [l["msg"] for l in lines]
    assert len(msgs) == n_threads * n_lines
    assert sorted(msgs) == sorted(f"t{k}-{i}" for k in range(n_threads) for i in range(n_lines))
    assert all(set(l) == {"t", "msg"} for l in lines)


def test_old_read_modify_write_loses_lines_on_the_same_rig(tmp_path):
    """Control: the pre-fix mechanism, replayed verbatim on the same file
    DB with a forced interleave, drops lines — so the test above is not
    vacuous. Each round both threads read the same base list (barrier +
    sleep inside the read/write window), then both write; the second
    write overwrites the first."""
    db_path = tmp_path / "old.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30, "check_same_thread": False})
    Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    crawl_id = _make_crawl(factory)

    def old_log_progress(msg, barrier):
        barrier.wait()
        with _scope(factory) as s:
            c = s.get(Crawl, crawl_id)
            base = list(c.progress or [])
            time.sleep(0.01)  # widen the window: both threads read before either writes
            c.progress = base + [{"t": "t", "msg": msg}]

    n_rounds = 10
    barrier = threading.Barrier(2)
    threads = [threading.Thread(target=lambda k=k: [old_log_progress(f"t{k}-{i}", barrier) for i in range(n_rounds)])
               for k in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with _scope(factory) as s:
        kept = s.get(Crawl, crawl_id).progress
    assert len(kept) == n_rounds  # one per round survived; the other was overwritten
    assert len(kept) < 2 * n_rounds


# ---------- the reader: same response shape, old-list fallback ----------

@pytest.fixture
def api_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="running", stats={}, progress=[])
    s.add(crawl)
    s.commit()
    app = FastAPI()
    app.add_api_route("/api/crawls/{crawl_id}/progress", api_main.progress, methods=["GET"])
    app.add_api_route("/api/crawls/{crawl_id}/cancel", api_main.cancel_crawl, methods=["POST"])
    app.dependency_overrides[api_main.db] = lambda: s
    return TestClient(app), s, crawl.id


def test_progress_endpoint_shape_and_since_pagination(api_client, monkeypatch):
    client, s, crawl_id = api_client
    # Table rows only (a crawl written after the migration).
    s.add_all([ProgressLog(crawl_id=crawl_id, message=f"line {i}") for i in range(3)])
    s.commit()

    r = client.get(f"/api/crawls/{crawl_id}/progress")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "error", "lines", "next"}
    assert body["status"] == "running"
    assert body["next"] == 3
    assert [l["msg"] for l in body["lines"]] == ["line 0", "line 1", "line 2"]
    assert all(set(l) == {"t", "msg"} for l in body["lines"])
    assert all(isinstance(l["t"], str) and l["t"] for l in body["lines"])

    r = client.get(f"/api/crawls/{crawl_id}/progress?since=2")
    assert [l["msg"] for l in r.json()["lines"]] == ["line 2"]
    assert r.json()["next"] == 3
    assert client.get(f"/api/crawls/{crawl_id}/progress?since=99").json()["lines"] == []


def test_progress_falls_back_to_stored_list_for_old_crawls(api_client):
    client, s, crawl_id = api_client
    stored = [{"t": "2026-12-02T10:00:00+00:00", "msg": "old line 1"},
              {"t": "2026-12-02T10:00:01+00:00", "msg": "old line 2"}]
    s.get(Crawl, crawl_id).progress = stored
    s.commit()
    body = client.get(f"/api/crawls/{crawl_id}/progress").json()
    assert body["lines"] == stored
    assert body["next"] == 2


def test_progress_mixes_stored_list_and_table_rows_without_dupes(api_client):
    """A pre-migration crawl that is cancelled after the migration: the
    stored lines come first, then the append-only rows. log_progress
    never writes to both, so nothing is duplicated."""
    client, s, crawl_id = api_client
    s.get(Crawl, crawl_id).progress = [{"t": "2026-12-02T10:00:00+00:00", "msg": "old line"}]
    s.add(ProgressLog(crawl_id=crawl_id, message="Cancelled by user"))
    s.commit()
    body = client.get(f"/api/crawls/{crawl_id}/progress").json()
    assert [l["msg"] for l in body["lines"]] == ["old line", "Cancelled by user"]
    assert body["next"] == 2


def test_cancel_line_visible_through_progress_endpoint(api_client):
    client, s, crawl_id = api_client
    s.add(ProgressLog(crawl_id=crawl_id, message="Crawled 3 URLs (0 queued)"))
    s.commit()
    assert client.post(f"/api/crawls/{crawl_id}/cancel").status_code == 200
    body = client.get(f"/api/crawls/{crawl_id}/progress").json()
    assert body["status"] == "cancelled"
    assert [l["msg"] for l in body["lines"]] == ["Crawled 3 URLs (0 queued)", "Cancelled by user"]
    # The cancel line went to the table, not the stored list.
    assert s.get(Crawl, crawl_id).progress == []


# ---------- the migration: applies (and reverts) on fresh SQLite ----------

def _alembic(*args, db_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_path}")
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def test_migration_applies_and_reverts_on_fresh_sqlite(tmp_path):
    db_path = tmp_path / "mig.db"
    # The full chain cannot run on SQLite: migration f3a8b2c7d1e5 uses
    # Postgres md5() in its indexes (pre-existing, unrelated to this
    # round). Stamp at the previous head so only this migration runs.
    r = _alembic("stamp", PREVIOUS_HEAD, db_path=db_path)
    assert r.returncode == 0, r.stderr
    r = _alembic("upgrade", "head", db_path=db_path)
    assert r.returncode == 0, r.stderr
    eng = create_engine(f"sqlite:///{db_path}")
    assert "progress_logs" in inspect(eng).get_table_names()
    cols = {c["name"] for c in inspect(eng).get_columns("progress_logs")}
    assert cols == {"id", "crawl_id", "created_at", "message"}
    r = _alembic("current", db_path=db_path)
    assert NEW_REVISION in r.stdout
    r = _alembic("heads", db_path=db_path)
    assert r.stdout.strip().split()[0] == NEW_REVISION  # still a single head
    r = _alembic("downgrade", PREVIOUS_HEAD, db_path=db_path)
    assert r.returncode == 0, r.stderr
    assert "progress_logs" not in inspect(create_engine(f"sqlite:///{db_path}")).get_table_names()
