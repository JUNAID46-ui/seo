# SEO Spider full report export

Johna reported (2026-12-04) that the Spider report has no full CSV
export, only the currently visible tab exports. This is the fix,
built the way he asked for the linking feature: in separate new
files only, no existing file touched, no migration, no rebuild of
the WAT stack.

## The choice Johna was asked to make, and how it was settled

The assistant had asked: build it in separate new files, or a small
fix inside SpiderView and api/spider.py. Johna's strict rule for
this tool is purani files nahi cherni, working code ko haath bhi
nahi lagana, and he already authorised building our own API when
it makes the work easier. So this was built the separate-files
way, as its own standalone API, exactly like the linking API.
Nothing in SpiderView, api/spider.py, api/main.py or any other
existing file was edited.

## What it exports

All 21 Spider tabs, each as its own CSV, plus summary.csv and
issues.csv, 23 files in total, also available as one zip:

internal, response, url, titles, meta, h1, h2, content, images,
canonicals, directives, hreflang, js, links, schema, social,
local, tech, security, external, sitemaps, summary, issues.

Tabs, columns and the "All" view mirror
dashboard/components/spider/tabs.js. Booleans are written Yes/No
and list columns are joined with " | ", matching the Indexability
column the dashboard already exports that way. One documented
difference: booleans the single-tab browser export writes as
true/false are written Yes/No here. CSV formula injection is
neutralised the same way as the linking report: a cell starting
with =, +, -, @, tab or CR gets a leading single quote.

Not included, by design: the dashboard's per-filter views (the
filters are a view on these same rows, so filter in the CSV), and
Custom Search / Custom Extraction results (those are ad-hoc
queries, not part of the Spider report).

## Files in this delivery (5 new files, nothing else)

- checks/spider_export.py, the export builder, reuses the existing
  api/spider.py row builders by import, reads a finished crawl
  read-only, never crawls, never writes to the crawl tables.
- spider_export_api.py, standalone FastAPI app, port 8013.
- run_spider_export.py, CLI.
- tests/test_spider_export.py, 6 tests.
- SPIDER_EXPORT.md, this file.

## Install

Copy the 5 files into the WAT folder, keeping the same paths
(checks/spider_export.py, spider_export_api.py,
run_spider_export.py, tests/test_spider_export.py). No alembic
migration, no docker rebuild, no dashboard change.

## Run it

CLI, from the WAT folder:

    python run_spider_export.py <crawl_id>

Writes ./spider-export-output/crawl-<id>/ with the 23 CSVs and
spider-export-crawl-<id>.zip.

API, from the WAT folder:

    uvicorn spider_export_api:app --host 127.0.0.1 --port 8013

Port 8013: 8010, 8011, 8012, 8020-8023, 8080, 8090, 3000 and 3010
are already taken. Endpoints:

- GET /health, public.
- GET /api/spider-export/crawls/{id}/tabs, tab list with row counts.
- POST /api/spider-export/crawls/{id}/export, rebuild the files.
- GET /api/spider-export/crawls/{id}/export/{name}.csv, one of the
  23 names.
- GET /api/spider-export/crawls/{id}/export-all.zip, all 23 CSVs.

Auth mirrors the linking API: when WAT_API_TOKEN is set, every
route except /health needs Authorization: Bearer <token>, and
/docs, /redoc and /openapi.json are closed the same way. When no
token is set, local requests work without one.

## Verification (assistant, this VM)

- New tests: 6 passed, 0 failed
  (pytest tests/test_spider_export.py -q).
- Existing linking tests still pass: 47 passed, 0 failed
  (tests/test_linking.py + tests/test_linking_api.py).
- Live HTTP smoke test on a seeded SQLite crawl: /health 200,
  /tabs 200 with 21 tabs, export-all.zip 200 with 23 files,
  titles.csv 200, unknown crawl 404.
- No existing file edited: only the 5 new files were added.

## Not tested

No live Postgres, no live crawl, no Docker run here, so the first
real check is on Johna's machine: run it against a real finished
crawl (packboxes is the obvious one) and open the zip. If a real
crawl has a heading, image or header shape the seeded tests did
not cover, the export for that tab could fail, and that would
show up as a 500 on that crawl, not a wrong CSV.
