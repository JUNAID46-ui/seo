# Round 45 — Page source partition safety

Page.source is a closed 3-value partition ("crawl" / "sitemap" /
"external", one producer family in crawler/engine.py — queue seeds
"crawl", sitemap orphans "sitemap", external-link probes "external").
The flagged gap was real: the column is a free String(16) with no
CHECK constraint, so a row can hold any value, and the readers did not
agree on what an unknown value means. This round proves the
mis-partition with a reproduction, then fixes it. It is NOT a
verify-first "already safe" verdict.

## The mis-partition, proved before the fix

A scratch reproduction (in /tmp, removed) seeded one row per bucket
plus one row with source "legacy" and status 500, then read it back
with the production code. Before the fix:

- "pages" count (`Page.source != "external"`): 3 — the legacy row counted
- "crawled" count (`Page.source == "crawl"`): 1 — the legacy row excluded
- "errors" count (`!= "external"`, status >= 400): 1 — the legacy 500 counted as an internal error
- `checks/context.py` load(): the legacy row was fed to every check as an internal page

So the same row was both internal (pages, errors, checks input) and
not-crawled (crawled count, crawl-specific check sets). The dict-level
`_feed_url_waste` had the same shape: a bare `else` labelled any
non-"crawl", non-"external" page "sitemap".

## Fix

- `db/models.py`: the closed set is now pinned as constants next to
  the model, with a comment explaining the fail-open trap:
  `PAGE_SOURCES = ("crawl", "sitemap", "external")`,
  `INTERNAL_PAGE_SOURCES = ("crawl", "sitemap")`.
- Every SQL reader that used `Page.source != "external"` (19 sites)
  now uses `Page.source.in_(INTERNAL_PAGE_SOURCES)`, so an unknown
  value is consistently excluded from every internal bucket instead
  of silently joining it: checks/context.py load() (the feed to all
  checks), api/main.py crawl summary + overview + URL grid,
  api/chat.py page sets and grounding lookups, api/spider.py /pages,
  /images, /sitemaps, scoring/verification.py re-check rows,
  scoring/templates.py template samples, reports/paperform.py status
  charts, reports/pdf.py totals, pipeline.py stats total.
- `checks/indexability/__init__.py` `_feed_url_waste`: the bare
  `else: found[...] = "sitemap"` became an explicit
  `elif p.get("source") == "sitemap"`. Unknown values are skipped
  there, never assigned a bucket.
- Deliberately NOT changed: all positive `== "crawl"` / `== "sitemap"`
  / `== "external"` readers (already fail-closed), the in-memory
  queue logic in crawler/engine.py (literals only, same file), and
  the `Page.source` sort expression in api/main.py (ordering only,
  no branching; and its grid base filter now excludes unknown rows
  anyway). No migration: the fix is reader-side only, and the
  alembic head stays 553561ac008f.

Canonical rows behave byte-identically: `in_(("crawl", "sitemap"))`
agrees with `!= "external"` on every value the crawler can write.

## Tests

New `tests/test_page_source_partition.py`, 8 tests, all passing:

- constants pinned (`PAGE_SOURCES`, `INTERNAL_PAGE_SOURCES`);
- source guard: no `Page.source != "external"` in any production
  .py file (comment lines excluded);
- producer guard: every source literal in crawler/engine.py (queue
  seeds + `"source":` dict values) is inside PAGE_SOURCES and the
  full set is still written;
- behavioural, on synthetic in-memory SQLite rows (crawl 200,
  sitemap 200, unknown "legacy" 500, external 200): context.load
  returns only crawl + sitemap; api crawl_summary totals are
  crawled 1, pages 2, indexable 2, errors 0, redirects 0; PDF
  report_data totals are crawled 1, errors 0, redirects 0;
- dict level: a feed URL with source "legacy" is absent from the
  feed-url-waste finding while crawl/sitemap feed URLs are still
  reported with the right labels, plus a control with no unknown
  row.

Negative controls verified (fixes temporarily reverted, then
restored): the context-load test fails with the old `!= "external"`
predicate, and the feed-waste test fails with the old bare `else`.

## Tests

- Coordinator command, full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1304 passed, 4 skipped** (round 44 was 1296/4; +8 new tests,
  matches exactly: 1296 + 8 = 1304). Mocked/synthetic tests only,
  no live Postgres, crawl, or Gemini call.
- One self-inflicted break caught by the suite run: the first
  templates.py edit dropped a closing paren (the `in_(` adds one
  more open paren); fixed, then the full suite went green.
  `py_compile` on all touched files passes.
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 1154-1155, func.md5 on Link.to_url/from_url with the
  exact-url predicate). No key values anywhere.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker wat-dashboard`. No migration, no `wat-beat` change.
Note: `wat-beat` exists only in the standalone `wat/docker-compose.yml`
(Round 35); the full-platform compose has no `wat-beat` service, so do
not run `up -d wat-beat` against the full-platform stack (retention is
off by default there).

## Honest limits

- Fail-closed, not a fallback bucket: an unknown-source row is now
  excluded from every internal count and check, so it is visible
  nowhere rather than counted wrongly. If a future code change adds
  a fourth source value on purpose, its rows will silently drop out
  of the tool until the readers are updated — the producer guard
  test fails loudly in that case (a new literal outside PAGE_SOURCES
  breaks the suite), which is the tripwire, but it only fires when
  the tests run.
- No DB-level CHECK constraint was added: that needs a migration,
  and this round needs none. A hand-edited row with an unknown value
  is handled safely by the readers, but nothing stops one being
  written.
- Normalisation happens at the readers, not at construction:
  hand-built page dicts that bypass context.load() still carry
  whatever source string they hold; only the `_feed_url_waste`
  branch was hardened at dict level, because it was the one
  dict-level reader with a fail-open `else`. The other dict-level
  readers are positive `== "crawl"` / `== "sitemap"` checks, which
  already exclude unknown values.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
