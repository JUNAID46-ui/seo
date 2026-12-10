<?php

namespace App\Support;

use App\Support\Mlops\ModelRegistry;
use App\Support\Mlops\MlopsLogger;
use App\Support\Rag\RagStore;

/**
 * Fine-tuning — READY, not faked.
 *
 * No model is trained here and none is claimed: there is no GPU in this
 * VM and no approved-examples dataset yet. What exists is the real
 * pipeline:
 *
 *   1. Approved interactions accumulate in the feedback store (the chat
 *      records every Apply the user makes: message + retrieved context +
 *      final applied patch — ONLY interactions the user approved).
 *   2. `php artisan ai:export-tuning-data` exports them as JSONL in
 *      Gemini or OpenAI fine-tuning format.
 *   3. The user runs the fine-tune (see backend/resources/docs/fine-tuning.md
 *      and scripts/fine-tune-gemini.sh) and points the app at the tuned
 *      model with AI_API_MODEL in backend/.env — no code change needed.
 *
 * RAG + the feedback loop come first: fine-tuning on a handful of
 * examples is worse than useless, so the exporter refuses to write a
 * file with fewer than 10 approved examples (override with --force).
 */
final class AiTuningExporter
{
    public const MIN_EXAMPLES = 10;

    public const SYSTEM_PROMPT = 'You parse a document request into a JSON patch for Paperform Document Studio. Return ONLY a JSON object, no other text. Extract facts from pasted data (company, dates, totals, items, KPIs) with source user. Never invent amounts, dates or business facts. If the message has structured data but no document type, infer a sensible report from the data.';

    /**
     * @return array{count: int, path: string, format: string}
     */
    public static function export(RagStore $store, string $format = 'gemini', ?string $out = null): array
    {
        $format = in_array($format, ['gemini', 'openai'], true) ? $format : 'gemini';
        $out ??= \App\Support\Paths::storage('app/ai/tuning-data.jsonl');
        $dir = dirname($out);
        if (! is_dir($dir)) mkdir($dir, 0777, true);
        $rows = $store->feedbackRows('chat_apply');
        $fh = fopen($out, 'w');
        $count = 0;
        foreach ($rows as $row) {
            $meta = $row['meta'];
            if (empty($meta['message']) || empty($meta['patch']) || ! is_array($meta['patch'])) continue;
            $example = $format === 'gemini'
                ? self::toGeminiExample($meta)
                : self::toOpenAiExample($meta);
            fwrite($fh, json_encode($example, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)."\n");
            $count++;
        }
        fclose($fh);
        // MLOps telemetry: one record per fine-tune export (counts only —
        // the exported file itself holds the approved interactions).
        // This is an EXPORT, not training: no model is trained here.
        MlopsLogger::log([
            'kind' => 'fine_tune_export',
            'model' => 'fine-tuning-pipeline',
            'model_version' => ModelRegistry::model('fine_tuning_pipeline')['version'] ?? '1.0.0',
            'input_hash' => MlopsLogger::inputHash($out.'|'.$count),
            'outcome' => 'ok',
            'examples' => $count,
        ]);
        return ['count' => $count, 'path' => $out, 'format' => $format];
    }

    /** Gemini tuning format: {"messages": [{"role": "user", ...}, {"role": "model", ...}]}. */
    public static function toGeminiExample(array $interaction): array
    {
        $user = (string) ($interaction['message'] ?? '');
        $retrieved = $interaction['retrieved'] ?? [];
        if (is_array($retrieved) && $retrieved !== []) {
            $ids = array_map(fn ($r) => is_array($r) ? ($r['id'] ?? '') : (string) $r, $retrieved);
            $user .= "\nRetrieved designs: ".implode(', ', array_filter($ids));
        }
        return ['messages' => [
            ['role' => 'user', 'content' => $user],
            ['role' => 'model', 'content' => json_encode($interaction['patch'], JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)],
        ]];
    }

    /** OpenAI fine-tuning format: system + user + assistant messages. */
    public static function toOpenAiExample(array $interaction): array
    {
        return ['messages' => [
            ['role' => 'system', 'content' => self::SYSTEM_PROMPT],
            ['role' => 'user', 'content' => (string) ($interaction['message'] ?? '')],
            ['role' => 'assistant', 'content' => json_encode($interaction['patch'], JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)],
        ]];
    }
}
