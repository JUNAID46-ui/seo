"""Tests for P2-21: crawl memory — PageHtml batch insert during the crawl.

Before the fix, `crawler/engine.py` held the zlib-compressed HTML of every
crawled page in the `html_store` dict and only inserted the PageHtml rows
once the crawl ended — a 5,000-page crawl could hold >1 GB in RAM. The fix
flushes the store to the DB every HTML_FLUSH_BATCH (100) pages while the
crawl is running, and the final save only flushes the remainder.

All tests use a fake DB session that captures the executed statements —
no live Postgres, no live crawl.
"""
import asyncio
import sys
import zlib
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crawler import engine  # noqa: E402
from crawler.engine import HTML_FLUSH_BATCH, flush_html_store  # noqa: E402


class _FakeSession:
    """Records every execute call: (statement, params list)."""

    def __init__(self, fail=False):
        self.executed = []
        self.fail = fail

    def execute(self, stmt, params=None):
        if self.fail:
            raise RuntimeError("boom")
        self.executed.append((stmt, list(params or [])))
        return None


def _fake_scope(session):
    @contextmanager
    def scope():
        yield session
    return scope


def _store(n, prefix="https://example.com/p"):
    return {f"{prefix}{i}/": zlib.compress(f"<html><body>page {i}</body></html>".encode())
            for i in range(n)}


def _all_rows(session):
    return [row for _stmt, params in session.executed for row in params]


def test_250_pages_produce_3_execute_calls_not_250(monkeypatch):
    """N pages must cost ceil(N / batch) execute calls, with every row present."""
    session = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    store = _store(250)

    assert flush_html_store(1, store) == 250
    assert len(session.executed) == 3
    assert [len(params) for _stmt, params in session.executed] == [100, 100, 50]
    rows = _all_rows(session)
    assert len(rows) == 250
    assert {r["url"] for r in rows} == {f"https://example.com/p{i}/" for i in range(250)}
    assert all(r["crawl_id"] == 1 for r in rows)
    assert all(r["html"] == zlib.compress(f"<html><body>page {int(r['url'].split('/p')[1].rstrip('/'))}</body></html>".encode())
               for r in rows)
    assert store == {}  # memory freed once the insert commits


def test_partial_final_batch_is_flushed(monkeypatch):
    """150 pages: a full batch of 100 plus a partial batch of 50, nothing left behind."""
    session = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    store = _store(150)

    assert flush_html_store(1, store) == 150
    assert [len(params) for _stmt, params in session.executed] == [100, 50]
    assert len(_all_rows(session)) == 150
    assert store == {}


def test_single_page_and_empty_store(monkeypatch):
    session = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))

    assert flush_html_store(1, _store(1)) == 1
    assert len(session.executed) == 1
    assert len(_all_rows(session)) == 1

    assert flush_html_store(1, {}) == 0
    assert len(session.executed) == 1  # no execute call for an empty store


def test_failed_flush_loses_nothing_and_retries(monkeypatch):
    """A failed batch insert must keep every row in memory for the final save."""
    failing = _FakeSession(fail=True)
    monkeypatch.setattr(engine, "session_scope", _fake_scope(failing))
    messages = []
    monkeypatch.setattr(engine, "log_progress", lambda cid, msg: messages.append(msg))
    store = _store(120)

    assert flush_html_store(1, store) == 0
    assert len(store) == 120  # nothing dropped
    assert messages and "PageHtml batch insert failed" in messages[0]

    # The final save retries with a working session: all rows land, once.
    working = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(working))
    assert flush_html_store(1, store) == 120
    assert len(_all_rows(working)) == 120
    assert store == {}


def test_concurrent_flushes_neither_lose_nor_duplicate_rows(monkeypatch):
    """The exact pattern fetch_one uses: several workers hit the threshold at
    once, guarded by one lock with a re-check inside it. Every row is
    inserted exactly once and the store ends up empty."""
    session = _FakeSession()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    store = _store(250)
    lock = asyncio.Lock()

    async def worker():
        async with lock:
            if len(store) >= HTML_FLUSH_BATCH:
                flush_html_store(1, store)

    async def go():
        await asyncio.gather(*(worker() for _ in range(5)))

    asyncio.run(go())
    rows = _all_rows(session)
    assert len(rows) == 250
    assert len({r["url"] for r in rows}) == 250  # no duplicates
    assert store == {}
    assert len(session.executed) == 3
