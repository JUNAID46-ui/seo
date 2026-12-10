# Round 43 — follower probe-result precision (round-40 (b) / round-42 follow-up (b))

Verify-first: a cheaper precise fix DOES exist, so it was built.
Round 40 rejected the more precise option as duplicating the gating
logic; this round does the same thing without duplicating it.

## The fix

`api/main.py` (health endpoint only) + 4 new tests in
`tests/test_p3_12_health_worker_tasks.py`.

The leader/follower design (rounds 38-40) had the follower reuse
the leader's final gated result, so a leader whose ping failed
handed its follower "error" even if the follower's own ping
answered, and a follower whose own ping failed got the leader's
"ok". The two facts the gated result conflates — (a) did the probe
round-trip, (b) did this call's ping answer — are now separated:

- New helper `_gate_probe_result(probe_ok, worker_status)`: the
  single gate rule, byte-for-byte the leader's old inline logic.
  Ping "not_configured" reports "not_configured"; any other
  non-"ok" ping (failed, hung, never answered) reports "error"
  regardless of the probe result; only ping "ok" reports the probe
  result honestly. The leader now calls it instead of inlining the
  if/elif/else, so the rule exists once.
- New helper `_wait_worker_status(worker_results, deadline)`: the
  bounded ping-outcome poll loop, also extracted so it exists once
  (leader and follower share it).
- The leader publishes its raw probe outcome (`entry["probe_ok"]`)
  in the `finally`, before the gated result and the event, so a
  follower that sees a published result always sees the outcome
  too. A stuck probe can still never leave the marker set.
- The follower, on waking, re-applies the shared gate with its OWN
  ping outcome instead of inheriting the leader's gated result.
  Waiting for the own ping is bounded by the same shared deadline,
  and health() joins the ping thread anyway, so it adds no latency
  to the call.

Unchanged on purpose: the follower still does not cache its own
value (the leader's gated result is what the 10s TTL cache holds,
so the documented staleness — a cached "error" hiding a recovery
for up to 10s — is unchanged), and the one-probe-per-10s bound,
the ~2s worst case, the response shape, and the 503-only-when-DB-
down rule are all unchanged. No new dependency, no new process,
no migration.

## What was NOT fixed (remaining known trade-off)

The second half of the round-40 trade-off stays: a follower whose
leader has not published by the follower's deadline still returns
"error" even if the leader would have succeeded a moment later.
There is no cheap fix for that one — waiting past the deadline
would break the ~2s worst case, and dispatching its own probe
would break the one-probe-per-10s bound. It is the existing
timeout behaviour, kept inside the budget.

## Tests

- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1292 passed, 4 skipped** (round 42 was 1288/4; +4 new tests,
  matches exactly).
- New tests: `test_gate_probe_result_truth_table` (the shared gate
  pinned directly, all 8 combinations); two deterministic
  `_worker_tasks_status`-level tests with controlled per-call ping
  outcomes against the slow (0.5s) fake probe —
  `test_health_follower_reuses_probe_not_leader_ping_failure`
  (leader ping failed, follower ping ok, probe ok: leader "error",
  follower "ok", one dispatch, cache still holds the leader's
  "error") and the mirror
  `test_health_follower_own_ping_failure_is_error` (leader "ok",
  follower "error"); plus the end-to-end
  `test_health_follower_gates_probe_with_own_ping` through
  health() with a new "fail_once" fake ping (first ping raises,
  lock-guarded counter, later pings answer), asserting each of the
  two concurrent calls reports worker_tasks matching its OWN ping
  outcome, exactly one failed ping between them, one probe
  dispatched, both calls > 0.1s (waited on the in-flight probe,
  not a cache hit).
- Negative control verified: with the follower temporarily
  reverted to returning the leader's gated result (round-40
  behaviour), 3 of the 4 new tests fail (the truth-table unit test
  passes, as expected — the helper itself was left in place);
  after restoring the fix, all pass. The new + round-40
  concurrency tests were run 5x in isolation: 7 passed, 5/5 runs.
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 1154-1155; shifted from 1084-1085 by the lines added
  above it, content byte-identical). No key values anywhere.
  Migration head still single `553561ac008f`; no migration added.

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
  Postgres, API call, or crawl. The two deterministic follower
  tests call `_worker_tasks_status` directly with preset ping
  outcomes rather than through a real ping thread; the health()-
  level test uses real threads but a fake broker.
- The fix only covers the in-flight window (<= 2s): sequential
  calls inside the 10s TTL still reuse the cached leader value,
  including its ping outcome, by design.
- The follower deadline fallback is unchanged (see above): if the
  leader has not published by the follower's deadline, the
  follower still returns "error".
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
