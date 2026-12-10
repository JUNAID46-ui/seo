# Round 40 — "Needs manual check" normalisation + strict probe-cache bound

Two follow-ups: the last free-string confidence comparison, and the
unlocked TTL cache. Ran sequentially, one worker at a time. No
transient failures this round.

## 1. "Needs manual check" comparison normalised (round-39 follow-up (a))

`scoring/priority.py`, 1 line, + 1 test in `tests/test_core.py`.

What the comparison decides: in `health()`, an issue whose confidence
is exactly `"Needs manual check"` contributes only 40% of its normal
cost to the health deduction (`0.4` factor vs `1`). Concrete impact:
one impact-4 issue on 1 of 10 pages costs 2.64 health points
discounted vs 6.6 full (health 97 vs 93); an impact-5 issue at full
page share costs 10 vs 25, a 15-point swing. A renamed value such as
`"needs manual check"` (lowercase) or `"  Needs Manual Check "` would
previously have silently taken the full cost and lowered the reported
health score. Verified by reading the function and by the numbers in
the new test.

Why normalisation, not evidence (and why not a shared helper): no
evidence field exists to drive this off. `Ctx.add`
(`checks/context.py:42`) builds every issue from `{"confidence":
"Confirmed", "source": "Crawler", "effort": 2, "pages": [],
"evidence": {}}` plus writer kwargs; there is no `verified` /
`needs_review` boolean anywhere, and the seven writers of `"Needs
manual check"` (rendering mobile-mismatch, site_quality nap-phones,
indexability intermittent-errors / noindex-linked / robots-blocks,
nap_consistency, index_bloat estimate) share no other distinguishing
field. An evidence-driven fix like round 39 would have meant adding a
field at every writer plus the health reader, a far bigger diff that
changes the issue-dict shape. Rejected a shared canonical-mapping
helper for the same reason: there is exactly one load-bearing
confidence comparison in production code, so a helper would have one
caller, and mapping invented spellings (e.g. `"Manual check needed"`)
would be guessing at strings no writer produces. The smaller option,
case-insensitive strip, covers the realistic renames (case /
whitespace drift) and keeps all three known values byte-for-byte
identical.

The fix: `0.4 if i["confidence"] == "Needs manual check" else 1`
became `0.4 if (i["confidence"] or "").strip().lower() == "needs
manual check" else 1`. No scoring numbers, priority bands, or PDF/API
output shape changed. `api/main.py` untouched for this item.

Other confidence comparisons audited (grep for `confidence ==` / `!=`
/ `.get("confidence"` across `scoring/`, `checks/`, `api/`,
`reports/`, `crawler/` plus all `["confidence"]` reads): production
code has exactly one load-bearing comparison, the one above. Benign,
display/pass-through only: `api/chat.py` (8 reads, rendered into chat
text), `api/ai_review.py:132` (passed into the LLM payload),
`reports/paperform.py:111` and `reports/tasks.py:13` (PDF/CSV output).
Benign, writer side: all `confidence="Likely"` / `"Confirmed"` /
`"Needs manual check"` assignments in `checks/*` and
`scoring/root_cause.py` write the label; they do not read it. The
round-39 exposed-files gate in `root_cause.py:633` already reads
evidence, not the label. Tests only: all remaining `== "Confirmed"` /
`== "Likely"` / `== "Needs manual check"` matches are assertions
pinning writer output; they drive no runtime behaviour and were left
alone.

New test `test_health_manual_check_confidence_spelling` in
`tests/test_core.py` (existing file covering `health()`), pinning exact
scores: `"Needs manual check"` -> 97, `"needs manual check"` -> 97,
`"  Needs Manual Check "` -> 97, `"Confirmed"` -> 93, `"Likely"` ->
93, `None` -> 93 (no label means full cost, same as Confirmed).

## 2. Probe-cache bound made strict under concurrency (round-38
## follow-up (d))

`api/main.py` (health endpoint only) + 3 new tests in
`tests/test_p3_12_health_worker_tasks.py` (16 -> 19).

The round-38 TTL cache was per-process and unlocked: two concurrent
health calls that both missed the cache at the same instant could each
dispatch one `health_probe` task, so the one-task-per-10s bound was
not strict under concurrency. Now it is, with no serialisation on the
probe wait.

- New module state: `_worker_tasks_lock = threading.Lock()` and
  `_worker_tasks_in_flight` (a `{"event": threading.Event, "result":
  ...}` dict while a probe is in flight, else `None`), with a comment
  explaining the design.
- `_worker_tasks_status()` now does cache lookup + leader election in
  one critical section under the lock: the first caller that misses
  becomes the leader and dispatches; a later caller that finds a probe
  in flight is a follower. The follower waits on the leader's `Event`,
  bounded by its own shared deadline, with no lock held, and reuses
  the leader's decided result. Followers wait in parallel and wake
  together, so health calls never serialise on the probe wait.
- The leader publishes in a `finally`: cache store + marker clear
  (identity-checked) under the lock, then `entry["result"] = result`
  before `event.set()`, so a follower waking on the event always sees
  the result and a stuck probe can never leave the marker set.
- Follower fallback: if the leader still has not published by the
  follower's deadline, it returns `"error"` without dispatching and
  without caching (the budget is spent, and caching the fallback would
  poison the cache with a value the leader may contradict a moment
  later).
- `_reset_worker_tasks_cache()` now also clears the in-flight marker
  under the lock. No fixture code change was needed beyond a comment
  update, since every health fixture already calls this reset.
  Blank-broker behaviour is unchanged: the blank check still runs
  before the cache lookup, never dispatches, and never returns a stale
  cached `ok`/`error` (its cache write is now also under the lock).
- Response shape `{"ok", "db", "redis", "worker", "worker_tasks"}` and
  the 503-only-when-DB-down rule are unchanged; worst case stays ~2s;
  no new dependency, no new process.

Rejected: (1) a plain lock around cache read + write only — not
enough, because both concurrent callers can check (miss) before
either stores, so both would still dispatch; the lock had to also
guard the leader election in the same critical section, which is what
was built. (3) leave the race as documented — rejected, because the
benefit is real (a strict one-task-per-10s bound per process instead
of one per concurrent caller) and the fix is small (~60 lines in
`api/main.py`, one lock + one event + one dict), with no new
dependency or process and the full suite green. Also considered and
rejected: sharing the raw probe outcome and letting each follower
re-apply its own ping gate — more precise in one corner (leader ping
fails, follower ping ok), but it duplicates the gating logic and the
cache already shares the gated result sequentially, so the in-flight
window (at most ~2s, vs the 10s TTL window already accepted) carries
the same documented staleness trade-off; the smaller option was
picked.

New tests: `test_health_concurrent_calls_dispatch_one_probe` (two
real threads started off a barrier against the slow 0.5s fake probe
dispatch exactly one probe between them, both return `worker_tasks:
"ok"` in < 2.5s); `test_health_second_call_while_probe_in_flight_reuses_result`
(a second call started as soon as the dispatch is observed reuses the
leader's result, dispatches nothing; the > 0.1s lower bound on its
elapsed time proves it waited on the in-flight probe rather than a
finished cache entry);
`test_health_stuck_in_flight_falls_back_within_deadline` (a planted
never-published in-flight marker makes a later call return `"error"`
in < 1.5s with a 0.2s budget and zero dispatches; after the marker is
cleared, the next call dispatches a fresh probe and reports `"ok"`,
proving the fallback did not poison the cache). All existing cache
tests (hit, expiry, TTL 0, cached error, not_configured,
ping-still-live) pass unchanged. The new concurrency tests run 5x in
isolation by the worker: 3 passed, 5/5 runs.

## Tests

- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1249 passed, 4 skipped** (round 39 was 1245/4; +4 new tests:
  1 priority + 3 probe-cache, matches exactly). Note on the second
  worker's flagged delta (resolved, not a discrepancy): it wrote that
  round 39 reported 1245 and its +3 tests predicted 1248 against the
  1249 it saw. That forgets the first item of this same round, which
  added +1 test (1245 + 1 + 3 = 1249 exactly).
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 1080-1085). No key values anywhere.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker`. No migration, no dashboard change, no `wat-beat`
change.

## Honest limits

- Mocked/synthetic tests only: no live Redis, Celery worker,
  Postgres, API call, or crawl.
- A genuinely different label that means the same thing in English
  (e.g. `"Manual check needed"`) still takes full cost in `health()`;
  the fix covers case/whitespace variants only. The durable end-state
  would be a closed confidence enum at `Ctx.add`, but that is a larger
  change, scheduled for round 41.
- The probe-cache bound is still per API process: N processes behind a
  load balancer can still queue up to N probes per 10s. A follower
  reuses the leader's final gated result, so a leader whose ping
  failed hands its follower `"error"` even if the follower's own ping
  answered; same staleness class as the TTL cache, but confined to the
  <=2s in-flight window. The follower fallback returns `"error"` even
  if the leader would have succeeded a moment after the follower's
  deadline; that is the existing timeout behaviour, kept inside the
  budget.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
