"""Round 39 (P3-12 follow-up, round-35 item (a)): warm the worker.tasks
import at startup so the first /api/health call does not pay it.

Mechanism (verified, not assumed): `import api.main` does not import
worker.tasks (checked in a subprocess below), and the first health call
paid the one-off import inside the ping thread's 2s join — importing
worker.tasks pulls in Celery/Kombu/SQLAlchemy, 0.54s cold on this
machine (measured in a scratch probe). 0.54s fits the 2s budget here,
but it comes out of the ping's budget, so on a cold or loaded host a
live worker could be reported as "worker": "error" on the very first
call while the abandoned import thread finished in the background and
later calls were fine. (A dead broker is a different story: the real
control.ping takes ~6s to raise against a refused broker, so it misses
the 2s join warm or not — the warm-up matters for the live-worker case,
where the ping itself answers fast.)

Fix: the FastAPI lifespan startup hook calls _warm_worker_import(),
which imports worker.tasks once in a background daemon thread before
the app serves. The import stays lazy at module import time (no
top-level import — worker/tasks.py never imports api.main, so there
is no cycle either way, but a top-level import would put the ~0.5s
Celery import on every `import api.main`, including test collection).
Rejected alternatives: (2) reporting a distinct first-call value
changes the response contract for a transient state; (3) a longer
first-call budget breaks the ~2s worst case. The response shape
{"ok", "db", "redis", "worker", "worker_tasks"} and the status rule
(503 only when the DB is down) are unchanged, as is the ~2s worst
case for steady-state calls.

The two end-to-end tests run the slow-import scenario in a
subprocess: evicting worker.tasks from sys.modules in-process would
leave abandoned daemon threads behind (the control case's ping/probe
threads keep running against the re-imported module), which could
leak a cached "error" into later tests. A subprocess exits and takes
its abandoned threads with it. Everything is mocked: no live Redis,
no live Postgres, no live Celery worker, no live crawl — the broker
client is faked, the DB session is faked, and the worker is faked by
patching the (re-imported) worker.tasks.celery_app.

Honest limit: the warm-up is best-effort background work. A health
call arriving in the first instant after startup, before the warm-up
thread finishes, still pays the import inside the bounded join —
the old behaviour, one possibly-wrong first reading, never a hang.
In practice uvicorn's own startup covers the ~0.5s import.
"""
import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402

WAT_DIR = Path(__file__).resolve().parent.parent


class _SlowImport:
    """Meta-path finder that delays the worker.tasks import by `delay`
    seconds, then returns None so the normal finders do the real
    import. The delay stands in for a cold / loaded host, where the
    one-off Celery import costs far more than the ~0.5s measured
    here."""

    def __init__(self, delay=1.0):
        self.delay = delay

    def find_spec(self, name, path=None, target=None):
        if name == "worker.tasks":
            time.sleep(self.delay)
        return None


class _FailingImport:
    """Meta-path finder that makes `import worker.tasks` raise."""

    def find_spec(self, name, path=None, target=None):
        if name == "worker.tasks":
            raise ImportError("worker.tasks is broken (test)")
        return None


@contextlib.contextmanager
def _evicted_worker_tasks(finder):
    """Evict worker.tasks from sys.modules with `finder` installed, and
    restore the original module object afterwards, so no other test
    sees the re-imported module. The parent package's `tasks`
    attribute is restored too (the re-import rebinds it)."""
    orig = sys.modules.get("worker.tasks")
    parent = sys.modules.get("worker")
    sys.meta_path.insert(0, finder)
    sys.modules.pop("worker.tasks", None)
    try:
        yield orig
    finally:
        sys.meta_path.remove(finder)
        if orig is not None:
            sys.modules["worker.tasks"] = orig
            if parent is not None:
                parent.tasks = orig


def test_import_stays_lazy_at_module_import_time():
    """Regression: importing api.main must not import worker.tasks.

    The round-39 fix warms the import at startup (lifespan hook),
    not at module import time — a top-level import would put the
    ~0.5s Celery import on every `import api.main`. Checked in a
    subprocess so this process's own already-imported worker.tasks
    cannot mask it."""
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, r'__WAT_DIR__'); "
         "import api.main; print('worker.tasks' in sys.modules)"],
        cwd=WAT_DIR, capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "False"


def test_startup_hook_calls_warmup(monkeypatch):
    """Entering the app's lifespan (what uvicorn does before serving)
    calls _warm_worker_import exactly once."""
    calls = []
    monkeypatch.setattr(api_main, "_warm_worker_import", lambda: calls.append(True))
    with TestClient(api_main.app):
        pass
    assert calls == [True]


def test_warmup_runs_in_background_and_imports(monkeypatch):
    """_warm_worker_import returns at once (the import runs in the
    background thread) and the thread then lands worker.tasks in
    sys.modules. The import is slowed to 1.0s so "returns at once"
    is measurable: the call must return in well under the delay."""
    monkeypatch.setattr(api_main, "_worker_import_thread", None)
    with _evicted_worker_tasks(_SlowImport(delay=1.0)):
        started = time.monotonic()
        t = api_main._warm_worker_import()
        assert time.monotonic() - started < 0.5, "warm-up blocked the caller"
        assert "worker.tasks" not in sys.modules, "import finished before the call returned"
        t.join(timeout=10)
        assert not t.is_alive()
        assert "worker.tasks" in sys.modules


def test_warmup_only_starts_once(monkeypatch):
    """A repeat call returns the already-started thread instead of
    importing the module twice over."""
    monkeypatch.setattr(api_main, "_worker_import_thread", None)
    t1 = api_main._warm_worker_import()
    t2 = api_main._warm_worker_import()
    assert t1 is t2
    t1.join(timeout=10)


def test_warmup_failure_never_breaks_startup(monkeypatch):
    """A broken worker.tasks must not break API startup: the warm-up
    thread swallows the import error and health() keeps its lazy
    import (and reports "error") as before."""
    monkeypatch.setattr(api_main, "_worker_import_thread", None)
    with _evicted_worker_tasks(_FailingImport()):
        t = api_main._warm_worker_import()  # must not raise
        t.join(timeout=10)
        assert not t.is_alive()
        assert "worker.tasks" not in sys.modules


# End-to-end slow-import scenario, run in a subprocess (see the module
# docstring for why): the DB session and the Redis client are faked,
# the worker is faked by patching the re-imported module's celery_app,
# and the worker.tasks import is slowed by 1.0s on top of the real
# ~0.5s import, against a 0.5s health budget — so a call that pays
# the import misses the budget and one that does not answers "ok".
_SUBPROCESS_SCRIPT = r'''
import json
import sys
import time
sys.path.insert(0, r"__WAT_DIR__")
import api.main as m


class _FakeSession:
    def execute(self, stmt):
        return [(1,)]

    def close(self):
        pass


m.SessionLocal = lambda: _FakeSession()


class _FakeClient:
    def ping(self):
        return True

    def close(self):
        pass


class _FakeRedis:
    @staticmethod
    def from_url(url, **kw):
        return _FakeClient()


m.redis = type("FakeRedisModule", (), {"Redis": _FakeRedis})()


class _FakeControl:
    def ping(self, timeout=None):
        return [{"worker@test": {"ok": "pong"}}]


class _FakeResult:
    def get(self, timeout=None):
        return {"ok": True, "ts": "2026-12-03T00:00:00+00:00"}


class _FakeApp:
    control = _FakeControl()

    def send_task(self, name, *args, **kwargs):
        return _FakeResult()


class _SlowImport:
    def find_spec(self, name, path=None, target=None):
        if name == "worker.tasks":
            time.sleep(1.0)
        return None


sys.meta_path.insert(0, _SlowImport())
sys.modules.pop("worker.tasks", None)
m.HEALTH_WORKER_TIMEOUT_S = 0.5
if sys.argv[1] == "warm":
    t = m._warm_worker_import()
    t.join(timeout=10)
    assert "worker.tasks" in sys.modules, "warm-up did not import worker.tasks"
    sys.modules["worker.tasks"].celery_app = _FakeApp()
t0 = time.monotonic()
r = m.health()
el = time.monotonic() - t0
body = r if isinstance(r, dict) else json.loads(r.body)
print(json.dumps({"elapsed": el, "body": body}))
'''


def _run_slow_import_scenario(mode):
    script = _SUBPROCESS_SCRIPT.replace("__WAT_DIR__", str(WAT_DIR))
    r = subprocess.run(
        [sys.executable, "-c", script, mode],
        cwd=WAT_DIR, capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip())


def test_first_health_call_after_warmup_is_ok_with_slow_import():
    """The fix: with the import warmed before the first request, a
    slow (1.0s + real ~0.5s) worker.tasks import no longer comes out
    of the health call's 0.5s budget — the call answers "worker":
    "ok" fast, against a live (faked) worker."""
    out = _run_slow_import_scenario("warm")
    assert out["body"] == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert out["elapsed"] < 1.5, f"took {out['elapsed']:.2f}s — the call still paid the import"


def test_first_health_call_without_warmup_reports_error_with_slow_import():
    """The mechanism, as the control: with no warm-up, the same slow
    import inside the ping thread misses the 0.5s join and the first
    call reports "worker": "error" even though the worker is alive —
    while the call itself still answers in ~2s (bounded joins, never
    a hang). This is what the warm-up in the test above fixes."""
    out = _run_slow_import_scenario("cold")
    assert out["body"] == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}
    assert out["elapsed"] < 3.0, f"took {out['elapsed']:.2f}s — the endpoint hung past its bound"
