# Round 47: dashboard API filter validation

## What it covered

Verify-first enumeration of the filter parameters on the API list
endpoints (`api/main.py`, `api/spider.py`). A throwaway probe against
the pre-fix tree confirmed the flagged problem was real, in four
places; the `q` filter language on `/pages` was already safe (unknown
field/value is a 400, pinned in `test_pages_search.py`), and the
remaining list params (`limit`/`offset` range checks, `site_id` id
lookup, spider endpoints) need no change.

Unknown filter values are now a 400 naming the parameter and the
allowed values, instead of a silent 200 with an empty list or a
silent fall back. Matching is case-insensitive and ignores surrounding
whitespace, so `critical` still filters as `Critical`.

- `GET /api/crawls/{id}/issues?category=` — closed set of four, the
  only values `score()` ever assigns, taken from
  `scoring/priority.py` `CATEGORY_ORDER`: Critical, Quick win,
  Strategic, Nice to have. Unknown value (e.g. `Critcal`) was 200
  with `[]`; now 400.
- `GET /api/crawls/{id}/issues?module=` — modules are an open set
  (each check names its own), so the allowed values are the modules
  this crawl actually has, read from its own issues. A typo
  (`On-pag`) or a module with no issues in this crawl (`Security`)
  was 200 with `[]`; now 400 naming the modules present. A crawl
  with no issues at all has no modules, so the filter is left alone
  and returns `[]` as before.
- `GET /api/crawls/{id}/pages?sort=` — the 21 grid column keys, now
  listed as `PAGE_SORT_KEYS` beside `_sort_expr`. An unknown key was
  silently ignored (default depth/inlinks order); now 400.
- `GET /api/crawls/{id}/pages?dir=` — must be `asc` or `desc`. Any
  other value was silently treated as `asc`; now 400.

One existing test pinned the old behaviour and was updated to pin
the new one: `test_pages_search.py::test_sorting` (unknown sort key
now 400s instead of falling back to the default order).

## Dashboard

No dashboard change needed. It calls `/issues` with no query params
(`CrawlView.js`, `SpiderView.js`) and passes only `COLSETS` keys
(all 21 are in `PAGE_SORT_KEYS`) with `dir` `asc`/`desc`, so nothing
it sends is newly rejected.

## Files

- `api/main.py` — `_match_enum` helper, `ISSUE_CATEGORIES`,
  `PAGE_SORT_KEYS` / `PAGE_SORT_DIRS`, validation in `issues()` and
  `pages()`.
- `tests/test_filter_validation.py` — new, 40 tests: 400s for unknown
  values (naming the allowed values), acceptance of every valid
  category (4), every module present in the crawl (3), every sort key
  (21), case/whitespace tolerance, empty-crawl module behaviour,
  combined category+module, and a sync pin between `PAGE_SORT_KEYS`
  and `_sort_expr`.
- `tests/test_pages_search.py` — one assertion updated (see above).

## Suite

Full suite after this round: 1348 passed, 4 skipped (was 1308
passed, 4 skipped after round 46; +40, all in the new test file).
Run with
`SKIP_DB_TESTS=1 <venv>/bin/python -m pytest tests/ -q` from
`seo-platform-wat/wat`.

## Honest limits

- Mocked/synthetic only: TestClient + in-memory SQLite, no live
  Postgres, Celery, crawl, Gemini or dashboard. No live browser
  check that the dashboard still loads.
- `module` validation is per-crawl, by design: a module that is real
  in the codebase but has no issues in this crawl is a 400 naming
  what the crawl has, not an empty list. If a future dashboard
  dropdown is built from a fixed module list, selecting an empty
  module would surface that 400 instead of "no issues".
- Not covered: `report-designed.pdf` option params (`template_id`,
  `typography`, `chart_palette`, `status`, `paper`) — not list
  filters, left as-is; `/api/crawls?site_id=` — id lookup, an
  unknown id returning `[]` is normal id semantics.
- No migration added; alembic head unchanged (`553561ac008f`).
- The md5 `inspect_url` filter in `api/main.py` (now lines
  1216-1217, `func.md5(...)` with the exact-url predicate) is
  intact and untouched.
