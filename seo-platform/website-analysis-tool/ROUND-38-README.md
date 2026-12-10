# Round 38 — slow-ping test de-flake + health-probe TTL cache

Two follow-ups from round 37, both in the `/api/health` area. Ran
sequentially, one worker at a time. No transient failures this round.

## 1. Slow-ping test de-flake (test-only)

`tests/test_p3_12_health_worker_tasks.py` only. `api/main.py` was not
touched for this item.

The round-37 test `test_health_slow_ping_fast_probe_is_ok` asserted a
fake ping answering at 1.9s of the 2.0s `HEALTH_WORKER_TIMEOUT_S`
budget, leaving only ~0.1s for thread-start overhead before the join
missed it and the test flaked to `"error"`. That is a test-construction
problem, not a code problem: `api/main.py` joins the ping thread with
exactly the 2.0s timeout, and the 2.0s production budget is unchanged.

The fix: the fake Celery app's `"slow"` ping behaviour now sleeps
1.5s instead of 1.9s (same 2.0s budget, so margin grows from ~0.1s to
0.5s). The probe still answers at 0.5s, so the ping is still 3x slower
than the probe and the test still proves the round-37 point: the probe
wins even when the ping is pathologically slow. Assertions unchanged:
200, `{"ok": true, "db": "ok", "redis": "ok", "worker": "ok",
"worker_tasks": "ok"}`, elapsed < 2.5s, `send_calls ==
["health_probe"]`. The margin rationale is documented in three places:
the inline comment at the `time.sleep(1.5)` call, the
`_fake_celery_app` docstring, and the test's own docstring (which now
also says the sequential round-36 order would have left ~0.5s for the
probe's 0.5s answer, rather than the old ~0.1s claim). The `"slow"`
behaviours are local to this file and used only by this test
(confirmed by grep), so no other test was affected. One deliberate
leftover: the module docstring's line 16 still says 1.9s — it
describes the original round-37 scenario that motivated the parallel
ping/probe design, i.e. history, not the current fake timing.

## 2. Probe-result TTL cache (health-probe pile-up bounded)

`api/main.py` (health endpoint only) + the health test files.

Round 37's parallel dispatch queues one tiny no-op `health_probe`
task per health call even when no worker answers the ping, so a
frequent health monitor against a dead broker piles one task per call
into the queue until the broker recovers or the queue is purged.
Now bounded: a module-level in-memory cache for the `worker_tasks`
result only.

- New constant `HEALTH_PROBE_CACHE_TTL_S = 10` and module-level
  `_worker_tasks_cache = {"value": None, "at": 0.0}`.
- In `_worker_tasks_status()`: a call inside the TTL returns the
  cached `worker_tasks` value with no new probe dispatch; on a miss
  or expiry it dispatches exactly as before (round-37 parallel
  dispatch, shared 2.0s deadline) and stores the decided result with
  the current monotonic time. The timestamp is absolute, not refreshed
  on a hit, so a monitor polling faster than the TTL cannot keep a
  stale value alive forever.
- Only the probe dispatch is cached. The DB, Redis, and worker pings
  still run live on every call, so `db`, `redis`, and `worker` stay
  fresh. Response shape `{"ok", "db", "redis", "worker",
  "worker_tasks"}` and the status rule (503 only when the DB is down)
  are unchanged, and the ~2s worst case is unchanged.
- `not_configured` is cached too, and the blank-broker check runs
  before the cache lookup, so a blank-broker call never dispatches
  and never returns a stale cached `ok`/`error`.
- The staleness trade-off is documented in a comment and in the
  docstring: a cached `"ok"` can mask a worker that died up to 10s
  ago, and a cached `"error"` can hide a recovery for up to 10s; 10s
  is short enough for a health endpoint. The cache is per-process, no
  shared state, no new dependency.
- New test-only helper `_reset_worker_tasks_cache()`. The module-level
  cache leaks across tests, and every health file asserts exact
  `worker_tasks` values, so each of the five health test files'
  `client` fixture now calls it first (`test_p3_12_health_db.py`,
  `test_p3_12_health_parallel.py`, `test_p3_12_health_redis.py`,
  `test_p3_12_health_worker.py`, `test_p3_12_health_worker_tasks.py`).
  No other test file calls `/api/health` (verified by grep).

`tests/test_p3_12_health_worker_tasks.py`: 7 new tests (9 -> 16) —
second call within the TTL dispatches no second probe (`send_calls`
stays at 1) and returns the same value; re-probe after expiry (cache
timestamp aged past the TTL, no 10s sleep in the test); TTL patched to
0 never reuses; cached `"error"` reused within the TTL then re-probed
after expiry (recovery-masking trade-off documented in the test);
`not_configured` cached over two blank-broker calls with zero
dispatches; blank broker never returns a cached `"ok"`; ping still
runs live (second call reports `worker: error` live while
`worker_tasks` returns the cached `"ok"`).

## Tests

- Health files only: **37 passed** (was 30, +7 new).
- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1235 passed, 4 skipped** (round 37 was 1228/4; +7 new tests,
  matches exactly). The slow-ping test run 3 extra times in isolation
  by its worker: passed 3/3.
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 911-916). No key values anywhere.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker`. No migration, no dashboard change, no
`wat-beat` change.

## Honest limits

- Mocked/synthetic tests only: no live Redis, Celery worker,
  Postgres, API call, or crawl. The 0.5s slow-ping margin is a
  judgement call, not a proof: on an extremely loaded machine a 1.5s
  ping plus thread-start overhead could still in principle miss the
  2.0s join, but 0.5s of headroom is 5x the old margin and the test
  now passes repeatedly.
- The TTL bound is per API process: with N API processes behind a
  load balancer, up to N probes per 10s can still be queued. The
  cache is in-memory only, so a process restart starts uncached. Two
  concurrent health calls that both miss the cache at the same instant
  can each dispatch one probe (no lock); the pile-up is bounded, not
  strictly one task per 10s under concurrency.
- The 10s staleness is real and pinned by tests: within the TTL,
  `worker_tasks: ok` can sit next to a live `worker: error`, and a
  recovered worker can still show `error` for up to 10s.
- DB tests skipped via `SKIP_DB_TESTS=1` per loop discipline; backend
  PHP tests not run (out of scope).
