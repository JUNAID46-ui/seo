<?php

namespace Tests\Unit;

use App\Support\Rag\RagChunkBuilder;
use App\Support\Rag\RagEmbedder;
use App\Support\Rag\RagIndexer;
use App\Support\Rag\RagRetriever;
use App\Support\Rag\RagStore;
use App\Support\Pipeline\LlmAdapter;
use PHPUnit\Framework\TestCase;

/**
 * RAG store / indexer / retriever tests (local SQLite temp files, faked
 * embedding HTTP). Not run here (no PHP in this VM); run: cd backend && composer test.
 */
class RagTest extends TestCase
{
    private string $tmp;

    protected function setUp(): void
    {
        $this->tmp = sys_get_temp_dir().'/rag-test-'.uniqid();
        mkdir($this->tmp, 0777, true);
    }

    protected function tearDown(): void
    {
        foreach (glob($this->tmp.'/*') ?: [] as $f) @unlink($f);
        @rmdir($this->tmp);
    }

    private function store(): RagStore
    {
        return new RagStore($this->tmp.'/vectors.sqlite');
    }

    public function test_store_put_all_count_and_meta(): void
    {
        $store = $this->store();
        $store->put('a', 'design', 'Formal diagonal cover, modern tone', [1.0, 0.0], ['source' => 'generated']);
        $store->put('b', 'palette', 'Corporate Blue palette', null, ['source' => 'catalog']);
        $this->assertSame(2, $store->count());
        $this->assertSame(1, $store->count('design'));
        $this->assertSame(1, $store->embeddedCount());
        $all = $store->all();
        $this->assertSame([1.0, 0.0], $all[0]['embedding']);
        $this->assertNull($all[1]['embedding']);
        $store->setMeta('mode', 'ml');
        $this->assertSame('ml', $store->getMeta('mode'));
    }

    public function test_feedback_records_approvals_and_design_ids(): void
    {
        $store = $this->store();
        $store->recordFeedback('chat_apply', '', ['message' => 'hi', 'patch' => ['title' => 'T']]);
        $store->recordFeedback('design_applied', 'des-00001', []);
        $store->recordFeedback('design_applied', 'des-00002', []);
        $this->assertSame(['chat_apply' => 1, 'design_applied' => 2], $store->feedbackCounts());
        $this->assertSame(['des-00001', 'des-00002'], $store->approvedDesignIds());
        $rows = $store->feedbackRows('chat_apply');
        $this->assertCount(1, $rows);
        $this->assertSame('hi', $rows[0]['meta']['message']);
    }

    public function test_chunk_builder_from_a_design_record(): void
    {
        $chunk = RagChunkBuilder::designChunk([
            'id' => 'des-00001', 'name' => 'Formal diagonal', 'category' => 'proposal',
            'template_id' => 'northstar', 'cover_style' => 'diagonal-dark-1',
            'accent' => '#194688', 'secondary' => '#377ADA', 'typography' => 'Modern Sans',
            'palette' => 'formal-monochrome',
            'design_tokens' => [
                'tone' => 'formal',
                'typography' => ['pairing_label' => 'Open Sans / Roboto'],
                'palette' => ['name' => 'Formal Monochrome', 'primary' => '#194688', 'secondary' => '#377ADA'],
                'cover' => ['composition' => 'diagonal'],
                'rationale' => 'Formal tone for a business proposal.',
            ],
            'provenance' => ['source' => 'generated', 'generator' => 'design-engine/1'],
        ]);
        $this->assertSame('des-00001', $chunk['id']);
        $this->assertSame('design', $chunk['kind']);
        $this->assertStringContainsString('formal', strtolower($chunk['text']));
        $this->assertSame('generated', $chunk['metadata']['source']);
        $this->assertGreaterThan(10, count(RagChunkBuilder::catalogChunks()));
    }

    public function test_indexer_without_key_stores_keyword_mode(): void
    {
        $dir = $this->tmp.'/data';
        mkdir($dir);
        file_put_contents($dir.'/designs-generated-10000.jsonl', json_encode([
            'id' => 'des-1', 'name' => 'Test', 'category' => 'report', 'template_id' => 'monograph',
            'cover_style' => 'x', 'accent' => '#111111', 'secondary' => '#222222', 'typography' => 'T',
            'palette' => 'p', 'design_tokens' => ['tone' => 'formal', 'typography' => ['pairing_label' => 'A / B'],
            'palette' => ['name' => 'P', 'primary' => '#111111', 'secondary' => '#222222'],
            'cover' => ['composition' => 'diagonal'], 'rationale' => 'r'],
            'provenance' => ['source' => 'generated'],
        ])."\n");
        file_put_contents($dir.'/designs-source-collected.jsonl', '');
        $summary = RagIndexer::index($this->store(), new RagEmbedder(new LlmAdapter(null, null, null)), $dir);
        $this->assertSame('keyword', $summary['mode']);
        $this->assertSame(0, $summary['embedded']);
        $this->assertGreaterThan(1, $summary['records']); // design + catalog chunks
    }

    public function test_retriever_ranks_by_cosine_and_respects_threshold(): void
    {
        $store = $this->store();
        $store->put('des-a', 'design', 'formal diagonal cover', [1.0, 0.0, 0.0], ['source' => 'generated']);
        $store->put('des-b', 'design', 'creative wave cover', [0.0, 1.0, 0.0], ['source' => 'generated']);
        $store->put('des-c', 'design', 'formal geometric cover', [0.9, 0.1, 0.0], ['source' => 'generated']);
        // Faked embedding HTTP: the query embeds as [1, 0, 0].
        $fetcher = fn (string $endpoint, array $payload): string => json_encode([
            'embeddings' => [['values' => [1.0, 0.0, 0.0]]],
        ]);
        $embedder = new RagEmbedder(new LlmAdapter(null, 'test-key', null, $fetcher));
        $res = (new RagRetriever())->retrieve($store, $embedder, 'formal business report design');
        $this->assertSame('ml', $res['mode']);
        $this->assertSame('des-a', $res['items'][0]['id']);
        $this->assertSame(1.0, $res['items'][0]['score']);
        $ids = array_column($res['items'], 'id');
        $this->assertNotContains('des-b', $ids); // cosine 0 < threshold
        $this->assertContains('des-c', $ids);
    }

    public function test_retriever_falls_back_to_keyword_and_labels_it(): void
    {
        $store = $this->store();
        $store->put('des-a', 'design', 'formal diagonal cover for business reports', null, ['source' => 'generated']);
        $store->put('des-b', 'design', 'creative wave cover for social media', null, ['source' => 'generated']);
        $res = (new RagRetriever())->retrieve($store, new RagEmbedder(new LlmAdapter(null, null, null)), 'formal business report');
        $this->assertSame('keyword', $res['mode']);
        $this->assertSame('des-a', $res['items'][0]['id']);
    }

    public function test_retriever_boosts_previously_approved_designs(): void
    {
        $store = $this->store();
        // Query embeds as [1,0,0]. des-a scores 0.92, des-b 0.98 — without
        // the boost des-b would win; the +0.1 approval boost puts des-a first.
        $store->put('des-a', 'design', 'formal diagonal cover', [0.92, 0.39, 0.0], ['source' => 'generated']);
        $store->put('des-b', 'design', 'formal diagonal cover', [0.98, 0.199, 0.0], ['source' => 'generated']);
        $store->recordFeedback('design_applied', 'des-a', []);
        $fetcher = fn (): string => json_encode(['embeddings' => [['values' => [1.0, 0.0, 0.0]]]]);
        $embedder = new RagEmbedder(new LlmAdapter(null, 'test-key', null, $fetcher));
        $res = (new RagRetriever())->retrieve($store, $embedder, 'formal design');
        $this->assertSame('des-a', $res['items'][0]['id']);
        $this->assertTrue($res['items'][0]['boosted']);
        $this->assertSame(1.0, $res['items'][0]['score']); // 0.92 + 0.1, capped
    }

    public function test_retriever_returns_none_when_index_empty(): void
    {
        $res = (new RagRetriever())->retrieve($this->store(), new RagEmbedder(new LlmAdapter(null, null, null)), 'anything');
        $this->assertSame('none', $res['mode']);
        $this->assertSame([], $res['items']);
    }

    public function test_keyword_score_and_cosine_helpers(): void
    {
        $this->assertEqualsWithDelta(1.0, RagRetriever::cosine([1, 0], [1, 0]), 0.001);
        $this->assertEqualsWithDelta(0.0, RagRetriever::cosine([1, 0], [0, 1]), 0.001);
        $this->assertGreaterThan(0.5, RagRetriever::keywordScore('formal report', 'Formal diagonal cover for business reports'));
        $this->assertSame(0.0, RagRetriever::keywordScore('zzzqqq', 'formal diagonal'));
    }
}
