<?php

namespace Tests\Unit;

use App\Support\AiChatLlm;
use App\Support\Pipeline\LlmAdapter;
use PHPUnit\Framework\TestCase;

/**
 * Real-AI chatbot client tests (faked HTTP — no key, no network).
 * Not run here (no PHP in this VM); run: cd backend && composer test.
 */
class AiChatLlmTest extends TestCase
{
    private function llmWith(callable $fetcher): AiChatLlm
    {
        return new AiChatLlm(new LlmAdapter(LlmAdapter::DEFAULT_CHAT_URL, 'test-key', 'gemini-3.6-flash', $fetcher));
    }

    public function test_not_configured_without_key(): void
    {
        $llm = new AiChatLlm(new LlmAdapter(null, null, null));
        $this->assertFalse($llm->isConfigured());
        $this->assertNull($llm->completePatch('Make an invoice for Acme', []));
        $this->assertSame('Gemini', $llm->providerLabel());
        $this->assertSame('gemini-3.6-flash', $llm->model());
    }

    public function test_llm_patch_from_pasted_csv_data(): void
    {
        $fetcher = function (string $endpoint, array $payload): string {
            $this->assertStringContainsString('chat/completions', $endpoint);
            return json_encode(['choices' => [['message' => ['content' => json_encode([
                'category' => 'report', 'title' => 'Sales Report', 'full_build' => true,
                'sections' => [
                    ['heading' => 'Executive Summary', 'body' => 'Sales totalled $4,550 across 3 months.'],
                    ['heading' => 'Data Table', 'body' => '| Month | Sales |'],
                ],
                'evidence' => [['field' => 'total_sales', 'value' => '4550', 'source' => 'user']],
            ])]]]]);
        };
        $patch = $this->llmWith($fetcher)->completePatch("Month,Sales\nJanuary,1200\nFebruary,1540\nMarch,1810", []);
        $this->assertSame('report', $patch['category']);
        $this->assertSame('Sales Report', $patch['title']);
        $this->assertSame('Executive Summary', $patch['sections'][0]['heading']);
        $this->assertSame('user', $patch['evidence'][0]['source']);
    }

    public function test_invalid_json_gets_one_repair_retry_then_succeeds(): void
    {
        $calls = 0;
        $fetcher = function () use (&$calls): string {
            $calls++;
            if ($calls === 1) return 'Sure! Here is your document: {not json';
            return json_encode(['choices' => [['message' => ['content' => '{"category": "proposal", "title": "Fixed Title"}']]]]);
        };
        $patch = $this->llmWith($fetcher)->completePatch('Proposal for Acme', []);
        $this->assertSame('Fixed Title', $patch['title']);
        $this->assertSame(2, $calls);
    }

    public function test_invalid_json_twice_returns_null_for_rule_fallback(): void
    {
        $fetcher = fn () => 'not json at all';
        $this->assertNull($this->llmWith($fetcher)->completePatch('Proposal for Acme', []));
    }

    public function test_llm_failure_returns_null(): void
    {
        $fetcher = function (): void { throw new \RuntimeException('boom'); };
        $this->assertNull($this->llmWith($fetcher)->completePatch('Proposal for Acme', []));
    }

    public function test_patch_is_validated_like_the_rule_parser(): void
    {
        $fetcher = fn () => json_encode(['choices' => [['message' => ['content' => json_encode([
            'category' => 'not-a-category',
            'title' => str_repeat('x', 500),
            'sections' => array_fill(0, 40, ['heading' => 'S', 'body' => 'b']),
        ])]]]]);
        $patch = $this->llmWith($fetcher)->completePatch('hello', []);
        $this->assertArrayNotHasKey('category', $patch);
        $this->assertSame(150, strlen($patch['title']));
        $this->assertCount(30, $patch['sections']);
    }

    public function test_system_prompt_covers_extraction_summary_rag_and_research(): void
    {
        $prompt = AiChatLlm::systemPrompt(
            [['id' => 'des-00001', 'kind' => 'design', 'source' => 'generated', 'license' => null, 'score' => 0.9, 'text' => 'Design des-00001: formal tone']],
            [['field' => 'founded', 'value' => '1976', 'source' => 'wikipedia']]
        );
        $this->assertStringContainsString('EXTRACTION', $prompt);
        $this->assertStringContainsString('SUMMARIZATION', $prompt);
        $this->assertStringContainsString('des-00001', $prompt);
        $this->assertStringContainsString('wikipedia', $prompt);
        $this->assertStringContainsString('never invent', strtolower($prompt));
    }

    public function test_anomaly_explanations_come_back_aligned(): void
    {
        $fetcher = fn () => json_encode(['choices' => [['message' => ['content' => '{"explanations": ["On 2026-12-25, sales were unusually high."]}']]]]);
        $out = $this->llmWith($fetcher)->explainAnomalies([
            ['date' => '2026-12-25', 'field' => 'sales', 'value' => 1054504, 'median' => 656000, 'z' => 3.1, 'direction' => 'spike'],
        ], 'Daily sales');
        $this->assertCount(1, $out);
        $this->assertStringContainsString('2026-12-25', $out[0]);
    }

    public function test_anomaly_explanations_null_when_count_mismatches(): void
    {
        $fetcher = fn () => json_encode(['choices' => [['message' => ['content' => '{"explanations": []}']]]]);
        $this->assertNull($this->llmWith($fetcher)->explainAnomalies([
            ['date' => '2026-12-25', 'field' => 'sales', 'value' => 1, 'median' => 1, 'z' => 3, 'direction' => 'spike'],
        ]));
    }
}
