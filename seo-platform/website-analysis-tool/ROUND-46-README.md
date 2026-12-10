# WAT iteration loop — Round 46: AI-review status constants

## What it covered

The AI-review status family ("ready" / "unavailable") was duplicated as raw
string literals on both sides of the review handoff: the writer
(api/ai_review.py) stored status="ready" / "unavailable", and the reader
(reports/pdf.py) compared row.status != "ready". A rename of the literal on
one side would silently break the other: a ready review omitted from the PDF,
or a stale review re-run instead of served from cache. The column default in
db/models.py was a third copy of "ready".

This round makes the values a single source of truth. No values changed, no
behaviour changed, only the duplication was removed.

## Changes

- db/models.py: new module constants AI_REVIEW_STATUS_READY = "ready" and
  AI_REVIEW_STATUS_UNAVAILABLE = "unavailable", defined just above class
  AiReview. The column default now uses AI_REVIEW_STATUS_READY, and the
  class docstring names the constants.
- api/ai_review.py: imports both constants from db.models and uses them in
  all four places (cache check in generate_review, the two "unavailable"
  store_review calls for no-key / model-failure, the "ready" store_review
  call on success).
- reports/pdf.py: imports AI_REVIEW_STATUS_READY from db.models and uses it
  in get_ai_review.
- tests/test_ai_review.py, tests/test_ai_review_api.py,
  tests/test_ai_review_eeat_stats_offmarket.py, tests/test_pdf_ai_review.py:
  assertions on the raw strings now use the constants (via the ai_review
  module or db.models), so the tests assert writer/reader agreement, not
  two independent literals.
- tests/test_ai_review_status_constants.py (new, 4 tests): pins the wire
  values ("ready" / "unavailable"), proves both modules import the same
  constant objects from db.models, and proves the agreement end to end with
  a real SQLite session and the real store_review / get_ai_review: a review
  stored ready is shown in the PDF, a review stored unavailable is hidden.

Note: the only remaining "ready" / "unavailable" literals in the tree are
the two constant definitions in db/models.py and prose in module docstrings
and one comment, which describe the values rather than using them.

## Suite

Full suite after this round, run as
SKIP_DB_TESTS=1 .venv/bin/python -m pytest tests/ -q
from ~/workspace/paperform/seo-platform-wat/wat:

1308 passed, 4 skipped (was 1304 passed, 4 skipped after round 45; +4 new
tests in test_ai_review_status_constants.py).

## Honest limits

- Mocked/synthetic only: the new tests use in-memory SQLite and the faked
  model paths already used by the existing AI-review tests. No live API
  calls, no live crawls, no live Gemini, no live Redis/Celery/Postgres.
- The migration b7c3e9a1f4d2_ai_reviews.py still carries its own
  server_default='ready' literal; migrations are historical records and were
  deliberately not touched.
- No migration added; alembic head is unchanged (553561ac008f).
- The md5 inspect_url filter in api/main.py (lines 1154-1155) was verified
  intact after this round.

## Install

Copy the files in this folder over the matching paths in
~/workspace/paperform/seo-platform-wat/wat (same relative paths), then
rebuild the wat-api / wat-worker / wat-dashboard containers. No manual
alembic step is needed for this round (no migration).
