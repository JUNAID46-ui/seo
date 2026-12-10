# Round 42 — free-string sweep + issue-key linkage audit

Two items. Ran sequentially, one worker at a time. No transient
failures this round. This is the FINAL round of the loop: per Johna's
instruction (2026-12-03 08:54 PKT) there are no more intermediate
deliveries and no round 43; one final cumulative zip is built by the
main agent when the loop finishes.

## 1. Systematic sweep for other free-string comparisons gating
## behaviour (round-41 follow-up (a))

5 production files, 8 lines + 1 import, + 8 tests in new
`tests/test_free_string_sweep.py`.

The confidence rounds (39-41) fixed one label family — exact string
equality on a free string silently changing behaviour when the string
is renamed. The sweep audited every exact string comparison that
branches behaviour in `scoring/`, `checks/`, `api/`, `reports/`,
`crawler/`, `worker/`, `integrations/`, `db/` (crawl `status`, issue
`module`, issue `source`, `index_reason` strings, `Crawl.stats` keys,
AI-review `status`, Celery task states, dashboard-facing API filters,
sitemap `kind`/`generator`, guard vendor, heading/link zones, schema
`og:type`/`schema_types`, PageSpeed category, GSC verdict/kind,
`loading="lazy"`, NAP branch source, `root_cause.py` key literals).
Full audit table in the worker's report (summarised in the BACKLOG
round-42 log entry). Two load-bearing families found outside
confidence, both fixed with minimal round-40-style normalisation:

Fix 1, issue module "Opportunity" (the direct confidence parallel).
One writer, `checks/search_console/__init__.py` striking-distance
(impact 3, WEIGHT 6), two readers. A renamed spelling used to cost up
to 6 health points and list the opportunity under "unexplained" in the
PDF. No evidence field exists to drive this off (the other 19 module
values are display-only), so the two comparisons were normalised,
round-40 style, rather than building a 20-value module enum:
- `scoring/priority.py:86`: `i["module"] == "Opportunity"` became
  `(i["module"] or "").strip().lower() == "opportunity"`
- `reports/pdf.py:96`: `i.module != "Opportunity"` became
  `(i.module or "").strip().lower() != "opportunity"`

Fix 2, Page `index_reason` literals. Writers are in-tree
crawler/verification literals; readers were exact and inconsistent
(the existing `_feed_handled` in
`checks/indexability/__init__.py:298` already lowercases this exact
string, which is the in-tree precedent followed):
- `checks/indexability/__init__.py:519` (robots-blocks): `==
  "Blocked by robots.txt"` became strip/lower compare. A drifted
  spelling used to silently kill the robots-blocks issues (impact 4
  sitemap, impact 1 linked).
- `checks/indexability/__init__.py:549` (sitemap-dirty): `!= "Blocked
  by robots.txt"` became strip/lower; `"noindex" not in ...` became
  `.lower()`; the hard-coded `"Recovered on re-check (content not
  re-fetched)"` literal became `RECOVERED_UNPARSED.lower()` using the
  constant that already exists in `scoring/verification.py:25` (new
  import at `checks/indexability/__init__.py:6`; no cycle, verification
  imports only config/crawler/db). A drifted spelling used to
  false-positive robots-blocked, noindex, and recovered-unparsed URLs
  as dirty.
- `checks/site_quality/__init__.py:860` (sitemap-stale-files): same
  robots normalisation as above.
- `checks/indexability/__init__.py:353` (bot-protection issue, impact
  4) and `checks/navigation.py:137` (menu-target state):
  `startswith("Bot protection")` became case-insensitive startswith.
  The prefix design already isolates the free-form vendor suffix; only
  the fixed prefix was fragile. Display text keeps the original reason
  spelling.

No scoring numbers, priority bands, health deductions, or API/PDF
output shapes changed. Canonical spellings behave byte-identically.
`api/main.py` untouched for this item.

New tests (`tests/test_free_string_sweep.py`, 8 tests, all passing):
they pin renamed-value behaviour end to end — health() 100 vs 94 for
`opportunity` / `  Opportunity ` / `On-page` / None; PDF
`report_data()["unexplained"]` excludes a lowercase-`opportunity`
issue but keeps the control; robots-blocks raised for `blocked by
robots.txt` and `  Blocked By Robots.Txt `; sitemap-dirty excludes
lowercase robots / lowercase recovered-unparsed / capitalised
`Noindex` while still listing a genuine 404 control; bot-protection
raised for lowercase and all-caps prefixes; lowercase bot-protection
menu target flagged in navigation with the original reason in the
state text; and `indexability.RECOVERED_UNPARSED ==
verification.RECOVERED_UNPARSED` pins the single source of truth.
Negative control: the worker temporarily reverted all eight
comparisons to the old exact logic, and all 8 new tests failed; after
restoring the fixes, all 8 pass again.

Benign, audited, not changed (see the BACKLOG log entry for the full
table): crawl `status` (writers are exactly 5 in-tree literals,
documented in the `db/models.py:29` comment; mismatches fail loud
(409) or safe); AI-review `status` "ready" (writers exactly two
literals in one file; a rename would re-run the LLM every time and
omit the review from the PDF — visible, not silent); Page `source`
"crawl"/"sitemap"/"external" (single producer family in
`crawler/engine.py`, closed 3-value partition; caveat: values persist
in DB rows, so if the set ever changed, old rows would mis-partition
with no migration — the set has never changed); issue `source`
(display/pass-through only, no branching reader); issue
`category`/`severity` (computed from impact/effort ints;
`CATEGORY_ORDER` lookup would KeyError loudly); `Crawl.stats` keys
(all `.get` with defaults, missing fails safe); Celery task states (no
code branches on a Celery state at all); health
`worker`/`redis`/`worker_tasks` "ok"/"error"/"not_configured"
(produced by functions in the same file, closed and co-located);
rendering "auto"/"raw"/"js" (API validates `^(auto|raw|js)$` at
`api/main.py:122`, 422 otherwise; `stats.mode` readers are wording
only); GSC kind "summary"/"rows" (closed pair; mismatch would visibly
drop the GSC summary); dashboard-facing API filters (unknown values
return an error message or an empty list, both visible, not silent);
sitemap `kind` "index"/"urlset" (closed vocabulary mirroring XML root
names, single producer); sitemap `generator` "WordPress core"/"Unknown"
(single producer `sitemap_generator()`); guard vendor "CAPTCHA"
(closed `MARKERS` list, reader in the same function); heading/link
zones (readers already use the `NAV_ZONE` constant and `_CHROME_ZONES`
set); schema `og:type` "article"/"product", `schema_types` "Review",
PageSpeed category "SLOW"/"AVERAGE", GSC verdict "PASS",
`loading="lazy"`, NAP branch source "site"/"Google listing" (external
data or same-file display-only); `root_cause.py:188` `cls == "moved"`,
`site_quality.py:246` `"Cross-domain" == "yes"` (writer and reader in
the same function, 4-6 lines apart); `api/chat.py:1371`
`classify_statement` status "ok" (internal, same file). Issue keys in
`root_cause.py` were observed, out of scope for this item, and are
item 2 below.

## 2. Issue-key linkage audit (round-42 (a) flag)

`scoring/root_cause.py` + `api/ai_review.py` + `api/chat.py` + new
`tests/test_root_cause_round42.py` (14 tests) + new
`tests/test_issue_key_coverage.py` (6 tests).

Audit results: written keys **170** (160 static `key="..."` in
`checks/`, plus 2 pipeline writers in `pipeline.py`:
`internal-http`, `external-broken`, plus 8 dynamic expansions:
`schema-article/product/service` from `PAGE_TYPES` labels,
`nap-name/address/phone/hours/website-mismatch` from the titles dict),
plus one open family that cannot be enumerated:
`version-mismatch-{plugin}` (one key per plugin name). Mapped in
`scoring/root_cause.py`: **53 before, 55 after** this round. Dead
mappings (mapped but never written): **zero**. The audit's fear was
unfounded in that direction: every referenced key has a live writer,
including `internal-http`, which is written only in `pipeline.py`,
not in `checks/`. Written but unmapped: **117 before, 115 after**.
The engine was never a 1:1 mapping (only ~31% of keys have a cause);
the PDF "unexplained" list is by design for most of them. Verdict rule
applied per key: a cause exists only where symptoms share one
evidenced underlying fix, or where the issue's own fix does not
already state the cause.

Genuine gaps fixed, minimal:
1. `scoring/root_cause.py`: new `exact_duplicates()` cause
   (`exact-duplicates`, key `duplicate-exact`). Its weaker sibling
   `duplicate-near` already groups under `near-dup-swap`, but the
   mechanism differs (same page under several URLs with no canonical,
   fix by picking one URL and 301/canonicalising), so it is its own
   cause reading the check's `{"groups": [...]}` evidence, not an
   extra key on `near-dup-swap`.
2. `scoring/root_cause.py`: new `redirect_loops()` cause
   (`redirect-loop`, key `redirect-loops`), reading the issue's `{url:
   "A -> B -> A"}` evidence. Deliberately NOT folded into
   `redirects()`: a loop has no final URL, so the "moved pages" cause
   would tell the user to update links to a destination that does not
   exist. Loop-start pages are now filtered out of `redirects()`
   groups for the same reason (previously a loop page was classed
   "moved" and got wrong advice).
3. `api/ai_review.py`: `CONTACT_KEYS` gains `phone-area-code-city`
   (the contact cause covered 5 keys, the digest only 4; same drift
   class as B-N44 `multi-number-routing`); `FOOTER_KEYS` gains
   `hidden-headings` (the set already holds non-footer
   `hidden-content`, so this matches the `template_chrome` cause key
   set).
4. `api/chat.py`: `_answer_phone` now covers all three phone keys
   (`phone-invalid`, `phone-area-code-city`, `multi-number-routing`)
   instead of only `phone-invalid`; a site whose only phone finding
   was an area-code mismatch used to be told "No invalid phone
   numbers". `phone-invalid` stays first and keeps its evidence rows.
   One shared handler, so both the local and DB paths are fixed.

Other key lists checked and in sync, no change: chat `NAP_KEYS`
matches the `nap_consistency` cause exactly; `api/ai_review.py`
`img-broken` lookup, `reports/paperform.py` `crawl-coverage` lookup,
dashboard `CrawlView.js`/`tabs.js` lookups are all graceful
single-key reads of live keys. `FOOTER_KEYS` vs `template_chrome` is
now equal too (see fix 3).

Deliberately unmapped (115 keys, full list in
`tests/test_issue_key_coverage.py` `EXPECTED_UNMAPPED`): standalone
findings whose issue already carries the root-cause-level fix (most of
the list, e.g. `thin-content`, `server-errors`, `soft-404`,
`sitemap-missing`, `review-spam`, form/a11y/heading/title/schema
singletons — grouping them would invent a shared cause the evidence
does not support); Google-side observations with no site-side cause
(`gsc-canonical`, `gsc-not-indexed`, `traffic-nonindexable`,
`cannibalization`); `striking-distance` (Opportunity module, already
excluded from PDF "unexplained" by design); near-misses considered and
rejected with reasons recorded in the test docstring
(`canonical-to-bad`/`links-to-noncanonical` have no template grouping
to fold into; `external-broken` fix differs from `broken-internal`;
`branch-no-location-page`/`nap-not-on-google`/`schema-none-sitewide`
are self-contained singletons).

Coverage test (the durable guard, not a framework): new
`tests/test_issue_key_coverage.py` (6 tests). The written set is
derived at test time by scanning `checks/` + `pipeline.py` source
(plus dynamic families expanded from `PAGE_TYPES` and the nap titles
dict); the mapped set is derived from `root_cause.py` source (all
issue-key literals plus targeted AST extraction of `has()` args,
`issue_keys` lists, the `template_gaps` element dict, and
key-gathering comprehensions). It fails loudly on: a new check key
with no mapping decision, a dead mapping, a stale entry in
`EXPECTED_UNMAPPED`, a remapped key still listed there, and drift
between `CONTACT_KEYS`/`FOOTER_KEYS`/`NAP_KEYS`/chat handler tuples
and the cause key sets they mirror. Negative controls verified (in
`/tmp`, removed): a fake new key, a fake dead mapping, and a removed
key each fail as intended. Honest limit, stated in the test docstring:
it pins linkage at the key-string level only; whether each cause fires
on real evidence is covered by the behavioural root-cause tests.
Second limit: dead-mapping detection relies on the AST extractor
covering the referencing patterns in use; a dead key introduced via a
brand-new referencing pattern would slip past the dead check (the
intersection path still counts written keys referenced by any literal
pattern).

New `tests/test_root_cause_round42.py` (14 tests, round-19 style
hand-built issue dicts): exact-duplicates fires alone and in `run()`,
separate from `near-dup-swap`, fires without groups evidence, quiet
without the key; redirect-loop fires, quiet without the key, and loop
pages get only the loop cause while a genuinely moved page still gets
`redirect-content`; chat phone answers area-code-only and
multi-number-only cases, keeps the "No invalid phone numbers" reply
when none exist, keeps invalid-number evidence rows first; digest
contact/footers include the two newly synced keys. Targeted:
`test_issue_key_coverage.py` + `test_root_cause_round42.py`: 20
passed.

## Tests

- Coordinator-verified full suite in the durable venv
  (`SKIP_DB_TESTS=1 .../.venv/bin/python -m pytest tests/ -q`):
  **1288 passed, 4 skipped** (round 41 was 1260/4; +28 new tests:
  8 free-string sweep + 6 key coverage + 14 round-42 root-cause,
  matches exactly: 1260 + 8 + 20 = 1288). Mocked/synthetic tests
  only, no live Postgres, crawl, or Gemini call.
- `api/main.py` md5 `inspect_url` filter verified intact by direct
  read (lines 1080-1085). No key values anywhere.

## Install

Extract into `website-analysis-tool\`, replace on conflict, then
`docker compose -f docker-compose.full-platform.yml up -d --build
wat-api wat-worker wat-dashboard`. No migration, no `wat-beat` change.
Note: `wat-beat` exists only in the standalone `wat/docker-compose.yml`
(Round 35); the full-platform compose has no `wat-beat` service, so do
not run `up -d wat-beat` against the full-platform stack (retention is
off by default there).

## Honest limits

- Case/whitespace normalisation only covers case/whitespace drift,
  same as rounds 40-41: a synonym rename ("Opportunities", "Blocked by
  robots", "Manual check needed") still breaks, by design, with no
  guessing at synonyms. Normalisation happens at the readers, not at
  construction: hand-built issue/page dicts that bypass `Ctx.add`/the
  crawler get no canonicalisation, but the readers now tolerate their
  spellings. DB rows written by older code keep whatever strings they
  hold; the fixes make the readers tolerate case/whitespace variants
  of those rows, which is the main practical benefit.
- The key-coverage test pins linkage at the key-string level only;
  whether each cause fires on real evidence is covered by the
  behavioural root-cause tests. Dead-mapping detection relies on the
  AST extractor covering the referencing patterns in use; a dead key
  introduced via a brand-new referencing pattern would slip past the
  dead check.
- The `version-mismatch-{plugin}` key family cannot be enumerated
  (one key per plugin name); it is handled as an open family in the
  coverage test, not as individual keys.
- DB tests skipped via `SKIP_DB_TESTS=1`; backend PHP tests not run
  (out of scope).
- This is the final round. Per Johna's instruction, the loop stops
  here: no round 43, no more intermediate deliveries. The main agent
  builds one final cumulative zip for him to install once.
