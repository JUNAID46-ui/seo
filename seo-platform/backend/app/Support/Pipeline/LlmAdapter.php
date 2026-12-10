<?php

namespace App\Support\Pipeline;

use App\Support\Mlops\ModelRegistry;
use App\Support\Mlops\MlopsLogger;

/**
 * Optional OpenAI-compatible LLM adapter for the intelligence pipeline
 * and the AI chatbot.
 *
 * Default provider is Google Gemini (free tier) via its OpenAI-compatible
 * endpoint — the same AI_API_KEY the chatbot uses. Any OpenAI-compatible
 * endpoint works too: set AI_API_URL / AI_API_MODEL in backend/.env.
 *
 * The adapter is OPTIONAL: it only calls out when AI_API_KEY is set
 * server-side (the URL defaults to Gemini's endpoint). The key is
 * server-side only — never in the frontend, never hardcoded, never logged.
 *
 * With no key configured, or on ANY failure, completeJson() / embedTexts()
 * return null and the caller MUST fall back to its rule-based / keyword
 * implementation. Callers must never claim live LLM use when this
 * returns null.
 *
 * Embeddings use Gemini's native REST API (gemini-embedding-2) and only
 * work when the provider is Gemini — an OpenAI key cannot embed on
 * Gemini. When embeddings are unavailable, RAG falls back to keyword
 * search and says so.
 *
 * Pure PHP (stream-context HTTP), no Laravel facades, so it is unit-testable
 * with an injected $fetcher callable. The fetcher contract is
 *   fn(string $endpoint, array $payload): ?string  (raw response body)
 * and it is used for both chat completions and embedding batches.
 */
final class LlmAdapter
{
    public const DEFAULT_CHAT_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/';

    public const GEMINI_MODEL = 'gemini-3.6-flash';

    public const OPENAI_MODEL = 'gpt-4o-mini';

    public const EMBEDDING_MODEL = 'gemini-embedding-2';

    public const EMBEDDING_URL = 'https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:batchEmbedContents';

    /** @var callable(string,array):?string|null */
    private $fetcher;

    private string $url;

    private ?string $key;

    private string $model;

    public function __construct(?string $url = null, ?string $key = null, ?string $model = null, ?callable $fetcher = null)
    {
        $this->url = $url ?? (getenv('AI_API_URL') ?: self::DEFAULT_CHAT_URL);
        $this->key = $key ?? (getenv('AI_API_KEY') ?: null);
        // Model name comes from the MLOps registry (models.json) first;
        // AI_API_MODEL env wins; the per-provider default is the fallback.
        // The GEMINI_MODEL / OPENAI_MODEL constants stay as fallbacks only.
        $this->model = $model ?? ModelRegistry::chatModel($this->defaultModelFor($this->url));
        $this->fetcher = $fetcher;
    }

    private function defaultModelFor(string $url): string
    {
        return str_contains($url, 'generativelanguage.googleapis.com') ? self::GEMINI_MODEL : self::OPENAI_MODEL;
    }

    /** True only when a key is configured server-side (the URL always has a default). */
    public function isConfigured(): bool
    {
        return (bool) $this->key;
    }

    public function providerLabel(): string
    {
        return str_contains($this->url, 'generativelanguage.googleapis.com') ? 'Gemini' : 'OpenAI-compatible';
    }

    public function model(): string
    {
        return $this->model;
    }

    public function chatUrl(): string
    {
        return $this->url;
    }

    /**
     * Ask the LLM for a JSON object. Returns the decoded array, or null when
     * not configured, on any HTTP/parse failure, or when the reply is not a
     * JSON object. Never throws; never includes the key in any output.
     */
    public function completeJson(string $system, string $user, int $timeoutSeconds = 25): ?array
    {
        if (! $this->isConfigured()) return null;
        $start = microtime(true);
        $result = $this->completeJsonInner($system, $user, $timeoutSeconds);
        // MLOps telemetry: one JSONL record per LLM call (hash only, no prompt text, no key).
        MlopsLogger::log([
            'kind' => 'llm_chat',
            'model' => $this->model,
            'model_version' => ModelRegistry::model('chat_llm')['version'] ?? $this->model,
            'input_hash' => MlopsLogger::inputHash($system."\n".$user),
            'latency_ms' => (int) round((microtime(true) - $start) * 1000),
            'outcome' => $result === null ? 'null' : 'ok',
        ]);
        return $result;
    }

    private function completeJsonInner(string $system, string $user, int $timeoutSeconds = 25): ?array
    {
        if (! $this->isConfigured()) return null;
        $endpoint = str_ends_with(rtrim($this->url, '/'), '/chat/completions')
            ? rtrim($this->url, '/')
            : rtrim($this->url, '/').'/chat/completions';
        try {
            $raw = $this->fetcher
                ? ($this->fetcher)($endpoint, [
                    'model' => $this->model,
                    'messages' => [
                        ['role' => 'system', 'content' => $system.' Return ONLY a JSON object, no other text.'],
                        ['role' => 'user', 'content' => $user],
                    ],
                ])
                : $this->httpPost($endpoint, [
                    'model' => $this->model,
                    'messages' => [
                        ['role' => 'system', 'content' => $system.' Return ONLY a JSON object, no other text.'],
                        ['role' => 'user', 'content' => $user],
                    ],
                ], $timeoutSeconds);
            if (! is_string($raw) || $raw === '') return null;
            return self::jsonFromChatResponse($raw);
        } catch (\Throwable) {
            return null;
        }
    }

    /**
     * The HTTP body is the OpenAI-style envelope {"choices":[{"message":{"content":"..."}}]}; the
     * model's JSON object is inside message.content, often wrapped in ```json fences or prose.
     * Returns that object, or null. (Earlier code decoded the envelope itself, so every real
     * reply was treated as a document patch named "choices" and sanitized to nothing.)
     */
    public static function jsonFromChatResponse(string $raw): ?array
    {
        $envelope = json_decode($raw, true);
        $content = is_array($envelope) ? ($envelope['choices'][0]['message']['content'] ?? null) : null;
        if (is_array($content)) {   // some providers return content parts
            $content = implode('', array_map(fn ($p) => is_array($p) ? (string) ($p['text'] ?? '') : (string) $p, $content));
        }
        if (! is_string($content)) return null;
        $content = preg_replace('/^\s*```(?:json)?\s*|\s*```\s*$/i', '', trim($content));
        $start = strpos($content, '{');
        $end = strrpos($content, '}');
        if ($start === false || $end === false || $end <= $start) return null;
        $decoded = json_decode(substr($content, $start, $end - $start + 1), true);
        return is_array($decoded) && $decoded !== [] ? $decoded : null;
    }

    /**
     * Embed texts with Gemini gemini-embedding-2 (batched, up to 100 per
     * call). Returns a list of float arrays in the same order as $texts,
     * or null when not configured, when the provider is not Gemini, or on
     * any failure. Never throws. The key is sent as an x-goog-api-key
     * header, never in the URL, and never logged.
     */
    public function embedTexts(array $texts, int $timeoutSeconds = 60): ?array
    {
        if (! $this->isConfigured() || $this->providerLabel() !== 'Gemini') return null;
        $start = microtime(true);
        $result = $this->embedTextsInner($texts, $timeoutSeconds);
        MlopsLogger::log([
            'kind' => 'rag_embedding',
            'model' => ModelRegistry::embeddingModel(),
            'model_version' => ModelRegistry::model('rag_embeddings')['version'] ?? ModelRegistry::embeddingModel(),
            'input_hash' => MlopsLogger::inputHash(implode("\n", array_map('strval', $texts))),
            'latency_ms' => (int) round((microtime(true) - $start) * 1000),
            'outcome' => $result === null ? 'null' : 'ok',
            'tokens' => null,
        ]);
        return $result;
    }

    private function embedTextsInner(array $texts, int $timeoutSeconds = 60): ?array
    {
        if (! $this->isConfigured() || $this->providerLabel() !== 'Gemini') return null;
        $embeddingModel = ModelRegistry::embeddingModel(self::EMBEDDING_MODEL);
        $endpoint = 'https://generativelanguage.googleapis.com/v1beta/models/'.$embeddingModel.':batchEmbedContents';
        $texts = array_values(array_filter(array_map('strval', $texts), fn ($t) => trim($t) !== ''));
        if ($texts === []) return [];
        $payload = ['requests' => array_map(fn ($t) => [
            'model' => 'models/'.$embeddingModel,
            'content' => ['parts' => [['text' => $t]]],
        ], $texts)];
        try {
            $raw = $this->fetcher
                ? ($this->fetcher)($endpoint, $payload)
                : $this->httpPostRaw($endpoint, $payload, $timeoutSeconds, true);
            if (! is_string($raw) || $raw === '') return null;
            $decoded = json_decode($raw, true);
            $embeddings = is_array($decoded) ? ($decoded['embeddings'] ?? null) : null;
            if (! is_array($embeddings) || count($embeddings) !== count($texts)) return null;
            $out = [];
            foreach ($embeddings as $e) {
                if (! is_array($e['values'] ?? null) || $e['values'] === []) return null;
                $out[] = array_map('floatval', $e['values']);
            }
            return $out;
        } catch (\Throwable) {
            return null;
        }
    }

    private function httpPost(string $endpoint, array $payload, int $timeoutSeconds): ?string
    {
        $ctx = stream_context_create(['http' => [
            'method' => 'POST',
            'header' => "Content-Type: application/json\r\nAuthorization: Bearer ".$this->key,
            'content' => json_encode($payload),
            'timeout' => $timeoutSeconds,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($endpoint, false, $ctx);
        if ($raw === false) return null;
        $decoded = json_decode($raw, true);
        $content = is_array($decoded) ? ($decoded['choices'][0]['message']['content'] ?? null) : null;
        return is_string($content) ? $content : null;
    }

    /** Raw POST returning the whole response body (used for embeddings). */
    private function httpPostRaw(string $endpoint, array $payload, int $timeoutSeconds, bool $googleKeyHeader): ?string
    {
        $headers = "Content-Type: application/json\r\n";
        if ($googleKeyHeader) $headers .= 'x-goog-api-key: '.$this->key."\r\n";
        $ctx = stream_context_create(['http' => [
            'method' => 'POST',
            'header' => $headers,
            'content' => json_encode($payload),
            'timeout' => $timeoutSeconds,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($endpoint, false, $ctx);
        return $raw === false ? null : $raw;
    }
}
