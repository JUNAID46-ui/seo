<?php

namespace App\Support;

use App\Support\Pipeline\LlmAdapter;

/**
 * The REAL AI chatbot client — a Gemini (free tier) LLM via its
 * OpenAI-compatible endpoint, or any OpenAI-compatible endpoint set in
 * backend/.env (AI_API_URL / AI_API_KEY / AI_API_MODEL).
 *
 * This is an LLM API integration, NOT training and NOT fine-tuning: no
 * model weights change here. The model turns the user's message — plain
 * language or pasted raw data (CSV, JSON, tables, free text) — into the
 * app's existing patch JSON. The rule parser (AiDocumentParser) is only
 * the fallback, and the reply always says which one answered.
 *
 * Extraction: the system prompt tells the model to pull structured facts
 * out of pasted data (company/client names, dates, totals, line items,
 * KPI figures) and record each fact with source 'user'. Numbers must
 * come from the pasted data — nothing is invented.
 *
 * Summarization: for long pasted data the model writes an Executive
 * Summary section FIRST (3–6 short bullets: what the data shows, key
 * totals, the main change), grounded only in the provided data.
 *
 * RAG grounding: retrieved designs (from the RAG index) are injected as
 * context, with their ids + provenance. The model prefers a retrieved
 * design's template/cover/accent when composing, and cites the design id.
 * Researched company facts (confirmed by the user) are injected the same
 * way and override anything the model might guess.
 */
final class AiChatLlm
{
    private LlmAdapter $llm;

    public function __construct(?LlmAdapter $llm = null)
    {
        $this->llm = $llm ?? new LlmAdapter();
    }

    public function lastError(): ?string
    {
        return $this->llm->lastError();
    }

    public function isConfigured(): bool
    {
        return $this->llm->isConfigured();
    }

    public function providerLabel(): string
    {
        return $this->llm->providerLabel();
    }

    public function model(): string
    {
        return $this->llm->model();
    }

    /** The exact system prompt sent to the model (public so tests can assert on it). */
    public static function systemPrompt(array $retrieved = [], array $researchFacts = []): string
    {
        $categories = implode(', ', AiDocumentParser::CATEGORIES);
        $templates = implode(', ', AiDocumentParser::TEMPLATES);
        $prompt = "You parse a document request into a JSON patch for Paperform Document Studio. Return ONLY a JSON object, no other text.\n"
            ."Allowed keys: category (one of: $categories), report_type (website_audit, social_media_report, business_proposal, audit_report), audit_scope (internal, external, both), title (max 150 chars), subtitle, company_name, client_name, author, city, template_id (one of: $templates), accent (hex like #4568F5), secondary (hex), cover_style, full_build (boolean — true when the user wants the WHOLE document built), use_starter (boolean), replace_sections (boolean), sections (array of {heading, body}), extra_sections (array of {heading, body}), chart_types (array of ids like bar, column, line, pie, gauge), invoice ({number, currency, tax_rate, discount, amount_paid, due_date, replace_items, items: [{description, quantity, unit_price}]}), evidence (array of {field, value, source: user|example}).\n"
            ."EXTRACTION: when the user pastes raw data — CSV rows, JSON, tables, free text — extract the structured facts into the patch: company/client names, dates, totals, line items, KPI figures. Put every extracted fact in evidence with source 'user'. Every number you use MUST come from the pasted data; never invent amounts, dates or business facts. If the message has structured data but no document type, infer a sensible report from the data (e.g. a sales table becomes a Sales Report) — do not ask the user for the type. Only ask for more information when the request has neither data nor a document type.\n"
            ."SUMMARIZATION: when the pasted data is long (many rows or a long text), put an 'Executive Summary' section FIRST with 3–6 short bullets: what the data shows, the key totals, and the main change or pattern. Ground every bullet in the provided data only.\n"
            ."Do NOT invent business facts, amounts or dates the user did not give. Anything you add that the user did not provide must be marked source 'example' in evidence.\n";
        if ($retrieved !== []) {
            $lines = [];
            foreach ($retrieved as $item) {
                $lines[] = '- '.($item['id'] ?? '').' ('.($item['kind'] ?? 'design').', source '.($item['source'] ?? 'generated').($item['license'] ? ', license '.$item['license'] : '').', score '.($item['score'] ?? '').'): '.($item['text'] ?? '');
            }
            $prompt .= "RETRIEVED DESIGNS (real designs from the app's dataset — use these, do not invent designs):\n".implode("\n", $lines)."\n"
                ."When composing the document, prefer the first retrieved design's template/cover/accent unless the user asked otherwise, and cite the design id in your reply. Never present a retrieved design as your own invention.\n";
        }
        if ($researchFacts !== []) {
            $lines = [];
            foreach ($researchFacts as $f) {
                $lines[] = '- '.($f['field'] ?? '').': '.($f['value'] ?? '').' (source: '.($f['source'] ?? 'user').')';
            }
            $prompt .= "CONFIRMED RESEARCHED COMPANY FACTS (the user confirmed these from the internet — use them, never invent company facts):\n".implode("\n", $lines)."\n";
        }
        return $prompt;
    }

    /**
     * Ask the LLM for a patch. Returns the sanitized patch, or null when
     * not configured or when the model fails twice. Invalid JSON gets ONE
     * repair retry (asked for JSON only); after that the caller falls back
     * to the rule parser.
     */
    public function completePatch(string $message, array $doc = [], array $retrieved = [], array $researchFacts = []): ?array
    {
        if (! $this->isConfigured()) return null;
        $system = self::systemPrompt($retrieved, $researchFacts);
        $user = 'Message: '.$message."\nCurrent document: category=".($doc['category'] ?? '').', title='.($doc['title'] ?? '').', company='.($doc['company_name'] ?? '').', client='.($doc['client_name'] ?? '').', sections='.count($doc['sections'] ?? []).'.';
        $patch = $this->llm->completeJson($system, $user);
        // Retry only when the model answered with something that was not JSON;
        // a rejected key, missing model or quota error will not fix itself.
        if ($patch === null && $this->llm->lastError() === LlmAdapter::ERR_NOT_JSON) {
            $patch = $this->llm->completeJson(
                $system."\nYour previous reply was not valid JSON. Reply with ONLY the JSON object, no markdown fences, no extra text.",
                $user
            );
        }
        if ($patch === null) return null;
        $sanitized = AiDocumentParser::sanitizePatch($patch);
        return $sanitized === [] ? null : $sanitized;
    }

    /**
     * One-line plain-language explanations for statistical anomalies.
     * Returns explanations aligned with $anomalies, or null when the LLM
     * is unavailable/fails (the caller uses templated lines instead).
     * Explanations describe the numbers only — the prompt forbids
     * inventing causes.
     */
    public function explainAnomalies(array $anomalies, string $context = ''): ?array
    {
        if (! $this->isConfigured() || $anomalies === []) return null;
        $lines = [];
        foreach ($anomalies as $i => $a) {
            $lines[] = ($i + 1).'. '.($a['date'] ?? 'no date').' — '.$a['field'].' = '.number_format((float) $a['value'], 0)
                .', typical (median) '.number_format((float) ($a['median'] ?? 0), 0).', z = '.($a['z'] ?? '').', '.($a['direction'] ?? '');
        }
        $result = $this->llm->completeJson(
            'You write one-line plain-language explanations for statistical anomalies in business data. Return ONLY a JSON object {"explanations": ["...", ...]} with exactly one line per anomaly, in the same order. Each line states the date, the figure and how unusual it is — grounded ONLY in the numbers given. Never invent a cause (no "because of a sale", no "due to marketing"). If a cause is not in the data, say the data does not say why.',
            "Context: $context\nAnomalies:\n".implode("\n", $lines)
        );
        if (! is_array($result['explanations'] ?? null)) return null;
        $out = array_values(array_map('strval', $result['explanations']));
        return count($out) === count($anomalies) ? $out : null;
    }
}
