"""P3-12: /api/health pings the database.

Healthy DB -> 200 {"ok": true, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}; dead DB -> 503
with the same shape and "db": "error", so a load balancer / Docker
healthcheck can tell the difference. The ping is bounded by
HEALTH_DB_TIMEOUT_S: a session that never answers still gets a prompt 503
instead of hanging the endpoint.

Everything is mocked or in-memory SQLite: no live Postgres, no live crawl.
The session is faked by patching api.main.SessionLocal, which is what the
health ping opens (it needs its own session inside the worker thread).
Redis is faked the same way: api.main.redis is patched with a module whose
Redis.from_url().ping() answers, so these DB tests do not depend on a
broker. Redis-specific cases (down / hanging / unconfigured) live in
test_p3_12_health_redis.py.
"""
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    monkeypatch.setattr(worker_tasks, "celery_app", _fake_celery_app("ok"))
    app = FastAPI()
    app.add_api_route("/api/health", api_main.health, methods=["GET"])
    return TestClient(app)


class _FakeSession:
    """execute() either answers SELECT 1, raises, or hangs, per test."""

    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour
        self.closed = False

    def execute(self, stmt):
        if self.behaviour == "raise":
            raise OperationalError("SELECT 1", None, Exception("connection refused"))
        if self.behaviour == "hang":
            time.sleep(30)
        return [(1,)]

    def close(self):
        self.closed = True


def _patch_session(monkeypatch, behaviour="ok"):
    made = []
    def factory():
        s = _FakeSession(behaviour)
        made.append(s)
        return s
    monkeypatch.setattr(api_main, "SessionLocal", factory)
    return made


def test_health_ok_when_db_up(client, monkeypatch):
    _patch_session(monkeypatch, "ok")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_503_when_db_down(client, monkeypatch):
    _patch_session(monkeypatch, "raise")
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_503_when_session_factory_fails(client, monkeypatch):
    monkeypatch.setattr(api_main, "SessionLocal", lambda: (_ for _ in ()).throw(Exception("bad DSN")))
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_503_fast_when_db_hangs(client, monkeypatch):
    """A ping that never returns still answers within the timeout."""
    _patch_session(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "HEALTH_DB_TIMEOUT_S", 0.2)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 5
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}


def test_health_ok_against_real_sqlite_session(client, monkeypatch):
    """SELECT 1 runs for real (in-memory SQLite, not Postgres)."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    monkeypatch.setattr(api_main, "SessionLocal", sessionmaker(bind=eng, expire_on_commit=False))
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
