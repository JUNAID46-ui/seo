<?php

namespace Tests\Unit;

use App\Support\ChartBuilder;
use App\Support\ContentParser;
use App\Support\CoverArt;
use App\Support\Palette;
use PHPUnit\Framework\TestCase;

class VisualEngineTest extends TestCase
{
    public function test_every_cover_style_produces_valid_svg_for_every_orientation(): void
    {
        $colors = Palette::build('#4568F5', null, 'atelier');
        $this->assertCount(158, CoverArt::catalogue());
        foreach (array_merge(array_column(CoverArt::catalogue(), 'id'), array_keys(CoverArt::LEGACY)) as $style) {
            foreach ([[210, 297], [297, 210]] as [$w, $h]) {
                $cover = (new CoverArt)->build($style, $w, $h, $colors, '2026');
                $this->assertStringStartsWith('data:image/svg+xml;base64,', $cover['svg']);
                $xml = simplexml_load_string($cover['svg_raw']);
                $this->assertNotFalse($xml, "$style svg is not valid XML");
                $this->assertSame("0 0 {$this->n($w)} {$this->n($h)}", (string) $xml['viewBox']);
                $this->assertContains($cover['layout']['title_tone'], ['light', 'dark']);
                $this->assertGreaterThan(0, $cover['layout']['title_top']);
                $this->assertLessThan(1, $cover['layout']['title_top']);
            }
        }
    }

    public function test_every_chart_type_builds_a_view(): void
    {
        $parser = new ContentParser;
        $builder = new ChartBuilder;
        $ctx = ['width' => 172, 'colors' => Palette::build('#16866A', null, 'atelier', 'vivid'), 'template' => 'atelier', 'landscape' => false];

        $this->assertCount(31, ChartBuilder::TYPES);
        $samples = [
            'gantt' => "Task | Start | End\nOne | 2026-01-05 | 2026-02-01\nTwo | 2026-01-20 | 2026-03-01",
            'sankey' => "A | B | 10\nA | C | 5\nB | D | 8",
            'hierarchy' => "Name | Reports to | Role\nAna | | CEO\nBo | Ana | CTO\nCy | Ana | CFO",
            'sunburst' => "X > a | 10\nX > b | 5\nY > c | 8",
            'map' => "United States | 40\nEurope | 20\nNowhere | 1",
            'candlestick' => "Mon | 10 | 12 | 9 | 11\nTue | 11 | 13 | 10 | 10",
            'boxplot' => "A | 1 | 2 | 3 | 4 | 5\nB | 2 | 3 | 4 | 6 | 9",
            'waterfall' => "Start | 100\nCost | -30\nTotal | =",
        ];
        foreach (array_keys(ChartBuilder::TYPES) as $type) {
            $data = $samples[$type] ?? "Label | Series A | Series B\nOne | 40 | 10\nTwo | 60 | 30\nThree | 20 | 50";
            $block = $parser->parse("::: $type Test\n$data\n:::")[0];
            $view = $builder->build($block, $ctx);
            $this->assertNotEmpty($view['kind'], $type);
            if ($view['kind'] === 'canvas') {
                $this->assertNotEmpty($view['labels'] ?: ($view['side_legend'] ?? $view['legend_override'] ?? []), "$type has no labels or legend");
                $this->assertGreaterThan(0, $view['h'], $type);
            }
            if (isset($view['svg'])) {
                $this->assertNotFalse(simplexml_load_string(base64_decode(substr($view['svg'], 26))), "$type svg invalid");
            }
        }
    }

    public function test_axis_scale_is_nice_and_covers_the_data(): void
    {
        $block = (new ContentParser)->parse("::: column\nA | 47\nB | 183\n:::")[0];
        $view = (new ChartBuilder)->build($block, ['width' => 172, 'colors' => Palette::build('#4568F5', null, 'atelier'), 'template' => 'atelier', 'landscape' => false]);

        $this->assertSame(['0', '50', '100', '150', '200'], array_column($view['ticks'], 'label'));
    }

    public function test_palette_generates_secondary_and_chart_colours(): void
    {
        $c = Palette::build('#4568F5', null, 'atelier', 'brand');
        $this->assertMatchesRegularExpression('/^#[0-9A-F]{6}$/', $c['secondary']);
        $this->assertNotSame($c['accent'], $c['secondary']);
        $this->assertSame(Palette::STANDARD_CHART_COLORS, $c['chart']);

        // Johna's rule (2026-11-29): charts ALWAYS use the standard basic
        // colours, whatever the design, the accent or the named palette.
        // Every palette name — brand, mono, vivid, every reference
        // palette — resolves to the same list.
        foreach (Palette::chartPaletteNames() as $name) {
            $this->assertSame(Palette::STANDARD_CHART_COLORS, Palette::build('#C47A2C', '#1F3A5F', 'signal', $name)['chart'], $name);
        }
        $this->assertSame('#1F3A5F', Palette::build('#C47A2C', '#1f3a5f', 'signal')['secondary']);
    }

    private function n(float $v): string
    {
        return rtrim(rtrim(number_format($v, 2, '.', ''), '0'), '.');
    }
}
