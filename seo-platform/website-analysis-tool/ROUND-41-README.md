# Round 41 — closed confidence enum at Ctx.add + shared-cache verdict

Two items. Ran sequentially, one worker at a time. No transient
failures this round.

## 1. Closed confidence enum at Ctx.add (round-40 follow-up (a))

`checks/context.py` + `scoring/root_cause.py` + new
`tests/test_confidence_enum.py` (8 tests).

Confidence was a free string, and two rounds of point fixes (round 39
dropped the exposed-files confidence gate, round 40 normalised the
`health()` "Needs manual check" comparison) had been needed because a
renamed label silently changed behaviour. Now the enum lives at the
single construction point.

- `checks/context.py`: module-level closed set near `Ctx.add`,
  `CONFIDENCES = ("Confirmed", "Likely", "Needs manual check")`,
  plus a lowercase lookup dict. New `normalize_confidence(value)`:
  strips whitespace, matches case-insensitively against the closed
  set, stores the canonical spelling. So `"confirmed"`, `"  Likely "`,
  `"NEEDS MANUAL CHECK"` all land canonical. `Ctx.add` now normalises
  the merged dict's confidence before appending. No other part of
  `Ctx.add` changed.
- `scoring/root_cause.py`: `Engine.add` builds *cause* dicts, not
  issue dicts, but its confidence is the same label set, so it now
  does `kw["confidence"] =
  normalize_confidence(kw.get("confidence", "Confirmed"))` instead of
  `kw.setdefault("confidence", "Confirmed")`. Imported from
  `checks.context`; no circular import (`checks/__init__.py` is empty
  and `checks/context.py` imports only sqlalchemy + `db.models`,
  nothing from scoring).

Unknown-value fallback and why: unknown / empty / `None` / non-string
values fall back to `"Confirmed"`, with the reasoning recorded in a
comment on `normalize_confidence`. Not raising, because one misspelled
label must never break a whole audit run; not keeping the unknown
string, because that defeats the enum. The fallback preserves the
round-40 `None` behaviour exactly: `None` previously took full cost
in `health()` (pinned at 93), and `Confirmed` also takes full cost, so
`None` still scores 93. Pinned end to end in the new tests: a `Ctx.add`
issue with `"needs manual check"` (lowercase) scores 97,
`"Confirmed"` / `"Likely"` / `"Very likely"` / `None` all score 93.

Full writer audit: production code uses exactly three spellings, no
other variant anywhere. `confidence="..."` assignments in `checks/`
(35 lines across 13 files: schema, rendering, site_quality,
performance, onpage, indexability, contact, nap_consistency,
functionality, index_bloat, review_spam, navigation, plus the
`Ctx.add` default) use only `"Confirmed"` / `"Likely"` / `"Needs
manual check"`, including ternaries between them (e.g. `"Confirmed" if
... else "Likely"`). The seven `"Needs manual check"` writer sites are
rendering mobile-mismatch, site_quality nap-phones, indexability
intermittent-errors / noindex-linked / robots-blocks, nap_consistency,
and index_bloat (estimate branch). `scoring/root_cause.py`: 4 explicit
`confidence="Likely"` cause writes plus the `"Confirmed"` default.
`api/`, `crawler/`, `reports/`: zero confidence writers. Readers:
exactly one load-bearing comparison, `health()` in
`scoring/priority.py:89` (already case-insensitive from round 40,
untouched, needs no change now that writers are canonical). All other
reads are display/pass-through only: `api/chat.py`,
`api/ai_review.py:132`, `reports/paperform.py:111`,
`reports/tasks.py:13`, dashboard `Conf` component. No other
issue-dict builder exists: `checks/context.py:43` is the sole
`issues.append` in the tree; `pipeline.py` only copies keys into ORM
`Issue`/`RootCause` rows. Non-canonical spellings exist only in tests,
not production: `"confirmed"` and `"Very likely"` in
`tests/test_root_cause_exposed_files.py` (hand-built issue dicts fed
directly to the RootCause engine, bypassing `Ctx.add`, deliberately
testing that the cause fires on evidence not the label) and
`"high"`/`"High"` in `test_crawl_delete.py`,
`test_p3_13_celery_retry.py`, `test_retention_cleanup.py` (direct ORM
fixtures, not via `Ctx.add`). All still pass unchanged.
`checks/navigation.py:126` mentions "confirmed" in a prose comment
only. No existing test asserted an unknown confidence passing through
verbatim, so none needed updating. New tests (8): every canonical
value passes through unchanged; case/whitespace variants normalise to
canonical; unknown values / empty string / `None` fall back to
`"Confirmed"`; the `health()` 97-vs-93 behaviour still holds end to
end through `Ctx.add`.

## 2. Shared Redis probe cache: NOT worth building (round-40
## follow-up (b), verify-first finding)

No production code changed. 3 new regression tests in
`tests/test_p3_12_health_worker_tasks.py` (19 -> 22) pinning the
current per-process behaviour.

What was verified first: `health()` runs DB, Redis, worker ping and
probe in parallel threads with a shared 2.0s deadline;
`_redis_status()` already imports `redis` at module top (line 5) and
uses `redis.Redis.from_url(url, socket_connect_timeout=2.0,
socket_timeout=2.0)`; `_worker_tasks_status()` has the round-38 10s
TTL cache plus the round-40 lock, leader/follower event and in-flight
marker, so one process dispatches at most one probe per 10s, strictly,
under concurrency. `config.py` defines `redis_url: str =
"redis://localhost:6379/0"`, and `requirements.txt` has `redis==5.2.1`
and `celery[redis]==5.5.3`, so no new dependency would have been
needed. That was not the blocker.

Deciding evidence, the deployment: `wat/docker-compose.yml` has a
single `api` service, no `replicas:`, command is plain `uvicorn
api.main:app --host 0.0.0.0 --port 8000` with no `--workers`. The
full-platform compose `wat-api` is the same, one service, same uvicorn
line, host port 8011. `README.md` documents only `uvicorn api.main:app
--port 8000` and `docker compose up --build`. N equals 1 in every
shipped deployment, so the per-process bound already is the global
bound and a shared cache would save zero probes.

Cost side, had it been built: a correct cross-process design needs a
Redis SET NX lease plus a separate result key, a leader crash leaves
the lease blocking followers, followers must poll Redis for the
leader's result inside the 2s budget, and it adds at least a GET plus
SET NX per health call on a path that already pings Redis live per
call, plus a wider staleness blast radius (one process's cached
"error" masking recovery for the others). The saving, even at
hypothetical N greater than 1, is at most N minus 1 tiny no-op
`health_probe` tasks per 10s, each consumed instantly by the worker.
Redis down is also a non-case for sharing: the probe cannot be
dispatched without the broker anyway.

New regression tests: `test_health_two_fresh_processes_each_dispatch_one_probe`
(two calls in one process dispatch one probe; the same two calls
across two fresh processes, reset standing in for fresh module state,
dispatch two, pinning N processes equals N probes per 10s as the
documented limit);
`test_health_probe_cache_is_in_process_only_no_extra_redis_calls`
(counting `Redis.from_url()` calls shows exactly one per health call,
the live `_redis_status()` ping, on both the dispatching call and the
TTL-cached call, so the probe cache makes no Redis call);
`test_health_deployment_is_single_api_process` (text check on the
tree's `docker-compose.yml` for a single `api` service, no `replicas:`,
no `--workers`, with `uvicorn api.main:app`; it fails loudly if the API
is ever scaled, which is the trigger to revisit the shared cache, not
a test to delete). No fixture changes needed since every health fixture
already calls `_reset_worker_tasks_cache()`. `api/main.py` was not
touched for this item.

## Tests

- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1260 passed, 4 skipped** (round 40 was 1249/4; +11 new tests:
  8 confidence enum + 3 probe-cache, matches exactly: 1249 + 8 + 3 =
  1260). Health worker-tasks file: 22 passed (was 19). Targeted:
  `test_confidence_enum.py` + `test_core.py` +
  `test_root_cause_exposed_files.py`: 34 passed.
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
- Normalisation happens only at `Ctx.add` / `RootCause.add`.
  Hand-built issue dicts (tests, or any future code constructing issue
  dicts directly) bypass it; `health()` keeps its own round-40
  case-insensitive comparison as a second line of defence for those.
- A genuinely different English label meaning the same thing (e.g.
  `"Manual check needed"`) still falls back to `Confirmed` (full
  cost), not to `"Needs manual check"`: by design, no guessing at
  synonyms.
- DB rows written before this change keep whatever string they already
  hold; no migration or backfill was done.
- The N equals 1 claim rests on the shipped compose files and README
  as checked above; a user running the API outside those files with
  multiple workers or replicas would have N greater than 1, and only
  then does the shared cache become worth revisiting. The deployment
  test covers the tree's compose only, not the full-platform compose
  outside the tree, which the worker checked by hand.
- The two-process test simulates the second process with a cache reset
  in one process, not two real OS processes; it pins the
  cache-isolation property, not a multi-process deployment.
- The 10s staleness trade-off from rounds 38 and 40 stands unchanged:
  a cached "ok" can mask a dead worker for up to 10s, a cached "error"
  can hide a recovery for up to 10s, per process.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
