"""P3-12 (round 32): /api/health also reports Redis/Celery health.

Status rule: "ok" is false (503) only when the DB is down. Redis down
must NOT make the endpoint 503 — the API can still serve reads and the
Celery worker is a separate process — so a dead broker is reported as
"redis": "error" with a 200, letting a monitor see the degraded worker
path without the API looking dead. An empty broker URL is
"redis": "not_configured", not an error. The Redis ping uses the same
2s bounded-thread pattern as the DB ping: a hung connect still answers
promptly.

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


def _fake_redis_module(behaviour="ok", calls=None):
    """Stands in for the redis module: Redis.from_url() -> fake client."""

    class _Redis:
        @staticmethod
        def from_url(url, **kwargs):
            if calls is not None:
                calls.append(url)
            return _FakeRedisClient(behaviour)

    return type("FakeRedisModule", (), {"Redis": _Redis})()


class _FakeSession:
    """execute() either answers SELECT 1 or raises, per test."""

    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour

    def execute(self, stmt):
        if self.behaviour == "raise":
            raise OperationalError("SELECT 1", None, Exception("connection refused"))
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
    monkeypatch.setattr(worker_tasks, "celery_app", _fake_celery_app("ok"))
    app = FastAPI()
    app.add_api_route("/api/health", api_main.health, methods=["GET"])
    return TestClient(app)


def test_health_redis_ok(client, monkeypatch):
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_redis_down_still_200(client, monkeypatch):
    """Dead broker -> "redis": "error" but the endpoint stays 200."""
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("raise"))
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "error", "worker": "ok", "worker_tasks": "ok"}


def test_health_redis_down_fast_when_ping_hangs(client, monkeypatch):
    """A ping that never returns still answers within the timeout."""
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("hang"))
    monkeypatch.setattr(api_main, "HEALTH_REDIS_TIMEOUT_S", 0.2)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 5
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "error", "worker": "ok", "worker_tasks": "ok"}


def test_health_redis_not_configured(client, monkeypatch):
    """Empty broker URL -> "not_configured", and no client is created."""
    calls = []
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok", calls))
    monkeypatch.setattr(api_main.settings, "redis_url", "")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
    assert calls == []


def test_health_db_down_still_reports_redis(client, monkeypatch):
    """DB down -> 503, with the redis field present (here: "error")."""
    _patch_session(monkeypatch, "raise")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("raise"))
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "error", "worker": "ok", "worker_tasks": "ok"}


def test_health_db_down_redis_not_configured(client, monkeypatch):
    """DB down + no broker configured -> 503, redis "not_configured"."""
    _patch_session(monkeypatch, "raise")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    monkeypatch.setattr(api_main.settings, "redis_url", "   ")
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
