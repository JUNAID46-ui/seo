<?php

namespace App\Support;

/**
 * Builds chart geometry. Shapes are SVG (crisp vector in the PDF); every label,
 * value and legend is HTML so it uses the document fonts. All sizes are in mm.
 *
 * The 30 chart types in Johna's design references (2026-11-29,
 * "30+ Graph & Chart Types") all map onto TYPES below — the chatbot
 * (AiDocumentParser::CHART_TYPES / frontend aiChat.js CHART_TYPES) listens
 * for the image names and returns the matching id:
 *   Bar→bar, Column→column, Line→line, Area→area, Pie→pie, Doughnut→donut,
 *   Scatter→scatter, Bubble→bubble, Radar→radar, Polar→polar,
 *   Stacked Bar→stackedbar, Stacked Column→stacked, 100% Stacked→percent,
 *   Combo→combo, Gantt→gantt, Funnel→funnel, Pyramid→pyramid,
 *   Donut Progress→ring, Gauge→gauge, Thermometer→thermometer, Map→map,
 *   Hierarchy→hierarchy, Tree Map→treemap, Waterfall→waterfall,
 *   Candlestick→candlestick, Box Plot→boxplot, Table Chart→heatmap
 *   (Table heatmap, plus the native markdown tables in every section),
 *   Bullet Chart→bullet, Sankey→sankey, Sunburst→sunburst.
 * The 31st type, 'progress' (Progress bars), is an extra the images do
 * not list. No chart type was copied from Canva or any other platform.
 */
final class ChartBuilder
{
    use ChartKit;

    public const TYPES = [
        'bar' => 'Horizontal bars', 'column' => 'Columns', 'stacked' => 'Stacked columns', 'stackedbar' => 'Stacked bars',
        'percent' => '100% stacked', 'line' => 'Line', 'area' => 'Area', 'combo' => 'Combo (columns + line)',
        'pie' => 'Pie', 'donut' => 'Doughnut', 'ring' => 'Donut progress', 'polar' => 'Polar area', 'radar' => 'Radar',
        'scatter' => 'Scatter plot', 'bubble' => 'Bubble', 'gantt' => 'Gantt', 'funnel' => 'Funnel', 'pyramid' => 'Pyramid',
        'gauge' => 'Gauge', 'thermometer' => 'Thermometer', 'progress' => 'Progress bars', 'bullet' => 'Bullet',
        'map' => 'World map', 'hierarchy' => 'Hierarchy', 'treemap' => 'Tree map', 'waterfall' => 'Waterfall',
        'candlestick' => 'Candlestick', 'boxplot' => 'Box plot', 'heatmap' => 'Table heatmap', 'sankey' => 'Sankey',
        'sunburst' => 'Sunburst',
    ];

    /** Fence keywords accepted by the parser, mapped to chart types. */
    public const ALIASES = [
        'bar' => 'bar', 'bars' => 'bar', 'column' => 'column', 'columns' => 'column', 'stacked' => 'stacked',
        'stackedbar' => 'stackedbar', 'percent' => 'percent', 'line' => 'line', 'area' => 'area', 'combo' => 'combo',
        'pie' => 'pie', 'donut' => 'donut', 'doughnut' => 'donut', 'ring' => 'ring', 'polar' => 'polar', 'radar' => 'radar',
        'scatter' => 'scatter', 'bubble' => 'bubble', 'gantt' => 'gantt', 'funnel' => 'funnel', 'pyramid' => 'pyramid',
        'progress' => 'progress', 'gauge' => 'gauge', 'gauges' => 'gauge', 'thermometer' => 'thermometer', 'bullet' => 'bullet',
        'map' => 'map', 'hierarchy' => 'hierarchy', 'org' => 'hierarchy', 'treemap' => 'treemap', 'waterfall' => 'waterfall',
        'candlestick' => 'candlestick', 'boxplot' => 'boxplot', 'heatmap' => 'heatmap', 'sankey' => 'sankey', 'sunburst' => 'sunburst',
    ];

    /** Charts whose rows hold words (names, dates, links), not just numbers. */
    public const TEXT_TYPES = ['hierarchy', 'sankey', 'gantt', 'sunburst'];

    private const AXIS = 13.0;

    /** Walk parsed blocks (including callouts and groups) and attach chart views. */
    public function enrich(array $blocks, array $ctx): array
    {
        foreach ($blocks as &$block) {
            if ($block['type'] === 'chart') {
                $block['view'] = $this->build($block, $ctx);
            } elseif (isset($block['blocks'])) {
                $block['blocks'] = $this->enrich($block['blocks'], $ctx);
            }
        }

        return $blocks;
    }

    public function build(array $chart, array $ctx): array
    {
        $colors = $ctx['colors']['chart'];
        $width = max(80.0, (float) $ctx['width'] - 10.4); // chart box padding
        $seriesCount = max(1, count($chart['series']), max(array_map(fn ($r) => count($r['values']), $chart['rows'])));
        $series = [];
        for ($i = 0; $i < $seriesCount; $i++) {
            $series[] = ['name' => $chart['series'][$i] ?? null, 'color' => $colors[$i % count($colors)]];
        }

        if ($chart['chart'] === 'percent') {
            $chart = $this->normalise($chart);
        }

        return match ($chart['chart']) {
            'column', 'stacked', 'line', 'area', 'percent' => $this->cartesian($chart, $series, $width, $ctx),
            'pie', 'donut' => $this->pie($chart, $colors, $ctx),
            'gauge' => $this->gauges($chart, $colors, $ctx),
            'progress' => $this->progress($chart, $colors),
            'bar' => $this->bars($chart, $series),
            default => (new AdvancedCharts)->build($chart, $series, $width, $ctx),
        };
    }

    /** 100% stacked: every row becomes shares of its own total. */
    private function normalise(array $chart): array
    {
        foreach ($chart['rows'] as &$row) {
            $sum = array_sum($row['values']) ?: 1;
            $row['values'] = array_map(fn ($v) => $v / $sum * 100, $row['values']);
        }
        $chart['prefix'] = '';
        $chart['suffix'] = '%';

        return $chart;
    }

    // ----------------------------------------------------------- bars / progress

    private function bars(array $chart, array $series): array
    {
        $max = max(1e-9, ...array_merge(...array_map(fn ($r) => $r['values'] ?: [0], $chart['rows'])));
        $rows = array_map(fn ($r) => [
            'label' => $r['label'],
            'bars' => array_map(fn ($v, $i) => [
                'percent' => round($v / $max * 100, 2), 'display' => $r['display'][$i] ?? '', 'color' => $series[$i]['color'],
            ], $r['values'], array_keys($r['values'])),
        ], $chart['rows']);

        return ['kind' => 'bar', 'rows' => $rows, 'legend' => $this->legend($series)];
    }

    private function progress(array $chart, array $colors): array
    {
        $items = array_map(function ($r, $i) use ($colors) {
            [$pct, $target] = $this->ratio($r);

            return ['label' => $r['label'], 'display' => $r['display'][0] ?? '', 'target' => $target,
                'percent' => $pct, 'color' => $colors[$i % count($colors)]];
        }, $chart['rows'], array_keys($chart['rows']));

        return ['kind' => 'progress', 'items' => $items];
    }

    // ------------------------------------------------------------------ gauges

    private function gauges(array $chart, array $colors, array $ctx): array
    {
        $items = [];
        foreach (array_slice($chart['rows'], 0, 4) as $i => $r) {
            [$pct] = $this->ratio($r);
            $w = 44.0;
            $h = 25.0;
            $cx = $w / 2;
            $cy = 22.0;
            $rad = 17.0;
            $stroke = 6.0;
            $track = sprintf('<path d="M %s %s A %s %s 0 0 1 %s %s" fill="none" stroke="%s" stroke-width="%s"/>',
                $this->n($cx - $rad), $this->n($cy), $this->n($rad), $this->n($rad), $this->n($cx + $rad), $this->n($cy),
                $ctx['colors']['accent_tint'], $this->n($stroke));
            $value = '';
            if ($pct > 0.5) {
                $theta = deg2rad(180 - 180 * min(100, $pct) / 100);
                $value = sprintf('<path d="M %s %s A %s %s 0 0 1 %s %s" fill="none" stroke="%s" stroke-width="%s"/>',
                    $this->n($cx - $rad), $this->n($cy), $this->n($rad), $this->n($rad),
                    $this->n($cx + $rad * cos($theta)), $this->n($cy - $rad * sin($theta)),
                    $colors[$i % count($colors)], $this->n($stroke));
            }
            $items[] = ['svg' => $this->svg($w, $h, $track.$value), 'w' => $w, 'h' => $h, 'label' => $r['label'],
                'display' => $r['display'][0] ?? '', 'percent' => round($pct)];
        }

        return ['kind' => 'gauge', 'items' => $items];
    }

    // -------------------------------------------------------------- pie / donut

    private function pie(array $chart, array $colors, array $ctx): array
    {
        $size = $ctx['landscape'] ? 52.0 : 56.0;
        $c = $size / 2;
        $r = $c - 0.8;
        $rows = array_values(array_filter($chart['rows'], fn ($row) => ($row['values'][0] ?? 0) > 0));
        $total = array_sum(array_map(fn ($row) => $row['values'][0], $rows));
        $bg = $ctx['template'] === 'canvas' ? $ctx['colors']['accent_tint'] : '#FFFFFF';
        $parts = [];
        $legend = [];
        $angle = -90.0;

        foreach ($rows as $i => $row) {
            $color = $colors[$i % count($colors)];
            $share = $total > 0 ? $row['values'][0] / $total : 0;
            $legend[] = ['color' => $color, 'label' => $row['label'], 'display' => $row['display'][0] ?? '',
                'percent' => $this->pct($share * 100)];
            if ($share >= 0.9999) {
                $parts[] = sprintf('<circle cx="%1$s" cy="%1$s" r="%2$s" fill="%3$s"/>', $this->n($c), $this->n($r), $color);
                continue;
            }
            $sweep = $share * 360;
            $a1 = deg2rad($angle);
            $a2 = deg2rad($angle + $sweep);
            $parts[] = sprintf('<path d="M %1$s %1$s L %2$s %3$s A %4$s %4$s 0 %5$d 1 %6$s %7$s Z" fill="%8$s" stroke="%9$s" stroke-width="0.6"/>',
                $this->n($c), $this->n($c + $r * cos($a1)), $this->n($c + $r * sin($a1)), $this->n($r),
                $sweep > 180 ? 1 : 0, $this->n($c + $r * cos($a2)), $this->n($c + $r * sin($a2)), $color, $bg);
            $angle += $sweep;
        }
        $donut = $chart['chart'] === 'donut';
        if ($donut) {
            $parts[] = sprintf('<circle cx="%1$s" cy="%1$s" r="%2$s" fill="%3$s"/>', $this->n($c), $this->n($r * 0.62), $bg);
        }

        // Percentage data: the hole shows the largest share. Other data: the total.
        $isShare = $chart['suffix'] === '%';
        $lead = $legend ? array_reduce($legend, fn ($a, $b) => ($a === null || (float) $b['percent'] > (float) $a['percent']) ? $b : $a) : null;

        return [
            'kind' => 'pie', 'donut' => $donut, 'svg' => $this->svg($size, $size, implode('', $parts)), 'size' => $size,
            'legend' => $legend, 'show_values' => ! $isShare,
            'center' => $isShare && $lead ? $lead['percent'] : $chart['prefix'].$this->compact($total, $total).$chart['suffix'],
            'center_caption' => $isShare && $lead ? $lead['label'] : 'Total',
        ];
    }

    // ---------------------------------------------- column / stacked / line / area

    private function cartesian(array $chart, array $series, float $width, array $ctx): array
    {
        $type = $chart['chart'];
        $rows = $chart['rows'];
        $n = count($rows);
        $plotW = $width - self::AXIS;
        $plotH = $ctx['landscape'] ? 48.0 : 56.0;
        $pad = 4.0;
        $stacked = $type === 'stacked' || $type === 'percent';
        $sCount = count($series);

        $max = 0.0;
        foreach ($rows as $r) {
            $max = max($max, $stacked ? array_sum($r['values']) : max($r['values'] ?: [0]));
        }
        [$top, $step] = $type === 'percent' ? [100.0, 25.0] : $this->scale($max);
        $y = fn (float $v) => $pad + (1 - $v / $top) * ($plotH - $pad);
        $band = $plotW / max(1, $n);
        $parts = [];
        $ticks = [];

        for ($t = 0; $t <= 4; $t++) {
            $v = $step * $t;
            $yy = $y($v);
            $parts[] = $t === 0
                ? sprintf('<line x1="0" y1="%1$s" x2="%2$s" y2="%1$s" stroke="#B9C0CB" stroke-width="0.35"/>', $this->n($yy), $this->n($plotW))
                : sprintf('<line x1="0" y1="%1$s" x2="%2$s" y2="%1$s" stroke="#E3E6EB" stroke-width="0.25" stroke-dasharray="1.2,1.2"/>', $this->n($yy), $this->n($plotW));
            $ticks[] = ['top' => round($yy - 1.6, 2), 'label' => $chart['prefix'].$this->compact($v, $top).$chart['suffix']];
        }

        $labels = [];
        if ($type === 'column' || $stacked) {
            $group = min($band * 0.7, $stacked ? 18 : 10 * $sCount + 4);
            $barW = $stacked ? $group : ($group - ($sCount - 1) * 0.8) / $sCount;
            foreach ($rows as $i => $r) {
                $x0 = $band * $i + ($band - $group) / 2;
                $acc = 0.0;
                foreach ($series as $s => $meta) {
                    $v = $r['values'][$s] ?? 0.0;
                    if ($stacked) {
                        $yTop = $y($acc + $v);
                        $hgt = $y($acc) - $yTop;
                        if ($hgt > 0.05) {
                            $parts[] = sprintf('<rect x="%s" y="%s" width="%s" height="%s" fill="%s"/>',
                                $this->n($x0), $this->n($yTop), $this->n($barW), $this->n($hgt), $meta['color']);
                        }
                        $acc += $v;
                    } else {
                        $x = $x0 + $s * ($barW + 0.8);
                        $parts[] = $this->column($x, $y($v), $barW, $y(0), $meta['color']);
                    }
                }
                if (($sCount === 1 || $stacked) && $type !== 'percent') {
                    $total = $stacked ? $acc : ($r['values'][0] ?? 0);
                    $labels[] = ['left' => round(self::AXIS + $band * $i, 2), 'width' => round($band, 2), 'top' => round($y($total) - 4.6, 2),
                        'text' => $stacked ? $chart['prefix'].$this->compact($total, $top).$chart['suffix'] : ($r['display'][0] ?? '')];
                }
            }
        } else {
            foreach (array_reverse(array_keys($series)) as $s) {
                $points = [];
                foreach ($rows as $i => $r) {
                    $points[] = [$band * ($i + 0.5), $y($r['values'][$s] ?? 0.0)];
                }
                $line = implode(' ', array_map(fn ($p) => $this->n($p[0]).','.$this->n($p[1]), $points));
                $color = $series[$s]['color'];
                if ($type === 'area') {
                    $first = $points[0];
                    $last = end($points);
                    $parts[] = sprintf('<polygon points="%s,%s %s %s,%s" fill="%s" fill-opacity="%s"/>',
                        $this->n($first[0]), $this->n($y(0)), $line, $this->n($last[0]), $this->n($y(0)), $color, $sCount > 1 ? '0.22' : '0.18');
                }
                $parts[] = sprintf('<polyline points="%s" fill="none" stroke="%s" stroke-width="0.9" stroke-linejoin="round" stroke-linecap="round"/>', $line, $color);
                if ($n <= 24) {
                    foreach ($points as $p) {
                        $parts[] = sprintf('<circle cx="%s" cy="%s" r="1.05" fill="#FFFFFF" stroke="%s" stroke-width="0.6"/>', $this->n($p[0]), $this->n($p[1]), $color);
                    }
                }
            }
            if ($sCount === 1 && $n <= 16) {
                foreach ($rows as $i => $r) {
                    $labels[] = ['left' => round(self::AXIS + $band * $i, 2), 'width' => round($band, 2),
                        'top' => round($y($r['values'][0] ?? 0) - 5.4, 2), 'text' => $r['display'][0] ?? ''];
                }
            }
        }

        return [
            'kind' => 'cartesian', 'svg' => $this->svg($plotW, $plotH, implode('', $parts)), 'plot_w' => round($plotW, 2),
            'plot_h' => $plotH, 'axis' => self::AXIS, 'ticks' => $ticks, 'values' => $labels,
            'categories' => array_column($rows, 'label'), 'legend' => $sCount > 1 ? $this->legend($series) : [],
            'dense' => $n > 8,
        ];
    }
}
