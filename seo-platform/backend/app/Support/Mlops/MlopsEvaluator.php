<?php

namespace App\Support\Mlops;

use App\Support\AiDocumentParser;
use App\Support\AnomalyDetector;
use App\Support\Rag\RagRetriever;

/**
 * MLOps evaluation harness (PHP side) — OFFLINE, no API key needed.
 *
 * Golden sets (the same sets live in frontend/test-mlops-eval.mjs, the
 * runnable Node harness — the two must agree; the Node harness is the
 * one CI runs here because PHP is not available in this VM):
 *   (a) chatbot patch accuracy — rule parser (AiDocumentParser) on
 *       fixed prompts, expected category/title/sections;
 *   (b) RAG precision@5 / recall — keyword retrieval on a fixed
 *       synthetic corpus with labelled relevant ids;
 *   (c) anomaly precision/recall — statistical detection on synthetic
 *       labelled series (spikes/dips planted at known dates).
 *
 * The LLM parts are SKIPPED and labelled when no key is set — they are
 * never faked as passing. Scores are compared with the baseline in
 * storage/mlops/eval-baseline.json; a drop below baseline fails
 * (non-zero exit from `php artisan mlops:eval`).
 */
final class MlopsEvaluator
{
    /** Fixed chatbot prompts: [message, expected category, expected title fragment]. */
    public const CHAT_GOLDEN = [
        ['Make an invoice for Acme, bill to Sara, items: Design 2 x $500', 'invoice', null],
        ['Make a company profile for Acme Studio', 'company', 'Acme Studio'],
        ['Make a website technical audit for Acme Studio', 'seo', 'Acme Studio'],
        ['Make a social media report for Acme Studio', 'social_media', 'Acme Studio'],
        ['Make a business proposal for Acme Studio', 'proposal', 'Acme Studio'],
    ];

    /** Fixed RAG corpus: [id, text, relevant query tokens]. */
    public const RAG_GOLDEN = [
        ['des-modern-minimal', 'modern minimal cover crisp typography annual report', ['modern', 'minimal']],
        ['des-bold-poster', 'bold poster cover bright colours marketing campaign', ['bold', 'poster']],
        ['des-audit-grid', 'technical audit grid layout security performance report', ['audit', 'technical']],
        ['des-social-bright', 'social media report bright gradient instagram engagement', ['social', 'media']],
        ['des-invoice-clean', 'invoice clean table payment due date billing', ['invoice', 'clean']],
        ['des-proposal-navy', 'business proposal navy serif executive summary pricing', ['proposal', 'navy']],
    ];

    /** Synthetic labelled series: [values, expected anomaly indices]. */
    public const ANOMALY_GOLDEN = [
        [[100, 102, 98, 101, 99, 103, 100, 101, 99, 500], [9]],
        [[200, 198, 202, 199, 201, 200, 198, 202, 199, 20], [9]],
        [[50, 51, 49, 50, 52, 48, 51, 50, 49, 50], []],
        [[10, 11, 9, 10, 12, 8, 11, 10, 9, 10, 11, 90, 10], [11]],
    ];

    public static function evalChatbot(): array
    {
        $correct = 0;
        $details = [];
        foreach (self::CHAT_GOLDEN as [$message, $category, $titleFrag]) {
            $result = AiDocumentParser::parse($message, []);
            $patch = $result['patch'] ?? [];
            $ok = ($patch['category'] ?? null) === $category
                && ($titleFrag === null || str_contains((string) ($patch['title'] ?? ''), $titleFrag));
            if ($ok) $correct++;
            $details[] = ['prompt' => $message, 'expected_category' => $category, 'got_category' => $patch['category'] ?? null, 'pass' => $ok];
        }
        return ['accuracy' => count(self::CHAT_GOLDEN) ? round($correct / count(self::CHAT_GOLDEN), 3) : 0, 'correct' => $correct, 'total' => count(self::CHAT_GOLDEN), 'details' => $details];
    }

    public static function evalRag(): array
    {
        $candidates = array_map(fn ($g) => ['id' => $g[0], 'text' => $g[1]], self::RAG_GOLDEN);
        $precisions = [];
        $recalls = [];
        $details = [];
        foreach (self::RAG_GOLDEN as [$id, $text, $tokens]) {
            $query = implode(' ', $tokens);
            $ranked = RagRetriever::rankCandidatesForEval($query, $candidates);
            $topIds = array_column(array_slice($ranked['items'], 0, 5), 'id');
            $relevant = [$id];
            $hits = count(array_intersect($topIds, $relevant));
            $precisions[] = $topIds === [] ? 0 : $hits / count($topIds);
            $recalls[] = $hits / count($relevant);
            $details[] = ['query' => $query, 'expected' => $id, 'top5' => $topIds, 'pass' => in_array($id, $topIds, true)];
        }
        return [
            'precision_at_5' => round(array_sum($precisions) / max(1, count($precisions)), 3),
            'recall_at_5' => round(array_sum($recalls) / max(1, count($recalls)), 3),
            'details' => $details,
        ];
    }

    public static function evalAnomaly(): array
    {
        $tp = 0; $fp = 0; $fn = 0;
        $details = [];
        foreach (self::ANOMALY_GOLDEN as [$values, $expectedIdx]) {
            $points = [];
            foreach ($values as $i => $v) $points[] = ['date' => '2026-01-'.str_pad((string) ($i + 1), 2, '0', STR_PAD_LEFT), 'value' => $v];
            $found = AnomalyDetector::detect($points, 'sales');
            $foundIdx = [];
            foreach ($found as $f) {
                $idx = array_search($f['value'], $values, true);
                if ($idx !== false) $foundIdx[] = $idx;
            }
            $tp += count(array_intersect($foundIdx, $expectedIdx));
            $fp += count(array_diff($foundIdx, $expectedIdx));
            $fn += count(array_diff($expectedIdx, $foundIdx));
            $details[] = ['expected' => $expectedIdx, 'found' => $foundIdx];
        }
        $precision = ($tp + $fp) > 0 ? $tp / ($tp + $fp) : 1.0;
        $recall = ($tp + $fn) > 0 ? $tp / ($tp + $fn) : 1.0;
        return ['precision' => round($precision, 3), 'recall' => round($recall, 3), 'tp' => $tp, 'fp' => $fp, 'fn' => $fn, 'details' => $details];
    }

    /** Full run: scores + baseline comparison. LLM parts are skipped offline (labelled, never faked). */
    public static function run(): array
    {
        $chat = self::evalChatbot();
        $rag = self::evalRag();
        $anomaly = self::evalAnomaly();
        $scores = [
            'chatbot_patch_accuracy' => $chat['accuracy'],
            'rag_precision_at_5' => $rag['precision_at_5'],
            'rag_recall_at_5' => $rag['recall_at_5'],
            'anomaly_precision' => $anomaly['precision'],
            'anomaly_recall' => $anomaly['recall'],
        ];
        $baselines = ModelRegistry::evalBaselines();
        $failures = [];
        foreach ($scores as $key => $score) {
            $base = $baselines[$key] ?? null;
            if ($base !== null && $score < (float) $base - 0.0001) {
                $failures[] = "{$key} = {$score} is below baseline {$base}.";
            }
        }
        return [
            'generated_at' => gmdate('Y-m-d\TH:i:s\Z'),
            'mode' => 'offline — LLM parts skipped (no API key in eval); rule/keyword/statistical paths only',
            'scores' => $scores,
            'baselines' => $baselines,
            'failures' => $failures,
            'pass' => $failures === [],
            'detail' => ['chatbot' => $chat, 'rag' => $rag, 'anomaly' => $anomaly],
        ];
    }
}
