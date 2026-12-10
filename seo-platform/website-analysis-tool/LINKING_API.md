# WAT Linking API

Standalone API for the local linking feature (URL classification,
similarity grouping, internal link recommendations, redirect map,
cannibalization). New files only: `linking_api.py`,
`tests/test_linking_api.py`. No existing file is changed, and there is
no dashboard wiring yet, because that would mean editing existing
files.

## Run

From the `website-analysis-tool` folder:

```
uvicorn linking_api:app --host 127.0.0.1 --port 8012
```

Default port is 8012. Ports 8000, 8010, 8011, 8020-8023, 8080, 8090,
3000 and 3010 are already taken by the Paperform / WAT / security
stacks.

## Environment

| Variable | Meaning |
| --- | --- |
| `DATABASE_URL` | Same value the WAT stack uses. Falls back to `config.settings.database_url` when unset. |
| `LINKING_PORT` | Port when running `python linking_api.py` directly. Default 8012. |
| `LINKING_OUTPUT_DIR` | Where analysis files go. Default `./linking-output`. |
| `WAT_API_TOKEN` | Optional. When set, every route except `/health` needs header `Authorization: Bearer <token>` (missing/wrong token returns 401). When unset, local requests are allowed without a token. The API docs (`/docs`, `/redoc`, `/openapi.json`) follow the same rule: open when no token is set, 401 without a valid Bearer token when one is set. |

No keys in files, no Gemini key, no other AI API key, no external AI
call anywhere. The analysis is local (TF-IDF over stored crawl data)
and read-only on the crawl; it never crawls and never auto-applies
redirects. Generated Apache/nginx rules are in the HTML report and
must be reviewed before applying.

## Endpoints

Base URL in the examples: `http://127.0.0.1:8012`. Replace
`<crawl_id>` with a finished crawl id. All list endpoints support
`?limit=` (default 100, max 500) and `?offset=` (default 0).

Health (public, no auth):

```
curl http://127.0.0.1:8012/health
```

Run the analysis (writes the 4 linking tables when the migration is
applied; `?files_only=true` writes CSV/HTML files only):

```
curl -X POST "http://127.0.0.1:8012/api/linking/crawls/1/analyze"
curl -X POST "http://127.0.0.1:8012/api/linking/crawls/1/analyze?files_only=true"
```

List endpoints. If the analysis has not been run yet for that crawl,
each returns 404 telling the caller to POST analyze first. It never
returns an empty success and never triggers a silent re-crawl.

```
curl "http://127.0.0.1:8012/api/linking/crawls/1/classifications"
curl "http://127.0.0.1:8012/api/linking/crawls/1/classifications?classification=spam"
curl "http://127.0.0.1:8012/api/linking/crawls/1/recommendations"
curl "http://127.0.0.1:8012/api/linking/crawls/1/recommendations?source_url=https://example.com/blog/"
curl "http://127.0.0.1:8012/api/linking/crawls/1/redirects"
curl "http://127.0.0.1:8012/api/linking/crawls/1/cannibalization"
curl "http://127.0.0.1:8012/api/linking/crawls/1/clusters"
```

CSV export (name is one of `classifications`, `recommendations`,
`redirects`, `cannibalization`, `clusters`):

```
curl -o classifications.csv "http://127.0.0.1:8012/api/linking/crawls/1/export/classifications.csv"
```

Standalone HTML report:

```
curl "http://127.0.0.1:8012/api/linking/crawls/1/report.html"
```

With a token set:

```
curl -H "Authorization: Bearer $WAT_API_TOKEN" "http://127.0.0.1:8012/api/linking/crawls/1/classifications"
```

## Notes for later work

- Results come from the four linking tables when they hold rows for
  the crawl; in files-only mode the same endpoints fall back to the
  generated CSV files, even when the tables exist but are empty.
  Clusters are not stored in a table, so they are always served from
  `clusters.csv`. In files-only
  mode the cannibalization `losers` field is a human-readable string
  (`url (action); ...`) because the CSV flattens the loser objects;
  in DB mode it is the full list of loser objects with
  `redirect_to_winner` / `redirect_code` / `redirect_reason`.
- The API reuses `checks/linking.analyze_crawl` and
  `run_linking.run`, so the CLI and the API always compute the same
  result. A future dashboard tab only needs to call these endpoints;
  no existing file has to change for that.
- Tests: `pytest tests/test_linking_api.py -q` (TestClient + temp
  SQLite, 13 tests).

## Not live tested

- No Docker run, no live Postgres, no live crawl, no live server
  run (uvicorn was not started against a real database here).
- Auth was tested only with TestClient and a token set in the test
  process, not against a running server.
- No dashboard tab, no PDF section: both would need edits to
  existing files, which Johna's rule forbids.
