# Round 44 patch — crawl-status cleanup gap, verify-first

Install AFTER round 43. Extract into `website-analysis-tool\`, replace on conflict, then rebuild the usual services (`wat-api wat-worker wat-dashboard`); no new migration (head still `553561ac008f` from round 33). No API key anywhere in this patch. `api/main.py` was NOT touched this round; the md5 `inspect_url` filter is byte-identical (verified by direct read, lines 1154-1155).

## Verdict: no gap — nothing to build

The flagged gap was that an unknown crawl status is never cleaned up by `CLEANUP_STATUSES` in `worker/tasks.py`. Before writing any code, every writer of `Crawl.status` in the tree was enumerated:

- `api/main.py:649` create crawl -> "queued"
- `crawler/engine.py:455` crawl starts -> "running"
- `pipeline.py:174` success -> "done" (+ finished_at)
- `pipeline.py:182` CrawlBlocked -> "failed" (+ finished_at)
- `pipeline.py:196` generic failure -> "failed" (+ finished_at)
- `crawler/engine.py:796` cancelled mid-run -> "cancelled" (+ finished_at)
- `api/main.py:736` cancel endpoint -> "cancelled" (+ finished_at)
- `worker/tasks.py:140` retry reset -> "queued" (finished_at cleared)

That is exactly the documented set in `db/models.py:29` (queued, running, done, failed, cancelled). No migration ever altered the status domain: the initial schema (`d2d166168923`) creates it as plain `String(20)` with no CHECK constraint and no later ALTER, so old rows written before the cleanup existed carry one of the same five values. No bulk update, `setattr`, or raw-SQL writer of the status exists anywhere in the tree (verified by grep).

`CLEANUP_STATUSES = ("done", "failed", "cancelled")` therefore covers all three terminal statuses. The two excluded statuses (queued, running) are active by design: deleting them would pull rows out from under the worker, and DELETE `/api/crawls/{id}` refuses them with 409 for the same reason. Every terminal path also sets `finished_at`, so no finished crawl is left behind by the no-finished_at guard either. Per the round brief, since no gap can arise, no production code was changed.

## What changed

One new test file, `tests/test_retention_cleanup_statuses.py` (4 tests), pinning the current behaviour:

- `test_cleanup_statuses_cover_all_terminal_statuses`: `CLEANUP_STATUSES` is exactly {done, failed, cancelled}; it excludes the active statuses; terminal + active == the full reachable set. If a new status is ever introduced, this test must be updated deliberately.
- `test_every_reachable_status_treated_correctly`: one old crawl per reachable status; done/failed/cancelled (40 days old) are deleted, queued/running (no finished_at, the realistic shape) are kept; result `{deleted: 3, kept: 0, skipped_no_finished_at: 0}`.
- `test_unknown_status_is_never_deleted`: a directly-seeded "mystery" status with a 400-day-old finished_at is left alone while a genuinely old done crawl is deleted. Fail-safe pin: the task deletes only statuses it recognises, and the enumeration above shows no such value is reachable today.
- `test_old_running_crawl_never_deleted`: a 400-day-old "running" crawl (and a queued one) survive retention. This pins the known limit below rather than fixing it.

## Files in this patch (1 + this README)

- `tests/test_retention_cleanup_statuses.py` (new)

## Tests run

Full suite in the durable venv (`SKIP_DB_TESTS=1 /home/hatch/workspace/paperform/wat-iter-loop/.venv/bin/python -m pytest tests/ -q`): **1296 passed, 4 skipped, 1 warning** (pre-existing starlette `BlockingPortal` deprecation warning) in ~73s. Round 43 was 1292/4; the delta is +4 new tests, 0 failures. Targeted run (`test_retention_cleanup_statuses` + `test_retention_cleanup` + `test_retention_beat_schedule`): 11 passed. `api/main.py` md5 `inspect_url` filter verified intact by direct read (lines 1154-1155). No API keys in any file (grep scan clean). No migration added.

## Honest limits (not verified live)

- No Postgres, no real crawl, no live Gemini call, no live Google call, no real Celery/Redis/beat run. All tests are mocked/synthetic (in-memory SQLite, task called directly via `.run`).
- Known limit, recorded not built: a worker killed mid-run (OOM, SIGKILL, `task_time_limit`) leaves a "running" row with no `finished_at` that the retention task never reaps, because the tree has no heartbeat or stale-running detection. Telling a dead worker from a legitimately long crawl (up to the 6h `task_time_limit`) needs that detection, so it is a separate item, not a minimal fix for this round. The `test_old_running_crawl_never_deleted` test pins the current leave-it-alone behaviour so any future stale-runner work has to change it deliberately.
