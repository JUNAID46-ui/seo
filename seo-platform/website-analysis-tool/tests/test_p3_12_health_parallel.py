"""Round 33: /api/health pings DB and Redis concurrently.

Round 32 left an honest limit: health() called _redis_status() then
_db_ok() one after the other, each bounded at 2s by its own daemon
thread + join, so the worst case was ~4s when both services hang. The
two pings now run side by side, so the worst case is ~2s — the slower
of the two, not the sum. The response shape and the status rule are
unchanged: 503 only when the DB is down, Redis down is
"redis": "error" with a 200.

The timing tests below are what prove the concurrency: with both
timeouts patched to 1.0s, a sequential implementation would take
~2.0s, while the parallel one answers in ~1.0s, so the < 1.6s bound
only passes if the pings actually overlap.

Everything is mocked: no live Redis, no live Postgres, no live crawl.
The broker client is faked by patching api.main.redis, and the DB
session by patching api.main.SessionLocal.
"""
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from worker import tasks as worker_tasks  # noqa: E402


class _FakeRedisClient:
    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour

    def ping(self):
        if self.behaviour == "raise":
            raise ConnectionError("connection refused")
        if self.behaviour == "hang":
            time.sleep(30)
        return True

    def close(self):
        pass


def _fake_redis_module(behaviour="ok"):
    """Stands in for the redis module: Redis.from_url() -> fake client."""

    class _Redis:
        @staticmethod
        def from_url(url, **kwargs):
            return _FakeRedisClient(behaviour)

    return type("FakeRedisModule", (), {"Redis": _Redis})()


class _FakeSession:
    """execute() either answers SELECT 1, raises, or hangs, per test."""

    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour

    def execute(self, stmt):
        if self.behaviour == "raise":
            from sqlalchemy.exc import OperationalError

            raise OperationalError("SELECT 1", None, Exception("connection refused"))
        if self.behaviour == "hang":
            time.sleep(30)
        return [(1,)]

    def close(self):
        pass


def _patch_session(monkeypatch, behaviour="ok"):
    monkeypatch.setattr(api_main, "SessionLocal", lambda: _FakeSession(behaviour))



class _FakeProbeResult:
    """Stands in for the AsyncResult of the health_probe task (round 36)."""

    def get(self, timeout=None):
        return {"ok": True, "ts": "2026-12-03T00:00:00+00:00"}


def _fake_celery_app(behaviour="ok"):
    """Stands in for worker.tasks.celery_app (round 35): control.ping()
    answers like a live worker, and send_task() (round 36) returns a
    result whose .get() answers like the health_probe task.
    Worker-specific cases live in test_p3_12_health_worker.py."""

    class _Control:
        def ping(self, timeout=None):
            return [{"worker@test": {"ok": "pong"}}]

    class _App:
        control = _Control()

        def send_task(self, name, *args, **kwargs):
            return _FakeProbeResult()

    return _App()

@pytest.fixture
def client(monkeypatch):
    # Round 38: clear the probe-result cache so no earlier test's
    # worker_tasks value leaks into this one.
    api_main._reset_worker_tasks_cache()
    _patch_session(monkeypatch, "ok")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    monkeypatch.setattr(worker_tasks, "celery_app", _fake_celery_app("ok"))
    app = FastAPI()
    app.add_api_route("/api/health", api_main.health, methods=["GET"])
    return TestClient(app)


def _both_timeouts(monkeypatch, seconds):
    monkeypatch.setattr(api_main, "HEALTH_DB_TIMEOUT_S", seconds)
    monkeypatch.setattr(api_main, "HEALTH_REDIS_TIMEOUT_S", seconds)


def test_health_both_hang_answers_within_one_timeout(client, monkeypatch):
    """Both services hanging still answers in ~1 timeout, not ~2.

    With both timeouts at 1.0s, sequential pings would take ~2.0s;
    the < 1.6s bound only passes if the pings actually overlap.
    """
    _patch_session(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("hang"))
    _both_timeouts(monkeypatch, 1.0)
    started = time.monotonic()
    r = client.get("/api/health")
    elapsed = time.monotonic() - started
    assert elapsed < 1.6, f"took {elapsed:.2f}s — pings did not run concurrently"
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "error", "worker": "ok", "worker_tasks": "ok"}


def test_health_db_hang_redis_ok(client, monkeypatch):
    """DB hanging + Redis up -> 503, db "error", redis "ok", promptly."""
    _patch_session(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    _both_timeouts(monkeypatch, 1.0)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 1.6
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_redis_hang_db_ok(client, monkeypatch):
    """Redis hanging + DB up -> 200, db "ok", redis "error", promptly."""
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("hang"))
    _both_timeouts(monkeypatch, 1.0)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 1.6
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "error", "worker": "ok", "worker_tasks": "ok"}
