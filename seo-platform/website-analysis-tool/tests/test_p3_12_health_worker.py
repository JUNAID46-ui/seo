"""P3-12 follow-up (round 35): /api/health also reports Celery worker health.

The round-32 Redis PING only proved the broker answers, not that the
Celery worker process is alive, consuming tasks, or that the result
backend is usable. health() now also pings the worker with
celery_app.control.ping (the one celery_app from worker/tasks.py,
reused, never rebuilt per call) and reports it as "worker": "ok" /
"error" / "not_configured".

Status rule, as for Redis: "ok" is false (503) only when the DB is
down. A dead worker is reported as "worker": "error" with a 200 — the
API can still serve reads, and the worker is a separate process. An
empty broker URL is "not_configured", not an error. The worker ping
uses the same 2s bounded-thread pattern as the DB and Redis pings, and
all three run concurrently, so the endpoint still answers in ~2s even
when everything hangs.

Everything is mocked: no live Redis, no live Postgres, no live Celery
worker, no live crawl. The broker client is faked by patching
api.main.redis, the DB session by patching api.main.SessionLocal, and
the worker by patching worker.tasks.celery_app with a fake whose
control.ping() answers, raises, returns no replies, or hangs.
"""
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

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
            raise OperationalError("SELECT 1", None, Exception("connection refused"))
        if self.behaviour == "hang":
            time.sleep(30)
        return [(1,)]

    def close(self):
        pass


def _patch_session(monkeypatch, behaviour="ok"):
    monkeypatch.setattr(api_main, "SessionLocal", lambda: _FakeSession(behaviour))


def _fake_celery_app(behaviour="ok", calls=None, send_calls=None):
    """Stands in for worker.tasks.celery_app: control.ping() answers like
    a real worker, or fails the way a dead one does. "ok" returns one
    reply (a live worker); "empty" returns no replies (no worker
    answered); "raise" raises (broker unreachable); "hang" never
    returns. Round 36: send_task() records the dispatch and returns a
    result whose .get() answers like the health_probe task."""

    class _Control:
        def ping(self, timeout=None):
            if calls is not None:
                calls.append(timeout)
            if behaviour == "raise":
                raise ConnectionError("broker unreachable")
            if behaviour == "hang":
                time.sleep(30)
            if behaviour == "empty":
                return []
            return [{"worker@test": {"ok": "pong"}}]

    class _Result:
        def get(self, timeout=None):
            return {"ok": True, "ts": "2026-12-03T00:00:00+00:00"}

    class _App:
        control = _Control()

        def send_task(self, name, *args, **kwargs):
            if send_calls is not None:
                send_calls.append(name)
            return _Result()

    return _App()


def _patch_worker(monkeypatch, behaviour="ok", calls=None, send_calls=None):
    monkeypatch.setattr(worker_tasks, "celery_app", _fake_celery_app(behaviour, calls, send_calls))


@pytest.fixture
def client(monkeypatch):
    # Round 38: clear the probe-result cache so no earlier test's
    # worker_tasks value leaks into this one.
    api_main._reset_worker_tasks_cache()
    _patch_session(monkeypatch, "ok")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    _patch_worker(monkeypatch, "ok")
    app = FastAPI()
    app.add_api_route("/api/health", api_main.health, methods=["GET"])
    return TestClient(app)


def test_health_worker_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_worker_down_still_200(client, monkeypatch):
    """Dead worker (ping raises) -> "worker": "error" but still 200."""
    _patch_worker(monkeypatch, "raise")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}


def test_health_worker_no_replies_is_error(client, monkeypatch):
    """Ping answered by nobody (empty reply list) -> "worker": "error"."""
    _patch_worker(monkeypatch, "empty")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}


def test_health_worker_down_fast_when_ping_hangs(client, monkeypatch):
    """A ping that never returns still answers within the timeout."""
    _patch_worker(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 5
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}


def test_health_worker_not_configured(client, monkeypatch):
    """Empty broker URL -> "not_configured", and no ping is sent."""
    calls = []
    send_calls = []
    _patch_worker(monkeypatch, "ok", calls, send_calls)
    monkeypatch.setattr(api_main.settings, "redis_url", "")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
    assert calls == []
    assert send_calls == []


def test_health_db_down_still_reports_worker(client, monkeypatch):
    """DB down + worker down -> 503, with the worker field present."""
    _patch_session(monkeypatch, "raise")
    _patch_worker(monkeypatch, "raise")
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "error", "worker_tasks": "error"}


def test_health_all_three_hang_answers_within_one_timeout(client, monkeypatch):
    """DB + Redis + worker all hanging still answers in ~1 timeout.

    With all three timeouts at 1.0s, sequential pings would take ~3.0s;
    the < 2.5s bound only passes if the pings actually overlap.
    """
    _patch_session(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("hang"))
    _patch_worker(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "HEALTH_DB_TIMEOUT_S", 1.0)
    monkeypatch.setattr(api_main, "HEALTH_REDIS_TIMEOUT_S", 1.0)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 1.0)
    started = time.monotonic()
    r = client.get("/api/health")
    elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"took {elapsed:.2f}s — pings did not run concurrently"
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "error", "worker": "error", "worker_tasks": "error"}
