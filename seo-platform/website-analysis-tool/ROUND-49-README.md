# Round 49 — probe-cache staleness window narrowed, verify-first

Two-tier probe-cache TTL: a cached result whose probe round-tripped
re-probes after 2s; a result whose probe did not round-trip keeps the
full 10s. The verify-first measurement corrected the task's framing
before anything was built.

## The measurement (before any edit)

Scratch tests (run, recorded, deleted — the permanent versions are
the tests below) against the current code, mocked, cache aged instead
of sleeping:

- M1, concurrency: 10 simultaneous health calls off a barrier
  dispatch exactly 1 probe. The round-40 leader/follower bound holds
  at N=10, not just N=2.
- M2a, error-state rate at TTL 10: against a dead worker (probe
  times out), 5 polls aged 3s apart dispatch exactly 1 probe — the
  pile-up bound is 1 per 10s.
- M2b, candidate (a) simulation: the same 5 polls with the TTL
  patched to 2 dispatch 5 probes. Candidate (a) — shorten the TTL
  only for cached "error" — weakens the pile-up bound 5x.
- M3, ok-state rate at TTL 2: against a live worker, 5 polls aged
  3s apart dispatch 5 probes, all "ok". The extra dispatches in the
  ok state are consumed, not queued.

The conclusion the measurements force: in the outage state the
cached value IS "error", so the ERROR ttl is what stops the pile-up,
not the ok ttl as the task framed it. Candidate (a) has it
backwards, and candidate (b) (lower the TTL overall) fails the same
way on its error half. The free narrowing is the inverse of (a):
shorten the TTL for entries whose probe round-tripped — a probe that
round-tripped was consumed by the worker, so re-probing soon cannot
pile tasks into a dead broker's queue, and the moment a re-probe
fails its entry flips to the 10s TTL. No other cheap narrowing was
found: the remaining 10s window is exactly the pile-up bound.

## The fix

`api/main.py` (health endpoint only) + 8 new tests in
`tests/test_p3_12_health_worker_tasks.py`.

- New constant `HEALTH_PROBE_CACHE_TTL_CONSUMED_S = 2` (one probe
  budget, `HEALTH_WORKER_TIMEOUT_S`). The long TTL
  `HEALTH_PROBE_CACHE_TTL_S = 10` is unchanged.
- The cache entry now stores `probe_ok` alongside `value` and `at`:
  whether the probe that produced the value round-tripped, or None
  when no probe was dispatched (`not_configured`). The leader's
  `finally` stores it, the blank-broker branch stores None (a
  previous entry may have stored True; a blank-broker entry must not
  inherit the short TTL), and `_reset_worker_tasks_cache()` clears
  it.
- New helper `_probe_cache_ttl_s(probe_ok)`: short TTL when the
  probe round-tripped, long TTL otherwise. The cache lookup calls
  it instead of reading `HEALTH_PROBE_CACHE_TTL_S` directly.
- Effect: a cached "ok" masks a dead worker for at most ~2s instead
  of ~10s; a ping-gated "error" whose probe round-tripped re-probes
  after 2s too; only a genuinely failed probe keeps the 10s, so a
  recovery is still masked for up to 10s — that is the price of the
  bound, kept on purpose. The DB, Redis and worker pings still run
  live on every call, so only `worker_tasks` carries any staleness
  at all. The leader/follower concurrency design, the one-probe-
  per-window bound, the ~2s worst case, the response shape, and the
  503-only-when-DB-down rule are all unchanged. No new dependency,
  no new process, no migration.

Two existing tests needed small updates for the new rule (behaviour
unchanged, docstrings corrected): `test_health_worker_tasks_zero_ttl_never_reuses`
now patches both TTLs to 0 (patching only the long one would still
let a round-tripped entry reuse for the short TTL);
`test_health_worker_tasks_cached_error_reused_then_reprobed` and
`test_health_worker_tasks_cached_but_ping_still_live` had docstrings
claiming a 10s window that is now 2s for the ping-gated error and
the cached "ok" — the 10s recovery-masking claim now lives on the
new test that pins it for a genuinely failed probe.

## Tests

- Full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1360 passed, 4 skipped** (round 48 was 1352/4; +8 new tests,
  matches exactly).
- New tests: `test_probe_cache_ttl_short_when_probe_round_tripped`
  (the TTL rule directly: True -> 2, False -> 10, None -> 10);
  `test_health_ten_concurrent_calls_dispatch_one_probe` (the
  task's asked-for concurrency measurement, now permanent: 10
  threads, one probe, all "ok", each < 2.5s);
  `test_health_cached_ok_reprobed_after_short_ttl` (ok re-probed
  after ageing 3s — past the 2s short TTL, inside the 10s long
  one);
  `test_health_cached_ping_gated_error_reprobed_after_short_ttl`
  (same, for the ping-failed / probe-ok error);
  `test_health_cached_probe_failed_error_held_for_full_ttl`
  (failed-probe error still cached at 3s, re-probed only after
  ageing past 10s);
  `test_health_dead_worker_noticed_within_short_ttl` (cached "ok"
  masks the dead worker immediately, re-probes to "error" after
  the short TTL);
  `test_health_recovery_still_masked_for_full_ttl` (recovered
  worker still "error" at 3s, "ok" only after ageing past 10s);
  `test_health_error_ttl_is_the_pileup_bound` (the measurement
  that rejects candidate (a), pinned: 5 polls aged 3s apart
  dispatch 1 probe at TTL 10, 5 probes with the long TTL patched
  to 2).
- Negative control verified: with the TTL selection temporarily
  reverted to always the long TTL, 4 of the new tests fail (the
  TTL unit test, cached-ok re-probe, ping-gated re-probe,
  dead-worker-noticed) and the 3 bound-preservation tests pass,
  as they should; after restoring the fix all pass. The health
  worker-tasks file was run 2x in isolation by the worker: 34
  passed, 2/2 runs.
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 1293-1294; shifted from 1216-1217 by the lines added
  above it, content byte-identical: `func.md5` on `Link.to_url` /
  `Link.from_url` with the exact-url predicate). No key values
  anywhere. Migration head still single `553561ac008f`; no
  migration added.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker wat-dashboard`. No migration, no `wat-beat`
change. Note: `wat-beat` exists only in the standalone
`wat/docker-compose.yml` (Round 35); the full-platform compose has
no `wat-beat` service, so do not run `up -d wat-beat` against the
full-platform stack (retention is off by default there).

## Honest limits

- Mocked/synthetic tests only: no live Redis, Celery worker,
  Postgres, API call, or crawl. Ageing stands in for wall-clock
  time in every TTL test; the 2s short TTL was chosen as one probe
  budget, not tuned against a live monitor.
- The recovery-masking window is unchanged at 10s on purpose: a
  worker that recovers still reports `worker_tasks: "error"` for
  up to 10s, because re-probing sooner while the probe path is
  broken is exactly what piles up. The live `worker` ping reports
  the recovery immediately, so only the `worker_tasks` field lags.
- The bound is still per API process: N processes behind a load
  balancer can still queue up to N probes per 10s. A follower
  still does not cache its own value, and the follower deadline
  fallback is unchanged.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
