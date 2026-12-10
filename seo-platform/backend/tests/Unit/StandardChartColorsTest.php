<?php

namespace Tests\Unit;

use App\Support\ChartBuilder;
use App\Support\ContentParser;
use App\Support\DesignEngine;
use App\Support\Palette;
use PHPUnit\Framework\TestCase;

/**
 * Standard chart colours — Johna's rule (2026-11-29): "Design jaisa
 * bhi ho, graph to basic colors ka hona chahiye" — whatever the
 * document design is, charts ALWAYS use the standard basic colours
 * (blue, green, yellow, orange, red, purple, teal, pink), never the
 * design palette, the accent, or a user-named chart palette. The
 * design palette still drives the cover, headings and tables.
 *
 * NOT RUN in this VM (no PHP/Composer here; first run on Johna's
 * machine/Docker: composer install && composer test). PHP syntax is
 * unlinted here.
 */
class StandardChartColorsTest extends TestCase
{
    public function test_standard_chart_colors_are_the_eight_basic_colours_in_order(): void
    {
        $this->assertSame([
            '#2563EB', // blue
            '#16A34A', // green
            '#EAB308', // yellow
            '#EA580C', // orange
            '#DC2626', // red
            '#7C3AED', // purple
            '#0D9488', // teal
            '#DB2777', // pink
        ], Palette::STANDARD_CHART_COLORS);
    }

    public function test_chart_colors_ignore_the_named_palette(): void
    {
        foreach (Palette::chartPaletteNames() as $name) {
            $this->assertSame(Palette::STANDARD_CHART_COLORS, Palette::chartColors($name, []), $name);
        }
        // Unknown names resolve to the standard list too.
        $this->assertSame(Palette::STANDARD_CHART_COLORS, Palette::chartColors('neon', []));
        $this->assertSame(Palette::STANDARD_CHART_COLORS, Palette::chartColors('brand', []));
        $this->assertSame(Palette::STANDARD_CHART_COLORS, Palette::chartColors('mono', []));
    }

    public function test_build_uses_standard_chart_colours_for_any_design(): void
    {
        // Luxury Gold accent and Minimal Gray accent: the design colours
        // follow the accent, the charts must not.
        $gold = Palette::build('#D97706', null, 'monograph', 'luxury_gold');
        $grey = Palette::build('#6B7280', null, 'gridline', 'minimal_gray');
        $this->assertSame(Palette::STANDARD_CHART_COLORS, $gold['chart']);
        $this->assertSame(Palette::STANDARD_CHART_COLORS, $grey['chart']);
        $this->assertSame('#D97706', $gold['accent']);
        $this->assertSame('#6B7280', $grey['accent']);
        $this->assertNotSame($gold['accent'], $grey['accent']);
        // …and for every template + named palette combination.
        foreach (['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas'] as $template) {
            foreach (Palette::chartPaletteNames() as $name) {
                $this->assertSame(
                    Palette::STANDARD_CHART_COLORS,
                    Palette::build('#C47A2C', '#1F3A5F', $template, $name)['chart'],
                    "{$template} / {$name}"
                );
            }
        }
    }

    public function test_design_engine_never_overrides_chart_colours(): void
    {
        foreach (['formal', 'modern', 'bold', 'elegant', 'minimal', 'creative'] as $tone) {
            $spec = DesignEngine::designDocument(['category' => 'proposal', 'tone' => $tone, 'seed' => "std-{$tone}"]);
            $this->assertSame(Palette::STANDARD_CHART_COLORS, $spec['palette']['chart'], $tone);
            $this->assertSame('standard', $spec['components']['chart_palette'], $tone);
        }
        // Luxury Gold and Minimal Gray accents steer the design palette…
        $gold = DesignEngine::designDocument(['category' => 'report', 'tone' => 'elegant', 'accent' => '#D97706', 'seed' => 'gold']);
        $grey = DesignEngine::designDocument(['category' => 'report', 'tone' => 'minimal', 'accent' => '#6B7280', 'seed' => 'grey']);
        $this->assertNotSame($gold['palette']['primary'], $grey['palette']['primary']);
        // …but both chart in the standard basic colours.
        $this->assertSame(Palette::STANDARD_CHART_COLORS, $gold['palette']['chart']);
        $this->assertSame(Palette::STANDARD_CHART_COLORS, $grey['palette']['chart']);
    }

    public function test_chart_builder_cycles_the_standard_colours(): void
    {
        $ctx = ['width' => 172, 'colors' => Palette::build('#D97706', null, 'monograph', 'luxury_gold'), 'template' => 'monograph', 'landscape' => false];
        // Pie with 5 slices: legend colours are the first 5 standard colours.
        $pie = (new ContentParser)->parse("::: pie\nA | 10\nB | 20\nC | 30\nD | 5\nE | 15\n:::")[0];
        $view = (new ChartBuilder)->build($pie, $ctx);
        $this->assertSame(['#2563EB', '#16A34A', '#EAB308', '#EA580C', '#DC2626'], array_column($view['legend'], 'color'));

        // Gauge with 4 scores: one standard colour per score, in order.
        // (Gauge items carry no 'color' key — the colour is the value
        // arc inside each item's SVG.)
        $gauge = (new ContentParser)->parse("::: gauge\nPerformance | 64\nAccessibility | 88\nBest practices | 92\nSEO | 79\n:::")[0];
        $view = (new ChartBuilder)->build($gauge, $ctx);
        $expected = ['#2563EB', '#16A34A', '#EAB308', '#EA580C'];
        foreach ($view['items'] as $i => $item) {
            // The SVG is embedded as a base64 data URI, so decode it before looking for the colour.
            $svg = str_starts_with($item['svg'], 'data:image/svg+xml;base64,') ? base64_decode(substr($item['svg'], 26)) : $item['svg'];
            $this->assertStringContainsString($expected[$i], $svg, "gauge item {$i} should use {$expected[$i]}");
        }

        // 10 slices cycle back to the start of the standard list.
        $rows = implode("\n", array_map(fn ($i) => "S{$i} | ".($i + 1), range(1, 10)));
        $many = (new ContentParser)->parse("::: pie\n{$rows}\n:::")[0];
        $view = (new ChartBuilder)->build($many, $ctx);
        $colors = array_column($view['legend'], 'color');
        $this->assertCount(10, $colors);
        $this->assertSame('#2563EB', $colors[8]);
        $this->assertSame('#16A34A', $colors[9]);
    }
}
