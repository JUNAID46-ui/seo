# Content Export triggers (dashboard button + Ask AI chat)

The missing half of what Johna asked on 2026-12-08: internal linking
got its button + chat triggers the same night, content extraction only
got its engine (wat-content-export.zip, CLI-shaped). This zip adds the
same two triggers for content extraction, so Johna never has to run a
command or type a crawl id.

## What it does

On a finished crawl, on Johna's ask only, never automatically:

- Dashboard: the crawl view gains a **Content export** tab (key `e`).
  It shows a **Run content extraction** button, the counts (exported /
  skipped / total), a **Download content zip** button, and a table of
  pages (page, .md file, title, words, status, reason).
- Ask AI chat: asking for the content (English or Roman Urdu, for
  example "content extract karo", "har page ka content nikal do",
  "wordpress se content export karo", "migration export karo") runs
  the export and answers with the counts, the skipped reasons and a
  **Download content zip** button.
- The zip is the same as the CLI produces: one .md file per page
  (metadata + content, nav/footer/sidebar/ads removed) plus
  `index.csv`.

## How it works

The export engine (`checks.content_extract.write_content_export`)
runs in-process inside wat-api, exactly like the linking analysis:
no new service, no new port. The dashboard reaches the new endpoints
through the existing same-origin `/api/wat` proxy, and Ask AI calls
the same functions in-process. Auth is the existing token: the router
is mounted with `require_api_token`, like the spider / chat /
AI-review / linking routers.

Results are cached under `/tmp/content-export-output/crawl-<id>/`
(the only writable path in the read-only wat-api container), so a
second view or download is a fast read, never a re-run. The export
is deterministic over the stored crawl data, so a cached result
always matches a fresh run. `CONTENT_EXPORT_DIR` overrides the cache
base (used by the tests). If the wat-api container is recreated,
`/tmp` is empty and the next view re-runs the export; on Johna's
174-page site that takes seconds.

Limits, same as linking: on a very large crawl the chat call can
time out after 70 seconds, but the zip is still cached and a repeat
ask returns the summary immediately.

## Files in this zip

New files (paths are relative to the website-analysis-tool folder):

- `api/content_export.py` — the router (run / status / pages /
  download), the chat intent (`is_content_export_request`) and the
  chat answer (`content_export_chat_answer`).
- `dashboard/components/ContentView.js` — the Content export tab.
- `tests/test_content_export_triggers.py` — 28 tests.
- `CONTENT_EXPORT_TRIGGERS.md` — this file.

Changed files (full files, same as the linking-triggers zip did):

- `api/chat.py` — one import + one intercept, after the linking
  intercept, before `ai_answer`. Content questions are checked
  before the AI so a configured model cannot answer them from memory.
- `api/main.py` — one import + one `include_router` line with
  `require_api_token`.
- `dashboard/components/CrawlView.js` — one import, one tab
  (`Content export`, key `e`), one view line.

No migration, no new dependency, no change to the export engine, the
crawler or the worker. The chat intent is deliberately narrow:
"thin content", "duplicate content", "content issues", "content
freshness" and the spider export never trigger an export.

## Endpoints

- `POST /api/crawls/{id}/content-export/run` — run the export.
  404 unknown crawl, 409 crawl not done. Returns
  `{crawl_id, exported, skipped, total, zip}`.
- `GET /api/crawls/{id}/content-export` — whether an export is
  cached, with summary counts. Never runs an export.
- `GET /api/crawls/{id}/content-export/pages?limit=100&offset=0` —
  cached index rows. 404 when no export has been run yet.
- `GET /api/crawls/{id}/content-export/download` — the zip
  (`content-export-crawl-<id>.zip`). Runs the export first when
  nothing is cached. 404 unknown crawl, 409 crawl not done.

## Install (Johna's Windows machine, CMD)

Extract `wat-content-export-triggers.zip` with replace into the
website-analysis-tool folder:

```
C:\Users\MBS\Downloads\seo-platform-complete-source-2026-12-09\seo-platform\website-analysis-tool
```

Then rebuild wat-api and wat-dashboard once, from the platform folder:

```
cd C:\Users\MBS\Downloads\seo-platform-complete-source-2026-12-09\seo-platform
docker compose -f docker-compose.full-platform.yml up -d --build wat-api wat-dashboard
```

Then open a finished crawl at http://localhost:3010, press `e` or
click **Content export**, press **Run content extraction**, and press
**Download content zip**. Or ask in Ask AI: "content extract karo".

## Tests

```bash
pytest tests/test_content_export_triggers.py -q
```

Seeded SQLite crawls only, no live crawl, no network. Covers the
chat intent (English + Roman Urdu matches, unrelated questions
ignored), the button endpoints (run / status / pages / download),
the real zip contents (3 .md + index.csv on the seeded crawl),
404 / 409 / 401 / 503, and the cache (second download is byte
identical). Run the neighbouring suites too after install of this
zip in the tree: `pytest tests/test_content_export.py
tests/test_linking_triggers.py tests/test_chat.py -q`.
