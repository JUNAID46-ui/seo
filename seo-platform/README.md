# Paperform Document Studio

A self-hostable studio for building professional business documents and exporting them as print-ready PDFs. The frontend is React + Vite. The API is Laravel 12 with Dompdf 3.

## What it does

- **Eight document types**, each with built-in professional starter content: company profile, business proposal, SEO audit, social media plan, marketing strategy, development proposal, business report, and invoice/estimate. Starter content uses clearly marked example figures for you to replace.
- **Rich content blocks** written in a simple markup inside each section: subheadings, bullet and numbered lists, tables (numeric columns right-align automatically), KPI cards, charts, timelines, callouts (info, success, warning), quotes with attribution, bold/italic text and manual page breaks. A toolbar inserts every block, so nobody has to memorise syntax.
- **Universal data import.** One **Import data** button takes CSV/TSV, Excel (.xlsx/.xls), JSON, free text, or a Google Sheets link — and external forms/webhooks can send data to `POST /api/import-data`. After import you preview the detected columns/fields, pick the target (a section as table/chart/KPIs/timeline, invoice items, or whole-document fields), then Insert/Apply and Export PDF. See [Universal Import](#universal-import).
- **Real invoice engine.** Line items, quantities, unit prices, discount, tax (custom label and rate), amount paid, balance due and 9 currencies. Totals are calculated on the server in integer cents, so they never drift.
- **Six template families**: Atelier (editorial), Northstar (corporate), Monograph (minimal), Signal (bold), Gridline (technical), Canvas (creative). Each has its own section styling, tables, KPI cards and charts.
- **158 cover designs** that combine with any template: 23 motif families (Swoosh curves, City skyline, Angled slabs, Chevrons, Folded panels, Waves, Flow lines, Hexagons, Network, Glow orbs, Orbit rings, Halftone dots, Rising bars, Colour blocks, Mosaic, Corner prisms, Diagonal bands, Ribbons, Bold arcs, Duotone, Split panel, Classic frame, Big year) in light and dark versions with three layouts each, plus 10 archetypes ported from the reference cover generator (Wave overlay, Diagonal split, Cityscape bars, Dot grid modern, Geometric blocks, Minimal frame, Hexagon accent, Curved ribbon, Sidebar stripe, Corner bracket) in light and dark. The art is vector SVG generated for the exact page size, so every design works on A4, Letter and Legal, portrait or landscape. All cover text is real text in the document fonts.
- **31 chart types**: column, grouped column, stacked column, stacked bar, 100% stacked, horizontal bar, line, area, combo (columns + line on two axes), waterfall, candlestick, Gantt, pie, doughnut, donut progress, polar area, radar, tree map, sunburst, scatter, bubble, box plot, funnel, pyramid, Sankey, hierarchy (org chart), world map (by country or continent), gauge, thermometer, bullet, progress bars and table heatmap. Axes, legends, units ($, %, k, M) and value labels are handled automatically. Shapes are vector graphics and every label uses the document fonts.
- **Colour system**: the 10 signature palettes (Corporate Blue, Elegant Navy, Purple Dream, Business Green, Bold Orange, Classic Red, Minimal Gray, Luxury Gold, Fresh Teal, Creative Gradient) plus 24 two-colour themes and any custom main and secondary colour. Charts always use the standard basic colours — see [Charts: standard basic colors](#charts-standard-basic-colors).
- **Cover dataset export**: `php artisan covers:export` writes every cover in every signature palette (1,580 records) as SVG files plus a `covers.jsonl` index with a plain-language description and the exact API parameters that reproduce each design.
- **Professional typography.** Inter, Libre Baskerville, Playfair Display and Poppins are bundled (SIL Open Font License) and embedded as subsets in every PDF.
- **Accessible colour system.** One accent colour generates the full palette, and very light accents are automatically darkened for text so headings stay readable.
- **Print features**: cover page, table of contents, running header, footer with custom text, "01 / 05" page numbering that skips the cover, DRAFT / CONFIDENTIAL / APPROVED / PAID watermarks, acceptance and sign-off block, PDF metadata (title, author, subject), A4 / Letter / Legal, portrait or landscape.
- **Live preview from the real template.** The editor preview is rendered by the same Blade template that produces the PDF, shown in a sandboxed iframe, so layout, fonts and colours match the export. An exact PDF preview is one click away.
- **Work is never lost.** Autosave to the browser, project export/import as JSON (including the logo), section reorder and duplicate, and keyboard shortcuts (Ctrl/Cmd+S exports the project, Ctrl/Cmd+P opens the PDF preview).

## Quick start with Docker

Requirements: Docker Engine with the Compose plugin.

```bash
cp .env.example .env
docker compose up --build
```

- Studio: http://localhost:8080
- API health: http://localhost:8000/api/health

For a hosted deployment, build the frontend with your public API URL and set `CORS_ALLOWED_ORIGINS` in `.env` to the exact frontend origin:

```bash
VITE_API_BASE_URL=https://api.example.com docker compose build frontend
docker compose up -d
```

## Run without Docker

### Backend

Requirements: PHP 8.2+, Composer 2, and the PHP extensions `ctype`, `dom`, `fileinfo`, `gd`, `mbstring`, `openssl`, `tokenizer`, `xml`.

```bash
cd backend
cp .env.example .env
composer install
php artisan key:generate
php artisan serve --host=127.0.0.1 --port=8000
```

Set `CORS_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173` in `backend/.env` for local development.

### Frontend

Requirements: Node.js 20+.

```bash
cd frontend
cp .env.example .env
npm ci
npm run dev
```

## Content markup

| Write this | You get |
|---|---|
| `## Heading` | Subheading |
| `- item` / `1. item` | Bullet / numbered list |
| `**bold**`, `*italic*` | Emphasis |
| `\| A \| B \|` rows | Table. The first row is the header, `\|---\|` rows are ignored |
| `> Quote` then `> -- Name, Role` | Quote with attribution |
| `::: kpis` ... `:::` | KPI cards, one per line: `value \| label \| note` |
| `::: column Title` ... `:::` | Chart, one data point per line: `label \| value`. Any of the 31 type keywords works: `column stacked stackedbar percent bar line area combo waterfall candlestick gantt pie donut ring polar radar treemap sunburst scatter bubble boxplot funnel pyramid sankey hierarchy map gauge thermometer bullet progress heatmap`. `::: chart line Title` also works |
| Special row formats | `scatter`: label \| x \| y. `bubble`: label \| x \| y \| size. `boxplot`: label \| min \| q1 \| median \| q3 \| max. `candlestick`: label \| open \| high \| low \| close. `gantt`: task \| start \| end (dates `2026-01-05` or numbers). `sankey`: source \| target \| value. `hierarchy`: name \| reports to \| role. `sunburst`: `Parent > Child \| value`. `waterfall`: label \| change, and a total row with `=`. `map`: country or continent \| value. `bullet`: label \| value \| target \| max |
| First row `Month \| 2025 \| 2026` | Names the series, so each later row carries one value per series |
| `::: gauge` / `::: progress` | One item per line: `label \| value \| target` (target defaults to 100) |
| `::: timeline` ... `:::` | Timeline, one step per line: `when \| title \| detail` |
| `::: callout Title` ... `:::` | Callout box. Also `::: success` and `::: warning` |
| `[page-break]` | Start a new page |

All user text is HTML-escaped before the small set of formatting tags is applied.

## API

| Method | Path | Purpose | Rate limit |
|---|---|---|---|
| GET | `/api/health` | Health check | none |
| GET | `/api/options` | Catalog of templates, cover styles, chart types and palettes, typography, paper sizes, statuses, currencies and limits | none |
| GET | `/api/covers?accent=%234568F5&secondary=&orientation=portrait` | All 158 cover thumbnails (raw SVG + text layout) in the given colours. About 110 KB gzipped | 120/min per IP |
| POST | `/api/preview-html` | Returns `{ "html": "..." }` rendered by the PDF template, for the live preview | 90/min per IP |
| POST | `/api/generate-pdf` | Returns the PDF (`preview=1` for inline, otherwise attachment) | 12/min per IP |
| POST | `/api/ai-chat` | Real AI document request (Gemini LLM primary, rule parser as labelled fallback) → `{ reply, patch, summary, checklist, needs_more, full_build, evidence, manifest, source, llm_configured, provider, model, retrieval, anomalies }` (JSON body `{ message, doc, research? }`) | 30/min per IP |
| GET | `/api/ai-chat/status` | AI + RAG status → `{ llm_configured, provider, model, rag: { indexed, embedded, embedding_model, last_indexed, feedback: { total, by_design } } }` | none |
| POST | `/api/ai-chat/feedback` | Record an approval (design applied / recommendation applied) → `{ ok, feedback }` (body `{ design_id?, recommendation?, kind }`) | 30/min per IP |
| POST | `/api/business-lookup` | Company/brand research (Wikipedia + Knowledge Graph + Places + official website) → `{ status, business, profile, facts, conflicts, alternatives, sources_used, message }` (JSON body `{ name, city?, place_id? }`) | 30/min per IP |
| POST | `/api/import-data` | Universal Import — JSON/CSV/text/rows/fields/Sheets link → `{ source, kind, document, patch, summary, rows_detected, columns, manifest }`; a document `POST /api/generate-pdf` can render. Multipart `file` (.csv/.json, 5 MB) also accepted | 30/min per IP |
| GET | `/api/templates?q=&page=&per_page=` | Searchable template variants (imported first, then generated) | 120/min per IP |
| GET | `/api/templates/{id}` | One template variant by id (`tpl-0001` … or an imported id) | 120/min per IP |
| GET | `/api/fonts/{file}` | Bundled font files for the preview (whitelisted names only) | none |
| POST | `/api/intelligence/runs` | Start a full-platform intelligence run → run record (201, or 202 when paused at N027 for approval). Body: `{ business_name, business_id?, website|urls, location?, instructions?, config?, include_company_research?, include_competitors?, max_pages? }` | 30/min per IP |
| GET | `/api/intelligence/runs/{id}` | Run status: per-node states, run log, outbox events, claims | 120/min per IP |
| GET | `/api/intelligence/graph` | Workflow graph registries: 28 nodes, 37 edges, states, knowledge graph | 120/min per IP |
| POST | `/api/intelligence/runs/{id}/approve` | Resume a WAITING_FOR_APPROVAL run. Body `{ approved: true\|false }` — true publishes, false cancels | 30/min per IP |
| GET | `/api/intelligence/runs/{id}/report` | Published report for a COMPLETED run: manifest JSON + PDF artifact id/path (409 while unpublished) | 120/min per IP |
| POST | `/api/business-research` | Acquisition: identity resolution + planned source branches for a business (no adapters run). Body `{ company_name, location?, website?, mode? }` + tenant_id | 30/min per IP |
| POST | `/api/business-identity/resolve` | Acquisition: identity resolution — candidates + confidence; below 0.80 → `needs_confirmation` | 30/min per IP |
| POST | `/api/data-acquisition` | Acquisition: start a full run. Body: business input + `mode` FREE-FIRST/BALANCED/PREMIUM + `tenant_id` → 201, or 202 when paused at N002 for identity confirmation | 30/min per IP |
| GET | `/api/data-acquisition/{id}` | Acquisition run status: per-node states, log, completeness | 120/min per IP |
| POST | `/api/data-acquisition/{id}/confirm-identity` | Acquisition: confirm the identity of a `pending_identity` run; resumes it from N002. Body `{ candidate }` | 30/min per IP |
| GET | `/api/businesses/{id}/sources` | Acquisition: sources used for a business (latest run for this tenant) | 120/min per IP |
| GET | `/api/businesses/{id}/facts` | Acquisition: normalized facts for a business, each with provenance | 120/min per IP |
| GET | `/api/businesses/{id}/evidence` | Acquisition: evidence records for a business, each with provenance | 120/min per IP |
| GET | `/api/businesses/{id}/data-completeness` | Acquisition: N024 completeness report for a business (complete / partial + missing fields) | 120/min per IP |
| GET | `/api/providers` | Acquisition: Source Registry list (11 sources, all registry fields) | 120/min per IP |
| GET | `/api/providers/usage` | Acquisition: cost/quota usage from CostController (measured spend, cache hits, alerts). Figures are global until usage is partitioned per tenant | 120/min per IP |
| GET | `/api/graph/{analysis_id}` | Acquisition: knowledge-graph relationships persisted for a run (spec Section 20) | 120/min per IP |

`POST` endpoints accept `multipart/form-data`:

| Field | Required | Values / limits |
|---|---:|---|
| `category` | yes | `company`, `proposal`, `seo`, `social_media`, `marketing`, `development`, `report`, `invoice` |
| `title` | yes | max 150 characters |
| `template_id` | yes | `atelier`, `northstar`, `monograph`, `signal`, `gridline`, `canvas` |
| `accent` | yes | hex colour, e.g. `#4568F5` |
| `secondary` | no | hex colour; generated from the accent when empty |
| `cover_style` | no | `template` (default) or `<family>-<light\|dark>-<1\|2\|3>`, e.g. `swoosh-dark-2`, `skyline-light-1`, `overlay-light-1` (see `GET /api/options` for all 158). Earlier ids such as `split` or `orbit` still work |
| `chart_palette` | no | Accepted for compatibility (any name from `GET /api/options`), but **ignored**: charts always use the standard basic colours (see [Charts: standard basic colors](#charts-standard-basic-colors)). Stored value `standard` on new documents. |
| `typography` | yes | `Modern Sans`, `Classic Serif`, `Editorial Serif`, `Geometric` |
| `orientation`, `paper` | yes | `portrait`/`landscape`; `A4`/`Letter`/`Legal` |
| `include_cover`, `include_toc`, `page_numbers` | yes | boolean |
| `include_signoff`, `preview` | no | boolean |
| `status` | no | `none`, `draft`, `confidential`, `approved`, `paid` |
| `sections[n][heading]`, `sections[n][body]` | yes, except invoices | up to 30 sections; heading max 180, body max 20,000 |
| `company_name`, `client_name`, `author`, `reference`, `subtitle`, `footer_note`, `document_date` | no | metadata |
| `company_details`, `client_details` | no | addresses, max 600 each |
| `invoice[...]` | invoices only | `number`, `due_date`, `currency`, `tax_label`, `tax_rate`, `discount`, `amount_paid`, `payment_details`, `notes`, and `items[n][description\|details\|quantity\|unit_price]` (1 to 100 items) |
| `logo` | no | PNG/JPG, max 3 MB and 4000×4000 px |

The API is stateless. It does not store documents or logos.

## Tests

```bash
cd backend
composer install
composer test
```

The suite has 26 tests (2,371 assertions): unit tests for the content parser (including escaping and chart data), the invoice calculator, every cover style in three page shapes, every chart type, axis scaling and the palettes; and feature tests for validation, every template, every cover style with every chart type and palette across paper sizes and orientations, invoice rendering with a logo, the cover gallery endpoint, preview HTML escaping, and font serving. Added by the AI Chat work: unit tests for the AI chat parser (`AiDocumentParserTest`), template variants and the report manifest (`TemplateVariantsTest`, `ReportManifestTest`), and feature tests for the Google business lookup with faked HTTP (`BusinessLookupTest`, no live key needed). Added by Universal Import: feature tests for `POST /api/import-data` (`ImportDataTest`, Sheets path with faked HTTP) and a unit test that “Company profile for Acme Studio” names the company (`AiDocumentParserTest`). Added by the real-AI chatbot + RAG work: unit tests for the LLM client (`AiChatLlmTest`, faked HTTP, invalid JSON → repair retry → fallback), RAG store/chunks/retriever (`RagTest`), anomaly detection + tuning export (`AnomalyAndTuningTest`, Nova-style daily series), and company research (`CompanyResearchTest`, faked HTTP: Wikipedia/KG/Places merge, ambiguous, not-found, conflicts); `BusinessLookupTest` now covers Wikipedia (no key), Places and not-found. Frontend Node tests: `frontend/test-import.mjs` (59 tests) and `frontend/test-aichat.mjs` (26 tests: LLM CSV patch + citations, invalid-JSON repair, fallback transparency, auto-apply, RAG cosine/keyword/threshold/boost, structured-data fallback, Nova-style anomaly spike, research helpers, manifest with retrieval/anomalies/wikipedia) — 280 Node tests total, all passing, plus the frontend build (`npm run build`). Added by the acquisition work: `frontend/test-acquisition-graph.mjs` (39: graph registry, fallback decisions, quality engine, pipeline N017–N024, runner happy path / fallback / partial / resume), `frontend/test-acquisition-sources.mjs` (23: registry, adapter contract, identity scoring, Places field masks, SERP evidence types, competitor scoring, review retention, historical marking), `frontend/test-acquisition-ops.mjs` (41: cost modes, quotas, rate limiting, budget alerts, caching/dedup, freshness per type), and `frontend/test-acquisition-api.mjs` (17: the 11 Section 21 endpoints, tenant isolation fail-closed, response shaping, dashboard aggregates math, identity-confirmation flow shaping).

**Backend tests were not run in this VM** (no PHP/Composer here, and the `apt-get` install to add them was declined by the user — it was not retried). Run them on your machine/Docker before trusting the backend import path: `cd backend && composer install && composer test`. PHP syntax of the new backend files is unlinted here for the same reason. That includes the new `backend/tests/Unit/IntelligenceRunTest.php` (manifest, QA gate, approval flow, publishing, engine snapshot/restore) — written only, mirroring the Node suite `frontend/test-intelligence.mjs`, which does run and passes 10/10. The same applies to the acquisition API test `backend/tests/Unit/AcquisitionApiTest.php` (tenant extraction/validation, business-id derivation, public run view, tenant matching, identity → common-response shaping, the 11-endpoint registry) — written only, mirroring the Node suite `frontend/test-acquisition-api.mjs`, which does run and passes 17/17.

Frontend import tests (Node, no browser needed) — 59/59 pass in this VM:

```bash
cd frontend
npm ci
node test-import.mjs   # CSV/TSV, XLSX round-trip, JSON rows/fields, Sheets URL + fake fetch, free text via aiChat, errors
node test-workflow.mjs # 36 checks: workflow engine + six graphs (registry, merge, feedback, QA gate, approval, publishing)
node test-pipeline.mjs # 29 checks: pipeline stages N001–N019, verification rule, scoring, WAT fallback
node test-intelligence.mjs # 10 checks: intelligence wiring N020–N024 (manifest, QA gate, approval, publishing)
node test-acquisition-graph.mjs # 39 checks: acquisition graph (26 nodes, 57 edges), fallback chains, quality engine, pipeline N017–N024, runner
node test-acquisition-sources.mjs # 23 checks: source registry (11 sources), adapter contract, identity scoring, Places masks, SERP evidence types
node test-acquisition-ops.mjs # 41 checks: cost modes, quotas, rate limiting, budget alerts, caching/dedup, freshness per type
node test-acquisition-api.mjs # 17 checks: the 11 Section 21 endpoints, tenant isolation, response shaping, dashboard aggregates, identity confirmation
node run-acquisition-sample.mjs # sample acquisition run (Acme Studio, Lahore) → ~/workspace/paperform/output-acquisition-run-acme.json + output-acquisition-manifest-acme.json
npm run build          # Vite build passes (664 kB JS incl. SheetJS)
```

```bash
cd frontend
npm ci
npm run build
```

## Project layout

```
backend/
  app/Http/Controllers/PdfGeneratorController.php   endpoints
  app/Http/Requests/GenerateDocumentRequest.php     validation
  app/Services/DocumentRenderer.php                 view data, palette, Dompdf, header/footer/watermark
  app/Support/ContentParser.php                     markup to blocks (escaped)
  app/Support/CoverArt.php                          158 cover designs: SVG art + text layout
  app/Support/ChartBuilder.php                      core charts and dispatch
  app/Support/AdvancedCharts.php                    the extended chart library (22 types)
  app/Support/ChartKit.php                          shared axis scaling, number formatting, SVG output
  resources/data/world-dots.php                     dot-matrix world map (175 countries)
  app/Support/Palette.php                           colour maths, secondary colour, standard chart colours
  app/Support/InvoiceCalculator.php                 invoice maths in cents
  app/Support/DocumentOptions.php                   single source of truth for options
  resources/views/pdf/                              document + partials (cover, blocks, invoice, sign-off, styles)
  resources/fonts/                                  bundled OFL fonts
frontend/src/
  PdfGenerator.jsx                                  app shell and state
  components/                                       sections, invoice, design, page, preview, Universal Import, AI chat
  data/catalog.js, data/presets.js                  options and built-in starter content
  lib/                                              API client, document model, CSV, storage, invoice totals, AI chat parser, report manifest, template variants, universal import (importData.js)
  test-import.mjs, make-import-sample.mjs           Node tests for the import parsers; sample-file builder
```

## Production checklist

1. Serve over HTTPS behind a reverse proxy. The API container runs Apache with `public/` as the document root.
2. Set `APP_ENV=production`, `APP_DEBUG=false`, a persistent `APP_KEY`, exact `CORS_ALLOWED_ORIGINS`, and `TRUSTED_PROXIES` when behind a proxy.
3. Keep `storage/` writable by the web user. Dompdf caches font metrics in `storage/fonts`.
4. Size request-body limits at the proxy and in PHP for a 3 MB logo plus section text.
5. Review the rate limits for your traffic and add edge-level abuse protection for public use.
6. Run `composer audit`, `npm audit`, the backend tests and the frontend build on the production image before each release.
7. Dompdf renders synchronously. Load-test large documents against your CPU and memory limits, and move to a queue if exports become large or frequent.

## Known limitations

- No user accounts, server-side document storage, billing or team permissions.
- The table of contents lists sections in order but does not print page numbers, because Dompdf cannot know them before layout.
- The live preview shows where page breaks are forced. The exported PDF is the authority on final pagination.
- Dompdf does not support SVG gradients, clip paths or custom fonts inside SVG, so gradients are built from stepped colour bands and translucent layers, and all text is HTML placed over the art.
- Negative values are supported by the waterfall, scatter, bubble and box plot charts; other charts draw them as zero.
- The world map is a dot-matrix at 2.5 degree resolution: very small countries are shown with a single dot, and Russia is counted in Europe.

## Data credits

- World map: derived from world-atlas 2.0.2 (ISC licence), which is built from public-domain Natural Earth data. Continent assignment by this project.
- Fonts: Inter, Libre Baskerville, Playfair Display, Poppins (SIL Open Font License 1.1), see `backend/resources/fonts/LICENSE.txt`.

## AI Chat

The **AI Chat** panel (left rail, second icon) builds a whole document from one plain-language message — no manual section-by-section work. It parses the condition and the data, picks the document type, builds all sections with proper formatting (headings, lists, tables, KPI cards, charts where the data fits), picks a suitable template / cover / colours, and leaves the document ready to **Export PDF** in one click.

How it works:

1. Type a request in English or Roman Urdu, e.g. `Make an invoice for Acme, bill to Sara, items: Design 2 x $500, Hosting 1 x $200`. You can also paste raw data — CSV rows, a JSON dump, a table, or free text — and the chatbot turns it into a document instead of failing.
2. The chat shows a short summary of what it understood plus a checklist of what was auto-filled (document type, sections, formatting, design, business details, ready-to-export).
3. When the chatbot returns a **complete** document, it is **auto-applied** to the editor and the reply says *"document ready hai — Export PDF dabao"*. Press **Generate PDF** / **Export PDF**. The manual **Apply to document** button appears only for partial patches (`needs_more`).

> **The chat never ends with data understood but nothing in the document.** If it genuinely cannot understand your input, it says so plainly and tells you what to add — it never shows a fake success.

### Real AI chatbot (Gemini free tier)

The chatbot is a **real LLM**, not rule-based. The rule parser is only a clearly-labelled fallback.

- **Primary path:** `POST /api/ai-chat` calls a real LLM through an OpenAI-compatible API. Default provider is **Google Gemini (free tier)**: endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`, model `gemini-3.6-flash`. Any other OpenAI-compatible key/endpoint also works — set `AI_API_URL` / `AI_API_MODEL` to yours.
- **System prompt:** the model must answer with **strict JSON in the app's patch schema** (`category, company_name, city, client, title, sections [{heading, body, chart_type?, chart_data?}], design tokens, evidence`) and turn pasted raw data (CSV, JSON, tables, free text) into sections/charts instead of failing. It must **never invent business facts** — only user-provided data is used; everything else is marked `source: example`. The returned patch is validated like any other patch (title ≤ 150 chars, ≤ 30 sections, section body ≤ 20,000 chars). If the model returns invalid JSON, the server retries **once** with a repair prompt; if it still fails, it falls back to the rule parser and **says so in the reply**.
- **Structured data with no document type:** the LLM infers a sensible report from the data (e.g. a sales table → Sales Report) instead of asking. `needs_more` is only used when the request is genuinely ambiguous (no data AND no type).
- **Transparency — every reply carries its source**, shown as a badge in the chat panel:
  - `AI (Gemini)` — the LLM answered.
  - `built-in parser — AI key not set` — the rule parser ran because no key is configured.
  - `built-in parser — AI failed` — the LLM call failed and the parser took over.
  - The panel's example chips are labelled *"Examples — apna data bhi bhej sakte ho"* — they are examples, not pre-set answers.

#### Activating it (Johna must do this himself — the key is never sent in chat)

1. Go to **Google AI Studio** — https://aistudio.google.com → **Get API key** → **Create API key** (free tier). No card needed for the free tier.
2. In `backend/.env` (server-side only — **never in frontend code, never pasted in chat**):
   ```bash
   AI_API_URL=https://generativelanguage.googleapis.com/v1beta/openai/
   AI_API_KEY=YOUR_API_KEY_HERE...
   AI_API_MODEL=gemini-3.6-flash
   ```
3. Restart the API container: `docker compose restart api` (or restart `php artisan serve` if running without Docker).
4. Chat once and check the badge says **AI (Gemini)**. `GET /api/ai-chat/status` shows the same state (`llm_configured: true`).

**Without a key** the chatbot still works, but only with the built-in rule parser — and the reply **says so** ("AI key not set — add AI_API_KEY in backend/.env and restart the api container"). It never silently pretends to be AI. No model is trained here and no API key is ever sent to the frontend or logged.

### RAG — Retrieval-Augmented Generation (retrieval, NOT training)

The chatbot retrieves real designs from the app's own dataset before it answers, so its design choices are grounded in real data instead of invented. **No model weights change** — RAG is retrieval + LLM generation, not fine-tuning and not training.

- **Corpus (10,015 designs + catalog):** every record in `backend/resources/data/designs-generated-10000.jsonl` and `designs-source-collected.jsonl` becomes a text chunk (design description: tone, composition, palette, typography, cover params, template family) + metadata (design id, provenance `source` + `license`, palette, tone). The template/palette/typography catalog and the report-writing methods are indexed as catalog chunks too. `RagChunkBuilder` has an `extraFiles` hook so user-uploaded documents can be indexed later — document upload indexing is not built yet.
- **Embeddings:** Google Gemini `gemini-embedding-2` through the **same** `AI_API_KEY` (free tier), batched 100 at a time by `RagEmbedder`. No key → retrieval falls back to keyword/TF-IDF matching and the reply is labelled **"keyword search, not ML embeddings"** — keyword search is never presented as ML.
- **Vector store:** a local SQLite file `storage/app/rag/vectors.sqlite` (tables: `vectors`, `meta`, `feedback`), cosine similarity computed in PHP (`RagStore` / `RagRetriever`). Zero new services; works inside the existing Docker setup. Honest limit: fine at the 10k-record scale — the upgrade path is Chroma/Qdrant/pgvector when the corpus grows much larger.
- **Indexer:** `php artisan rag:index` builds/rebuilds the index (run it once after adding the key, and again whenever the datasets change); `php artisan rag:status` shows record count, coverage vs the datasets, embedding model used and last-indexed time.
- **Retrieval at chat time:** the user's message is embedded → top-5 designs/docs by cosine similarity, minimum similarity **0.35** (keyword fallback: 0.25). Below threshold means **no retrieval**, and the reply says so. Retrieved items (IDs + provenance + scores) are injected into the LLM prompt, returned in the API response as `retrieval: {mode: 'ml'|'keyword'|'none', items: [{id, source, license, score}]}`, shown in the chat as citations, and recorded in the report manifest as `retrieved_designs` (with `retrieval_mode`).

### What the chatbot does with your pasted data (ML features)

1. **Extraction.** The LLM pulls structured facts from pasted CSV/JSON/tables/free text — company/client names, dates, totals, line items, KPI figures — into the patch. Each fact's source is recorded in the manifest (`source: user`). Numbers must come from the pasted data; nothing is invented.
2. **Summarization.** For long pasted data, the LLM writes an **Executive Summary** section (3–6 short bullets: what the data shows, key totals, main change) as the *first* section of the generated report, grounded only in the provided data.
3. **Anomaly detection.** On imported numeric time-series data (daily/monthly sales, orders, visitors — including the Nova Traders shape: daily rows with sales/expenses/orders), statistical detection runs **before** the LLM: **z-score ≥ 2.5** and **IQR** (outside Q1 − 1.5·IQR … Q3 + 1.5·IQR), minimum 7 points, at most 10 findings. Spikes/dips become findings in the report with the actual values + dates as evidence; the LLM then writes a one-line plain-language explanation per anomaly, grounded in the numbers — **no invented causes**. The same detection runs in the frontend (`frontend/src/lib/anomaly.js`, mirror of `backend/app/Support/AnomalyDetector.php`) and in the backend; flags go into the patch **and** the manifest, not just the chat reply. This is statistical detection + LLM wording, not a trained detector.
4. **Feedback loop (learning from your approvals).** Every Apply/approval is recorded locally — which design (design id) and which recommendation was applied — in the RAG SQLite file's `feedback` table (or `storage/app/rag/feedback.json`). Retrieval re-ranking **boosts previously-approved designs by +0.1 score** (capped at 1.0, flagged `boosted: true`) so the chatbot prefers your taste over time. `php artisan rag:feedback` shows approval counts per design/recommendation; `rag:status` shows totals. No personal data leaves the machine. Learning needs your approvals to accumulate before it changes anything.
5. **Fine-tuning (when you're ready) — pipeline ready, NO model trained here.** There is no fine-tuned model and no training job was run (no GPU, no approved-examples dataset yet).
   - Export approved interactions only: `php artisan ai:export-tuning-data [--format=gemini|openai] [--out=path] [--force]` writes JSONL in Gemini format (`{messages:[{role:"user"},{role:"model"}]}`) or OpenAI format (system+user+assistant). Only interactions you actually approved (feedback rows) are exported — minimum 10 examples, otherwise it refuses and tells you to keep using the chatbot.
   - Tune it: `backend/resources/docs/fine-tuning.md` and `scripts/fine-tune-gemini.sh` show how to run the tune on the Gemini tuning API (creates a tuned model from `gemini-3.6-flash`) or OpenAI with that JSONL.
   - Point the app at it: set `AI_API_MODEL=<your tuned model name>` in `backend/.env` and restart the API container — the app already accepts any model name, so nothing else changes.
   - **RAG + the feedback loop come first**, because fine-tuning without enough approved examples is worse than useless.

## Universal Import

One **Import data** button (in any section, or via the API) takes data from almost any source and turns it into a PDF — no manual section-by-section work. Every import shows a preview first: detected columns/fields, then you pick the target and press Insert/Apply.

| Source | How it works |
|---|---|
| CSV / TSV | Paste rows, or upload a `.csv` / `.tsv` file (up to 5 MB). Quoted fields, commas, tabs and semicolons are handled. |
| Excel | Upload a `.xlsx` or `.xls` file. Parsed **in the browser** with SheetJS (`xlsx` npm package) — no server needed. First sheet, first row = header. |
| JSON | Paste or upload JSON. An array of objects (or `{rows\|data\|items}`) becomes rows; an object with `title` / `company_name` / `client_name` / `author` / `category` / `sections` / `items` fills the document fields. A `.paperform.json` project file opens as a whole document. A **business-report JSON** — `{ report_text, daily_sales, monthly, stores, products, employees, feedback, inventory }` — is also understood: the numbered sections in `report_text` become the narrative, and each array becomes a computed summary section (monthly table + chart, daily totals, stores, products, employees, feedback, inventory), with totals computed from the arrays and anything that does not reconcile flagged in a Sources & Evidence section. |
| Plain text | Paste free text — the AI chat parser turns it into document fields and sections (e.g. “Company profile for Acme Studio, sections: About Us, Services”), not a raw dump. Tabular pasted text is detected and treated as rows. |
| Google Sheets | Paste the sheet link. It fetches the sheet's **published CSV export** (`docs.google.com/spreadsheets/d/<id>/export?format=csv`). The sheet **must be published**: File → Share → Publish to web. No sign-in, no API key. Private/unpublished sheets return a clear error telling you to publish. |
| Google Forms | Forms has **no direct data API** without OAuth, so there is no direct Forms import. Use the Sheet linked to the form instead: in Google Forms → Responses → “View in Sheets”, publish that Sheet (File → Share → Publish to web), paste its link above. Every new form response lands in the Sheet, so re-importing the same link picks it up. |
| External form / webhook | `POST /api/import-data` (below) — any form, website or automation sends JSON or CSV and gets back a document + manifest ready for `POST /api/generate-pdf`. |

After import, pick the target:

- **Into a section** — as a table, any chart type, KPI cards or timeline (same kinds as the old CSV import).
- **As invoice items** — first column = description, second = quantity, third = unit price, fourth = details.
- **Apply to document** — JSON fields / free text fill the title, company, client, sections and invoice items. Sections are replaced only when the import lists sections.

Limits (honest): files up to 5 MB, at most 500 data rows per import. **Not supported:** `.docx` / `.pdf` text extraction, private Google Sheets that are not published, and a direct Google Forms API.

### Webhook: `POST /api/import-data`

```bash
# JSON fields → document + manifest (ready for /api/generate-pdf)
curl -X POST http://localhost:8000/api/import-data \
  -H 'Content-Type: application/json' \
  -d '{"source":"json","data":"{\"title\":\"Monthly Sales Report\",\"company_name\":\"Acme Studio\",\"sections\":[{\"heading\":\"Monthly Sales\",\"body\":\"January: $1,200\"}]}"}'

# CSV rows → document with a table section
curl -X POST http://localhost:8000/api/import-data \
  -H 'Content-Type: application/json' \
  -d '{"source":"csv","data":"Month,Sales\nJanuary,1200\nFebruary,1540"}'

# A form's linked Google Sheet (must be published)
curl -X POST http://localhost:8000/api/import-data \
  -H 'Content-Type: application/json' \
  -d '{"source":"sheets","url":"https://docs.google.com/spreadsheets/d/<id>/edit#gid=0"}'

# Multipart file upload
curl -X POST http://localhost:8000/api/import-data -F file=@sales.csv
```

Response: `{ source, kind, document, patch, summary, rows_detected, columns, manifest }`. `document` uses the same fields `POST /api/generate-pdf` takes. `kind` is `rows` (data became a table section), `patch` (document fields), or `paperform` (a saved project file). The endpoint has the same trust as `/api/ai-chat`: no auth is added — keep the API private or put your own auth in front of it if you expose it publicly.

Sample files (in `~/workspace/paperform/`): `sample-import.xlsx`, `sample-import.json`, `sample-import.csv` — monthly sales Jan–Jun 2026 for Acme Studio — and `output-sample-import.pdf` (6 pages: Monthly Sales Report, table + chart + KPI cards), built from them through the import parsers.

## Company/brand research from the internet

The app is for companies/businesses: type any company or brand name in the AI Chat and it fetches the business's **full info from the internet** — not just address/phone — then asks you to confirm before using it in the PDF.

- Endpoint: `POST /api/business-lookup` with `{ "name": "Acme Corp", "city": "Lahore" }` (or `{ "place_id": "ChIJ…" }`). Server-side only; keys live in `backend/.env`.
- Sources, in priority order:
  1. **Wikipedia API — free, NO key needed.** The company/brand page gives description, founded, headquarters, industry, products/services, key people, revenue/employees when listed. Disambiguation pages are detected: if the name is ambiguous the reply asks which one, with the options found.
  2. **Google Knowledge Graph Search API** (free tier, same Google key family): entity description, detailed description, URL, image, types.
  3. **Google Places API (New)** (needs a key, existing): address, phone, rating, reviews count, website, opening hours.
  4. **The company's OWN official website** — the homepage + `/about` page are fetched over HTTP and the title, meta description, about text and social profile links are extracted. Public pages only.
  - **No Google search scraping** — official Google APIs only. **No invented facts** — every field comes from one of the four sources above, or is left empty.
- **Merge:** the sources are combined into one profile (name, description, founded, headquarters, industry, products/services, website, social links, address, phone, rating, logo/image URL when available). **Each fact records its source** (`wikipedia` / `knowledge_graph` / `google_places` / `official_website` / `user`). **Conflicting facts** (e.g. two different founded years) are **flagged, not silently picked** — they appear in the confirm panel as conflicts.
- **Chat flow:** naming a company/brand in any chat message runs research automatically, shows the found profile and **asks for confirmation** before using it (confirm to use the researched facts in the PDF, decline to keep what you typed). If nothing is found it says so plainly and uses only what you typed. If the name is ambiguous it asks which one, with the options found.
- **Into the document:** confirmed facts go into the patch (`company_name`, `company_details`, About-section content) and into the manifest evidence with per-fact sources. The RAG/LLM prompt is given the researched facts first, so it prefers them over invented ones.
- **Keys:** Wikipedia needs none; Knowledge Graph + Places need the free Google key (see below). Without a Google key the research still runs on Wikipedia + the official website.
- **Honest limits:** Wikipedia covers notable companies only — small/local brands may have no page. The official-website fetch only reads public pages. No Google search scraping.
- The full platform's research nodes (N002/N004) can reuse this same service later — the platform itself was not rebuilt here.

### How to get a free Google API key

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a project (a new account includes free trial credits; the Places API also has a free monthly usage tier — check the current pricing page in the console).
2. **APIs & Services → Library**: enable **Places API (New)**. (Optional, for the fallback: enable **Knowledge Graph Search API**.)
3. **APIs & Services → Credentials → Create Credentials → API key**. Restrict the key: **API restrictions → Places API (New)** (and Knowledge Graph if used), and **Application restrictions** to your server IP / HTTP referrer as appropriate.
4. Put it in `backend/.env` (server-side only — never in frontend code or `.env` files shipped to the browser):
   ```bash
   GOOGLE_API_KEY=YOUR_API_KEY_HERE...
   # optional fallback
   KG_API_KEY=YOUR_API_KEY_HERE...
   ```
5. Restart the API container (`docker compose restart api`). The app still works without a key — it just skips auto-enrichment and uses user-typed info.

## Modern Designs & Audit Reports

Johna's brief (2026-11-29): teach the app modern business designs — Proposals, Reports, Audit — so it can make a **Website Technical Audit** (internal AND external) and a **Social Media report**, and train it on 5,800+ modern designs. He sent three design reference images as the source:

- `Professional_PDF_Design_Library.jpg` — 100+ covers, 10 palettes, 30+ chart types
- `Professional_PDF_Design_Showcase.jpg` — 100+ covers, same palettes and charts
- `100_Modern_PDF_Cover_Templates_Grid.png` — 100 modern covers

**Honest note — read this first:** this app has **no ML model to fine-tune** and no 5,800-design dataset was ever sent by a client. "Training" here means teaching the rule-based chatbot parser (English + Roman Urdu) and adding presets/templates/design variants. The 5,800+ number was first met by **generated combinations** of the tool's own designs (see [Templates: 5,800+](#templates-5800)), not 5,800 hand-designed templates — and Johna then corrected that: training must be on **real designs, not combinations**. The answer to that is the **Design Engine** below: the chatbot now composes a unique design per document from principles, and the 10,000+ total is 15 source designs + 10,000 engine-generated distinct designs. Johna said the dataset is the assistant's to take/generate — *"Dataset tum le lo, tumhare paas itni info ha"* — so the dataset files below were generated from the app's design system + his brief, not awaited from him.

**Canva:** Johna also suggested taking designs from Canva and other platforms to reach 5,800+. That was **not done**: Canva's templates are Canva's property, bulk copying breaks their terms, and bulk download is blocked / needs login. No Canva template, image, or text was copied into this app. The 10,000+ target is met instead by the Design Engine + free-license sources (see [Chatbot ko design karna sikhana (Design Engine)](#chatbot-ko-design-karna-sikhana-design-engine)). Public galleries may be used only for style inspiration, and only free-license assets (e.g. Pexels/Unsplash under the rules in that section, Google Fonts under OFL) may be added as cover backgrounds or fonts.

### New report types the chatbot builds

| What you ask for | Chatbot type | Category it maps to | Starter sections (in order) |
|---|---|---|---|
| Website Technical Audit / site audit / technical audit | `website_audit` | `seo` | Executive Summary, Scope & Method, Performance, SEO, Security, Accessibility, Mobile & UX, Content & Structure, Findings, Priority Action Plan, Conclusion |
| Social Media Report / Social Media Audit | `social_media_report` | `social_media` | Executive Summary, Platforms Overview, Audience & Growth, Content Performance, Engagement Analysis, Competitor Snapshot, Findings & Recommendations |
| Business Proposal / Proposal | `business_proposal` | `proposal` | Executive Summary, About Us, Problem / Opportunity, Proposed Solution, Scope of Work, Timeline, Investment / Pricing, Why Us, Terms, Next Steps |
| Audit Report (general) | `audit_report` | `report` | Executive Summary, Scope, Methodology, Findings, Risk Rating, Recommendations, Action Plan |

The backend only accepts the 8 categories in `DocumentOptions::CATEGORIES`, so new types map to the closest existing one (shown above). The chatbot detects **internal vs external** audit scope from the message: "internal audit" / "andar se" → internal, "external audit" / "bahar se" → external, both or neither → internal + external. The Scope & Method section and the summary say which scope was used.

Example prompts (English + Roman Urdu — all work in one message, "Poora PDF banao" builds the whole document):

```
Website technical audit for Acme Studio, Lahore, internal and external
Website ka technical audit banao, Acme Studio ke liye, andar se aur bahar se
External website audit for Acme Studio
Social media report for Acme Studio, Lahore
Social media report banao Acme Studio ke liye
Business proposal banao, company XYZ, client ABC, investment $24,500
Audit report for Acme Studio — scope, findings and action plan
Audit report banao Acme Studio ke liye
```

### Report-writing methods ("report likhne ke tareeqy")

The chatbot's starter sections follow a fixed writing method per type — it does not invent a different structure. The method is shown in the chat summary (e.g. `Method: Scope → Method → Findings → Recommendations → Action Plan`).

| Report type | Writing method (steps in order) |
|---|---|
| Annual / Business Report | Executive Summary → Performance → Financials → Challenges → Outlook |
| Proposal | Problem → Solution → Scope → Timeline → Investment → Next Steps |
| Audit | Scope → Method → Findings (severity-rated) → Recommendations → Action Plan |
| Website Technical Audit | Scope & Method → Performance → SEO → Security → Accessibility → Findings → Action Plan |
| Social Media Report | Platforms Overview → Audience & Growth → Content Performance → Engagement Analysis → Recommendations |

The `report` preset (Quarterly Business Report) now follows the Annual/Business method: Executive Summary, Performance, Financials, Challenges, Outlook (same content as before, redistributed — nothing was dropped).

### The design system from Johna's images

**10 colour palettes** (exact names from the images; hex values are the app's mapping — the images show swatches only, no hex codes). The Showcase image calls the purple one "Modern Purple"; it is the same palette as "Purple Dream".

| Palette | Hex ramp (dark → light) |
|---|---|
| Corporate Blue | `#0B2545` `#134074` `#1D65B8` `#4EA8DE` |
| Elegant Navy | `#081426` `#102542` `#1C3F6E` `#3B6998` |
| Purple Dream / Modern Purple | `#2E1065` `#5B21B6` `#7C3AED` `#A78BFA` |
| Business Green | `#14532D` `#15803D` `#22C55E` `#86EFAC` |
| Bold Orange | `#7C2D12` `#C2410C` `#EA580C` `#FB923C` |
| Classic Red | `#7F1D1D` `#B91C1C` `#DC2626` `#F87171` |
| Minimal Gray | `#111827` `#374151` `#6B7280` `#D1D5DB` |
| Luxury Gold | `#451A03` `#92400E` `#D97706` `#FBBF24` |
| Fresh Teal | `#134E4A` `#0F766E` `#14B8A6` `#5EEAD4` |
| Creative Gradient | `#9D174D` `#7E22CE` `#2563EB` `#38BDF8` |

**Cover styles** in the images map onto the tool's existing 33 cover families — **0 new cover families were added**, so the 158-cover count is unchanged: wave curves → swoosh/waves/ribbon/arc/overlay/curved; diagonal splits → splitdiag/split/diagonal/chevron/slabs; geometric blocks → geoblocks/blocks/mosaic; city skyline → skyline/cityscape; dark navy + gold → dark tone + Luxury Gold; light + blue accent → light tone + Corporate Blue; dots/halftone → halftone/dotgrid; hexagons → hex/hexaccent/network; circles/rings → orbit/glow; gradient sweeps → prism/duotone/overlay/arc. Report types on the covers (Annual, Business, Project, Proposal, Financial, Marketing, Company, Study) map to the 8 categories above.

**30 chart types** in the images are all supported — the chatbot picks them by name ("add a bar chart and a pie chart" sets `chart_types: ['bar', 'pie']`; a section called "Chart" uses the named type). Image name → app chart id: Bar→`bar`, Column→`column`, Line→`line`, Area→`area`, Pie→`pie`, Doughnut→`donut`, Scatter→`scatter`, Bubble→`bubble`, Radar→`radar`, Polar→`polar`, Stacked Bar→`stackedbar`, Stacked Column→`stacked`, 100% Stacked→`percent`, Combo→`combo`, Gantt→`gantt`, Funnel→`funnel`, Pyramid→`pyramid`, Donut Progress→`ring`, Gauge→`gauge`, Thermometer→`thermometer`, Map→`map`, Hierarchy→`hierarchy`, Tree Map→`treemap`, Waterfall→`waterfall`, Candlestick→`candlestick`, Box Plot→`boxplot`, Table Chart→`heatmap` (Table heatmap, plus the native markdown tables in every section), Bullet Chart→`bullet`, Sankey→`sankey`, Sunburst→`sunburst`. The app has one extra type the images do not list: `progress` (Progress bars).

## Chatbot ko design karna sikhana (Design Engine)

Johna's correction (2026-11-29): *"5800 designs pr karana ha, combinations pr nii"* — and then his new direction: *"What if ham apne chatbot ko design krna hi shika de, jeise Claude design krta ha PDF."* So instead of picking 1 of 5,800 fixed templates, the chatbot now **composes a design from principles for each document** — the way Claude designs a PDF. The engine lives in `frontend/src/lib/designEngine.js` with a PHP mirror in `backend/app/Support/DesignEngine.php` (same seed hash, same PRNG, same colour maths — the same seed gives the same design on both sides). It is rule-based and deterministic: **no ML model, no network, no API key**.

### The principles encoded

| Principle | How the engine applies it |
|---|---|
| Hierarchy | A type scale per tone: display / title / heading / body / caption sizes + line heights, so the title dominates and the body stays readable. |
| Grid | A 12-column grid with margins, gutter and a spacing scale (4–32), per tone (formal 20 mm margins, minimal 24 mm, bold 16 mm). |
| Contrast | Palette colours are checked against WCAG AA: body text ≥ 4.5:1 against the background. A failing check darkens the ink and is recorded in the spec (`palette.contrast.body.pass`). |
| Whitespace | Section gaps and header/footer treatments per tone (`rule` / `band` / `minimal`, numbered footer). |
| Typography pairing | 16 display+body pairings from real Google Fonts families (see below) — never a random font, always a tested pairing. |
| Colour harmony | A palette generated from a base hue: complementary / analogous / triadic / monochrome, plus the fixed 8 standard chart colours (charts never follow the design — see below). |
| Cover composition | A PARAMETERIZED cover (wave, diagonal, geometric blocks, arcs, asymmetric panel, skyline, gradient sweep) whose shape positions and sizes are seeded numbers — the cover is composed, not selected from the fixed 158. |
| Components | KPI cards, tables, callouts and timelines styled to match the tone (`card` / `rule` / `band`, `filled` / `rule` headers). |

### How the chatbot designs, step by step

1. **Read the brief** — tone from the message (English + Roman Urdu): `formal`, `modern`, `bold`, `elegant`, `minimal`, `creative`. Words like "formal" / "rasmi", "modern" / "jadeed", "bold" / "zabardast", "elegant" / "shandar", "minimal" / "saaf", "creative" / "rang bhara". No tone named → default by document type (audit/report → formal, proposal → modern, social media → creative, company profile → elegant, invoice → minimal).
2. **Pick the harmony** — base hue from the tone (or from a colour the user named), then a harmony, then the full palette with the contrast check.
3. **Pick the pairing** — one of the 16 font pairings, type scale by tone.
4. **Lay out the grid** — 12 columns, margins and spacing by tone.
5. **Compose the cover** — composition + seeded shape parameters + title-block position.
6. **Style the components** — KPIs, tables, callouts, timelines to match.
7. **Explain itself** — a short rationale is shown in the chat summary, e.g. *"Website Technical Audit ke liye formal tone chuna — formal aur readable… Cover diagonal composition hai, title top-left par, aur body text ka contrast 14.69:1 hai (WCAG AA pass)."*

Trigger it with a full build or with "design it" in the message — `"khud design karo"`, `"design it yourself"`, `"Claude jaisa design"`, `"design kar ke do"`. The composed spec goes in `patch.design` (and `patch.design_tokens`, the document field). **A template the user names always wins** — the fixed-template path still works.

Example prompts:

```
Poora PDF banao — website audit for Acme Studio, khud design karo, modern tone
Design it yourself — social media report for Acme Studio, creative
Company profile for Acme Studio, Lahore — khud design karo, elegant
Poora PDF banao — proposal for Acme, template northstar   (named template wins: no engine design)
```

### Typography — real Google Fonts (SIL OFL)

The 16 pairings use 8 Google Fonts families (https://fonts.google.com — 1,961 open families, SIL OFL / Apache, commercial use allowed, even in a product you sell): Inter, Montserrat, Poppins, Roboto, Lato, Open Sans, Vollkorn, Ubuntu — plus Playfair Display and Libre Baskerville (also Google Fonts). The first 8 pairings use the 4 families shipped as TTF files (`Inter`, `Libre Baskerville`, `Playfair Display`, `Poppins`); the extra 8 need Roboto, Montserrat, Lato, Open Sans, Vollkorn and Ubuntu, whose TTFs are NOT yet shipped — download them with `backend/resources/fonts/google-fonts/download.sh` (see that folder's README) and register them in `DocumentOptions::FONT_FILES`. Until then the renderer falls back to the mapped shipped typography for those pairings. basic-report (below) uses Vollkorn + Ubuntu — that is why those two families are in the list.

### Cover imagery — free-license rules

- **Pexels** (https://www.pexels.com/license/): free photos, commercial use allowed including inside a template you sell, if composed/modified — not sold unaltered.
- **Unsplash**: free, commercial use allowed, BUT images cannot be sold without significant modification, and compiling them to replicate a competing service is not permitted. Use as cover background **inside finished PDFs only**; do NOT bundle raw Unsplash files as a template library. No Unsplash+ (paid) images.

### Charts: standard basic colors

Johna's rule (2026-11-29): *"Design jaisa bhi ho, graph to basic colors ka hona chahiye"* — whatever the document design is, charts use the standard basic colours everybody generally uses. The design palette drives the cover, headings, tables and accents; **only charts are fixed**.

| # | Colour | Hex |
|---|---|---|
| 1 | Blue | `#2563EB` |
| 2 | Green | `#16A34A` |
| 3 | Yellow | `#EAB308` |
| 4 | Orange | `#EA580C` |
| 5 | Red | `#DC2626` |
| 6 | Purple | `#7C3AED` |
| 7 | Teal | `#0D9488` |
| 8 | Pink | `#DB2777` |

**The rule, in the code:** one list, three mirrors kept in sync — `Palette::STANDARD_CHART_COLORS` (backend, `app/Support/Palette.php`), `STANDARD_CHART_COLORS` (frontend, `src/data/catalog.js`), and `STANDARD_CHART_COLORS` (Python sample renderer, `~/workspace/paperform/build-modern-samples.py`). `Palette::chartColors()` returns that list for every palette name — `brand`, `mono`, `vivid`, every signature palette, any unknown name — so a user-named chart palette never overrides it, and the Design Engine's composed palette never overrides it either (a design spec carries `palette.chart` = the standard list and `components.chart_palette = 'standard'`). Every chart type draws its series from this list in order, cycling if there are more series than colours: bar, column, line, area, pie, doughnut, gauge, funnel and all the rest (`ChartBuilder` + `AdvancedCharts` take their colours from `Palette::build()`).

**Why:** readability and convention — readers recognise blue/green/yellow/red series at a glance in any report, and a gold or grey design no longer makes its charts gold or grey. A Luxury Gold design and a Minimal Gray design both chart in blue, green and yellow (covered by `StandardChartColorsTest` on the backend and the "Charts:" Node tests).

There is no per-chart colour override anywhere in the app — no escape hatch was added. The `chart_palette` field is still accepted by the API and stored on the document for compatibility, but it is ignored when rendering.

### Designs: 10,000+ — the honest count

**15 source designs + 10,000 engine-generated distinct designs = 10,015 total.**

| Part | Count | File |
|---|---|---|
| Source-collected designs (free-license only, provenance per record) | 15 | `backend/resources/data/designs-source-collected.jsonl` |
| Engine-generated distinct designs | 10,000 | `backend/resources/data/designs-generated-10000.jsonl` |
| **Total** | **10,015** | |

**The sources give hundreds of real designs at most, NOT thousands** — that is stated plainly here, not hidden. The 10,000+ total is therefore mostly engine-generated distinct designs plus these source designs. Do not present the total as 10,000 collected designs.

**Source designs (15)** — each record carries `provenance: {source, license, url}`:

| Source design | Source | Licence |
|---|---|---|
| CoverVerse: Classic Frame | CoverVerse (https://github.com/tahsan2544/CoverVerse) | MIT |
| CoverVerse: Modern Gradient | CoverVerse | MIT |
| CoverVerse: Minimal Centered | CoverVerse | MIT |
| CoverVerse: Ribbon Top | CoverVerse | MIT |
| CoverVerse: Split Side | CoverVerse | MIT |
| CoverVerse: Geometric Corner | CoverVerse | MIT |
| CoverVerse: Watermark | CoverVerse | MIT |
| CoverVerse: Academic Seal | CoverVerse | MIT |
| CoverVerse: Notebook | CoverVerse | MIT |
| CoverVerse: Prism | CoverVerse | MIT |
| Eisvogel pandoc LaTeX template | https://github.com/Wandmalfarbe/pandoc-latex-template | BSD 3-Clause |
| basic-report v0.5.0 (Typst Universe, Roland Schätzle) | https://typst.app/universe/package/basic-report/ | MIT |
| typst-ori | Typst Universe | MIT |
| latex-template-whitepaper-basic | GitHub | MIT |
| OIST latex-templates (structure only, no university branding) | GitHub | MIT |

CoverVerse's README states "500+ template variations (10 layouts x 50 colour palettes)" — the 500 are combinations, so only its **10 layouts** are counted as source designs. The records are metadata + an adaptation mapping onto the app's own renderer (fallback cover, accent, typography); no source project's code, image or text is bundled. Typst Universe has 1,785 packages — only the verified ones above are used; each package has its own licence, so nothing else from it is claimed.

**Excluded on purpose:** Figma Community (no blanket licence — each file is licensed by its creator, login required, some paid; inspiration only, per-file clearance only) and Canva (proprietary, excluded entirely — no templates copied).

**Engine-generated designs (10,000)** — each record is a full design spec (layout, typography, palette harmony, parameterized cover, components, rationale), seeded deterministically. Uniqueness rule: no two records share the same (cover composition + cover params, layout, typography, palette) tuple — see `designSpecKey()`; the generator re-seeds on a collision and asserts the final count. Regenerate:

```bash
node frontend/generate-designs-10000.mjs        # writes designs-generated-10000.jsonl (asserts 10,000 unique tuples)
node frontend/generate-source-designs.mjs       # writes designs-source-collected.jsonl (asserts 15 records, 10 CoverVerse layouts)
```

Both files are importable with the existing command (records satisfy `TemplateVariants::validateDatasetRecord()`; `provenance` is accepted and carried through by `normalizeDatasetRecord()`):

```bash
php artisan templates:import backend/resources/data/designs-generated-10000.jsonl
php artisan templates:import backend/resources/data/designs-source-collected.jsonl
```

**What these designs are — and are not:** the 10,000 are generated originals from encoded design principles, not hand-designed templates and not ML training. When source-collected designs arrive later, they merge as a separate dataset file with provenance per record — the combined total above is updated the same way.

## Templates: 5,800+

The shipped app has 158 real cover designs, 6 template families, 10 signature palettes and 4 typography options. The template system expands them into distinct, named, selectable variants:

**158 covers × 10 signature palettes × 4 typography options = 6,320 variants**

Each variant is a real combination the renderer already supports (`cover_style` + accent/secondary + `typography` + `template_id`), so every variant can be applied from the Design panel (**Template variants** search) or `GET /api/templates?q=…` and exported as a PDF today.

**What this is — and is not:** these 6,320 are *generated* combinations of the shipped designs. They are not 5,800 individually designed templates, and the app has not been trained on 5,800 real templates — no such dataset was provided, and no Canva or other platform's templates were copied. The count is exact and reproducible: run `php artisan templates:generate` to write all 6,320 records as JSONL. The 158 covers are the tool's own covers, in the styles of Johna's three design reference images (see above); the 10 palettes are the named palettes from those images. **Note:** Johna rejected combinations as the answer to the 5,800+ target — the target is now met by the Design Engine + source designs instead (15 source + 10,000 engine-generated distinct designs = 10,015; see [Chatbot ko design karna sikhana (Design Engine)](#chatbot-ko-design-karna-sikhana-design-engine)). These 6,320 combinations remain as selectable template variants in the Design panel, and their dataset file below is kept for that purpose — it is labelled combinations, not designs.

### The modern design dataset (generated, in the repo)

The 5,800+ modern design dataset ships as a real file, generated from the app's design system + Johna's brief (he said to take/generate the dataset — see above):

- **File:** `backend/resources/data/templates-modern-5800.jsonl` — 6,320 records, one JSON object per line, each validated against the same rules as `TemplateVariants::validateDatasetRecord()`.
- **Contents:** every combination of the 158 covers × 10 named palettes × 4 typographies, in the same deterministic order as `TemplateVariants::all()` (covers in catalogue order → palettes → typographies, template id cycled `atelier, northstar, monograph, signal, gridline, canvas`). Records are `mod-0001`…`mod-6320`, carry a category cycled `proposal / report / seo / social_media` (1,580 each), and `design_tokens` with `palette_set: "modern"`, the cover family/tone/variant, and the three source image filenames.
- **Regenerate:** `python3 backend/resources/data/generate-modern-dataset.py` (same folder) — it asserts the counts (158 covers, 10 palettes, 4 typographies, 6,320 records) and that every record validates.
- **Import:** the file is importable with the existing command:

```bash
php artisan templates:import backend/resources/data/templates-modern-5800.jsonl   # validates, then saves to storage/app/templates/imported.jsonl
php artisan templates:import backend/resources/data/templates-modern-5800.jsonl --dry-run  # validate only
```

Imported records are listed first in `GET /api/templates` and in the Design panel (marked `Imported dataset`), ahead of the generated variants. The record format is the same as `backend/resources/data/templates.example.jsonl`:

```json
{"id": "mod-0001", "name": "Swoosh curves light 1 · Corporate Blue · Modern Sans", "category": "proposal", "template_id": "atelier", "cover_style": "swoosh-light-1", "accent": "#1D65B8", "secondary": "#4EA8DE", "typography": "Modern Sans", "palette": "corporate_blue", "design_tokens": {"palette_set": "modern", "family": "swoosh", "tone": "light", "variant": 1, "source_images": ["Professional_PDF_Design_Library.jpg", "Professional_PDF_Design_Showcase.jpg", "100_Modern_PDF_Cover_Templates_Grid.png"]}}
```

To replace the generated dataset with real hand-designed templates later, send a dataset file in the same JSONL format and import it with `templates:import` — imported records are listed first and marked source `imported`.

## Evidence & report manifest

Following the platform architecture docs (see below), the chat follows **evidence before narrative**:

- Every business fact in a generated PDF comes from user-typed data or a Google lookup, with its source recorded (`user`, `google_places`, `google_knowledge_graph`).
- Starter/preset figures are labelled **example** — they are placeholders, never real business facts. The chat checklist warns: *"Starter example figures included — verify and replace them before sending."*
- Nothing is invented: amounts, dates and names come only from the message or Google. Generic plan steps (e.g. a Timeline with Discovery/Delivery/Review) are a plan template, not claims about the business.

The chat and the renderer communicate through a **versioned report manifest** (JSON, `manifest_version: 1`), not arbitrary HTML:

```json
{"manifest_version": 1, "generated_at": "2026-11-29T00:00:00Z", "source": "ai-chat",
 "business": {"company_name": "Acme", "client_name": "Sara"},
 "document": {"category": "proposal", "title": "Business Proposal for Sara", "template_id": "northstar", "accent": "#4568F5"},
 "sections": [{"heading": "Executive Summary", "body": "...", "evidence_refs": ["ev-1"]}],
 "evidence": [{"id": "ev-1", "field": "company_name", "value": "Acme", "source": "user"}],
 "unverified": ["ev-3"]}
```

`POST /api/ai-chat` returns the manifest with the patch; the AI Chat panel shows it under **Report manifest** (expandable). The same manifest is built in the frontend (`frontend/src/lib/manifest.js`) and on the server (`backend/app/Support/ReportManifest.php`), and validated (required identity/scope, evidence refs resolve, no executable content). Rendering stays deterministic: the same manifest + theme + renderer version produces the same PDF.

## Report Intelligence Engine (Full Platform)

The full platform from `Report_Intelligence_Graph.html` is now wired end-to-end — the workflow engine, the pipeline stages and the report path run as one system, not as separate demos. The frontend has an **Intelligence** panel (left rail) with a start-a-run form, live node statuses, the run log, evidence/verification state, approve/reject buttons and the published report.

### The graph as built

- **28 nodes (N001–N028), 37 edges (E001–E037), 10 states** — canonical registry `backend/resources/data/intelligence-graph.json`, mirrored in `frontend/src/lib/workflowEngine.js`. Business input → identity → domain discovery → research planner → parallel branches (company research, website crawl, competitors) → merge at N012 (600 s soft deadline for optional inputs) → evidence extraction/verification/storage → intelligence → root cause → recommendations → priority scoring → **N020 report manifest → N021 design engine adapter → N022 Paperform render → N023 QA → N024 publishing**, with N025 error classification, N026 targeted recovery, N027 human approval and N028 retry scheduler.
- **Evidence rule (N014):** a claim is VERIFIED only with ≥ 1 independent SUPPORTS at confidence ≥ 0.8 and no unresolved CONTRADICTS. Only verified claims are labelled verified in the published report; the rest are labelled unverified.
- **Recommendation score (N019):** `0.35×impact + 0.25×urgency + 0.25×confidence + 0.15×(1−effort)`, inputs normalised 0–1. The Website Analysis Tool's own priority formula is carried as `wat_priority` / `wat_category` labels only and never orders the list.
- **Root causes (N017):** CONFIRMED only with a rule match + direct evidence + confidence ≥ 0.85; otherwise INFERRED ("Likely cause, not yet confirmed").
- **QA gate (N023):** layout completeness, all expected sections present, chart data present, no unsupported claims. `min_confidence ≥ 0.8` publishes directly; a pass with flagged claims or `min_confidence < 0.8` pauses at N027 for human approval; a fail routes to N026 recovery (max 2 rendering-repair attempts via E031).
- **Wiring code:** `backend/app/Support/WorkflowEngine.php` (engine + `snapshot()`/`restore()` for resuming paused runs across requests) and `IntelligenceRunner.php` (the stageRunner: N001–N019 → `PipelineRunner`, N020 → `WatManifestMapper` + `ReportManifest`, N021 → `DesignEngine`, N022 → `DocumentRenderer`/Dompdf, N023 → QA, N024 → publish), `backend/app/Http/Controllers/IntelligenceRunController.php` (the API), `frontend/src/lib/intelligence.js` (JS mirror), `frontend/src/components/IntelligenceRun.jsx` (the run view). Runs are stored as JSON under `storage/app/intelligence/runs/{run_id}/` (`run.json`, `evidence-graph.json`, `manifest.json`, `design.json`, `qa.json`, `published-manifest.json`, `report.pdf` when rendered).

### What runs rule-based vs what needs keys/infra

| Part | Without keys/infra | With keys/infra |
|---|---|---|
| Pipeline N001–N005, N012–N019 (identity, plan, merge, evidence, root cause, scoring) | Rule-based, runs as-is | LLM-labelled stages N004, N009, N013, N016 use the LLM adapter when `AI_API_URL` + `AI_API_KEY` are set server-side (`AI_API_MODEL`, default `gpt-4o-mini`); otherwise rules |
| Website stages N006–N009, N017 (crawl, SEO, content, root cause) | Website Analysis Tool client returns its flagged fallback sample (`source: fallback`) — never presented as live data | Live crawl via the Website Analysis Tool FastAPI service (`WAT_API_URL`, default `http://localhost:8000`; `POST /api/crawls` always sends `confirm_permission: true`). The tool itself needs PostgreSQL + Redis + Celery + Playwright Chromium (see its own `docker-compose.yml`) |
| PageSpeed / Search Console data in the report | Absent — the manifest says so, and performance claims stay Likely, never Confirmed | `PSI_API_KEY` + `GSC_SERVICE_ACCOUNT` in the **tool's own `.env`** (never in Paperform's) |
| PDF rendering N022 | Sample PDFs here are rendered with Python/reportlab (the backend cannot run in this VM) | Production: Paperform/Dompdf via `DocumentRenderer` |

### How to run a full analysis

```bash
# 1. Start a run (synchronous for now — a live crawl can take minutes)
curl -X POST http://localhost:8000/api/intelligence/runs \
  -H 'Content-Type: application/json' \
  -d '{"business_name": "Acme Studio", "website": "https://acme-studio.example", "location": "Lahore"}'
# → 201 with the run record, or 202 with status WAITING_FOR_APPROVAL

# 2. Watch statuses (or use the Intelligence panel, which polls)
curl http://localhost:8000/api/intelligence/runs/<run_id>

# 3. If paused at N027, approve (or reject)
curl -X POST http://localhost:8000/api/intelligence/runs/<run_id>/approve \
  -H 'Content-Type: application/json' \
  -d '{"approved": true}'

# 4. Fetch the published report
curl http://localhost:8000/api/intelligence/runs/<run_id>/report
# → { manifest, artifact_id, pdf_path, published_claims }
```

**Approving a paused run:** a run pauses at N027 when QA passes but flagged/unverified claims remain (or `min_confidence < 0.8`). In the Intelligence panel the run shows "Approve & publish" / "Reject & cancel"; via the API, `POST /api/intelligence/runs/{id}/approve` with `{"approved": true}` resumes to N024 publishing, `{"approved": false}` cancels the run (N027 → CANCELLED). Approval expires after 72 h per the graph (operator cancellation path). The engine state is restored from the stored snapshot (`WorkflowEngine::snapshot()`/`restore()`), so approval works across requests.

**Two PDFs, not merged:** the Website Analysis Tool's own `reports/pdf.py` produces the crawler's own audit PDF; N022 Paperform renders the final published report PDF. They are separate artifacts for separate audiences — the tool PDF is a reference, this PDF is the published report.

### Sample end-to-end run (Acme Studio, Lahore)

In `~/workspace/paperform/`: `output-intelligence-run-acme.json` (full run log), `output-intelligence-report-acme-manifest.json` (published manifest) and `output-intelligence-report-acme.pdf` (9 pages, reportlab-rendered). The run completed all 28 nodes (22 COMPLETED, N005/N010/N011 skipped as unrequested optionals, N025/N026/N028 skipped — nothing failed), paused at N027 for approval (QA pass, `min_confidence` 0.90, flagged claims `claim-3` slow-TTFB and `claim-4` thin content, both Likely 0.65), was approved, and published 3 of 5 claims verified. Top recommendation: fix the `/services/` template title (score 0.6825). Reproduce it with `node frontend/run-intelligence-sample.mjs` then `PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages python3 ~/workspace/paperform/build-full-platform-sample.py`. **All figures are example data** — the tool service was unreachable, so the fallback sample was used and re-labelled to the requested site (recorded in the run log).

### Honest limits

- Working implementation on the existing Laravel/React stack, **not** a production-certified FastAPI/PostgreSQL/Redis/Celery deployment: runs are synchronous in the request (a queue worker is the production shape), runs are JSON files (no DB migration), and there is no auth — runs are tenant-scoped only by a `business_id` field on the record. Real multi-tenant auth is a production step; keep the API private until then.
- Live crawling and LLM are adapters with rule-based fallbacks; no live Google/LLM testing was done here (no keys, no live service in this VM).
- Sample PDFs are reportlab-rendered, not Dompdf; backend PHPUnit tests were written but not run here (no PHP/Composer in this VM).

## Multi-Source Data Acquisition Engine

The acquisition engine (spec: `~/workspace/paperform/acquisition-spec.md`, sections 1–23, Johna 2026-11-29) collects business information from multiple legitimate sources, verifies it, normalizes it, preserves provenance, and connects it to the Business Knowledge Graph and Evidence Graph — feeding the AI Report Intelligence Engine above. It is the data layer the intelligence runs consume: a run that starts here ends as normalized entities + evidence + a completeness verdict, never as an unverified pile of scraped text.

### The graph (Section 1)

- **26 nodes (N001–N026), 57 edges** — canonical registry `backend/resources/data/acquisition-graph.json`, mirrored in `frontend/src/lib/acquisitionEngine.js` (the test suite asserts the two stay identical). Business input → identity resolution → source planning → 12 independent source branches fanning out from N003 → merge join at N017 → N018 entity resolution → N019 deduplication → N020 quality → N021 evidence → N022 verification → N023 persistence → N024 completeness gate. N025 classifies failures, N026 routes to the configured fallback source.
- **10 states** (PENDING, READY, RUNNING, COMPLETED, FAILED, RETRYING, BLOCKED, SKIPPED, CANCELLED, WAITING_FOR_APPROVAL) with declared transitions only; cancellation is valid from any non-terminal state.
- **Workflow edges and knowledge-graph edges are separate systems and are never mixed:** the graph above controls execution; Section 20 relationships (below) represent facts.

### Source Registry (Section 2)

- Centralized registry `backend/resources/data/sources.json`: **11 sources, 19 fields each** (source_id, source_name, source_type, provider, base_url, authentication_type, supported_data_types, supported_regions, cost_model, rate_limit, daily_quota, monthly_quota, attribution_requirements, retention_policy, licensing_constraints, reliability_score, enabled_status, priority, fallback_sources), plus meta (fallback chains, cost modes, review source registry, quality statuses, evidence types). `SourceRegistry.php` loads/validates it and tracks quota use in `storage/app/acquisition/quotas.json`.
- **No provider-specific logic is hardcoded into the intelligence agents:** every source is reached through an adapter that returns the common response `{status: ok|partial|failed|needs_key|skipped, source_id, fetched_at, data, evidence, errors, quota_used}`. `needs_key` means key-gated and unconfigured — never fake data. `skipped` (Common Crawl when historical data is not needed) is a clean non-failure: the branch contributes nothing and is not counted as missing data at N024.

### Adapters — which need keys, and the exact env vars (Sections 5–14)

Keys live in `backend/.env` only, server-side. The frontend never holds a key and never calls a provider directly.

| Adapter (source_id) | Env var(s) | Notes |
|---|---|---|
| Google Places API (New) — `google_places` | `GOOGLE_API_KEY` | Discovery (Text Search) separate from enrichment (Place Details); explicit FieldMasks, no wildcards. Places data retained max 30 days, never a permanent database. |
| PageSpeed Insights — `pagespeed` | `PSI_API_KEY` | Free quota 25,000 requests/day. CrUX field data counts as Confirmed; lab-only as Likely. |
| Search Console — `search_console` | `GSC_SERVICE_ACCOUNT`, `GSC_ACCESS_TOKEN` | OAuth, authorized properties only. No authorization → `NOT_AVAILABLE`; clicks/impressions are never estimated. |
| Bing Webmaster — `bing_webmaster` | `BING_API_KEY` | REST API only (no SOAP/POX). Metrics are Bing-specific, never merged with Google metrics. |
| DataForSEO SERP + keywords — `dataforseo` | `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` | One adapter serves both N011 (SERP) and N012 (keywords). Pay-as-you-go, no free tier. Three evidence types kept separate: observed SERP, provider-estimated, first-party. |
| Company registry — `company_registry` | `OPENCORPORATES_API_TOKEN` | SEC EDGAR leg needs no key. Registered address is kept separate from operating location. |
| Website crawler — `website_crawler` | `WAT_API_URL` (default `http://localhost:8000`) | The real Website Analysis Tool; every crawl sends `confirm_permission: true`. |
| Common Crawl — `historical_web` | — (free, no key) | Only when it materially improves the analysis; snapshots carry collection id + capture date and are never proof of current status. |
| Social discovery — `social_discovery` | — (free, no key) | Official-website links, authorized APIs, public search, user URLs. No private-profile scraping, no auth bypass. |
| Review sources — `review_sources` | `GOOGLE_API_KEY` (via Places aggregates) | No dedicated review provider is wired. Default retention is **aggregates only**; full text only when `retain_full_text` + `terms_allow_full_text` are both true. |
| Domain + DNS — `domain_dns` | — (free, no key) | RDAP preferred over WHOIS; DNS/hosting is NOT proof of ownership. Has no graph node — it feeds N006 domain discovery, not a branch. |

### Business identity pipeline (Section 3) — the 0.80 threshold

8 steps (permitted search → directories/discovery APIs → match signals on location/phone/address/name/domain → likely official domains → validate the candidate website → cross-source comparison → deterministic confidence score → store alternatives when ambiguous). Deterministic weights: exact name +0.30, domain contains name +0.20, location +0.15, phone +0.10, address +0.10, website reachable + title match +0.10, 2+ independent sources agree +0.05 (capped at 1.0). **Below 0.80 the run pauses in `pending_identity` (N002 WAITING_FOR_APPROVAL) and a human confirms the identity** — `POST /api/data-acquisition/{id}/confirm-identity` resumes it from N002 with confidence 1.0 / `human_confirmed`. A domain is never auto-selected when multiple businesses share similar names, and contact info is never invented. `IdentityResolver.php` (threshold configurable via `IDENTITY_CONFIDENCE_THRESHOLD`, default 0.80).

### Official-website source fields (Section 4)

The crawler (the existing Website Analysis Tool, reused — not rebuilt) collects: **identity** (name, logo, brand, tagline, about, description); **contact** (public phone/email, contact page, address, locations, contact-form URLs); **services** (names, descriptions, URLs, categories, service areas); **products** (names, descriptions, URLs, public prices when available); **structure** (sitemap, robots.txt, internal URLs, navigation, breadcrumbs, canonicals, redirects, status codes, internal/external links); **SEO** (titles, meta descriptions, H1–H6, canonical/robots meta, Open Graph, schema, alt text, word counts, duplicates, broken links, indexability); **technical** (HTML, headers, mobile/JS rendering, performance, image formats, templates); **conversion signals** (CTAs, contact/phone links, quote/booking/lead-capture forms). Robots handling, sitemap discovery, concurrency limits and the explicit permission mechanism are the crawler's own; auth/paywalls/access restrictions are never bypassed, and arbitrary URLs are validated (no SSRF).

### Failure policy (Sections 1, 17) and the completeness rule (Section 24/N024)

- **Optional branch failure never stops unrelated branches.** Any connector failure goes N025 (classify: transient / recoverable / fatal) → N026 (configured fallback, step by step, loop-guarded).
- **Fallback chains:** identity — official website → company registry → Google Places → licensed provider → manual confirmation. Website discovery — user domain → search result → directory → manual. Search intelligence — authorized Search Console → authorized Bing → licensed SERP provider → unavailable-data status.
- **A fallback must never silently change what the data means:** estimated keyword volume can never substitute for real Search Console clicks — first-party clicks/impressions/CTR stay `NOT_AVAILABLE` when the fallback can only supply estimated/observed SERP metrics (the meaning guard downgrades those fields).
- **Website crawl failure degrades the run to PARTIAL, never fails it.** A mandatory pipeline node (N017–N024) failing ends the run as FAILED with partial artifacts kept.
- **Completeness gate (N024): the run is PARTIAL, never COMPLETED, when a mandatory branch/field is missing.** Required fields are `business.name` + `business.website`; a missing website crawl adds `website_crawl` to `missing_mandatory`. Coverage = completed / planned branches (cleanly skipped branches excluded). Partial runs are stored and labelled partial, **never published as complete**.

### Cost modes (Section 18) and freshness (Section 19)

- **Modes:** FREE-FIRST (existing crawler, public official sources, free datasets, authorized no-cost access), BALANCED (FREE-FIRST + Google Places), PREMIUM (FREE-FIRST + all enabled paid providers, incl. DataForSEO). Unknown mode falls back to FREE-FIRST — never silently upgrades to paid. `CostController.php` authorizes every call (mode, quota, rate limit, budget cap, cache, domain dedup, field masks), records measured usage to `storage/app/acquisition/cost-usage.json`, and reports measured spend only — a paid source with no operator-set cost-per-request is **unknown-cost, never guessed**. Budget alerts at 50/80/100% of the monthly cap (`ACQUISITION_MONTHLY_CAP` in `backend/.env`, 0 = no cap); paid sources are disabled once the cap is reached.
- **Freshness — no universal cache duration:** website content refreshes on every new analysis; technical SEO is measured live; DNS caches for its TTL (default 3600 s); company registration defaults to 90 days; SERP to a 7-day observation window; Search Console is only as fresh as its range end; historical data is an immutable snapshot with a capture date; review aggregates default to 30 days. Stale data is marked STALE, never silently treated as current (`FreshnessEngine.php`).

### Normalization, quality, knowledge graph (Sections 15, 16, 20)

- **17 entities** (Business, BusinessLocation, BusinessDomain, Website, WebsitePage, BusinessService, BusinessProduct, SocialProfile, Competitor, Keyword, SearchMetric, ReviewAggregate, ResearchSource, RawSourceRecord, BusinessFact, Evidence, AcquisitionJob), every record carrying tenant_id, business_id, source_id, source_record_id, retrieved_at, source_timestamp, data_version, verification_status, provenance. Deduplication merges only on deterministic signals (shared domain/phone/address/registry id) — "Company A" / "Company A LLC" / "Company A Services" are never merged on name similarity alone, and originals are always preserved.
- **Quality engine:** source reliability, claim confidence and data completeness are three separate measurements, never collapsed into one number. Statuses: VERIFIED, PARTIALLY_VERIFIED, UNVERIFIED, CONFLICTING, STALE, REJECTED, NOT_AVAILABLE. An LLM's self-reported confidence is NOT verification. Conflicts preserve both records, record timestamps, compare source authority, check direct evidence, apply the documented resolution policy, and escalate unresolved conflicts — never silently overwrite.
- **Knowledge graph (13 relationships):** BUSINESS → IDENTIFIED_BY → CompanyRegistryRecord; BUSINESS → DISCOVERED_THROUGH → GooglePlacesRecord; BUSINESS → OWNS_DOMAIN → Domain; DOMAIN → RESOLVES_TO → Website; WEBSITE → CONTAINS → WebsitePage; WEBSITE_PAGE → DESCRIBES → BusinessService; WEBSITE_PAGE → TARGETS → Keyword; BUSINESS → HAS_PROFILE → SocialProfile; BUSINESS → HAS_COMPETITOR → Competitor; SOURCE → SUPPORTS → BusinessFact; SOURCE → PRODUCED → RawSourceRecord; RAW_SOURCE_RECORD → NORMALIZED_TO → BusinessFact; BUSINESS_FACT → VERIFIED_BY → Evidence. A fact is verified only with ≥ 1 independent SUPPORTS at confidence ≥ 0.8 and no unresolved CONTRADICTS.

### API (Section 21)

`backend/app/Http/Controllers/AcquisitionController.php` + `backend/routes/api.php` (same throttle style as the intelligence routes: 30/min writes, 120/min reads). The 11 endpoints are listed in the [API](#api) table above, plus `POST /api/data-acquisition/{id}/confirm-identity` (resume a `pending_identity` run). Runs are stored as JSON under `storage/app/acquisition/runs/{run_id}/` (`run.json` + `pipeline.json`), the same shape as the intelligence runs.

**Tenant isolation (interim — no auth yet):** every endpoint requires a `tenant_id` (`X-Tenant-Id` header or `tenant_id` field) and every read filters by it — another tenant's run, business or graph returns 404, exactly as if it did not exist. This is NOT real auth (anyone who can reach the API can send any tenant header), so keep the API private until per-tenant API keys / login are added. One honest exception: `GET /api/providers/usage` returns the CostController report flagged `tenant_scope: global`, because cost usage is persisted in one shared file not yet partitioned per tenant.

### Operator dashboard (Section 22)

`frontend/src/components/AcquisitionMonitor.jsx` (client: `frontend/src/lib/acquisition.js`), embedded in the Intelligence panel. Shows source nodes with status, active connectors, completed/failed requests, records collected / verified / conflicting, missing fields, API consumption, estimated costs, cache hits, fallback usage and acquisition completeness. **Click any fact to inspect its provenance** (source_id, retrieved_at, confidence, verification status). The component only ever requests its own tenant id, and fetches nothing until one is set. Source response times are not recorded by the runner or the adapters yet, so the monitor says so instead of inventing timings.

### Scale path: 300 → 3,000 businesses/month

What is built for scale today: provider-independent adapters behind one registry (a new source is a registry entry + adapter, not a rewrite), cost modes with quotas/rate limits/budget caps, response caching + domain-level dedup + field masks + incremental retrieval (only fetch what changed since `last_retrieved_at`), per-type freshness policies, resume-after-interruption (state is persisted after every node transition; completed branches are never re-fetched), and JSON-file runs that map 1:1 onto a future DB/queue shape. What is NOT yet built for scale: the runs execute synchronously in the API request (a queue worker is the production shape), runs are JSON files (no DB migration), there is no auth, and no load test has measured 3,000/month — see the acceptance table below. Do not claim the whole system can operate for free without testing actual quotas, access restrictions and costs.

### Activation

```bash
# 1. Keys in backend/.env (only the ones you use; unconfigured sources report needs_key, never fake data)
GOOGLE_API_KEY=...            # Places (New) — also feeds Knowledge Graph in CompanyResearch
PSI_API_KEY=...               # PageSpeed Insights (25,000/day free)
GSC_SERVICE_ACCOUNT=...       # Search Console service-account JSON pointer (authorized properties only)
GSC_ACCESS_TOKEN=...          # Search Console OAuth access token (token exchange is a deployment step)
BING_API_KEY=...              # Bing Webmaster Tools (REST)
DATAFORSEO_LOGIN=...          # DataForSEO (pay-as-you-go, no free tier)
DATAFORSEO_PASSWORD=...
OPENCORPORATES_API_TOKEN=...  # OpenCorporates (SEC leg needs no key)
WAT_API_URL=http://localhost:8000   # Website Analysis Tool (default); in the full-platform compose file this is http://wat-api:8000
ACQUISITION_MONTHLY_CAP=0     # monthly spending cap, 0 = none
IDENTITY_CONFIDENCE_THRESHOLD=0.80  # below this, identity needs human confirmation

# 2. Restart the API (Docker: docker compose restart api / rebuild the full-platform stack)
# 3. Start a run (FREE-FIRST by default; BALANCED adds Places, PREMIUM adds DataForSEO)
curl -X POST http://localhost:8000/api/data-acquisition \
  -H 'Content-Type: application/json' -H 'X-Tenant-Id: tenant-acme' \
  -d '{"company_name": "Acme Studio", "location": "Lahore, Pakistan", "website": "https://acme.example", "mode": "FREE-FIRST"}'
# → 201 with the run record, or 202 with status PENDING_IDENTITY
curl http://localhost:8000/api/data-acquisition/acq-... -H 'X-Tenant-Id: tenant-acme'
curl http://localhost:8000/api/businesses/acme-studio/data-completeness -H 'X-Tenant-Id: tenant-acme'
curl http://localhost:8000/api/providers/usage -H 'X-Tenant-Id: tenant-acme'
```

### Sample end-to-end run (Acme Studio, Lahore)

`node frontend/run-acquisition-sample.mjs` → `~/workspace/paperform/output-acquisition-run-acme.json` (full run log) + `~/workspace/paperform/output-acquisition-manifest-acme.json` (normalized entities + evidence with provenance). Result: **PARTIAL** (18/26 nodes COMPLETED, 8 SKIPPED), coverage 0.3333, `missing_mandatory: ["website_crawl"]`. Identity resolved at 0.92. Google Places was `needs_key` (no `GOOGLE_API_KEY`) and the branch completed via the configured fallback to the company registry. The Website Analysis Tool was unreachable, so no live crawl ran, and the Common Crawl historical fallback was attempted and failed (no network access to the index from this VM) — the website branch is missing, which is exactly what makes the run partial. Search intelligence (GSC → Bing → SERP) exhausted to the unavailable-data status with no metrics estimated. Social profiles and review aggregates are **example figures** (source: example). Nothing is forced to COMPLETED: the completeness gate decides.

### Acceptance criteria (Section 23) — status

| # | Criterion | Status here |
|---|---|---|
| 1 | Company-name-only research works, with ambiguity handling | ✅ Pass — `POST /api/business-research` + `POST /api/business-identity/resolve`; below-threshold candidates return `needs_confirmation` with ranked alternatives, never auto-selected. Node tests cover the pause + human-confirmation resume. |
| 2 | Website crawling integrates with the existing crawler | ✅ Pass — `WebsiteCrawlerAdapter` via `WebsiteAnalysisClient` (`confirm_permission: true`); sample run shows the unreachable-service path honestly (fallback sample / failure, never live data). |
| 3 | Business source adapters work independently | ✅ Pass — 11 adapters behind the common response contract; Node tests (23) + PHPUnit (written, not run here). |
| 4 | Search Console supports authorized properties | ⚠️ Partial — adapter + controller wiring built (authorized-properties-only, `NOT_AVAILABLE` without authorization, no estimated clicks/impressions); **not tested against a live authorized property** (no OAuth credentials in this VM). |
| 5 | Bing Webmaster supports authorized properties | ⚠️ Partial — same as (4): REST adapter built, Bing metrics labelled Bing-specific; **not tested against a live authorized property**. |
| 6 | PageSpeed returns validated performance data | ⚠️ Partial — adapter built (CrUX field + Lighthouse lab, key-gated); **not tested with a live key** in this VM (sample run reports `needs_key`). |
| 7 | SERP data has a clearly identified provider | ✅ Pass — every SERP/keyword metric carries provider + methodology + evidence type (`observed_serp` / `provider_estimated` / `first_party_gsc`); DataForSEO is the wired provider. |
| 8 | Competitor discovery provides evidence + confidence | ✅ Pass — `CompetitorDiscovery` + N013 classification (direct/indirect/informational, evidence + confidence); search results are never auto-classified as competitors. |
| 9 | Social and review sources obey access rules | ✅ Pass — official links / authorized APIs / user URLs only; no private scraping; reviews default to aggregates-only. |
| 10 | Every important fact has provenance | ✅ Pass — every fact carries source_id, retrieved_at, confidence, verification status; the dashboard inspects provenance per fact. |
| 11 | Conflicting facts are preserved | ✅ Pass — conflict procedure preserves both records with timestamps and authority comparison; the sample run records 4 conflicts. |
| 12 | Data freshness is tracked | ✅ Pass — per-type freshness policies + STALE marking; no universal cache duration. |
| 13 | Fallback sources work | ✅ Pass — configured chains (identity / website discovery / search intelligence) with the meaning guard; sample run shows Places→registry recovery and search-intelligence exhaustion to unavailable. |
| 14 | Provider costs and quotas are tracked | ✅ Pass — CostController (measured spend, quotas, rate limits, budget alerts, cache/dedup); usage endpoint returns measured figures only. |
| 15 | Partial failures do not destroy successful results | ✅ Pass — optional branch failures skip only that branch; the sample run keeps registry/social/review results and finishes PARTIAL with partial artifacts kept. |
| 16 | Graph execution can resume after interruption | ✅ Pass — state persisted after every node transition; `AcquisitionRunner::resume()` continues from the last completed node without re-fetching completed branches (Node tests cover interrupt + resume). |
| 17 | Tenant isolation is tested | ✅ Pass (data layer) — tenant_id required on every endpoint, every read filters by it, cross-tenant reads 404; Node tests (17, incl. fail-closed cases) + PHPUnit (written, not run here). **Not real auth** — that is a production step. |
| 18 | The final normalized dataset can feed the AI Report Intelligence Engine | ✅ Pass — N017–N024 output is the 17-entity normalized schema + evidence + knowledge-graph relationships, the same manifest contract the intelligence engine consumes. |
| — | Integration tests, security tests, measured load tests | ❌ **Not run here** — no live keys, no live services, no PHP in this VM. The platform must NOT be declared production-ready until integration tests, security tests and measured load tests (300 → 3,000/month) pass. |

## Longer-term platform blueprint (not built yet)

Two architecture PDFs supplied with this task describe the longer-term platform and are **reference only — not built here**:

- *LLM + Graph Engineered Platform Architecture* (13 pages) and *Business Intelligence Platform Complete Architecture* (17 pages): integrate the Website Analysis Tool (Python/FastAPI/Celery) with Paperform into an evidence-driven business-intelligence platform — company research, permission-gated website audit, competitor intelligence, knowledge graph, LLM planner/extractor/verifier, report manifest as the integration contract, 300 businesses/month at launch scaling toward 3,000/month.
- The golden output example is the 6-page **Company Profile** sample (AchiveX Team, prepared for Roman Aronov): cover, contents, About Us with KPI cards, Mission & Values, Services table, How We Work timeline, Client Results charts, Leadership & Reach, Contact.

What this task *does* take from those docs: evidence before narrative, the report manifest as the chat→renderer contract, and deterministic rendering. The workflow engine, pipeline stages and N020–N024 wiring described in [Report Intelligence Engine (Full Platform)](#report-intelligence-engine-full-platform) are now built; what remains longer-term is the production deployment (queues, graph store, multi-tenancy, 300–3,000/month scale, live-service operations). Those remain the longer-term blueprint.
