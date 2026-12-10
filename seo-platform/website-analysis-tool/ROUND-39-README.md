# Round 39 — health warm-up, evidence-driven exposed-files gate, detail-view Delete

Three follow-ups from earlier rounds, all still open. Ran sequentially,
one worker at a time. No transient failures this round.

## 1. First-health-call import race (round-35 follow-up (a))

`api/main.py` (health endpoint only) + new
`tests/test_p3_12_health_warmup.py` (7 tests).

Mechanism verified, not assumed: `import api.main` does NOT import
`worker.tasks` (checked in a subprocess: `'worker.tasks' in
sys.modules` is `False` after import), and `worker/tasks.py` never
imports `api.main`, so there is no cycle either way. The first health
call paid the one-off `worker.tasks` import inside the ping thread's
2s join, in both `_worker_status` and `_worker_tasks_status`. Measured
cold import: 0.54s on this machine (pulls in Celery/Kombu/SQLAlchemy).
That fits the 2s budget here, but it comes out of the ping's budget,
so on a cold or loaded host a live worker could be reported
`"worker": "error"` on the first call while the abandoned import
thread finished in the background and later calls were fine.

Fix: new `_warm_worker_import()` imports `worker.tasks` once in a
background daemon thread, guarded so a repeat call returns the
already-started thread, never raises, never blocks. A failed warm-up
import is swallowed; health keeps its lazy import and reports
`"error"` as before, so a broken `worker.tasks` can never break API
startup. New `_lifespan` passed to `FastAPI(..., lifespan=_lifespan)`:
the startup hook calls `_warm_worker_import()` before uvicorn serves,
so the first health call only does a fast `sys.modules` lookup. The
import stays lazy at module import time. Docstring notes in
`_worker_status` and `_worker_tasks_status` point at the warm-up.
Rejected: a distinct first-call response value (changes the response
contract for a transient state); a longer first-call budget (breaks
the ~2s worst case); a top-level `import worker.tasks` in `api/main.py`
(no cycle, but it would put the ~0.5s Celery import on every `import
api.main`, including test collection, defeating the deliberate
lazy-import design). Response shape and the status rule (503 only when
the DB is down) are unchanged; steady-state ~2s worst case unchanged;
no new dependency, no new process.

The 7 tests prove: import stays lazy at module import time
(subprocess regression test); the lifespan hook calls the warm-up
exactly once; warm-up returns in <0.5s while a 1.0s-slowed import runs
in the background and then lands in `sys.modules`; warm-up starts only
once; a failing import never breaks startup; end-to-end with a slow
import (1.0s + real ~0.5s) against a 0.5s budget, the warmed first call
answers `"worker": "ok"` in <1.5s, while the unwarm control reports
`"worker": "error"` but still answers in <3s (bounded, never a hang).
The two end-to-end tests run in subprocesses deliberately, so the
control case's abandoned daemon threads cannot leak a cached `"error"`
into later tests.

## 2. Exposed-files cause gate no longer trusts the confidence label
## (round-36 follow-up (b))

`scoring/root_cause.py`, `exposed_files()` only, + 3 new tests in
`tests/test_root_cause_exposed_files.py`.

Verified first: the old gate returned early unless
`issue.get("confidence", "Confirmed") == "Confirmed"`. `_probe_exposed`
writes exactly two confidence values, `"Confirmed"` when at least one
sensitive file was found, `"Likely"` when only unchecked paths exist,
and the Likely branch is taken only when nothing was found, so by
construction a Likely issue never carries an `"HTTP 200"` row.
`Ctx.add` defaults confidence to `"Confirmed"`. Across the tree
confidence is a free string, not a closed set (`"Confirmed"`,
`"Likely"`, `"Needs manual check"`, computed ternaries). `broken_images()`
has no confidence gate at all; it reads the evidence rows directly.

Fix (option 2, drop the gate, rely on the evidence rule): deleted the
two-line confidence gate. The function now decides solely on the
existing evidence rule, rows whose `Found` starts with `"HTTP 200"`.
Docstring updated to record that the gate is the evidence, not the
label. Nothing else changed: the confirmed-found row definition, the
`exposed-files` key, summary/fix wording, and `pages_affected`
counting are all untouched. Rejected option (1) (normalise
case-insensitively, treat unknown/missing confidence as Confirmed only
when a found row exists): it keeps a second, label-driven decision
path that must stay in sync with whatever labels the check writes; a
renamed label that means "confirmed" but is not in the normalisation
list would still suppress the cause, and a `"Likely"` label attached to
evidence proving a file was found would still suppress a real
exposure. Option (2) is smaller (a 2-line deletion) and strictly more
robust, because the evidence rule already encodes the exact
distinction the gate was trying to make, and every existing behaviour
falls out of it unchanged.

New tests: renamed confidence `"confirmed"` (lowercase) with one
`"HTTP 200"` row fires once, `pages_affected` 1; unknown confidence
`"Very likely"` with one found row fires once; mixed issue (one found
row + two unchecked rows) with renamed confidence fires once, counts
only the found file, unchecked paths absent from summary and evidence.
All 7 existing tests pass unchanged, including the Likely
unchecked-only produces-no-cause tests (both direct and full-run
variants).

## 3. Delete button on the single-crawl detail page (round-30/35
## follow-up (c))

`dashboard/components/CrawlView.js` + one comment in
`dashboard/app/page.js`. No API change.

Verified first: the only `delete` match in `CrawlView.js` was
`q.delete(k)` on `URLSearchParams`, unrelated. The detail view lives in
`CrawlView.js` (route `dashboard/app/crawls/[id]/page.js` is just a
Suspense wrapper around it). `tick()` polls progress, then on
`done`/`failed` loads summary + issues + root-causes + nap-listing.
The header slot is the `actions` prop passed to `Frame` (appbar, next
to the crumb/title/status), previously rendered only when `s?.status
=== 'done'` (ThemeToggle, Task list CSV, PDF, Designed PDF). The DELETE
endpoint was verified read-only in `api/main.py`: 409 if queued/running,
deletes the crawl plus all crawl-keyed child rows, 404 when missing.

Change: new `deleting` state (single boolean, this view holds one
crawl) and new `delCrawl()` right after `const s = data?.summary`,
mirroring `dashboard/app/page.js` `delCrawl` exactly: same
`window.confirm` text, same `api('/api/crawls/${id}', { method:
'DELETE' })`, same "Deleting…" + disabled while in flight, same
409-detail-into-`.err`-slot and 404-silent behaviour, same
`/not found|404/i` test. Button sits in the header `actions` area,
after the existing buttons, plain `<button className="btn">`, no new
CSS, no serif, no green. It shows whenever the summary is loaded (any
status, mirroring the home page where Delete shows for any
`last_crawl`); the ThemeToggle/CSV/PDF/Designed-PDF buttons stay
`done`-only, so no other header behaviour changed. On success it does
`router.push('/')` (the same navigation the home page uses to open a
crawl, in reverse; no new navigation mechanism invented), because the
crawl no longer exists and there is nothing to show. On 404 it also
navigates home silently (the crawl is already gone, equivalent to the
list's silent reload). On 409/other errors it sets `error`, shown in
the existing `.err` slot. No `stopPropagation`: the button is in the
appbar, not inside a clickable row, so there is nothing to stop.
`dashboard/app/page.js`: one comment only, the stale "Delete lives in
the list, not the detail view" line now says the row button uses the
same flow as the detail view. No behaviour change.

`dashboard/test/api.test.js` was NOT extended: the change adds no new
testable helper (same as the round-37 history loading-state change).
`delCrawl` is component-local and the detail view has no rendering
harness in this repo. The `api()` contract it relies on (DELETE, 409
detail verbatim, 404 detail) is already covered by the round-30 tests
in that file.

## Tests

- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1245 passed, 4 skipped** (round 38 was 1235/4; +10 new tests:
  7 warm-up + 3 exposed-files, matches exactly). Health files
  together: 44 passed (was 37; +7). Exposed-files file: 10 passed
  (7 existing + 3 new).
- Dashboard `npm test`: **23 passed, 0 failed**
  (coordinator-verified); `npm run build` passes, 6/6 static pages
  generated (coordinator-verified).
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 983-988). No key values anywhere.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker wat-dashboard`. No migration, no `wat-beat` change.

## Honest limits

- Mocked/synthetic tests only: no live Redis, Celery worker,
  Postgres, API call, or crawl. The detail-view Delete button's
  end-to-end behaviour (confirm dialog, navigation home after a real
  delete, 409 message surfacing on a running crawl) is verified by
  code inspection + build only, not by clicking it against a running
  stack.
- The warm-up is best-effort background work: a health call arriving
  in the first instant after startup, before the warm-up thread
  finishes (~0.5s), still pays the import inside the bounded join —
  the old behaviour, one possibly-wrong first reading, never a hang.
  In practice uvicorn's own startup covers the import. The 0.54s
  import was measured on this machine; on a fast host the bug may
  never have been visible. Side measurement: against a dead broker the
  real `control.ping` takes ~6s to raise, so it misses the 2s join
  warm or not — the warm-up matters for the live-worker case, where
  the ping itself answers fast.
- The exposed-files fix assumes `_probe_exposed` keeps its current
  contract (Likely issues never carry `"HTTP 200"` rows). If a future
  check change ever put a found row under a Likely label, the cause
  would now fire on it; that is the intended evidence-driven
  behaviour, but it is a behaviour change worth knowing if that
  contract ever changes deliberately.
- Edge case on the detail Delete: if the crawl is still queued/running
  when Delete is clicked, the server refuses with 409 and the message
  lands in the `.err` slot — while the crawl is still running, that
  slot is the `Progress` view's `<p className="err">`, so it shows
  there rather than in the toolbar slot; same message either way.
  After a successful delete, `router.push('/')` runs before the
  `finally` clears `deleting`; the component unmounts on navigation,
  so the `setDeleting(false)` is a harmless no-op, same shape as the
  list view's `finally`.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
