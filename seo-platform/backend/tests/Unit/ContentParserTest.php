<?php

namespace Tests\Unit;

use App\Support\ContentParser;
use PHPUnit\Framework\TestCase;

class ContentParserTest extends TestCase
{
    private ContentParser $parser;

    protected function setUp(): void
    {
        $this->parser = new ContentParser;
    }

    public function test_paragraphs_are_split_on_blank_lines(): void
    {
        $blocks = $this->parser->parse("First line\nsame paragraph\n\nSecond paragraph");

        $this->assertCount(2, $blocks);
        $this->assertSame('First line<br>same paragraph', $blocks[0]['html']);
    }

    public function test_html_is_escaped_before_inline_formatting(): void
    {
        $blocks = $this->parser->parse('<script>alert(1)</script> **bold** and *italic*');

        $html = $blocks[0]['html'];
        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
        $this->assertStringContainsString('<strong>bold</strong>', $html);
        $this->assertStringContainsString('<em>italic</em>', $html);
    }

    public function test_lists_subheadings_and_quotes(): void
    {
        $blocks = $this->parser->parse("## Scope\n- One\n- Two\n\n1. First\n2. Second\n\n> Quoted\n> -- Author");

        $this->assertSame(['subheading', 'list', 'list', 'quote'], array_column($blocks, 'type'));
        $this->assertFalse($blocks[1]['ordered']);
        $this->assertSame(['One', 'Two'], $blocks[1]['items']);
        $this->assertTrue($blocks[2]['ordered']);
        $this->assertSame('Author', $blocks[3]['cite']);
    }

    public function test_tables_detect_numeric_columns(): void
    {
        $blocks = $this->parser->parse("| Item | Cost |\n|---|---|\n| Design | $1,200 |\n| **Total** | **$1,200** |");

        $this->assertSame('table', $blocks[0]['type']);
        $this->assertSame(['Item', 'Cost'], $blocks[0]['head']);
        $this->assertCount(2, $blocks[0]['rows']);
        $this->assertSame([0 => false, 1 => true], $blocks[0]['numeric']);
    }

    public function test_fenced_kpis_chart_timeline_and_callout(): void
    {
        $text = "::: kpis\n42% | Growth | YoY\n:::\n\n::: chart Traffic\nJan | 100\nFeb | 50\n:::\n\n"
            ."::: timeline\nWeek 1 | Kickoff | Workshop\n:::\n\n::: warning Heads up\nCheck this.\n:::\n\n[page-break]";

        $blocks = $this->parser->parse($text);

        $this->assertSame(['kpis', 'chart', 'timeline', 'callout', 'pagebreak'], array_column($blocks, 'type'));
        $this->assertSame('42%', $blocks[0]['items'][0]['value']);
        $this->assertSame('bar', $blocks[1]['chart']);
        $this->assertSame([100.0], $blocks[1]['rows'][0]['values']);
        $this->assertSame('Kickoff', $blocks[2]['items'][0]['title']);
        $this->assertSame('warning', $blocks[3]['tone']);
    }

    public function test_chart_types_series_and_units(): void
    {
        $blocks = $this->parser->parse("::: chart line Sessions\nJan | 1,200\n:::\n\n::: stacked\nMonth | Organic | Paid\nJan | $120 | $80\n:::\n\n::: donut\nA | 60%\nB | 40%\n:::");

        $this->assertSame(['line', 'stacked', 'donut'], array_column($blocks, 'chart'));
        $this->assertSame('Sessions', $blocks[0]['title']);
        $this->assertSame([1200.0], $blocks[0]['rows'][0]['values']);
        $this->assertSame(['Organic', 'Paid'], $blocks[1]['series']);
        $this->assertSame([120.0, 80.0], $blocks[1]['rows'][0]['values']);
        $this->assertSame('$', $blocks[1]['prefix']);
        $this->assertSame('%', $blocks[2]['suffix']);
    }

    public function test_unknown_fence_keeps_content(): void
    {
        $blocks = $this->parser->parse("::: mystery\nStill visible\n:::");

        $this->assertSame('group', $blocks[0]['type']);
        $this->assertSame('Still visible', $blocks[0]['blocks'][0]['html']);
    }
}
