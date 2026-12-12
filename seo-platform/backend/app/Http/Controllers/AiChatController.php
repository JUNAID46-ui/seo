<?php

namespace App\Http\Controllers;

use App\Support\AiChatLlm;
use App\Support\AiDocumentParser;
use App\Support\AnomalyDetector;
use App\Support\DesignEngine;
use App\Support\Rag\RagEmbedder;
use App\Support\Rag\RagIndexer;
use App\Support\Rag\RagRetriever;
use App\Support\Rag\RagStore;
use App\Support\ReportManifest;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Throwable;

/**
 * AI Chat — the REAL AI chatbot (primary) with a transparent fallback.
 *
 * Flow per message:
 *   1. Rule parser runs (cheap, always) as the fallback baseline.
 *   2. RAG retrieval runs over the local design index (ML embeddings when
 *      a Gemini key is set, keyword search otherwise — always labelled).
 *   3. When AI_API_KEY is set, the LLM (Gemini free tier by default)
 *      parses the message into the patch, grounded in the retrieved
 *      designs and in any confirmed researched company facts. Invalid
 *      JSON gets ONE repair retry; then the rule parser is used.
 *   4. Pasted numeric time series get statistical anomaly detection
 *      (z-score + IQR); findings go in the patch + manifest, with a
 *      one-line LLM explanation each when the LLM is available.
 *   5. Every reply says plainly who answered: "AI (Gemini)" or
 *      "built-in parser — AI key not set". Rule-parser output is never
 *      presented as AI.
 *
 * Keys live in backend/.env only (AI_API_KEY, GOOGLE_API_KEY, KG_API_KEY)
 * and are never sent to the frontend or logged.
 */
class AiChatController extends Controller
{
    public const KEY_NOT_SET_NOTICE = 'Note: AI key set nahi hai — asli AI chatbot ke liye backend .env mein AI_API_KEY dalo (Google AI Studio — aistudio.google.com — se free key), phir `docker compose restart api` chalao. Abhi built-in parser chal raha hai, jo AI nahi hai.';

    public function __invoke(Request $request): JsonResponse
    {
        $data = $request->validate([
            'message' => ['required', 'string', 'max:20000'],
            'doc' => ['nullable', 'array'],
            'research' => ['nullable', 'array'],
        ]);

        $message = $data['message'];
        $doc = $data['doc'] ?? [];
        $researchFacts = $this->researchFactsFromRequest($data['research'] ?? null);

        $llm = new AiChatLlm();
        $retrieval = $this->retrieve($message);
        $result = AiDocumentParser::parse($message, $doc);
        $source = 'rule';
        $llmFailed = false;
        $llmError = null;

        if ($llm->isConfigured()) {
            $llmPatch = $llm->completePatch($message, $doc, $retrieval['items'], $researchFacts);
            if ($llmPatch !== null && ! empty(array_diff_key($llmPatch, ['evidence' => true]))) {
                $result['patch'] = $llmPatch;
                $result['summary'] = $this->summaryFromPatch($llmPatch);
                $result['needs_more'] = empty($llmPatch['sections']) && empty($llmPatch['invoice']['items'] ?? []) && empty($llmPatch['full_build']) && empty($llmPatch['use_starter']);
                $result['full_build'] = ! empty($llmPatch['full_build']);
                $result['checklist'] = $this->checklistFromPatch($llmPatch, $doc);
                $result['reply'] = $this->aiReply($llm, $llmPatch, $retrieval);
                $source = 'ai';
                $this->composeDesignIfNeeded($result['patch'], $message, $doc);
            } else {
                $llmFailed = true;
                $llmError = $llm->lastError();
            }
        }

        // Anomaly detection on pasted numeric time series (both paths).
        $anomalies = $this->detectAnomalies($message, $llm);
        if ($anomalies !== []) {
            $this->attachAnomalies($result, $anomalies);
        }

        if ($source === 'rule' && ! $llm->isConfigured()) {
            $result['reply'] .= "\n\n".self::KEY_NOT_SET_NOTICE;
        } elseif ($source === 'rule' && $llmFailed) {
            $why = $llmError;
            $result['reply'] .= "\n\nAI (".$llm->providerLabel().") ne is baar jawab nahi diya"
                .($why ? " (wajah: {$why})" : '').", is liye built-in parser use ho raha hai.";
            $result['ai_error'] = $why;
        }
        if (($retrieval['mode'] ?? 'none') === 'none' && ($retrieval['total_indexed'] ?? 0) === 0) {
            $result['reply'] .= "\n\nRAG index khaali hai — design retrieval ke liye `php artisan rag:index` chalao (README dekhein).";
        }

        $docAfter = AiDocumentParser::applyPatch($doc, $result['patch']);
        $result['manifest'] = ReportManifest::build(
            $docAfter, $result['patch']['evidence'] ?? [], 'ai-chat', $retrieval,
            ['anomalies' => $anomalies]
        );

        return response()->json([
            'reply' => $result['reply'],
            'patch' => $result['patch'],
            'summary' => $result['summary'],
            'needs_more' => $result['needs_more'],
            'checklist' => $result['checklist'],
            'full_build' => $result['full_build'],
            'evidence' => $result['evidence'] ?? [],
            'manifest' => $result['manifest'],
            'source' => $source,
            'llm_configured' => $llm->isConfigured(),
            'provider' => $llm->providerLabel(),
            'model' => $llm->model(),
            'retrieval' => $retrieval,
            'anomalies' => $anomalies,
        ]);
    }

    /** GET /api/ai-chat/status — what the chat can do right now (no key is ever returned). */
    public function status(): JsonResponse
    {
        $llm = new AiChatLlm();
        $store = new RagStore($this->ragPath());
        return response()->json([
            'llm_configured' => $llm->isConfigured(),
            'provider' => $llm->providerLabel(),
            'model' => $llm->model(),
            'rag' => RagIndexer::status($store, $this->dataDir()),
        ]);
    }

    /**
     * POST /api/ai-chat/feedback — record an Apply/approval for the
     * feedback loop + the fine-tuning export. Fire-and-forget from the
     * frontend; never blocks the chat. Only interactions the user
     * actually applied are stored.
     */
    public function feedback(Request $request): JsonResponse
    {
        $data = $request->validate([
            'kind' => ['required', 'string', 'in:chat_apply,design_applied,recommendation_applied'],
            'ref' => ['nullable', 'string', 'max:200'],
            'design_id' => ['nullable', 'string', 'max:200'],
            'message' => ['nullable', 'string', 'max:20000'],
            'patch' => ['nullable', 'array'],
            'retrieved' => ['nullable', 'array'],
            'recommendation' => ['nullable', 'string', 'max:500'],
        ]);
        try {
            $store = new RagStore($this->ragPath());
            if ($data['kind'] === 'chat_apply') {
                $store->recordFeedback('chat_apply', $data['ref'] ?? '', [
                    'message' => $data['message'] ?? '',
                    'patch' => $data['patch'] ?? [],
                    'retrieved' => $data['retrieved'] ?? [],
                ]);
            } else {
                $store->recordFeedback($data['kind'], $data['ref'] ?? '', [
                    'recommendation' => $data['recommendation'] ?? null,
                ]);
            }
            if (! empty($data['design_id'])) {
                $store->recordFeedback('design_applied', $data['design_id'], [
                    'message' => $data['message'] ?? '',
                ]);
            }
            return response()->json(['ok' => true]);
        } catch (Throwable $e) {
            Log::warning('AI chat feedback recording failed: '.$e->getMessage());
            return response()->json(['ok' => false]);
        }
    }

    // ---- Helpers ----

    private function ragPath(): string
    {
        return storage_path('app/rag/vectors.sqlite');
    }

    private function dataDir(): string
    {
        return base_path('resources/data');
    }

    private function retrieve(string $message): array
    {
        try {
            $store = new RagStore($this->ragPath());
            if ($store->count() === 0) {
                return ['mode' => 'none', 'items' => [], 'threshold' => RagRetriever::COSINE_THRESHOLD, 'total_indexed' => 0];
            }
            return (new RagRetriever())->retrieve($store, new RagEmbedder(), $message);
        } catch (Throwable $e) {
            Log::warning('RAG retrieval failed: '.$e->getMessage());
            return ['mode' => 'none', 'items' => [], 'threshold' => RagRetriever::COSINE_THRESHOLD, 'total_indexed' => 0];
        }
    }

    /** Confirmed researched company facts from the request (frontend sends the confirmed profile). */
    private function researchFactsFromRequest(?array $research): array
    {
        if ($research === null) return [];
        if (isset($research['facts']) && is_array($research['facts'])) {
            return array_values(array_filter(array_map(fn ($f) => is_array($f) && isset($f['field'], $f['value'], $f['source'])
                ? ['field' => (string) $f['field'], 'value' => (string) $f['value'], 'source' => in_array($f['source'], ReportManifest::SOURCES, true) ? $f['source'] : 'user']
                : null, $research['facts'])));
        }
        return [];
    }

    /** Full build without a design: compose one with the Design Engine (same as the rule parser). */
    private function composeDesignIfNeeded(array &$patch, string $message, array $doc): void
    {
        if (empty($patch['full_build']) || ! empty($patch['design'])) return;
        if (! empty($patch['template_id'])) return; // user named a template
        $lower = mb_strtolower($message);
        $category = $patch['report_type'] ?? $patch['category'] ?? $doc['category'] ?? 'proposal';
        $tone = DesignEngine::detectTone($lower, $category);
        $design = DesignEngine::designDocument([
            'category' => $category, 'tone' => $tone,
            'company' => $patch['company_name'] ?? null, 'title' => $patch['title'] ?? '',
            'accent' => $patch['accent'] ?? null,
            'seed' => $category.'|'.($patch['title'] ?? '').'|'.($patch['company_name'] ?? ''),
        ]);
        $patch['design'] = $design;
        $patch['design_tokens'] = $design;
        if (empty($patch['accent'])) $patch['accent'] = $design['palette']['primary'];
        if (empty($patch['cover_style'])) $patch['cover_style'] = $design['cover']['fallback_cover_style'];
    }

    private function detectAnomalies(string $message, AiChatLlm $llm): array
    {
        $series = AnomalyDetector::extractSeriesFromText($message);
        if ($series === []) return [];
        $findings = AnomalyDetector::detectSeries($series);
        if ($findings === []) return [];
        $explanations = $llm->isConfigured()
            ? $llm->explainAnomalies($findings, 'Pasted business data (daily/monthly figures).')
            : null;
        foreach ($findings as $i => &$f) {
            $f['explanation'] = $explanations[$i] ?? AnomalyDetector::templatedExplanation($f);
        }
        return $findings;
    }

    private function attachAnomalies(array &$result, array $anomalies): void
    {
        $lines = array_map(fn ($a) => '- '.($a['explanation'] ?? AnomalyDetector::templatedExplanation($a)), $anomalies);
        $section = ['heading' => 'Findings — Unusual Values', 'body' => implode("\n", $lines)];
        $patch = &$result['patch'];
        $sections = $patch['sections'] ?? [];
        $sections[] = $section;
        $patch['sections'] = array_slice($sections, 0, 30);
        $patch['evidence'] = array_merge($patch['evidence'] ?? [], array_map(fn ($a) => [
            'field' => 'anomaly',
            'value' => ($a['date'] ? $a['date'].' — ' : '').$a['field'].' = '.number_format((float) $a['value'], 0).' (z = '.$a['z'].')',
            'source' => 'user',
        ], $anomalies));
        $result['summary'][] = 'Anomalies found: '.count($anomalies).' (see Findings — Unusual Values).';
        $result['checklist'][] = '✓ Anomaly check: '.count($anomalies).' unusual value(s) flagged with dates and figures.';
    }

    private function aiReply(AiChatLlm $llm, array $patch, array $retrieval): string
    {
        $label = 'AI ('.$llm->providerLabel().')';
        $title = $patch['title'] ?? ($patch['company_name'] ?? 'document');
        $reply = "$label ne document bana diya — $title. Document ready hai, Apply dabane ki zaroorat nahi — Export PDF dabao.";
        if (! empty($retrieval['items'])) {
            $mode = $retrieval['mode'] === 'ml' ? 'ML embeddings' : 'keyword search (ML embeddings nahi — key ya index nahi hai)';
            $ids = implode(', ', array_map(fn ($i) => $i['id'].' ('.$i['score'].')', $retrieval['items']));
            $reply .= "\nRAG ($mode): ye designs mile — $ids. In ki details manifest mein hain.";
        } elseif (($retrieval['total_indexed'] ?? 0) > 0) {
            $reply .= "\nRAG: koi design threshold se upar match nahi hua — design engine ne khud design banaya.";
        }
        return $reply;
    }

    private function summaryFromPatch(array $patch): array
    {
        $summary = [];
        if (isset($patch['category'])) $summary[] = 'Type: '.AiDocumentParser::CATEGORY_LABELS[$patch['category']];
        if (isset($patch['report_type'])) $summary[] = 'Report type: '.AiDocumentParser::REPORT_TYPES[$patch['report_type']]['label'];
        if (isset($patch['title'])) $summary[] = 'Title: '.$patch['title'];
        if (isset($patch['company_name'])) $summary[] = 'Company: '.$patch['company_name'];
        if (isset($patch['client_name'])) $summary[] = 'Client: '.$patch['client_name'];
        if (isset($patch['template_id'])) $summary[] = 'Template: '.$patch['template_id'];
        if (isset($patch['accent'])) $summary[] = 'Accent: '.$patch['accent'];
        if (! empty($patch['sections'])) $summary[] = 'Sections: '.implode(', ', array_column($patch['sections'], 'heading'));
        if (! empty($patch['invoice']['items'])) $summary[] = 'Items: '.count($patch['invoice']['items']);
        return $summary;
    }

    private function checklistFromPatch(array $patch, array $doc): array
    {
        $checklist = [];
        if (isset($patch['category'])) $checklist[] = '✓ Document type: '.AiDocumentParser::CATEGORY_LABELS[$patch['category']];
        $checklist[] = '✓ Sections built: '.count($patch['sections'] ?? $doc['sections'] ?? []);
        $checklist[] = '✓ Formatting: headings, lists, tables, KPIs and charts where the data fits';
        if (isset($patch['design'])) $checklist[] = '✓ Design composed: '.$patch['design']['tone'].' tone, '.$patch['design']['cover']['composition'].' cover';
        if (! empty($patch['company_name'])) $checklist[] = '✓ Business details filled: '.$patch['company_name'];
        if (! empty($patch['invoice']['items'])) $checklist[] = '✓ Invoice items filled: '.count($patch['invoice']['items']);
        if ($patch['use_starter'] ?? false) $checklist[] = '⚠ Starter example figures included — verify and replace them before sending.';
        $checklist[] = '✓ Ready to Export PDF — 1 click, no manual section work left';
        return $checklist;
    }
}
