# Round 48: key-coverage AST extractor hardening

## What it covered

Round 42's guard (`tests/test_issue_key_coverage.py`) detects a dead
root-cause mapping only through the referencing patterns its targeted
AST extractor knows: `has()` args, `issue_keys=` lists, the
`template_gaps` element dict, and the key-gathering comprehensions.
A dead key read through any other pattern (`.get()`, a membership
test, a set literal, a subscript, ...) slipped past silently. This
round hardens the extractor so it is pattern-independent.

Verify-first, before any edit: a scratch probe parsed a synthetic
module with a dead key referenced three ways the old extractor does
not know (`.get()`, `in self.issues`, a set literal under an
unwatched variable name). The old extractor found none of them, so
the old dead-mapping test passed silently; the new scan found all
three. That probe is now a test in the file (the negative control),
not a throwaway.

The hardening, in `tests/test_issue_key_coverage.py` only (no
production code changed):

- `_key_like_refs(tree)` — a second, independent extraction method:
  every string literal in `scoring/root_cause.py` that looks like an
  issue key (lowercase, hyphenated, `KEY_LIKE`), wherever it sits in
  the file. A key read through any pattern at all leaves such a
  literal behind, so a dead mapping can no longer hide behind a new
  referencing pattern. Verified on the real file before building it:
  the scan finds 90 hyphenated literals: the 55 targeted refs plus
  35 cause keys (one string, `sitewide-noindex`, is both a targeted
  ref and a cause key), leaving exactly 1 genuine non-key literal —
  so the scan has zero false positives on the current tree once
  those two classes are removed.
- `_cause_keys(tree)` — the cause keys, derived from the file itself
  (the `key=` argument of every `Engine.add()` call, including the
  literal parts of f-string cause keys `removed-section-` and
  `template-gap-`). Cause keys are removed from the scan side only,
  so a targeted ref that happens to equal a cause key is still
  checked.
- `NON_KEY_LITERALS` — the classified non-key hyphenated literals.
  Today exactly one: `moved-sitewide`, the variant-class label
  returned by `_variant_class()` and used as a redirect-group key in
  `redirects()`, not an issue key.
- `test_no_dead_mapping` now uses the union of both methods:
  `_targeted_refs | (_key_like_refs - _cause_keys)`, minus the
  written keys. The 6 original tests still pass unchanged in
  behaviour; 4 new tests pin the hardening.

## New tests (4)

- `test_literal_scan_catches_patterns_the_targeted_extractor_misses`
  — the negative control: a synthetic module with three phantom dead
  keys via `.get()`, a membership test, and a set literal. Asserts
  the old extractor misses all three (the blind spot, pinned so the
  control stays honest) and the hardened version catches all three.
- `test_literal_scan_sees_every_targeted_ref` — agreement between the
  two methods: every targeted ref the scan misses must be a
  single-word key (the documented blind spot below). Today the scan
  sees all 55 targeted refs.
- `test_literal_scan_precision` — every hyphenated literal the scan
  finds must be a targeted ref or a cause key. A new literal fails
  here loudly: either a dead mapping via a new pattern, or a new
  non-key literal to classify in `NON_KEY_LITERALS` with a reason.
- `test_non_key_literals_are_current` — `NON_KEY_LITERALS` must name
  only literals still in the file (mirrors
  `test_decision_list_is_current` for `EXPECTED_UNMAPPED`).

## Files

- `tests/test_issue_key_coverage.py` — the two new helpers, the
  `KEY_LIKE` / `NON_KEY_LITERALS` definitions, the hardened
  `test_no_dead_mapping`, the 4 new tests, and a round-48 paragraph
  in the module docstring. No production file changed.

## Suite

Full suite after this round: 1352 passed, 4 skipped (was 1348
passed, 4 skipped after round 47; +4, all in this file). Run with
`SKIP_DB_TESTS=1 <venv>/bin/python -m pytest tests/ -q` from
`seo-platform-wat/wat`.

## Honest limits

- Mocked/synthetic only: the guard reads source text with `ast` /
  regex, no live Postgres, Celery, crawl, Gemini or dashboard. The
  negative control runs on a synthetic module, not on a real dead
  mapping in production code.
- Residual blind spots of the literal scan, by construction (also
  documented in the test file's docstring):
  - Single-word keys have no hyphen, so the scan cannot tell them
    from ordinary words like "title" or "pages". Today the only
    single-word written key is `cannibalization`, deliberately
    unmapped, and it stays covered only by the targeted patterns.
    Every mapped written key today is hyphenated (verified).
  - A key string that exactly equals a cause key, read only through
    a pattern the targeted extractor does not know, is subtracted
    with the cause keys. Today only `sitewide-noindex` collides,
    and it is a written key, so it cannot be dead.
- The cause-key exclusion rests on the file's own convention that
  every cause is created through `Engine.add(key=...)`. A cause
  created through a different call would fail the precision test
  loudly rather than slip past.
- No migration added; alembic head unchanged (`553561ac008f`).
- The md5 `inspect_url` filter in `api/main.py` (lines 1216-1217,
  `func.md5(...)` with the exact-url predicate) is intact and
  untouched.

## Install

Extract with replace over the work tree (`seo-platform-wat/wat`),
no rebuild or migration needed (test-only change). Re-run the suite
to confirm: 1352 passed, 4 skipped.
