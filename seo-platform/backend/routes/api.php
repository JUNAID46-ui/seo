<?php

use App\Http\Controllers\AcquisitionController;
use App\Http\Controllers\AiChatController;
use App\Http\Controllers\BusinessLookupController;
use App\Http\Controllers\ImportDataController;
use App\Http\Controllers\IntelligenceRunController;
use App\Http\Controllers\MlopsController;
use App\Http\Controllers\PdfGeneratorController;
use App\Http\Controllers\TemplateController;
use Illuminate\Support\Facades\Route;

Route::get('/health', fn () => response()->json(['status' => 'ok', 'service' => 'paperform-pdf-api']));
Route::get('/options', [PdfGeneratorController::class, 'options']);
Route::get('/covers', [PdfGeneratorController::class, 'covers'])->middleware('throttle:120,1');
Route::get('/fonts/{file}', [PdfGeneratorController::class, 'font'])->where('file', '[A-Za-z0-9_]+\.ttf');
Route::post('/preview-html', [PdfGeneratorController::class, 'previewHtml'])->middleware('throttle:90,1');
Route::post('/generate-pdf', [PdfGeneratorController::class, 'generate'])->middleware('throttle:12,1');

// MLOps status — read-only: registry, datasets, eval scores, drift,
// run-log counts. No training, no promotion, no keys (see backend/MLOPS.md).
Route::get('/mlops/status', [MlopsController::class, 'status'])->middleware('throttle:120,1');

// AI Chat: plain-language document requests → patch + report manifest.
// The REAL AI chatbot: an LLM (Gemini free tier by default) is the primary
// path when AI_API_KEY is set server-side; otherwise the built-in rule
// parser runs and the reply says so (never presented as AI).
Route::post('/ai-chat', AiChatController::class)->middleware('throttle:30,1');
Route::get('/ai-chat/status', [AiChatController::class, 'status'])->middleware('throttle:120,1');
Route::post('/ai-chat/feedback', [AiChatController::class, 'feedback'])->middleware('throttle:30,1');
// Google business lookup (Places API New, KG fallback). No key →
// a clear needs_api_key response; never scrapes Google search pages.
Route::post('/business-lookup', BusinessLookupController::class)->middleware('throttle:30,1');
// Universal Import: external forms / webhooks send JSON or CSV and get back
// a document + manifest that POST /api/generate-pdf can render. No auth is
// added here — keep this API private / behind your own auth if public.
Route::post('/import-data', ImportDataController::class)->middleware('throttle:30,1');
// Template variants: 6,320 generated combinations + imported records.
Route::get('/templates', [TemplateController::class, 'index'])->middleware('throttle:120,1');
Route::get('/templates/{id}', [TemplateController::class, 'show'])->middleware('throttle:120,1');

// AI Report Intelligence Engine (full platform): workflow graph runs.
// Runs execute synchronously for now; a run paused at N027 (human
// approval) is resumed with POST .../approve. Runs are tenant-scoped by
// a `business_id` field on the run record — no auth is added here, so
// keep this API private / behind your own auth if public (see
// IntelligenceRunController). Stored as JSON under
// storage/app/intelligence/runs/{run_id}/.
Route::post('/intelligence/runs', [IntelligenceRunController::class, 'store'])->middleware('throttle:30,1');
Route::get('/intelligence/graph', [IntelligenceRunController::class, 'graph'])->middleware('throttle:120,1');
Route::get('/intelligence/runs/{id}', [IntelligenceRunController::class, 'show'])->middleware('throttle:120,1');
Route::post('/intelligence/runs/{id}/approve', [IntelligenceRunController::class, 'approve'])->middleware('throttle:30,1');
Route::get('/intelligence/runs/{id}/report', [IntelligenceRunController::class, 'report'])->middleware('throttle:120,1');

// Multi-Source Data Acquisition Engine (spec Section 21): the 11
// endpoints, wired to AcquisitionController. Same throttle style as
// the intelligence routes (30/min for writes, 120/min for reads).
// Tenant isolation is enforced at the data layer: every endpoint
// requires a tenant_id (X-Tenant-Id header or tenant_id field) and
// every read filters by it — there is NO auth yet, so keep this API
// private / behind your own auth until real multi-tenant auth is
// added (see AcquisitionController). Runs are stored as JSON under
// storage/app/acquisition/runs/{run_id}/.
Route::post('/business-research', [AcquisitionController::class, 'research'])->middleware('throttle:30,1');
Route::post('/business-identity/resolve', [AcquisitionController::class, 'resolveIdentity'])->middleware('throttle:30,1');
Route::post('/data-acquisition', [AcquisitionController::class, 'store'])->middleware('throttle:30,1');
Route::get('/data-acquisition/{id}', [AcquisitionController::class, 'show'])->middleware('throttle:120,1');
Route::post('/data-acquisition/{id}/confirm-identity', [AcquisitionController::class, 'confirmIdentity'])->middleware('throttle:30,1');
Route::get('/businesses/{id}/sources', [AcquisitionController::class, 'businessSources'])->middleware('throttle:120,1');
Route::get('/businesses/{id}/facts', [AcquisitionController::class, 'businessFacts'])->middleware('throttle:120,1');
Route::get('/businesses/{id}/evidence', [AcquisitionController::class, 'businessEvidence'])->middleware('throttle:120,1');
Route::get('/businesses/{id}/data-completeness', [AcquisitionController::class, 'businessCompleteness'])->middleware('throttle:120,1');
Route::get('/providers', [AcquisitionController::class, 'providers'])->middleware('throttle:120,1');
Route::get('/providers/usage', [AcquisitionController::class, 'providersUsage'])->middleware('throttle:120,1');
Route::get('/graph/{analysis_id}', [AcquisitionController::class, 'graph'])->middleware('throttle:120,1');
