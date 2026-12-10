# MLOps Runbook — Paperform Document Studio (Full Platform)

**ML operations, NOT model training. No model is trained in this
platform, and none is claimed.** The only "models" here are: an LLM API
(Gemini, called over HTTP), an embeddings API (Gemini, called over
HTTP), a statistical detector (z-score + IQR — statistics, not a
trained model), and scoring formulas (weighted sums). Fine-tuning is
**pipeline-ready only**: approved interactions can be exported as
tuning JSONL and tuned *outside* this platform by the user; no training
job runs here.

## 1. Model registry

**File:** `backend/resources/data/models.json` — the single source of
truth. Every model in use, with id, version, endpoint, purpose, owner,
status (`active` / `experimental — pipeline-ready only`), thresholds
and change history. The dataset manifest lives in the same file
(`datasets`: SHA-256, version, record count, provenance, lineage).

**Code reads it, it is not decoration:**

| Path | Reads from the registry |
|---|---|
| `backend/app/Support/Mlops/ModelRegistry.php` | Loads `models.json`, getters for model names, thresholds, datasets, baselines, drift bands |
| `backend/app/Support/Pipeline/LlmAdapter.php` | Default chat model (`AI_API_MODEL` env wins; `gemini-3.6-flash` is the fallback); embedding model + endpoint |
| `backend/app/Support/Rag/RagRetriever.php` | Cosine 0.35 / keyword 0.25 thresholds, top-k 5, approval boost +0.1 |
| `backend/app/Support/Rag/RagEmbedder.php` | Embedding model name |
| `backend/app/Support/AnomalyDetector.php` | z 2.5, IQR 1.5 + 0.25 min relative deviation floor, min 7 points, max 10 findings |
| `frontend/src/lib/mlops.js` + `frontend/src/data/registry.js` | JS mirror (generated copy — see below) |
| `frontend/src/lib/rag.js`, `anomaly.js`, `api.js` | Same thresholds + model names, same logger |

**Frontend copy:** `frontend/src/data/registry.js` is a *generated*
copy of `models.json` (plain Node cannot import JSON without an
import attribute, so the registry ships as a JS module). Regenerate
after editing the backend file — the command below preserves the
5-line GENERATED comment block at the top of the file (do NOT
rebuild the header with a string split on `export const REGISTRY`:
that substring also appears inside the old comment and truncates the
file — that exact mistake broke the copy once, 2026-11-30):

```bash
python3 - <<'EOF'
import json
from pathlib import Path
base = Path('.')  # run from paperform-document-studio/source/
d = json.loads((base / 'backend/resources/data/models.json').read_text())
reg = base / 'frontend/src/data/registry.js'
head = ''.join(reg.read_text().splitlines(keepends=True)[:5])
reg.write_text(head + 'export const REGISTRY = ' + json.dumps(d, indent=2, sort_keys=True) + ';\n')
EOF
```

`test-mlops.mjs` fails if the copy differs from the backend file, so
drift is caught by the test suite, not by inspection.

**Change a model/threshold/dataset?** Edit `models.json` (and
regenerate the JS copy), then run the eval harness and the CI gates
below *before* shipping. A threshold change is a config change, not a
free edit.

### Known gaps (hardcoded values left)

- `LlmAdapter::GEMINI_MODEL` / `OPENAI_MODEL` / `EMBEDDING_MODEL` /
  `EMBEDDING_URL` constants remain as **fallbacks** when the registry
  file is missing; the live paths read the registry first.
- `RecommendationGraph::WEIGHTS` (0.35/0.25/0.25/0.15),
  `RootCauseGraph::CONFIRMED_THRESHOLD` (0.85) and
  `EvidenceGraph::MIN_SUPPORT_CONFIDENCE` (0.8) still live in their
  PHP classes; the registry documents the same values, but the classes
  do not read them yet. The test suite asserts the registry values
  match the documented formula; wiring the classes to the registry is
  a follow-up, not done here.
- `AnomalyDetector::detectSeries()` still slices with the
  `MAX_FINDINGS` constant and the series-extraction guards still use
  `MIN_POINTS` directly — same values as the registry, but not read
  from it.
- `AiChatLlm` system-prompt text and the frontend `aiChat.js` rule
  parser are deterministic code, not registry-driven — intentionally.

### Audit fixes (2026-11-30, from `~/workspace/paperform/mlops-audit.md`)

- **F1 — verified already fixed, no code change needed.** The audit
  caught a transient state (concurrent edits during the audit) in
  which `frontend/src/lib/mlops.js` imported `models.json` directly
  and broke plain-Node runs. The current tree imports the registry
  only via the generated `frontend/src/data/registry.js` — no bare
  `.json` import exists anywhere in `frontend/src/` — and all suites
  pass in plain Node 24 (verified 2026-11-30: 301 tests across 11
  suites — 160 core + 21 MLOps + 120 acquisition — plus the eval
  harness, see §9).
- **F2 — fixed: IQR minimum-relative-deviation floor.** The recorded
  eval baseline (all 1.0) did not reproduce against the audit's
  golden series: the IQR fence flagged an ordinary 8 in a
  near-constant series (Q1=10, Q3=11, fence 8.5). The detector now
  requires an IQR-fence breach to also deviate materially from the
  median (`iqr_min_relative_deviation: 0.25`, registry threshold,
  read by both PHP `AnomalyDetector` and JS `anomaly.js`; median 0
  falls back to the plain fence). The golden series was restored to
  the audit's version (8 at index 5, expected anomaly only at index
  11) in both the JS and PHP eval mirrors, plus a regression test in
  `test-mlops.mjs`. Re-run after the fix: eval scores are 1.0 across
  the board and reproduce the recorded baseline. Minimum baselines
  (0.7/0.6) were NOT lowered.
- **W3 — fixed: per-record combination labels.** Every record in
  `templates-modern-5800.jsonl` now carries `"kind": "combination"`,
  not just the registry/README prose. The file was re-hashed
  (SHA-256 `9a7ad7df…`, 3,111,677 bytes, 6,320 records) and the
  registry manifest + generated JS copy updated; `mlops:verify-data`
  passes and `test-mlops.mjs` now asserts the label on every record.
- **Open from the audit (not fixed here):** W1 (RAG keyword ties on
  the real corpus — measure `ml` mode once a key + `rag:index`
  exist), W4 (PHP↔JS design determinism unproven
  here — diff outputs in Docker), W5 (Dompdf render time unmeasured
  — time a real `POST /api/generate-pdf` in Docker), W6 (example.com
  crawl figures have no on-disk artifact), W7 (707 kB bundle + chunk
  warning — code-split), W8 (WAT full-deps install not reproducible
  in this VM — document the venv setup).
- **Fixed after the audit (2026-11-30):** W2 — Google's AI Studio
  deprecations page confirms `gemini-2.0-flash` shut down 2026-06-01
  and `text-embedding-004` shut down 2026-01-14. Both defaults were
  switched to Google's recommended replacements: chat
  `gemini-3.6-flash`, embeddings `gemini-embedding-2` (registry,
  LlmAdapter/ModelRegistry constants, `.env.example`, JS fallbacks,
  docs, tests — all re-verified by the test suite + eval harness).

## 2. Run / telemetry logging

One structured JSONL record per LLM call, RAG retrieval, anomaly run
and fine-tune export:

- **PHP:** `backend/app/Support/Mlops/MlopsLogger.php` →
  `backend/storage/mlops/runs.jsonl`. Wired into `LlmAdapter`
  (`llm_chat`, `rag_embedding`), `RagRetriever` (`rag_retrieval`),
  `AnomalyDetector` (`anomaly`), `AiTuningExporter`
  (`fine_tune_export`).
- **JS:** `frontend/src/lib/mlops.js` (`logMlopsRunSync` /
  `logMlopsRunHashed`) — in-memory buffer + `localStorage`
  (`paperform.mlops.runs`, capped at 500 records). Wired into
  `rag.js` (`rankCandidates`), `anomaly.js` (`detectAnomalies`) and
  `api.js` (`fetchAiChat`).

Each record: `ts, kind, model, model_version, input_hash, latency_ms,
tokens (when known), retrieval_scores, outcome, error, findings`.
**Privacy: only a SHA-256 hash of the input is stored — never raw user
data, never prompts, never keys.** The logger strips
`api_key/key/prompt/message/raw_input/user_data` fields defensively,
never throws, and never changes the caller's behaviour.

**Log rotation:** when `runs.jsonl` passes ~10 MB (or monthly),
rename it to `runs-YYYY-MM.jsonl` and let the logger start a fresh
file. Never delete the live file while the API is running. Old
rotated files are the history the drift monitor reads.

## 3. Evaluation harness

**Runnable offline, no API key.** LLM parts are skipped and labelled
when no key is set — never faked as passing.

- **Node (the one CI runs here):** `frontend/test-mlops-eval.mjs`
  → writes `backend/storage/mlops/eval-latest.json`, compares with
  `backend/storage/mlops/eval-baseline.json`, **exits non-zero when a
  score drops below baseline**.
- **PHP:** `php artisan mlops:eval` (same golden sets, same baselines)
  — `backend/app/Support/Mlops/MlopsEvaluator.php`.
- **Golden sets** (shared JS `frontend/src/lib/mlopsEval.js` / PHP
  `MlopsEvaluator` — keep in sync):
  - (a) chatbot patch accuracy — rule parser on 5 fixed prompts
    (invoice, company profile, website audit, social media report,
    business proposal);
  - (b) RAG precision@5 / recall — keyword retrieval on a fixed
    6-item synthetic corpus with labelled relevant ids;
  - (c) anomaly precision/recall — statistical detection on 4
    synthetic labelled series (spikes/dips planted at known positions).

**Measured scores (2026-11-30, offline run, this VM):**

| Metric | Score | Baseline |
|---|---|---|
| chatbot_patch_accuracy | 1.0 | 0.8 |
| rag_precision_at_5 | 1.0 | 0.6 |
| rag_recall_at_5 | 1.0 | 0.6 |
| anomaly_precision | 1.0 | 0.7 |
| anomaly_recall | 1.0 | 0.7 |

These are the **offline paths** (rule parser / keyword retrieval /
statistics). Live-LLM accuracy is *not* measured here — that needs a
key and a human-labelled set, and is a known gap (see §8).

## 4. Drift monitoring

- **Node:** `frontend/mlops-drift.mjs` → writes
  `backend/storage/mlops/drift-status.json`, exits 2 on alert.
- **PHP:** `php artisan mlops:drift` — same logic
  (`backend/app/Support/Mlops/DriftMonitor.php`, mirrored in JS
  `analyzeDrift` in `mlops.js`).

Reads the run log + latest eval scores and checks them against the
bands in `models.json` → `drift_bands` (LLM p95 latency ≤ 25,000 ms,
RAG p95 ≤ 5,000 ms, mean retrieval score ≥ 0.35, anomaly alert rate ≤
10/run, eval drop vs baseline ≤ 0.05). Writes a drift report + status
flag (`ok` / `alert`).

**Alerts are reports only. There is NO silent auto-retraining and NO
auto-promotion anywhere in this codebase.** A drift alert means a
human runs the eval harness, looks at what changed, and decides.

**Latest drift run (2026-11-30):** status `ok`, 0 runs in the log
(no live traffic yet), eval scores all 1.0 — no alerts.

## 5. Data versioning

The manifest is `models.json` → `datasets` (SHA-256, record count,
version, provenance, lineage). Verify:

```bash
node mlops-verify-data.mjs        # from frontend/ — Node mirror
php artisan mlops:verify-data     # PHP mirror
```

**Latest result (2026-11-30): all 4 datasets match** —
`designs-generated-10000` 10,000 records, `designs-source-collected`
15, `templates-modern-5800` 6,320 (labelled combinations, NOT
designs), `templates.example` 3. A mismatch fails the check and must
block shipping until `models.json` is updated and the eval passes.

## 6. Fine-tune pipeline automation (pipeline-ready only)

The flow is wired, the training is not:

1. The user chats and **approves** results (Apply) — approvals are
   recorded in the RAG feedback store (the feedback loop also
   re-ranks retrieval +0.1 toward approved designs).
2. `php artisan ai:export-tuning-data` exports approved interactions
   as JSONL (Gemini or OpenAI format). Refuses under 10 approved
   examples unless `--force`. The export is logged as
   `fine_tune_export` in the run log.
3. The user runs the fine-tune **outside** this platform (see
   `backend/resources/docs/fine-tuning.md` and
   `scripts/fine-tune-gemini.sh`).
4. **HUMAN approval gate:** eval the tuned model against the golden
   sets, then — and only then — a human sets `AI_API_MODEL` to the
   tuned model in `backend/.env` and restarts the API. No code in this
   repo changes the model automatically, and no promotion step exists
   to automate.

**No model is trained here. No auto-promotion code exists. Do not add
one without the user's explicit approval.**

## 7. CI gates

Before a model, threshold or dataset change ships, **all** of these
must pass:

```bash
cd frontend
node test-aichat.mjs test-import.mjs test-workflow.mjs test-pipeline.mjs test-intelligence.mjs  # 160 tests
node test-mlops.mjs        # MLOps unit tests (registry, logger, drift, eval, versioning)
node test-mlops-eval.mjs   # eval harness — fails below baseline
node mlops-verify-data.mjs # dataset hashes match the registry
node mlops-drift.mjs       # drift status ok (or alerts reviewed by a human)
npm run build              # frontend build
```

`php artisan mlops:eval`, `mlops:drift`, `mlops:verify-data` and
`mlops:status` are the PHP mirrors for use on a machine with PHP.
PHPUnit backend tests exist but were **not runnable in this VM** (no
PHP here) — see §8.

**Status view / endpoint:** `GET /api/mlops/status`
(`backend/app/Http/Controllers/MlopsController.php`) — registry
version + models, dataset verification, latest eval scores vs
baseline, drift status, run-log counts. Frontend panel:
`frontend/src/components/MlopsStatus.jsx`, mounted at the bottom of
the Intelligence panel (`IntelligenceRun.jsx`). Read-only, round-3
minimal UI (white, system sans, near-black button, no new colours).

## 8. What is NOT done (honest limits)

- **No model is trained here** — fine-tuning is export-only.
- **No live-LLM eval** — the harness measures the offline paths
  only; with a key set, a human still needs to spot-check live LLM
  patches against the golden prompts.
- **No PHP tests run here** — there is no PHP/Composer/Docker in
  this VM. The PHP MLOps classes and artisan commands were written
  carefully and brace-checked, but **not executed**. Run
  `php artisan mlops:eval` / `mlops:verify-data` / `mlops:drift` on a
  machine with PHP before relying on them.
- **No Docker run here** — the status endpoint and panel were not
  exercised against a live API; the frontend build and Node tests
  are the verification that ran.
- **No auto-retraining, no auto-promotion, no scheduled export yet**
  — the fine-tune export is manual (`ai:export-tuning-data`); a
  cron/scheduled export is a follow-up, and it must still end at the
  human approval gate.
- **Run log starts empty** — drift monitoring only becomes
  meaningful once real traffic writes `runs.jsonl`.
- The WAT (Website Analysis Tool) tree was **not** modified: MLOps
  here covers the Paperform platform's LLM/RAG/anomaly paths only.
