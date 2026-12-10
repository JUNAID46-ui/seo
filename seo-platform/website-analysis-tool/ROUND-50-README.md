# Round 50 — final re-audit sweep, loop close-out

The last round. No new feature work, no production code changed, no
migration. This round re-audited the tree end to end after rounds
43-49, fixed the one known test-isolation quirk (and the second one
the sweep caught), and closes the loop.

## What the sweep verified

- **Migration chain:** `alembic heads` shows a single head,
  `553561ac008f` (progress_logs, round 33). 9 migration files, no
  branch, no new migration added this round.
- **md5 inspect_url filter:** intact in `api/main.py`, lines
  1293-1294, byte-identical in shape: `func.md5` on `Link.to_url` /
  `Link.from_url` with the exact-url predicate (`Link.to_url == u`,
  `Link.from_url == u`), plus the `hashlib.md5` digest at line 1292.
  No round 43-49 touched it except by line shifts; it was never
  weakened.
- **No API keys:** grep scan of the tree (source files, excluding
  vendored `dashboard/node_modules`, whose only matches are font-name
  false positives) finds no Google/Gemini/OpenAI/Stripe/GitHub key
  pattern and no assigned key value; only `.env.example` exists, no
  real `.env`.
- **Round folders 43-49:** all complete, each with a README.md
  (43: 3 files, 44: 2, 45: 13, 46: 9, 47: 4, 48: 2, 49: 3).
- **Round-40/41/42 follow-ups, all resolved:**
  - Round-40 (a) closed confidence enum — done round 41.
  - Round-40 (b) per-process probe-cache bound / shared Redis cache —
    round 41 verified it is NOT worth building (N=1 in every shipped
    deployment) and pinned the limit with regression tests, including
    the deployment test that fails loudly if the API is ever scaled.
  - Round-41 (a) free-string sweep — done round 42.
  - Round-41 (b) follower reuses the leader's gated probe result —
    done round 43 (cheaper precise fix found: the gate is now shared
    and the follower re-applies it with its own ping outcome).
  - Round-42 loop-end items — the follower item is the round-43 fix
    above; the per-process bound is the accepted limit pinned in
    round 41.
  - Round-43 remainder: a follower whose leader has not published by
    the deadline still returns "error" — accepted trade-off, no cheap
    fix (waiting would break the ~2s worst case, probing would break
    the one-probe-per-10s bound).
  - Round-44 known limit: a worker killed mid-run leaves a "running"
    row with no finished_at that retention never reaps (no heartbeat
    or stale-running detection) — recorded, not built; the test pins
    the leave-it-alone behaviour.
  - Round-45: unknown Page.source values are fail-closed out of every
    internal count; no DB-level CHECK constraint was added (needs a
    migration) — accepted, with the producer-guard test as tripwire.
  - Round-46: the `b7c3e9a1f4d2` migration still carries its own
    `server_default='ready'` literal — historical record, deliberately
    untouched.
  - Round-47: `module` validation is per-crawl by design; the
    `report-designed.pdf` option params were left as-is.
  - Round-48: literal-scan blind spots remain by construction
    (single-word keys have no hyphen; a key colliding with a cause key
    is subtracted) — documented in the test docstring.
  - Round-49: recovery still masked up to 10s for a genuinely failed
    probe, and the bound is still per API process — both kept on
    purpose.
- **No other real bug found in the sweep.** The sweep was a
  re-read of the tree plus the alone-vs-suite run below; nothing else
  needed a fix, so nothing else was changed.

## The fix: test-isolation quirk (round 44) + one more the sweep caught

`Base.metadata.create_all` creates the md5 expression indexes from
`db/models.py` (`ix_links_crawl_to`, `ix_links_crawl_from`,
`uq_pages_crawl_url_md5`), and SQLite needs the md5() function to
exist when the index is created. Two retention test files created
their own in-memory engine with no md5 registered, so they failed
when run alone and passed in the full suite only because other test
modules discard those indexes from the shared table metadata at
import time.

- `tests/test_retention_cleanup_statuses.py` (round 44, the flagged
  file): 3 of 4 failed alone, `no such function: md5` at
  `CREATE INDEX ix_links_crawl_to`.
- `tests/test_retention_beat_schedule.py` (round 35, caught by this
  round's sweep, same harness, same cause): 2 of 3 failed alone with
  the identical error.

Both now register the SQLite md5() shim on their own engine in the
fixture, the way `tests/test_long_url_inspect.py` does — with one
necessary difference: `deterministic=True`, as in
`db/migrations/env.py`. The first attempt (plain registration, the
long-url pattern verbatim) failed differently —
`non-deterministic functions prohibited in index expressions` —
because those files create the expression indexes while
test_long_url_inspect.py discards them and only needs md5() for
queries. The deterministic flag is what makes `CREATE INDEX` work,
and it matches the migration env's own registration.

## Sweep method (alone-vs-suite)

Every test file run alone, one pytest process per file, in the
durable venv with `SKIP_DB_TESTS=1`: 138 files. Before the fix
exactly 2 failed (the two above); the other 136 passed alone (one
file, `test_migrations_sqlite_chain.py`, shows 3 skipped alone, the
same Postgres-gated skips as in the full suite). No other file has
the alone-vs-suite fragility. After the fix both files pass alone
(4 passed, 3 passed) and together with the related retention /
long-url / empty-crawl files (25 passed).

## Tests

Full suite in the durable venv
(`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
**1360 passed, 4 skipped, 1 warning** (pre-existing starlette
`BlockingPortal` deprecation warning). Round 49 was also 1360/4 —
the count is unchanged because this round adds no tests, it only
makes two existing files self-contained. The md5 filter and the
migration head were re-verified after the fix (see above).

## Files in this patch (2 + this README)

- `tests/test_retention_cleanup_statuses.py` (md5 shim registration)
- `tests/test_retention_beat_schedule.py` (md5 shim registration)

## Install

Extract into `website-analysis-tool\`, replace on conflict. Test-only
change: no rebuild, no migration, no `alembic upgrade` needed.
Re-run the suite to confirm: 1360 passed, 4 skipped.

## Honest limits (accepted, recorded — the loop's remaining list)

- **P1-07 API auth is still not fixed** — blocked on a product
  decision since round 1; no token, no auth dependency anywhere.
  Anyone who can reach the API port can trigger crawls.
- **No live verification:** mocked/synthetic tests only — no live
  Postgres, crawl, Gemini, Redis/Celery, or dashboard browser check.
  The 4 skips are the Postgres-dependent tests.
- **Stale "running" crawls are never reaped:** a worker killed
  mid-run leaves a "running" row retention will not delete (round 44
  pin). Needs heartbeat / stale-running detection, a separate item.
- **Probe-cache bound is per API process** (N=1 in every shipped
  deployment; pinned by the round-41 deployment test). Recovery can
  still be masked up to 10s on `worker_tasks` after a genuinely
  failed probe; the live `worker` ping reports it immediately.
- **Follower deadline fallback** still returns "error" if the leader
  has not published in time (round 43).
- **Unknown Page.source rows are excluded everywhere, not counted**
  (round 45, fail-closed); no DB CHECK constraint on the column.
- **Key-coverage guard blind spots** (round 48): single-word keys and
  cause-key collisions, documented in that test's docstring.
- **Confidence normalisation happens at Ctx.add / RootCause.add
  only** (round 41); hand-built issue dicts bypass it, and a
  genuinely different English label still falls back to "Confirmed".
- **DB rows written before rounds 41/45 keep their old strings**; no
  migration or backfill was done for those reader-side fixes.
