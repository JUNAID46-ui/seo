# SEO Platform: Website Analysis + PDF Studio + AI Chat

## Shuru kaise karein (Docker)

```bash
cp backend/.env.example backend/.env
```

```bash
cp website-analysis-tool/.env.example website-analysis-tool/.env
```

```bash
docker compose -f docker-compose.full-platform.yml up --build -d
```

| Kya | Kahan |
|---|---|
| PDF Studio (documents, document AI chat, Intelligence runs) | http://localhost:8090 |
| Website Analysis dashboard (audit workbench, Ask AI, SEO Spider) | http://localhost:3010 |
| Website Analysis API docs | http://localhost:8011/docs |
| PDF Studio API health | http://localhost:8010/api/health |

Dono UIs ek doosre se jude hain: Studio ke left rail mein "Website Analysis" aur "SEO Spider", aur dashboard ke rail mein "PDF Studio".

**AI keys (optional):** Google AI Studio se free Gemini key lein. Chat mein paste na karein, sirf .env files mein daalein.

* `website-analysis-tool/.env` mein `AI_API_KEY=`: analysis chatbot (Ask AI) ke liye.
* `backend/.env` mein `AI_API_KEY=`: Studio ke document chatbot aur Intelligence ke AI stages ke liye.

Key ke baghair dono chatbots data ya rules se jawab dete hain aur saaf likhte hain ke ye AI nahi hai.

**Pehla audit:** dashboard par "New audit", ya Studio mein Intelligence panel: business name, website, location, phir "Start run". Run crawl khatam hone ka intezar karta hai (`WAT_CRAWL_WAIT_SECONDS`, default 900), phir report PDF aur designed PDF banata hai, aur N027 par aap ki approval ke baad publish karta hai.

## Is round mein kya theek hua (December 2026)

Pichle README mein likha tha ke backend tests kabhi chalaye nahi gaye. Ab chalaye gaye: shuru mein 275 mein se 42 fail the, ab **275 / 275 pass**. Frontend ke 11 suites (301 tests) bhi pass hain, aur tool ke 32 Python tests bhi. Jo asli bugs mile aur theek hue:

| Jagah | Bug | Asar |
|---|---|---|
| `LlmAdapter::completeJson` | Model ke jawab ki bajaye poora API envelope parse hota tha | Gemini key ke saath bhi document chatbot aur AI stages kabhi kaam na karte |
| `PipelineRunner` N007 | Crawl khatam hone ka intezar nahi tha, "queued" parh kar 0 findings ke saath aage barh jata tha | Live run mein crawl ka data kabhi report tak nahi pahunchta tha |
| N009 content check | Redirect aur error URLs par "Missing title" | Har 301 ek ghalat finding banta tha |
| Sample data runs | Tool band ho to example.com ka sample data asli business ke naam se report ban jata tha | Ab title par "SAMPLE DATA", pehla section notice, har page par DRAFT |
| Report "Root causes" section | "9 root causes, each with fix steps" likha tha lekin ek bhi nahi dikhaya | Ab har cause, pages, confidence aur fix steps |
| `config/cors.php` | Naye routes (ai-chat, intelligence, lookup, acquisition, templates, mlops) CORS list mein nahi the | Docker mein Studio ka Intelligence panel aur server AI chat browser block kar deta |
| `Palette::chartPaletteNames` | `standard` valid nahi tha jab ke Studio yahi bhejta hai | Har naye document ka live preview 422 deta tha |
| `docker-compose.full-platform.yml` | `postgresql://` URL (psycopg2 chahiye, installed psycopg3 hai) | wat-api aur worker start hote hi crash |
| Compose `paperform-api` | `backend/.env` image mein nahi jata aur env_file nahi tha | `AI_API_KEY`, `GOOGLE_API_KEY` container tak kabhi nahi pahunchte |
| `CompanyResearch` | `"“$name”"` mein PHP ne `$name”` ko variable samjha | Har "not found" lookup crash hokar `error` deta |
| Business lookup fetcher | Ek source ka 403 ya timeout poori lookup gira deta | Ab woh source skip hota hai |
| `DataForSEOAdapter` | Search volume metric ki shape ghalat | Keyword metrics padhne wale code ko kuch nahi milta |
| `AiDocumentParser` | "hello" par bhi "Got it, press Apply"; "Platforms Overview" ko summary samjha | Bematlab jawab aur khaali platform table |
| `Paths` helper (naya) | `function_exists('base_path')` hamesha true | Bina Laravel boot ke code crash (28 tests) |

Naya: website analysis ke liye **Ask AI** chatbot (tafseel `website-analysis-tool/README.md` mein).

**Jo abhi baqi hai:**

* `xlsx` 0.18.5 mein ek high severity vulnerability hai (prototype pollution, user ki apni upload ki hui Excel file parse karte waqt). Fixed version npm par nahi, SheetJS ke CDN par hai. Sandbox se wo host blocked tha, is liye test nahi ho saka. Apne machine par: `cd frontend && npm install https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz`, phir `node test-import.mjs` chala kar check karein.
* Studio ka API abhi bhi bina login ke hai. Internet par kholne se pehle auth lagayein.
* Platform ke apne bohat se generated texts mein em dashes hain. Sirf client report ka title badla gaya hai.
* `/api/generate-pdf` par 12 PDFs per minute ki limit hai; designed PDF bhi isi mein ginti hoti hai.
* Live Gemini call is sandbox se test nahi ho saka (host blocked, key nahi). Dono chatbots ka AI raasta fake OpenAI-compatible server se test hua.

---

# Paperform Document Studio — Full Platform (AI Report Intelligence Engine)

This zip is the **full platform**: the Paperform Document Studio source
(Laravel 12 API + React frontend) with the AI Report Intelligence Engine
wired end-to-end, **plus** the Website Analysis Tool as a separate service
folder. Nothing in the tool folder was edited — it is copied in intact.

(Canonical copy of this file lives at
`~/workspace/paperform/README-FULL-PLATFORM.md`, next to the zip, so the
zip can be rebuilt from source + the tool folder at any time.)

## What is in this zip

| Path | What it is |
|---|---|
| `backend/`, `frontend/`, `docker-compose.yml`, `deploy/` | Paperform Document Studio source (same as the standalone app). The Intelligence Engine lives in `backend/app/Support/WorkflowEngine.php`, `IntelligenceRunner.php`, `Pipeline/`, `backend/app/Http/Controllers/IntelligenceRunController.php`, `frontend/src/lib/intelligence.js`, `frontend/src/components/IntelligenceRun.jsx`. The Multi-Source Data Acquisition Engine lives in `backend/app/Support/Acquisition/` (graph, registry, 11 adapters, identity, pipeline, quality, cost, freshness), `backend/app/Http/Controllers/AcquisitionController.php`, `frontend/src/lib/acquisition.js` + `acquisitionEngine.js` / `acquisitionSources.js` / `acquisitionOps.js`, `frontend/src/components/AcquisitionMonitor.jsx`. See `README.md` → "Multi-Source Data Acquisition Engine" and "Report Intelligence Engine (Full Platform)". |
| `acquisition-spec.md` | The full acquisition spec (Johna's master prompt, sections 1–23) as shipped in this zip. |
| `website-analysis-tool/` | The **real** Website Analysis Tool **v3** (Python FastAPI + Celery/Redis + PostgreSQL + Playwright/httpx crawler, Next.js dashboard) — a separate service, copied in intact except for the merge edits listed in the copy manifest (bundled `pdf-studio/` removed, `docker-compose.yml` stripped of its duplicate Paperform, `PAPERFORM_URL` pointed at the platform Paperform). It is the platform's crawler / SEO / scoring stages (N006–N009, N016–N019). Its own README and `docker-compose.yml` live inside that folder. New in v3: SEO Spider, `site_quality` checks, audit signals, designed PDF (see "Website Analysis Tool v3" below). |
| `docker-compose.full-platform.yml` | Runs **both** services together (below). |
| `README-FULL-PLATFORM.md` | This file. |

## How the two services run together

```text
Browser ──► Paperform frontend (:8090) ──► Paperform API (:8010, Laravel)
                                                    │  WAT_API_URL=http://wat-api:8000
                                                    ▼
                                          WAT API (:8011 host, FastAPI)
                                            ├── Postgres (:5432) + Redis (:6379)
                                            ├── Celery worker (crawls)
                                            ├── WAT dashboard (:3010, Next.js, incl. /spider)
                                            └── designed PDF ──► Paperform API (:8010)
                                                PAPERFORM_URL=http://paperform-api
                                                (WAT → platform Paperform; the tool's
                                                bundled pdf-studio/ is NOT run here)
```

| Service | Container port | Host port | URL |
|---|---|---|---|
| Paperform frontend | 80 | 8090 | http://localhost:8090 |
| Paperform API (Laravel) | 80 | 8010 | http://localhost:8010/api/health |
| WAT API (FastAPI) | 8000 | 8011 | http://localhost:8011/api/health |
| WAT dashboard (Next.js) | 3000 | 3010 | http://localhost:3010 |
| Postgres (WAT) | 5432 | — (internal) | — |
| Redis (WAT) | 6379 | — (internal) | — |

Port reconciliation (v3): exactly ONE Paperform and ONE WAT. The tool's
own `docker-compose.yml` bundles a second Paperform as `pdf-api` (host
8001) + `pdf-editor` (host 8080) — those services are **not** in
`docker-compose.full-platform.yml`: they would clash with the platform's
ports and duplicate Paperform. `wat-api` has **no** `depends_on`
paperform-api (paperform-api already waits for wat-api healthy — the
reverse edge would be a compose cycle); a designed-PDF request before
Paperform is up fails with a clear 503 from the tool and never breaks
the standard render.

## Setup (order of startup)

```bash
# 1. Unzip, then create the two env files from their examples.
cp backend/.env.example backend/.env
cp website-analysis-tool/.env.example website-analysis-tool/.env

# 2. Paperform: set an APP_KEY and your frontend origin.
#    backend/.env: APP_KEY=<generate with `php artisan key:generate`>,
#    CORS_ALLOWED_ORIGINS=http://localhost:8090
#    WAT_API_URL is already set to http://wat-api:8000 in the compose file.

# 3. Website Analysis Tool: set its keys in website-analysis-tool/.env
#    (its own file — never in Paperform's .env):
#      PSI_API_KEY=...            # PageSpeed Insights (CrUX field data)
#      GSC_SERVICE_ACCOUNT=...    # Search Console service-account JSON
#      WAT_POSTGRES_PASSWORD=...  # set in your shell / .env before compose up
#      PAPERFORM_URL=http://paperform-api   # v3 designed PDF: already set
#        in the merged compose; the tool's own .env.example still says
#        http://localhost:8001 (its bundled pdf-studio) — do NOT use that
#        value in the merged platform. For a standalone tool run, keep
#        the bundled value and run its own compose instead.
#    Without PSI/GSC keys the tool still crawls — the report says the
#    data is absent and performance claims stay Likely, never Confirmed.
#
#    Paperform backend keys live in backend/.env (never in the tool's):
#      GOOGLE_API_KEY=...   # Places / Knowledge Graph (company research)
#      AI_API_KEY=...       # LLM chatbot + RAG (Gemini free tier)

# 4. Build and start everything (Postgres/Redis first, then the WAT API
#    with its migrations, then the worker, then Paperform).
docker compose -f docker-compose.full-platform.yml up --build -d

# 5. Check health, then open the studio.
curl http://localhost:8010/api/health
curl http://localhost:8011/api/health
open http://localhost:8090
```

Startup order is enforced by the compose file: `wat-api` waits for
Postgres healthy + Redis started, `wat-worker` the same, `paperform-api`
waits for `wat-api` healthy, `paperform-frontend` waits for
`paperform-api` healthy, `wat-dashboard` waits for `wat-api`.

## Running a full analysis

In the studio, open the **Intelligence** panel (left rail): enter the
business name + website + location, press **Start run**, watch the 28
nodes, and approve at N027 if the run pauses (QA passed with flagged
claims). Or via the API:

```bash
curl -X POST http://localhost:8010/api/intelligence/runs \
  -H 'Content-Type: application/json' \
  -d '{"business_name": "Acme Studio", "website": "https://acme-studio.example", "location": "Lahore"}'
curl http://localhost:8010/api/intelligence/runs/<run_id>
curl -X POST http://localhost:8010/api/intelligence/runs/<run_id>/approve \
  -H 'Content-Type: application/json' -d '{"approved": true}'
curl http://localhost:8010/api/intelligence/runs/<run_id>/report
```

A crawl is only started for a site the business owns or has permission
to audit: `POST /api/crawls` always sends `confirm_permission: true`.

## Website Analysis Tool v3 — what is new, and how the platform wires it

The platform copy is WAT v3 (263 files in the source tree, counted
with `find -type f`; 149 of them are the bundled `pdf-studio/` copy,
which is excluded — 114 files actually land in the platform copy). The graph
still has 28 nodes / 37 edges — the v3 functions are wired into the
existing nodes, not added as new ones (`backend/resources/data/
intelligence-graph.json`, version 1.2.0; evidence rule unchanged: ≥ 1
independent SUPPORTS at ≥ 0.8, no unresolved CONTRADICTS; root-cause
confirmation still ≥ 0.85).

- **SEO Spider (N006–N007)** — `/spider` in the WAT dashboard
  (spider + list modes, ~20 tabs: Internal, Response Codes, URL, Page
  Titles, Meta Description, H1, H2, Content, Images, Canonicals,
  Directives, Hreflang, JavaScript, Links, Structured Data, Open Graph,
  Local, Development, Security, External, Sitemaps; custom search /
  extraction; CSV export). Platform side: `WebsiteAnalysisClient::
  startSpiderCrawl()` / `getSpiderPages|External|Images|Sitemaps()` /
  `customSpiderSearch()` (`GET /api/crawls/{id}/spider/*`,
  `POST /api/crawls/{id}/spider/custom`); N006 passes `list_urls`
  through for list mode (exact URLs, no link following); N007 fetches
  the spider rows best-effort and keeps counts in the manifest
  (`manifest.spider`); the full rows stay in the WAT dashboard / CSV
  export. Custom search/extraction runs over the stored compressed HTML
  — no page is re-fetched.
- **Site quality checks (N008, N016)** — `checks/site_quality` runs with
  every crawl: sitemap systems, leaked shortcodes/placeholders, heading
  hygiene, Open Graph/brand consistency, alt quality, URL hygiene,
  local NAP, development (plugin versions, reCAPTCHA, Maps, third-party
  scripts), security headers, GEO/AI-search readiness. Each issue is an
  ordinary Issue row, tagged `site_quality: true` +
  `audit_signal_group` on the finding (`backend/app/Support/Pipeline/
  WatManifestMapper.php`; full key list in `backend/resources/data/
  wat-manifest-contract.json` → `site_quality`). They go through the
  same N014 verification rule as every other finding.
- **Audit signals (N008, N017)** — migration
  `deaac81a81d0_spider_data_and_audit_signals.py` (runs at wat-api
  startup via `alembic upgrade head`): new Page columns `og`, `heads`,
  `flags`, `res`, `nap`, `headers` + a `page_html` table (compressed
  HTML for the Spider). Verification re-checks error URLs up to 6 at a
  time (cap 500, was sequential / cap 200); confidence mapping is
  unchanged. `scoring/root_cause.py` adds the `sitemap-two-systems`
  root cause (two sitemap generators live at once).
- **Designed PDF (N022)** — `GET /api/crawls/{id}/report-designed.pdf`
  and `GET /api/pdf-studio/options`. How it flows:
  `WAT API → POST /api/generate-pdf → platform Paperform API (http://paperform-api, internal)`
  using `PAPERFORM_URL=http://paperform-api`. The tool's bundled
  `pdf-studio/` copy is **not** run in the merged platform (see the port
  table above). The platform's N022 fetches the designed PDF
  best-effort when the run used a live crawl and saves it as
  `report-designed.pdf` beside `report.pdf` (`designed_pdf_path` in the
  run record / report response; shown in the Intelligence panel). It is
  an extra artifact — the standard Paperform render is unchanged, and a
  missing designed PDF never fails the run. The platform manifest keeps
  the fixed `STANDARD_CHART_COLORS` for its own charts; `chart_palette`
  on the designed-PDF request is the WAT report's own choice.

## Multi-Source Data Acquisition Engine

The acquisition engine is the platform's data layer: it collects business
information from multiple legitimate sources, verifies it, normalizes it,
preserves provenance, and connects it to the Business Knowledge Graph and
Evidence Graph — feeding the intelligence runs above. Full detail lives in
`README.md` → "Multi-Source Data Acquisition Engine"; the short version:

- **Graph:** 26 nodes (N001–N026), 57 edges — identity → source planning → 12 independent source branches → merge (N017) → entity resolution → dedup → quality → evidence → verification → persistence → completeness gate (N024). Failures go N025 → N026 fallback.
- **Registry + adapters:** 11 sources in `backend/resources/data/sources.json` (19 fields each); 11 adapters behind one common response (`ok|partial|failed|needs_key|skipped`). Key-gated sources with no key report `needs_key` and no data is fabricated. Keys live in `backend/.env` only: `GOOGLE_API_KEY` (Places), `PSI_API_KEY` (PageSpeed), `GSC_SERVICE_ACCOUNT` / `GSC_ACCESS_TOKEN` (Search Console, authorized properties only), `BING_API_KEY`, `DATAFORSEO_LOGIN` / `DATAFORSEO_PASSWORD`, `OPENCORPORATES_API_TOKEN`, `WAT_API_URL`.
- **Identity:** deterministic confidence score, threshold 0.80 — below it the run pauses for human confirmation (`POST /api/data-acquisition/{id}/confirm-identity`). Contact info is never invented.
- **Completeness rule:** a run is PARTIAL, never COMPLETED, when a mandatory branch/field is missing (required: `business.name` + `business.website`; a missing website crawl adds `website_crawl`). Partial datasets are never published as complete.
- **Cost/freshness:** modes FREE-FIRST / BALANCED / PREMIUM, measured spend only (unknown-cost is never guessed), per-type freshness policies, no universal cache duration.
- **API (Section 21):** `POST /api/business-research`, `POST /api/business-identity/resolve`, `POST /api/data-acquisition`, `GET /api/data-acquisition/{id}`, `GET /api/businesses/{id}/sources|facts|evidence|data-completeness`, `GET /api/providers`, `GET /api/providers/usage`, `GET /api/graph/{analysis_id}` — plus the confirm-identity resume. Every endpoint requires a `tenant_id` (`X-Tenant-Id` header); every read filters by it. This is the interim data-layer measure — there is no auth yet, so keep the API private until real multi-tenant auth is added. Cost usage is returned flagged `tenant_scope: global` (not yet partitioned per tenant).
- **Dashboard:** the Data Acquisition Monitor in the Intelligence panel (source nodes, connectors, requests, records verified/conflicting, missing fields, API consumption, costs, cache hits, fallback usage, completeness) with per-fact provenance inspection.
- **Sample run:** `node frontend/run-acquisition-sample.mjs` → `output-acquisition-run-acme.json` + `output-acquisition-manifest-acme.json` (Acme Studio, Lahore): **PARTIAL**, coverage 0.3333, `missing_mandatory: ["website_crawl"]` — the Website Analysis Tool was unreachable and the historical fallback failed too. All figures are example data.

```bash
curl -X POST http://localhost:8010/api/data-acquisition \
  -H 'Content-Type: application/json' -H 'X-Tenant-Id: tenant-acme' \
  -d '{"company_name": "Acme Studio", "location": "Lahore, Pakistan", "website": "https://acme.example", "mode": "FREE-FIRST"}'
curl http://localhost:8010/api/data-acquisition/acq-... -H 'X-Tenant-Id: tenant-acme'
```

Acceptance (Section 23): 15 of 18 criteria pass here; Search Console / Bing / PageSpeed are wired but **not tested against live authorized properties or keys**; integration, security and measured load tests (300 → 3,000/month) have **not run** — the platform must not be declared production-ready until they pass. See the status table in `README.md`.

## Two PDFs — not merged

- The Website Analysis Tool's own `website-analysis-tool/reports/pdf.py`
  produces the **crawler's own audit PDF**.
- Paperform's N022 renders the **final published report PDF**.
- They are separate artifacts. The tool PDF is a reference; the
  published report is what N024 publishes. They are NOT merged.
- v3 adds a third artifact, the **designed PDF**
  (`GET /api/crawls/{id}/report-designed.pdf`): the tool renders it by
  calling the platform Paperform (see "Website Analysis Tool v3" above).
  N022 fetches it best-effort and stores it as `report-designed.pdf`
  beside the published report. It is an alternative rendering of the
  audit, not a merge of the two PDFs above.

## Honest limits

- This is a working implementation on the existing Laravel/React stack,
  **not** a production-certified FastAPI/PostgreSQL/Redis/Celery
  deployment. Runs execute synchronously in the API request (a queue
  worker is the production shape), runs are stored as JSON files, and
  there is no auth — runs are tenant-scoped only by a `business_id`
  field. Keep the API private until real multi-tenant auth is added.
- Live crawling and LLM are adapters with rule-based fallbacks. Without
  the WAT service running, the pipeline uses the flagged fallback sample
  (title "SAMPLE DATA", a notice section and a DRAFT watermark); without `AI_API_URL` + `AI_API_KEY`,
  LLM-labelled stages fall back to rules.
- Acquisition: no live provider keys were tested here — key-gated sources
  report `needs_key`, the sample run is example data and ends PARTIAL.
  Backend PHPUnit tests now run and pass (275 / 275, December 2026); rerun
  `vendor/bin/phpunit` and the frontend suites (`node test-acquisition-graph.mjs
  test-acquisition-sources.mjs test-acquisition-ops.mjs test-acquisition-api.mjs`)
  before trusting a deployment. There is no auth yet — tenant isolation is
  a `tenant_id` header checked at the data layer, and cost usage is global
  until partitioned per tenant.
- No live Google/LLM testing was done without keys. Report PDFs were
  rendered with Dompdf during the December 2026 review (live crawl ->
  findings -> report.pdf and report-designed.pdf). Rerun
  `vendor/bin/phpunit` and the frontend suites before trusting a deployment.

## MLOps — ML operations (no model is trained here)

Full runbook: `backend/MLOPS.md` in the source tree. In short:

- **Model registry** — `backend/resources/data/models.json`: every
  model in use (Gemini `gemini-3.6-flash` chat, Gemini
  `gemini-embedding-2` embeddings, the statistical anomaly detector,
  the scoring formulas), with version, endpoint, purpose, status and
  thresholds — plus the dataset manifest (SHA-256, record count,
  provenance, lineage). Code reads the registry; the JS copy
  (`frontend/src/data/registry.js`) is generated and test-guarded
  against drift. Fine-tuning is listed honestly as
  "pipeline-ready only" — no model is trained here.
- **Run / telemetry logging** — one structured JSONL record per LLM
  call, RAG retrieval, anomaly run and fine-tune export, to
  `backend/storage/mlops/runs.jsonl` (PHP) and a capped local buffer
  (frontend). Input hashes only — no raw user data, no prompts, no
  keys. Rotate at ~10 MB (see `backend/MLOPS.md`).
- **Evaluation harness** — offline golden sets (chatbot patch
  accuracy, RAG precision@5/recall, anomaly precision/recall):
  `node test-mlops-eval.mjs` (from `frontend/`) or
  `php artisan mlops:eval`. Scores are baseline-gated — the harness
  exits non-zero below baseline. Measured offline scores: 1.0 on all
  five metrics (baselines 0.6–0.8); the LLM parts are skipped without
  a key and labelled as such.
- **Drift monitoring** — `node mlops-drift.mjs` or
  `php artisan mlops:drift`: retrieval-score distribution, latency,
  anomaly alert rate and eval scores vs the bands in the registry;
  writes `backend/storage/mlops/drift-status.json`. Alerts are
  reports only — **no auto-retraining, no auto-promotion**.
- **Data versioning** — `node mlops-verify-data.mjs` or
  `php artisan mlops:verify-data`: re-hashes every dataset and
  reports match/mismatch. Latest run: all 4 datasets match.
- **Fine-tune pipeline (ready only)** — scheduled/manual export of
  approved feedback → tuning JSONL → eval → **human approval gate**
  before any model/config promotion. No auto-promotion code exists.
- **CI gates** — existing test suites (160 Node tests) + the MLOps
  tests (`node test-mlops.mjs`, 20 tests) + eval harness thresholds
  must pass before a model/threshold/dataset change ships.
- **Status** — `GET /api/mlops/status`, plus a small read-only panel
  at the bottom of the Intelligence view in the frontend.
