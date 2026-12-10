"""P3-12 follow-up (round 36): /api/health also proves the worker
consumes tasks and the result backend works.

The round-35 control.ping only proved a worker *process* answers
pings — a worker stuck inside a long task still answers, and the ping
says nothing about the result backend. health() now also dispatches
the tiny health_probe task (worker/tasks.py: no DB, no crawl, no side
effects) and waits for its result, reported as "worker_tasks": "ok" /
"error" / "not_configured".

Status rule, as for Redis/worker: "ok" is false (503) only when the
DB is down. A failed probe is "worker_tasks": "error" with a 200.
(Round 37) The probe is dispatched immediately, in parallel with
the ping — it no longer waits for the ping outcome first. Round
36's sequential order had a shared-deadline trade-off: a ping that
answers "ok" pathologically slowly (1.9s of the 2s budget) left the
probe almost no wait time, so it could report "error" even though
the worker was alive. Now the probe gets the whole budget, and the
ping outcome only decides how its result is reported: a failed /
hung ping means "worker_tasks": "error" with the probe result
ignored — but the probe WAS dispatched (one tiny no-op task per
health call is the cost). An empty broker URL is "not_configured",
not an error, and nothing is dispatched in that case. The probe
shares the worker ping's deadline, so the ping + probe pair
together still cost at most one 2s budget and the endpoint answers
in ~2s even when everything hangs.

Everything is mocked: no live Redis, no live Postgres, no live Celery
worker, no live crawl. The broker client is faked by patching
api.main.redis, the DB session by patching api.main.SessionLocal, and
the worker by patching worker.tasks.celery_app with a fake whose
control.ping() answers and whose send_task() returns a result that
answers, times out, raises, or hangs.

(Round 38) The probe result is cached for HEALTH_PROBE_CACHE_TTL_S
(10s) in a module-level dict, so a second health call inside the TTL
dispatches no new probe task — that bounds the round-37 pile-up (one
tiny task per call against a dead broker) to one task per 10s per
process. Only the probe dispatch is cached: the ping still runs live
on every call, so "worker" stays fresh. The cache is cleared in the
fixture below (api_main._reset_worker_tasks_cache), or one test's
worker_tasks value would leak into the next. Expiry is tested by
ageing the cached timestamp / patching the TTL, never by sleeping 10s.

(Round 40) The cache is now strict under concurrency: the first
caller that misses becomes the probe's leader and later callers
that find a probe in flight wait on the leader's event and reuse
its result instead of dispatching their own, so concurrent health
calls that all miss dispatch exactly one probe between them. The
lock guards only the cheap cache check-and-store and the leader
election, never the dispatch or the wait, so health calls never
serialise on the probe. A follower whose leader still has not
published by its own shared deadline falls back to "error"
without dispatching and without caching. The new tests use real
threads + a slow fake probe (no sleeps longer than the test
needs); the stuck-probe test plants an in-flight marker whose
event is never set, the way a leader delayed past its own
deadline would look.

(Round 41) Verified, NOT built: a shared (Redis) probe cache would
make the one-task-per-10s bound strict across processes, but every
shipped deployment runs exactly one API process — wat/docker-compose.yml
has a single `api` service with no `replicas:` and plain
`uvicorn api.main:app` (no `--workers`), the full-platform compose's
`wat-api` is the same single service, and the README documents only
`uvicorn api.main:app --port 8000` / `docker compose up --build` — so
N=1 in practice and the per-process bound already IS the global bound.
A shared cache would save zero probes while adding a cross-process
leader election (a Redis SET NX lease plus a result key, with a
leader crash leaving the lease blocking followers, and followers
polling Redis for the leader's result inside the 2s budget), extra
Redis round trips on a health path that already pings Redis live per
call, and a wider staleness blast radius (one process's cached "error"
masking recovery for the others) — for a saving of at most (N-1)
tiny no-op health_probe tasks per 10s, each consumed instantly by
the worker. The `redis` package is already there (api/main.py imports
it for _redis_status, redis==5.2.1 in requirements.txt), so no new
dependency would have been needed; the blocker is not the dependency,
it is that there is no second process to share with. If the API is
ever scaled to N>1 processes behind a load balancer, revisit the
shared cache then — test_health_deployment_is_single_api_process
below fails loudly on exactly that change. The tests added in round
41 pin the current per-process behaviour instead: a fresh process
dispatches its own probe, and the probe cache makes no Redis call.

(Round 49) Verify-first on the 10s staleness window: the TTL now
depends on whether the cached probe round-tripped, not on the
value. Measured before any edit (scratch, since deleted): 10
simultaneous health calls dispatch exactly 1 probe; against a dead
worker, 5 polls 3s apart dispatch 1 probe at TTL 10 but 5 at TTL 2
— so candidate (a), shortening the ERROR ttl, would weaken the
pile-up bound 5x: in the outage state the cached value IS "error",
so the error TTL is what stops the pile-up, not the ok TTL. The
free narrowing is the other direction: a probe that round-tripped
was consumed, so its entry re-probes after the short TTL (2s, one
probe budget) — a cached "ok" masks a death for at most ~2s, and a
ping-gated "error" whose probe round-tripped re-probes after 2s
too; only a genuinely failed probe keeps the full 10s, so a
recovery is still masked for up to 10s — that is the price of the
bound, kept on purpose, and the moment a re-probe fails its entry
flips to the 10s TTL. The new tests pin both tiers (short-TTL
re-probe for ok and for ping-gated error, full-TTL hold for a
failed probe, death noticed within the short TTL, recovery still
masked for the full TTL), the 10-thread concurrency bound, and
the error-TTL rate law that rejects candidate (a).
"""
import sys
import threading
import time
from datetime import datetime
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


class _FakeProbeResult:
    """Stands in for the AsyncResult of the health_probe task."""

    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour

    def get(self, timeout=None):
        if self.behaviour == "timeout":
            # Like Celery's AsyncResult.get: wait out the timeout, then raise.
            time.sleep(timeout if timeout is not None else 0.2)
            raise TimeoutError("result not ready")
        if self.behaviour == "hang":
            time.sleep(30)
        if self.behaviour == "raise":
            raise RuntimeError("task failed on the worker")
        if self.behaviour == "slow":
            # Round 37: the probe answers fast (0.5s) while the ping
            # is pathologically slow — the probe must still be "ok".
            time.sleep(0.5)
        return {"ok": True, "ts": "2026-12-03T00:00:00+00:00"}


def _fake_celery_app(ping_behaviour="ok", probe_behaviour="ok", send_calls=None):
    """Stands in for worker.tasks.celery_app. Ping behaviours: "ok"
    (one reply), "raise" (broker unreachable), "hang" (never returns),
    "slow" (round 37: answers "ok" pathologically slowly; round 38:
    at 1.5s of the 2s budget, leaving 0.5s of margin for
    thread-start overhead instead of the ~0.1s that 1.9s left),
    "fail_once" (round 43: the first ping() call raises, later ones
    answer — so two concurrent health calls see disagreeing ping
    outcomes; the counter is lock-guarded because the two pings
    run on different threads and a bare append + len check could
    let both calls see a count of 2 and neither fail).
    Probe behaviours: "ok" (result arrives), "timeout" (get() waits
    out its timeout then raises), "hang" (get() never returns),
    "raise" (the task itself failed), "slow" (round 37: result
    arrives after 0.5s)."""

    _ping_lock = threading.Lock()
    _ping_calls = []

    class _Control:
        def ping(self, timeout=None):
            if ping_behaviour == "fail_once":
                with _ping_lock:
                    _ping_calls.append(1)
                    first = len(_ping_calls) == 1
                if first:
                    raise ConnectionError("broker unreachable")
                return [{"worker@test": {"ok": "pong"}}]
            if ping_behaviour == "raise":
                raise ConnectionError("broker unreachable")
            if ping_behaviour == "hang":
                time.sleep(30)
            if ping_behaviour == "slow":
                # Round 37: answers "ok" pathologically slowly, but
                # still in time. Round 38: 1.5s of the default 2s
                # budget, not 1.9s — 1.9s left only ~0.1s of margin
                # for thread-start overhead, so on a heavily loaded
                # machine the ping thread could miss the 2.0s join
                # and the test flaked to "error". 1.5s leaves 0.5s
                # of margin and is still 3x the probe's 0.5s, so the
                # test still proves the round-37 point.
                time.sleep(1.5)
            return [{"worker@test": {"ok": "pong"}}]

    class _App:
        control = _Control()

        def send_task(self, name, *args, **kwargs):
            if send_calls is not None:
                send_calls.append(name)
            return _FakeProbeResult(probe_behaviour)

    return _App()


def _patch_worker(monkeypatch, ping_behaviour="ok", probe_behaviour="ok", send_calls=None):
    monkeypatch.setattr(
        worker_tasks, "celery_app",
        _fake_celery_app(ping_behaviour, probe_behaviour, send_calls),
    )


@pytest.fixture
def client(monkeypatch):
    # Round 38: clear the probe-result cache so no earlier test's
    # worker_tasks value leaks into this one. Round 40: the same
    # reset also clears the in-flight marker, so no earlier test's
    # probe leaks into this one either.
    api_main._reset_worker_tasks_cache()
    _patch_session(monkeypatch, "ok")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("ok"))
    _patch_worker(monkeypatch, "ok", "ok")
    app = FastAPI()
    app.add_api_route("/api/health", api_main.health, methods=["GET"])
    return TestClient(app)


def test_health_probe_task_returns_ok():
    """The probe task itself: no DB, no crawl, just {"ok", "ts"}."""
    result = worker_tasks.health_probe.run()
    assert result["ok"] is True
    datetime.fromisoformat(result["ts"])  # raises if not a UTC ISO timestamp


def test_health_worker_tasks_ok(client, monkeypatch):
    """Probe result arrives -> 200, "worker_tasks": "ok", and the
    health_probe task was actually dispatched."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_worker_tasks_timeout_still_200(client, monkeypatch):
    """Probe result never arrives -> "worker_tasks": "error" but still 200."""
    _patch_worker(monkeypatch, "ok", "timeout")
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    started = time.monotonic()
    r = client.get("/api/health")
    assert time.monotonic() - started < 5
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "error"}


def test_health_worker_tasks_failed_result_is_error(client, monkeypatch):
    """Probe task itself failed on the worker -> "worker_tasks": "error"."""
    _patch_worker(monkeypatch, "ok", "raise")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "error"}


def test_health_worker_tasks_dispatched_but_ignored_when_ping_fails(client, monkeypatch):
    """Worker ping already failed -> the probe IS dispatched now
    (round 37: parallel with the ping, no waiting for its outcome),
    but its result is ignored and "worker_tasks" is "error" — a
    probe "ok" would prove nothing when no worker answered the ping.
    The cost is one tiny no-op task queued into a dead broker."""
    send_calls = []
    _patch_worker(monkeypatch, "raise", "ok", send_calls)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}
    assert send_calls == ["health_probe"]


def test_health_slow_ping_fast_probe_is_ok(client, monkeypatch):
    """Round 37 — the fixed trade-off: the ping answers "ok"
    pathologically slowly (1.5s of the default 2s budget — round 38
    moved it down from 1.9s, which left only ~0.1s of margin for
    thread-start overhead and could flake to "error" on a heavily
    loaded machine; 1.5s leaves 0.5s of margin and is still 3x the
    probe's 0.5s, so the test still proves the point) while the probe
    answers fast (0.5s). Under round 36's sequential order the probe
    would have had ~0.5s left for its 0.5s answer and could still
    report "error"; dispatched in parallel it gets the whole budget,
    so "worker_tasks" is "ok". The whole call still answers in ~2s."""
    send_calls = []
    _patch_worker(monkeypatch, "slow", "slow", send_calls)
    started = time.monotonic()
    r = client.get("/api/health")
    elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"took {elapsed:.2f}s — ping + probe did not share one budget"
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_worker_tasks_not_configured(client, monkeypatch):
    """Empty broker URL -> "not_configured", and no probe is dispatched."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    monkeypatch.setattr(api_main.settings, "redis_url", "")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "db": "ok", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
    assert send_calls == []


def test_health_db_down_probe_failing_is_503(client, monkeypatch):
    """DB down + probe failing -> 503, with the worker_tasks field present."""
    _patch_session(monkeypatch, "raise")
    _patch_worker(monkeypatch, "ok", "timeout")
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "ok", "worker": "ok", "worker_tasks": "error"}


def test_health_all_hang_answers_within_one_timeout(client, monkeypatch):
    """DB + Redis + worker ping all hanging still answers in ~1 timeout.

    The probe IS dispatched here now (round 37: in parallel with the
    ping, even though the ping never answers), but its hung get()
    shares the same deadline, so the ping + probe pair costs one
    budget, not two: with all timeouts at 1.0s, a sequential
    implementation would take ~4.0s; the < 2.5s bound only passes if
    the pings actually overlap and the probe shares the ping's
    deadline.
    """
    _patch_session(monkeypatch, "hang")
    monkeypatch.setattr(api_main, "redis", _fake_redis_module("hang"))
    send_calls = []
    _patch_worker(monkeypatch, "hang", "hang", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_DB_TIMEOUT_S", 1.0)
    monkeypatch.setattr(api_main, "HEALTH_REDIS_TIMEOUT_S", 1.0)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 1.0)
    started = time.monotonic()
    r = client.get("/api/health")
    elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"took {elapsed:.2f}s — pings did not run concurrently"
    assert r.status_code == 503
    assert r.json() == {"ok": False, "db": "error", "redis": "error", "worker": "error", "worker_tasks": "error"}
    assert send_calls == ["health_probe"]


def _age_probe_cache():
    """Pretend the cached probe result is older than the TTL, without
    sleeping 10s: move its stored timestamp back past the TTL."""
    api_main._worker_tasks_cache["at"] = (
        time.monotonic() - api_main.HEALTH_PROBE_CACHE_TTL_S - 1
    )


def _age_probe_cache_short():
    """Round 49 — pretend the cached probe result is older than the
    short (consumed-probe) TTL but younger than the long TTL: move
    its stored timestamp back past HEALTH_PROBE_CACHE_TTL_CONSUMED_S
    (2s), not past HEALTH_PROBE_CACHE_TTL_S (10s). An entry whose
    probe round-tripped expires at this age; an entry whose probe
    failed does not."""
    api_main._worker_tasks_cache["at"] = (
        time.monotonic() - api_main.HEALTH_PROBE_CACHE_TTL_CONSUMED_S - 1
    )


def test_health_worker_tasks_cached_within_ttl_no_second_dispatch(client, monkeypatch):
    """Round 38 — the pile-up bound: a second health call inside the
    TTL returns the same "worker_tasks" value without dispatching
    a second probe task, so a monitor polling every second queues at
    most one probe per 10s instead of one per call. (Round 49: the
    cached "ok" here is a round-tripped probe, so its TTL is the
    short 2s one — the immediate second call is inside either TTL.)"""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.status_code == 200
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_worker_tasks_reprobed_after_ttl_expiry(client, monkeypatch):
    """Round 38 — after the TTL expires the next call dispatches a
    fresh probe instead of reusing the cached value. Expiry is
    simulated by ageing the cached timestamp, not by sleeping 10s."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    _age_probe_cache()
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_worker_tasks_zero_ttl_never_reuses(client, monkeypatch):
    """Round 38 — the TTL itself governs reuse: with the TTL patched
    to 0, even an immediately repeated call dispatches again.
    (Round 49: there are two TTLs now, so both are patched to 0 —
    patching only the long one would still let a round-tripped
    probe's entry reuse for the short TTL.)"""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_PROBE_CACHE_TTL_S", 0)
    monkeypatch.setattr(api_main, "HEALTH_PROBE_CACHE_TTL_CONSUMED_S", 0)
    client.get("/api/health")
    assert send_calls == ["health_probe"]
    client.get("/api/health")
    assert send_calls == ["health_probe", "health_probe"]


def test_health_worker_tasks_cached_error_reused_then_reprobed(client, monkeypatch):
    """Round 38 — a cached "error" is reused inside the TTL and only
    re-probed after expiry. (Round 49: this error is ping-gated —
    the ping failed but the probe round-tripped — so its TTL is now
    the short 2s one, not 10s; the test still passes because it ages
    the entry 11s. The 10s recovery-masking for a genuinely failed
    probe is pinned by
    test_health_recovery_still_masked_for_full_ttl instead.)"""
    send_calls = []
    _patch_worker(monkeypatch, "raise", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}
    assert send_calls == ["health_probe"]
    r2 = client.get("/api/health")
    assert r2.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _age_probe_cache()
    r3 = client.get("/api/health")
    assert r3.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_worker_tasks_not_configured_cached_never_dispatches(client, monkeypatch):
    """Round 38 — "not_configured" is cached too: two blank-broker
    calls dispatch nothing at all."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    monkeypatch.setattr(api_main.settings, "redis_url", "")
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "not_configured"
    assert send_calls == []
    r2 = client.get("/api/health")
    assert r2.json() == {"ok": True, "db": "ok", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
    assert send_calls == []


def test_health_blank_broker_never_returns_cached_ok(client, monkeypatch):
    """Round 38 — a blank-broker call never dispatches and never
    returns a stale cached value: an "ok" cached while the broker
    was configured is not served once the broker URL is blank."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    monkeypatch.setattr(api_main.settings, "redis_url", "")
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json() == {"ok": True, "db": "ok", "redis": "not_configured", "worker": "not_configured", "worker_tasks": "not_configured"}
    assert send_calls == ["health_probe"]


def test_health_worker_tasks_cached_but_ping_still_live(client, monkeypatch):
    """Round 38 — only the probe dispatch is cached, not the ping:
    after the worker dies, the next call inside the TTL still
    reports "worker": "error" live while "worker_tasks" returns
    the cached "ok" (the documented staleness trade-off: a cached
    "ok" can mask a worker that died up to the short TTL (2s) ago —
    round 49 narrowed this from 10s, because a round-tripped probe
    was consumed; see test_health_dead_worker_noticed_within_short_ttl
    for the window's far end)."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]
    _patch_worker(monkeypatch, "raise", "ok", send_calls)
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_concurrent_calls_dispatch_one_probe(client, monkeypatch):
    """Round 40: two health calls that both miss the cache at the same
    instant dispatch exactly one probe between them. Real threads,
    started together off a barrier, against the slow (0.5s) fake
    probe, so the second call lands while the first probe is still
    running; the second reuses the first call's result instead of
    dispatching its own. No sleep longer than the test needs: the
    only waits are the barrier and the probe's own 0.5s. The calls
    go through api_main.health() directly (TestClient is not safe
    to share across threads); the client fixture is still used for
    its patching + cache reset. Either arrival order passes: if the
    second call lands after the leader finished, it hits the cache,
    which is the same one-dispatch outcome."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "slow", send_calls)
    barrier = threading.Barrier(2, timeout=5)
    results = [None, None]

    def _run(i):
        barrier.wait(timeout=5)
        started = time.monotonic()
        results[i] = (api_main.health(), time.monotonic() - started)

    threads = [threading.Thread(target=_run, args=(i,), daemon=True) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert all(r is not None for r in results), "a health thread did not finish"
    for out, elapsed in results:
        assert elapsed < 2.5, f"took {elapsed:.2f}s, health calls serialised on the probe"
        assert out == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_second_call_while_probe_in_flight_reuses_result(client, monkeypatch):
    """Round 40: a call arriving while a probe is already in flight
    reuses the first call's result: it dispatches nothing of its own
    and still reports "worker_tasks": "ok". The leader runs in a
    thread against the slow (0.5s) fake probe; the second call starts
    as soon as the dispatch is observed (poll, no fixed sleep), so it
    lands inside the probe's wait. The > 0.1s lower bound on the
    second call proves it waited on the in-flight probe rather than
    on a finished cache entry (a cache hit would answer in ~0s)."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "slow", send_calls)
    leader_out = {}

    def _leader():
        leader_out["r"] = api_main.health()

    t = threading.Thread(target=_leader, daemon=True)
    t.start()
    poll_deadline = time.monotonic() + 5
    while not send_calls and time.monotonic() < poll_deadline:
        time.sleep(0.01)
    assert send_calls == ["health_probe"], "leader did not dispatch"
    started = time.monotonic()
    r2 = api_main.health()
    elapsed = time.monotonic() - started
    t.join(timeout=10)
    assert leader_out["r"] == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert r2 == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert elapsed < 2.5, f"took {elapsed:.2f}s"
    assert elapsed > 0.1, f"took {elapsed:.2f}s, second call did not wait on the in-flight probe"
    assert send_calls == ["health_probe"]


def test_health_stuck_in_flight_falls_back_within_deadline(client, monkeypatch):
    """Round 40: a probe that never publishes never blocks a later
    call past the shared deadline. The stuck marker is planted
    directly (an in-flight entry whose event is never set), the way
    a leader thread delayed past its own deadline would look: the
    follower waits only until its deadline, then falls back to
    "error" without dispatching and without caching. The planted
    marker is cleared in a finally, and the next call after that
    dispatches a fresh probe and reports "ok", proving the fallback
    did not poison the cache."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    stuck = {"event": threading.Event(), "result": None}
    try:
        with api_main._worker_tasks_lock:
            api_main._worker_tasks_in_flight = stuck
        started = time.monotonic()
        r = client.get("/api/health")
        elapsed = time.monotonic() - started
        assert elapsed < 1.5, f"took {elapsed:.2f}s, stuck probe blocked past the deadline"
        assert r.status_code == 200
        assert r.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "error"}
        assert send_calls == []
    finally:
        api_main._reset_worker_tasks_cache()
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]

def _counting_redis_module(calls):
    """Fake redis module that records every Redis.from_url() call."""

    class _Redis:
        @staticmethod
        def from_url(url, **kwargs):
            calls.append(url)
            return _FakeRedisClient("ok")

    return type("CountingFakeRedisModule", (), {"Redis": _Redis})()


def test_health_two_fresh_processes_each_dispatch_one_probe(client, monkeypatch):
    """Round 41 — the per-process bound, pinned: the TTL cache is
    in-process only, so a second API process with a fresh (empty)
    cache dispatches its own probe even inside the first process's
    TTL. Two calls in one process dispatch one probe (round 38);
    the same two calls across two fresh processes dispatch two —
    N processes behind a load balancer queue up to N probes per
    10s. That is the documented limit, and it is a non-problem
    while the deployment runs one API process (see
    test_health_deployment_is_single_api_process): the saving a
    shared cache would buy there is zero probes. The reset between
    the calls stands in for the second process's fresh module
    state (empty cache, no in-flight marker)."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.status_code == 200
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    # Second process: fresh module state, same TTL window.
    api_main._reset_worker_tasks_cache()
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_probe_cache_is_in_process_only_no_extra_redis_calls(client, monkeypatch):
    """Round 41 — the probe cache makes no Redis call at all: it is
    the module-level dict, not a shared key. Counting
    Redis.from_url() calls shows exactly one per health call — the
    live _redis_status() ping, which still runs on every call —
    on both the first call (probe dispatched) and the second call
    inside the TTL (probe served from the in-process cache). A
    Redis-backed shared cache would add at least a GET + SET NX
    per call on top of the ping."""
    redis_calls = []
    monkeypatch.setattr(api_main, "redis", _counting_redis_module(redis_calls))
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.status_code == 200
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    assert len(redis_calls) == 1, f"{len(redis_calls)} Redis clients, expected 1 (the ping)"
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    assert len(redis_calls) == 2, f"{len(redis_calls)} Redis clients, expected 2 (one ping per call)"


def test_health_deployment_is_single_api_process():
    """Round 41 — the premise the per-process bound rests on: the
    shipped compose runs exactly one API process, so the
    per-process one-task-per-10s bound already IS the global bound
    and a shared cache would save zero probes. This is a text
    check on the tree's own docker-compose.yml (single `api`
    service, no `replicas:`, plain `uvicorn api.main:app` with no
    `--workers`); the full-platform compose was checked the same
    way by hand (single `wat-api`, same uvicorn line, no
    `--workers`) but lives outside this tree so it is not asserted
    here. If this test ever fails because the API was scaled to
    N>1 processes, that is the trigger to revisit the shared
    (Redis) probe cache — do not just delete the test."""
    compose = (Path(__file__).resolve().parent.parent / "docker-compose.yml").read_text()
    assert "\n  api:\n" in compose, "no single api service in docker-compose.yml"
    assert "replicas:" not in compose, "api is scaled: revisit the shared probe cache"
    assert "--workers" not in compose, "api runs multiple workers: revisit the shared probe cache"
    assert "uvicorn api.main:app" in compose


def test_gate_probe_result_truth_table():
    """Round 43 — the single shared gate rule, pinned directly:
    only ping "ok" reports the probe result honestly; a failed or
    never-answered ping (None) reports "error" even when the probe
    round-tripped; "not_configured" passes through regardless of
    the probe outcome."""
    g = api_main._gate_probe_result
    assert g(True, "ok") == "ok"
    assert g(False, "ok") == "error"
    assert g(True, "error") == "error"
    assert g(False, "error") == "error"
    assert g(True, None) == "error"
    assert g(False, None) == "error"
    assert g(True, "not_configured") == "not_configured"
    assert g(False, "not_configured") == "not_configured"


def test_health_follower_reuses_probe_not_leader_ping_failure(client, monkeypatch):
    """Round 43 — the fixed case (a): the leader's ping failed but
    the probe round-tripped, and the follower's own ping answered.
    Deterministic at the _worker_tasks_status level: the leader runs
    in a thread with its own worker_results dict preset to
    "error", the follower calls with its own dict preset to "ok",
    both against the slow (0.5s) fake probe, the follower starting
    as soon as the dispatch is observed so it lands mid-flight.
    Under round 40 the follower inherited the leader's gated
    "error"; now it re-applies the gate to the leader's raw probe
    outcome with its own ping and returns "ok". Exactly one probe
    is dispatched, and the TTL cache still holds the leader's
    gated "error" — the follower does not cache its own value."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "slow", send_calls)
    leader_results = {"worker": "error"}
    follower_results = {"worker": "ok"}
    deadline = time.monotonic() + 5
    leader_out = {}

    def _leader():
        leader_out["r"] = api_main._worker_tasks_status(leader_results, deadline)

    t = threading.Thread(target=_leader, daemon=True)
    t.start()
    poll_deadline = time.monotonic() + 5
    while not send_calls and time.monotonic() < poll_deadline:
        time.sleep(0.01)
    assert send_calls == ["health_probe"], "leader did not dispatch"
    follower_out = api_main._worker_tasks_status(follower_results, deadline)
    t.join(timeout=10)
    assert leader_out["r"] == "error"
    assert follower_out == "ok"
    assert send_calls == ["health_probe"]
    assert api_main._worker_tasks_cache["value"] == "error"


def test_health_follower_own_ping_failure_is_error(client, monkeypatch):
    """Round 43 — the fixed case (b), the mirror direction: the
    leader's ping answered and the probe round-tripped, but the
    follower's own ping failed. The follower must report "error",
    not inherit the leader's "ok" — a probe "ok" proves nothing
    about a live worker for a call whose own ping went
    unanswered. Same deterministic setup as the test above, with
    the per-call ping outcomes swapped."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "slow", send_calls)
    leader_results = {"worker": "ok"}
    follower_results = {"worker": "error"}
    deadline = time.monotonic() + 5
    leader_out = {}

    def _leader():
        leader_out["r"] = api_main._worker_tasks_status(leader_results, deadline)

    t = threading.Thread(target=_leader, daemon=True)
    t.start()
    poll_deadline = time.monotonic() + 5
    while not send_calls and time.monotonic() < poll_deadline:
        time.sleep(0.01)
    assert send_calls == ["health_probe"], "leader did not dispatch"
    follower_out = api_main._worker_tasks_status(follower_results, deadline)
    t.join(timeout=10)
    assert leader_out["r"] == "ok"
    assert follower_out == "error"
    assert send_calls == ["health_probe"]
    assert api_main._worker_tasks_cache["value"] == "ok"


def test_health_follower_gates_probe_with_own_ping(client, monkeypatch):
    """Round 43 — the same fix end to end through health(): two
    concurrent health calls whose pings disagree — one ping fails,
    the other answers — each report worker_tasks from their OWN
    ping outcome, not the leader's. The fake ping fails on its
    first call only ("fail_once"), so exactly one of the two calls
    sees worker "error"; whichever call that is, its worker_tasks
    must match (the probe answers "ok", so worker_tasks is "ok"
    exactly when the call's own worker ping is "ok"). Under round
    40 the follower inherited the leader's gated result, so one of
    the two calls would violate the invariant: a follower whose
    ping answered got the leader's "error", or a follower whose
    ping failed got the leader's "ok". Real threads off a barrier,
    like the round-40 concurrency test; the > 0.1s bound on both
    calls proves each waited on the in-flight probe (a cache hit
    would answer in ~0s)."""
    send_calls = []
    _patch_worker(monkeypatch, "fail_once", "slow", send_calls)
    barrier = threading.Barrier(2, timeout=5)
    results = [None, None]

    def _run(i):
        barrier.wait(timeout=5)
        started = time.monotonic()
        results[i] = (api_main.health(), time.monotonic() - started)

    threads = [threading.Thread(target=_run, args=(i,), daemon=True) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert all(r is not None for r in results), "a health thread did not finish"
    assert sorted(r["worker"] for r, _ in results) == ["error", "ok"], (
        f"expected exactly one failed ping, got {[r['worker'] for r, _ in results]}"
    )
    for out, elapsed in results:
        assert elapsed < 2.5, f"took {elapsed:.2f}s"
        assert elapsed > 0.1, f"took {elapsed:.2f}s, call did not wait on the in-flight probe"
        assert (out["worker_tasks"] == "ok") == (out["worker"] == "ok"), (
            f"worker_tasks {out['worker_tasks']} does not match own ping {out['worker']}"
        )
    assert send_calls == ["health_probe"]

# ---------------------------------------------------------------------------
# Round 49 — two-tier probe-cache TTL: short when the probe round-tripped
# (consumed), full 10s when it did not (the pile-up bound).
# ---------------------------------------------------------------------------


def test_probe_cache_ttl_short_when_probe_round_tripped():
    """Round 49 — the TTL rule itself, pinned directly: an entry whose
    probe round-tripped gets the short TTL (2s, one probe budget);
    an entry whose probe failed, and one where no probe was
    dispatched (not_configured, probe_ok None), get the full 10s."""
    ttl = api_main._probe_cache_ttl_s
    assert ttl(True) == api_main.HEALTH_PROBE_CACHE_TTL_CONSUMED_S == 2
    assert ttl(False) == api_main.HEALTH_PROBE_CACHE_TTL_S == 10
    assert ttl(None) == api_main.HEALTH_PROBE_CACHE_TTL_S == 10


def test_health_ten_concurrent_calls_dispatch_one_probe(client, monkeypatch):
    """Round 49 — the concurrency bound at scale, as the task asked
    to measure it: ten health calls started together off a barrier
    dispatch exactly one probe between them (round 40 proved this
    for two). Real threads calling api_main.health() directly
    (TestClient is not safe to share across threads) against the
    slow (0.5s) fake probe, so the later calls land while the first
    probe is still running and wait on it as followers; any call
    landing after the leader finished hits the cache, which is the
    same one-dispatch outcome."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "slow", send_calls)
    barrier = threading.Barrier(10, timeout=5)
    results = [None] * 10

    def _run(i):
        barrier.wait(timeout=5)
        started = time.monotonic()
        results[i] = (api_main.health(), time.monotonic() - started)

    threads = [threading.Thread(target=_run, args=(i,), daemon=True) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert all(r is not None for r in results), "a health thread did not finish"
    for out, elapsed in results:
        assert elapsed < 2.5, f"took {elapsed:.2f}s, health calls serialised on the probe"
        assert out == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]


def test_health_cached_ok_reprobed_after_short_ttl(client, monkeypatch):
    """Round 49 — the narrowed death-masking window, ok side: a
    cached "ok" (its probe round-tripped, so it was consumed) is
    re-probed after the short TTL, not held for 10s. The entry is
    aged 3s — past the 2s short TTL, inside the 10s long one — so
    under the old single-TTL code this second call would still be
    cached and dispatch nothing."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe"]
    assert api_main._worker_tasks_cache["probe_ok"] is True
    _age_probe_cache_short()
    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert r2.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_cached_ping_gated_error_reprobed_after_short_ttl(client, monkeypatch):
    """Round 49 — the narrowed window, ping-gated error side: the
    ping failed but the probe round-tripped, so the cached "error"
    is a ping artefact over a consumed probe, and it re-probes after
    the short TTL too. Same 3s ageing as the ok test: past the short
    TTL, inside the long one."""
    send_calls = []
    _patch_worker(monkeypatch, "raise", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    assert api_main._worker_tasks_cache["probe_ok"] is True
    r2 = client.get("/api/health")
    assert r2.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _age_probe_cache_short()
    r3 = client.get("/api/health")
    assert r3.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_cached_probe_failed_error_held_for_full_ttl(client, monkeypatch):
    """Round 49 — the bound, kept: an "error" whose probe genuinely
    failed (result timed out, ping answered) is held for the full
    10s. Aged 3s — past the short TTL — it is still cached and
    dispatches nothing; only after ageing past the full TTL does the
    next call re-probe. This is the half candidate (a) would have
    broken: shortening this TTL is what piles probes into a dead
    worker."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "timeout", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    assert api_main._worker_tasks_cache["probe_ok"] is False
    r2 = client.get("/api/health")
    assert r2.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _age_probe_cache_short()
    r3 = client.get("/api/health")
    assert r3.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _age_probe_cache()
    r4 = client.get("/api/health")
    assert r4.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_dead_worker_noticed_within_short_ttl(client, monkeypatch):
    """Round 49 — the narrowed death-masking window end to end: an
    "ok" is cached while the worker is alive; the worker then dies
    (ping fails and the probe times out). The next call immediately
    still reports the cached "ok" next to a live "worker": "error"
    — the mask is real but short — and once the entry is aged past
    the short TTL the next call re-probes and reports "error". Under
    the old single-TTL code the re-probe would wait the full 10s."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    r1 = client.get("/api/health")
    assert r1.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "ok", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]
    _patch_worker(monkeypatch, "raise", "timeout", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    r2 = client.get("/api/health")
    assert r2.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "ok"}
    assert send_calls == ["health_probe"]
    _age_probe_cache_short()
    r3 = client.get("/api/health")
    assert r3.json() == {"ok": True, "db": "ok", "redis": "ok", "worker": "error", "worker_tasks": "error"}
    assert send_calls == ["health_probe", "health_probe"]


def test_health_recovery_still_masked_for_full_ttl(client, monkeypatch):
    """Round 49 — the price of the bound, kept on purpose: a worker
    that died (probe timed out) and then recovered still reports
    "error" until the cached entry expires after the full 10s. Aged
    3s — past the short TTL — the recovered worker is still masked
    and no probe is dispatched; only after ageing past the full TTL
    does the next call re-probe and report "ok". Shortening this
    window is exactly what candidate (a) proposed, and the rate test
    below shows what it would cost."""
    send_calls = []
    _patch_worker(monkeypatch, "ok", "timeout", send_calls)
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    r1 = client.get("/api/health")
    assert r1.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _patch_worker(monkeypatch, "ok", "ok", send_calls)
    _age_probe_cache_short()
    r2 = client.get("/api/health")
    assert r2.json()["worker_tasks"] == "error"
    assert send_calls == ["health_probe"]
    _age_probe_cache()
    r3 = client.get("/api/health")
    assert r3.json()["worker_tasks"] == "ok"
    assert send_calls == ["health_probe", "health_probe"]


def test_health_error_ttl_is_the_pileup_bound(client, monkeypatch):
    """Round 49 — the measurement that rejects candidate (a),
    pinned as a regression test: the pile-up rate against a dead
    worker is one probe per long TTL, and it is the ERROR ttl that
    sets it. With the probe timing out, five polls aged 3s apart
    (a monitor polling every few seconds) dispatch exactly one
    probe at TTL 10 — the outage state is governed by the long TTL.
    With the long TTL patched to 2 (what candidate (a) proposed
    for cached "error"), the same five polls dispatch five probes:
    5x the pile-up rate for the same outage. Any future round that
    shortens the failed-probe TTL must reckon with this test."""
    _patch_worker(monkeypatch, "ok", "timeout", send_calls := [])
    monkeypatch.setattr(api_main, "HEALTH_WORKER_TIMEOUT_S", 0.2)
    for _ in range(5):
        r = client.get("/api/health")
        assert r.json()["worker_tasks"] == "error"
        _age_probe_cache_short()
    assert send_calls == ["health_probe"], (
        f"{len(send_calls)} probes for 5 polls at TTL 10, expected 1"
    )
    monkeypatch.setattr(api_main, "HEALTH_PROBE_CACHE_TTL_S", 2)
    api_main._reset_worker_tasks_cache()
    send_calls2 = []
    _patch_worker(monkeypatch, "ok", "timeout", send_calls2)
    for _ in range(5):
        r = client.get("/api/health")
        assert r.json()["worker_tasks"] == "error"
        _age_probe_cache_short()
    assert send_calls2 == ["health_probe"] * 5, (
        f"{len(send_calls2)} probes for 5 polls at TTL 2, expected 5"
    )
