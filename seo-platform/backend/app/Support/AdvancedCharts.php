<?php

namespace App\Support;

/**
 * The extended chart library. Every chart returns a "canvas" view:
 *   svg    shapes (data URI), drawn at w x h millimetres
 *   labels HTML labels positioned over the SVG in mm: x, y (top), w, t (safe HTML), a (align), c (class)
 *   legend optional colour legend, table optional rows shown under the chart
 *
 * Label text is either parser output (already escaped) or produced here with e().
 */
final class AdvancedCharts
{
    use ChartKit;

    private array $parts = [];

    private array $labels = [];

    private array $pal = [];

    private array $colors = [];

    public function build(array $chart, array $series, float $width, array $ctx): array
    {
        $this->parts = [];
        $this->labels = [];
        $this->pal = $ctx['colors']['chart'];
        $this->colors = $ctx['colors'];
        $method = 'draw'.ucfirst($chart['chart']);
        $view = $this->{$method}($chart, $series, $width, $ctx);
        if (($view['kind'] ?? 'canvas') !== 'canvas') {
            return $view;
        }

        return $view + [
            'kind' => 'canvas',
            'svg' => $this->svg($view['w'], $view['h'], implode('', $this->parts)),
            'labels' => $this->labels,
            'legend' => [],
            'table' => [],
        ];
    }

    // ============================================================ XY charts

    private function drawScatter(array $chart, array $series, float $width, array $ctx, bool $bubble = false): array
    {
        $rows = $chart['rows'];
        $xs = array_map(fn ($r) => $r['signed'][0] ?? 0, $rows);
        $ys = array_map(fn ($r) => $r['signed'][1] ?? 0, $rows);
        $sizes = array_map(fn ($r) => abs($r['signed'][2] ?? 1), $rows);
        [$x0, $x1, $xStep] = $this->niceRange(min(0, min($xs)), max($xs));
        [$y0, $y1, $yStep] = $this->niceRange(min(0, min($ys)), max($ys));
        $axis = 13.0;
        $h = $ctx['landscape'] ? 56.0 : 64.0;
        $pw = $width - $axis - 2;
        $ph = $h - 8;
        $X = fn ($v) => $axis + ($v - $x0) / ($x1 - $x0) * $pw;
        $Y = fn ($v) => 2 + (1 - ($v - $y0) / ($y1 - $y0)) * ($ph - 2);
        $this->grid($axis, $pw, $Y, $y0, $y1, $yStep, $chart);
        for ($v = $x0; $v <= $x1 + 1e-9; $v += $xStep) {
            $this->line($X($v), 2, $X($v), $ph, '#EEF0F3', 0.25);
            $this->label($X($v) - 10, $ph + 1.2, 20, e($this->compact($v, $x1)), 'center', 'cl-axis');
        }
        $maxSize = max($sizes) ?: 1;
        foreach ($rows as $i => $r) {
            $cx = $X($xs[$i]);
            $cy = $Y($ys[$i]);
            $color = $this->color($this->pal, $bubble ? $i : 0);
            if ($bubble) {
                $rad = 2 + 9 * sqrt($sizes[$i] / $maxSize);
                $this->circle($cx, $cy, $rad, $color, 0.72);
                if (count($rows) <= 16) {
                    $this->label($cx - 14, $cy - 1.6, 28, $r['label'], 'center', $rad > 5 ? 'cl-inv' : 'cl-val');
                }
            } else {
                $this->circle($cx, $cy, 1.3, $color, 0.85);
                if (count($rows) <= 12) {
                    $this->label($cx + 1.8, $cy - 1.6, 30, $r['label'], 'left', 'cl');
                }
            }
        }
        $legend = [];
        if (isset($chart['series'][0], $chart['series'][1])) {
            $this->label($axis, $h - 2.6, $pw, $chart['series'][0].' &rarr;', 'right', 'cl-axis');
            $legend = [['color' => '#7A8291', 'label' => 'Vertical: '.$chart['series'][1]]];
        }

        return ['w' => $width, 'h' => $h, 'legend_override' => $legend];
    }

    private function drawBubble(array $chart, array $series, float $width, array $ctx): array
    {
        return $this->drawScatter($chart, $series, $width, $ctx, true);
    }

    private function drawCombo(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $n = count($rows);
        $axis = 13.0;
        $right = count($series) > 1 ? 13.0 : 0.0;
        $h = $ctx['landscape'] ? 52.0 : 60.0;
        $pw = $width - $axis - $right;
        $ph = $h - 8;
        [$top, $step] = $this->scale(max(array_map(fn ($r) => $r['values'][0] ?? 0, $rows)));
        [$top2, $step2] = $this->scale(max(1e-9, ...array_merge(...array_map(fn ($r) => array_slice($r['values'], 1) ?: [0], $rows))));
        $Y = fn ($v) => 3 + (1 - $v / $top) * ($ph - 3);
        $Y2 = fn ($v) => 3 + (1 - $v / $top2) * ($ph - 3);
        $this->grid($axis, $pw, $Y, 0, $top, $step, $chart);
        if ($right) {
            for ($t = 0; $t <= 4; $t++) {
                $this->label($axis + $pw + 1.5, $Y2($step2 * $t) - 1.6, $right - 2, e($this->compact($step2 * $t, $top2)), 'left', 'cl-axis');
            }
        }
        $band = $pw / max(1, $n);
        foreach ($rows as $i => $r) {
            $bw = min($band * 0.55, 14);
            $this->parts[] = $this->column($axis + $band * $i + ($band - $bw) / 2, $Y($r['values'][0] ?? 0), $bw, $Y(0), $series[0]['color']);
            $this->label($axis + $band * $i, $ph + 1.2, $band, $r['label'], 'center', 'cl-cat');
        }
        for ($s = 1; $s < count($series); $s++) {
            $pts = [];
            foreach ($rows as $i => $r) {
                $pts[] = [$axis + $band * ($i + 0.5), $Y2($r['values'][$s] ?? 0)];
            }
            $this->polyline($pts, $series[$s]['color'], 0.9);
            foreach ($pts as [$px, $py]) {
                $this->circle($px, $py, 1.1, '#FFFFFF');
                $this->ring($px, $py, 1.1, $series[$s]['color'], 0.6);
            }
        }

        return ['w' => $width, 'h' => $h, 'legend_override' => $this->legend($series)];
    }

    private function drawStackedbar(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $labelW = min(42.0, $width * 0.26);
        $valueW = 16.0;
        $bw = $width - $labelW - $valueW;
        $rowH = count($series) > 1 ? 8.0 : 7.0;
        $max = max(array_map(fn ($r) => array_sum($r['values']), $rows)) ?: 1;
        foreach ($rows as $i => $r) {
            $y = $i * $rowH;
            $x = $labelW;
            $this->label(0, $y + $rowH / 2 - 1.6, $labelW - 3, $r['label'], 'left', 'cl-cat');
            foreach ($series as $s => $meta) {
                $segment = ($r['values'][$s] ?? 0) / $max * $bw;
                if ($segment > 0.05) {
                    $this->rect($x, $y + 1.2, $segment, $rowH - 2.4, $meta['color']);
                    if ($segment > 9) {
                        $this->label($x, $y + $rowH / 2 - 1.6, $segment, $r['display'][$s] ?? '', 'center', 'cl-inv');
                    }
                }
                $x += $segment;
            }
            $this->label($x + 1.5, $y + $rowH / 2 - 1.6, $valueW, e($chart['prefix'].$this->compact(array_sum($r['values'])).$chart['suffix']), 'left', 'cl-val');
        }

        return ['w' => $width, 'h' => count($rows) * $rowH, 'legend_override' => $this->legend($series)];
    }

    // ===================================================== radial charts

    private function drawRadar(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $n = count($rows);
        $h = 72.0;
        $cx = $width / 2;
        $cy = $h / 2;
        $R = 27.0;
        [$top] = $this->scale(max(1e-9, ...array_merge(...array_map(fn ($r) => $r['values'] ?: [0], $rows))));
        $pt = fn ($i, $f) => [$cx + $R * $f * sin(2 * M_PI * $i / $n), $cy - $R * $f * cos(2 * M_PI * $i / $n)];
        for ($g = 1; $g <= 4; $g++) {
            $this->outline(array_map(fn ($i) => $pt($i, $g / 4), range(0, $n - 1)), '#DDE1E7', 0.3);
        }
        for ($i = 0; $i < $n; $i++) {
            [$ex, $ey] = $pt($i, 1);
            $this->line($cx, $cy, $ex, $ey, '#DDE1E7', 0.3);
            [$lx, $ly] = $pt($i, 1.16);
            $align = abs($lx - $cx) < 3 ? 'center' : ($lx > $cx ? 'left' : 'right');
            $this->label($align === 'right' ? $lx - 34 : ($align === 'center' ? $lx - 17 : $lx), $ly - 1.6, 34, $rows[$i]['label'], $align, 'cl-cat');
        }
        foreach ($series as $s => $meta) {
            $pts = array_map(fn ($i) => $pt($i, ($rows[$i]['values'][$s] ?? 0) / $top), range(0, $n - 1));
            $this->poly($pts, $meta['color'], 0.16);
            $this->outline($pts, $meta['color'], 0.8);
            foreach ($pts as [$px, $py]) {
                $this->circle($px, $py, 0.9, $meta['color']);
            }
        }

        return ['w' => $width, 'h' => $h, 'legend_override' => $this->legend($series)];
    }

    private function drawPolar(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = array_values(array_filter($chart['rows'], fn ($r) => ($r['values'][0] ?? 0) > 0));
        $size = 60.0;
        $c = $size / 2;
        $R = $c - 1;
        $max = max(array_map(fn ($r) => $r['values'][0], $rows)) ?: 1;
        $n = count($rows);
        for ($g = 1; $g <= 4; $g++) {
            $this->ring($c, $c, $R * $g / 4, '#E3E6EB', 0.3);
        }
        $legend = [];
        $total = array_sum(array_map(fn ($r) => $r['values'][0], $rows)) ?: 1;
        foreach ($rows as $i => $r) {
            $rad = $R * sqrt($r['values'][0] / $max); // area, not radius, is proportional to value
            $this->sector($c, $c, 0, $rad, -90 + 360 * $i / $n, -90 + 360 * ($i + 1) / $n, $this->color($this->pal, $i), 0.88);
            $legend[] = ['color' => $this->color($this->pal, $i), 'label' => $r['label'], 'display' => $r['display'][0] ?? '',
                'percent' => $this->pct($r['values'][0] / $total * 100)];
        }

        return ['w' => $size, 'h' => $size, 'side_legend' => $legend];
    }

    private function drawRing(array $chart, array $series, float $width, array $ctx): array
    {
        $items = array_slice($chart['rows'], 0, 4);
        $cell = $width / max(1, count($items));
        $d = min(34.0, $cell - 6);
        $h = $d + 10;
        foreach ($items as $i => $r) {
            [$pct] = $this->ratio($r);
            $cx = $cell * ($i + 0.5);
            $cy = $d / 2 + 1;
            $rad = $d / 2 - 2.5;
            $this->ring($cx, $cy, $rad, $this->colors['accent_tint'], 4.2);
            if ($pct >= 99.95) {
                $this->ring($cx, $cy, $rad, $this->color($this->pal, $i), 4.2);
            } elseif ($pct > 0.3) {
                $a2 = deg2rad(-90 + 3.6 * $pct);
                $this->parts[] = sprintf('<path d="M %s %s A %s %s 0 %d 1 %s %s" fill="none" stroke="%s" stroke-width="4.2"/>',
                    $this->n($cx), $this->n($cy - $rad), $this->n($rad), $this->n($rad), $pct > 50 ? 1 : 0,
                    $this->n($cx + $rad * cos($a2)), $this->n($cy + $rad * sin($a2)), $this->color($this->pal, $i));
            }
            $this->label($cx - $d / 2, $cy - 2.6, $d, e(round($pct).'%'), 'center', 'cl-big');
            $this->label($cx - $cell / 2, $d + 3, $cell, $r['label'], 'center', 'cl-cat');
        }

        return ['w' => $width, 'h' => $h];
    }

    private function drawSunburst(array $chart, array $series, float $width, array $ctx): array
    {
        $groups = [];
        foreach ($chart['rows'] as $r) {
            $path = array_map('trim', preg_split('/\s*(?:>|\/)\s*/', $r['raw'][0]));
            $value = (float) str_replace(',', '', preg_replace('/[^\d.,]/', '', $r['raw'][1] ?? '0'));
            if ($value <= 0) {
                continue;
            }
            $parent = $path[0];
            $groups[$parent]['total'] = ($groups[$parent]['total'] ?? 0) + $value;
            if (isset($path[1])) {
                $groups[$parent]['children'][$path[1]] = ($groups[$parent]['children'][$path[1]] ?? 0) + $value;
            }
        }
        $size = 64.0;
        $c = $size / 2;
        $total = array_sum(array_column($groups, 'total')) ?: 1;
        $angle = -90.0;
        $legend = [];
        $i = 0;
        foreach ($groups as $name => $g) {
            $color = $this->color($this->pal, $i++);
            $sweep = 360 * $g['total'] / $total;
            $this->sector($c, $c, 9, 19, $angle, $angle + $sweep, $color, 1, '#FFFFFF');
            $a = $angle;
            $j = 0;
            foreach ($g['children'] ?? [] as $child => $v) {
                $s = 360 * $v / $total;
                $this->sector($c, $c, 19.6, 30.5, $a, $a + $s, Palette::mix($color, '#FFFFFF', 0.2 + 0.14 * ($j++ % 4)), 1, '#FFFFFF');
                $a += $s;
            }
            $legend[] = ['color' => $color, 'label' => e($name), 'display' => e($chart['prefix'].$this->compact($g['total']).$chart['suffix']),
                'percent' => $this->pct($g['total'] / $total * 100)];
            $angle += $sweep;
        }
        $this->label($c - 8, $c - 3, 16, e($chart['prefix'].$this->compact($total).$chart['suffix']), 'center', 'cl-big');

        return ['w' => $size, 'h' => $size, 'side_legend' => $legend];
    }

    // ================================================== shapes & flows

    private function drawFunnel(array $chart, array $series, float $width, array $ctx, bool $pyramid = false): array
    {
        $rows = $chart['rows'];
        $n = count($rows);
        $fw = $width * 0.56;
        $stepH = 9.5;
        $gap = 0.9;
        $max = max(array_map(fn ($r) => $r['values'][0] ?? 0, $rows)) ?: 1;
        $first = $rows[0]['values'][0] ?? 0;
        $cx = $fw / 2;
        $h = $n * ($stepH + $gap);
        foreach ($rows as $i => $r) {
            $y = $i * ($stepH + $gap);
            if ($pyramid) {
                $wTop = $fw * $i / $n;
                $wBot = $fw * ($i + 1) / $n;
            } else {
                // Standard business funnel: an even taper, with the real numbers in the labels.
                $wTop = $fw * (1 - 0.62 * $i / $n);
                $wBot = $fw * (1 - 0.62 * ($i + 1) / $n);
            }
            $color = $this->color($this->pal, $i);
            $this->poly([[$cx - $wTop / 2, $y], [$cx + $wTop / 2, $y], [$cx + $wBot / 2, $y + $stepH], [$cx - $wBot / 2, $y + $stepH]], $color);
            $text = $r['display'][0] ?? '';
            if (! $pyramid && $i > 0 && $first > 0) {
                $text .= ' <span class="muted">· '.$this->pct(($r['values'][0] ?? 0) / $first * 100).'</span>';
            }
            if (min($wTop, $wBot) > 24) {
                $this->label($cx - min($wTop, $wBot) / 2, $y + $stepH / 2 - 1.6, min($wTop, $wBot), $r['display'][0] ?? '', 'center', 'cl-inv');
            }
            $this->line($cx + max($wTop, $wBot) / 2 + 1, $y + $stepH / 2, $fw + 4, $y + $stepH / 2, '#C9CED6', 0.25);
            $this->label($fw + 5, $y + $stepH / 2 - 3.1, $width - $fw - 5, '<b>'.$r['label'].'</b><br>'.$text, 'left', 'cl-two');
        }

        return ['w' => $width, 'h' => $h];
    }

    private function drawPyramid(array $chart, array $series, float $width, array $ctx): array
    {
        return $this->drawFunnel($chart, $series, $width, $ctx, true);
    }

    private function drawTreemap(array $chart, array $series, float $width, array $ctx): array
    {
        $items = array_values(array_filter(array_map(fn ($r, $i) => ['label' => $r['label'], 'display' => $r['display'][0] ?? '',
            'value' => $r['values'][0] ?? 0, 'i' => $i], $chart['rows'], array_keys($chart['rows'])), fn ($x) => $x['value'] > 0));
        usort($items, fn ($a, $b) => $b['value'] <=> $a['value']);
        $h = $ctx['landscape'] ? 60.0 : 72.0;
        $total = array_sum(array_column($items, 'value')) ?: 1;
        $scale = $width * $h / $total;
        foreach ($items as &$it) {
            $it['area'] = $it['value'] * $scale;
        }
        $rects = $this->squarify($items, 0, 0, $width, $h);
        foreach ($rects as $k => [$it, $x, $y, $rw, $rh]) {
            $this->rect($x + 0.3, $y + 0.3, max(0.1, $rw - 0.6), max(0.1, $rh - 0.6), $this->color($this->pal, $k));
            if ($rw > 14 && $rh > 8) {
                $this->label($x + 1.8, $y + 1.6, $rw - 3.6, '<b>'.$it['label'].'</b><br>'.$it['display'], 'left', 'cl-inv cl-two');
            }
        }

        return ['w' => $width, 'h' => $h];
    }

    /** Squarified treemap (Bruls, Huizing, van Wijk). Items sorted by value, each with an 'area'. */
    private function squarify(array $items, float $x, float $y, float $w, float $h): array
    {
        $out = [];
        while ($items) {
            $short = min($w, $h);
            $row = [];
            $worst = INF;
            while ($items) {
                $try = array_merge($row, [$items[0]]);
                $sum = array_sum(array_column($try, 'area'));
                $areas = array_column($try, 'area');
                $ratio = max(($short ** 2) * max($areas) / ($sum ** 2), ($sum ** 2) / (($short ** 2) * max(1e-9, min($areas))));
                if ($ratio > $worst) {
                    break;
                }
                $worst = $ratio;
                $row = $try;
                array_shift($items);
            }
            $sum = array_sum(array_column($row, 'area'));
            if ($w >= $h) {
                $cw = $sum / $h;
                $cy = $y;
                foreach ($row as $it) {
                    $ch = $it['area'] / $cw;
                    $out[] = [$it, $x, $cy, $cw, $ch];
                    $cy += $ch;
                }
                $x += $cw;
                $w -= $cw;
            } else {
                $rh = $sum / $w;
                $cx = $x;
                foreach ($row as $it) {
                    $cw = $it['area'] / $rh;
                    $out[] = [$it, $cx, $y, $cw, $rh];
                    $cx += $cw;
                }
                $y += $rh;
                $h -= $rh;
            }
        }

        return $out;
    }

    private function drawSankey(array $chart, array $series, float $width, array $ctx): array
    {
        $links = [];
        $nodes = [];
        foreach ($chart['rows'] as $r) {
            $from = trim($r['raw'][0]);
            $to = trim($r['raw'][1] ?? '');
            $v = (float) str_replace(',', '', preg_replace('/[^\d.,]/', '', $r['raw'][2] ?? '0'));
            if ($to === '' || $v <= 0) {
                continue;
            }
            $links[] = [$from, $to, $v];
            $nodes[$from] ??= ['in' => 0, 'out' => 0, 'level' => 0];
            $nodes[$to] ??= ['in' => 0, 'out' => 0, 'level' => 0];
            $nodes[$from]['out'] += $v;
            $nodes[$to]['in'] += $v;
        }
        for ($pass = 0; $pass < count($nodes); $pass++) { // longest-path levels
            foreach ($links as [$a, $b]) {
                $nodes[$b]['level'] = max($nodes[$b]['level'], $nodes[$a]['level'] + 1);
            }
        }
        $levels = max(array_column($nodes, 'level') ?: [0]) + 1;
        $h = $ctx['landscape'] ? 58.0 : 70.0;
        $nodeW = 3.4;
        $gap = 3.0;
        $columns = [];
        foreach ($nodes as $name => $nd) {
            $columns[$nd['level']][] = $name;
        }
        $k = INF;
        foreach ($columns as $names) {
            $sum = array_sum(array_map(fn ($nm) => max($nodes[$nm]['in'], $nodes[$nm]['out']), $names));
            $k = min($k, ($h - $gap * (count($names) - 1)) / max(1e-9, $sum));
        }
        $labelSpace = 30.0;
        $leftSpace = 26.0; // first-column labels sit to the left of their nodes
        $colX = fn ($lvl) => $levels === 1 ? $leftSpace : $leftSpace + $lvl * ($width - $nodeW - $labelSpace - $leftSpace) / ($levels - 1);
        $pos = [];
        foreach ($columns as $lvl => $names) {
            $y = 0;
            foreach ($names as $j => $nm) {
                $nh = max(1.2, max($nodes[$nm]['in'], $nodes[$nm]['out']) * $k);
                $pos[$nm] = ['x' => $colX($lvl), 'y' => $y, 'h' => $nh, 'outY' => $y, 'inY' => $y, 'color' => $this->color($this->pal, count($pos))];
                $y += $nh + $gap;
            }
        }
        foreach ($links as [$a, $b, $v]) {
            $t = $v * $k;
            $x0 = $pos[$a]['x'] + $nodeW;
            $x1 = $pos[$b]['x'];
            $y0 = $pos[$a]['outY'];
            $y1 = $pos[$b]['inY'];
            $xm = ($x0 + $x1) / 2;
            $this->parts[] = sprintf('<path d="M %1$s %2$s C %3$s %2$s, %3$s %4$s, %5$s %4$s L %5$s %6$s C %3$s %6$s, %3$s %7$s, %1$s %7$s Z" fill="%8$s" fill-opacity="0.32"/>',
                $this->n($x0), $this->n($y0), $this->n($xm), $this->n($y1), $this->n($x1), $this->n($y1 + $t), $this->n($y0 + $t), $pos[$a]['color']);
            $pos[$a]['outY'] += $t;
            $pos[$b]['inY'] += $t;
        }
        foreach ($pos as $nm => $p) {
            $this->rect($p['x'], $p['y'], $nodeW, $p['h'], $p['color']);
            $value = $chart['prefix'].$this->compact(max($nodes[$nm]['in'], $nodes[$nm]['out'])).$chart['suffix'];
            $first = $nodes[$nm]['level'] === 0;
            $this->label($first ? $p['x'] - $leftSpace : $p['x'] + $nodeW + 1.4, $p['y'] + $p['h'] / 2 - 3, $first ? $leftSpace - 1.6 : $labelSpace - 2,
                '<b>'.e($nm).'</b><br>'.e($value), $first ? 'right' : 'left', 'cl-two');
        }

        return ['w' => $width, 'h' => $h];
    }

    private function drawHierarchy(array $chart, array $series, float $width, array $ctx): array
    {
        $people = [];
        foreach ($chart['rows'] as $r) {
            $name = trim($r['raw'][0]);
            $people[$name] = ['parent' => trim($r['raw'][1] ?? ''), 'role' => trim($r['raw'][2] ?? ''), 'kids' => []];
        }
        $roots = [];
        foreach ($people as $name => $p) {
            if ($p['parent'] !== '' && isset($people[$p['parent']]) && $p['parent'] !== $name) {
                $people[$p['parent']]['kids'][] = $name;
            } else {
                $roots[] = $name;
            }
        }
        $leaves = 0;
        $depth = 0;
        $place = function ($name, $d) use (&$place, &$people, &$leaves, &$depth) {
            $depth = max($depth, $d);
            $people[$name]['depth'] = $d;
            if (! $people[$name]['kids'] || $d >= 4) {
                $people[$name]['slot'] = $leaves++;

                return $people[$name]['slot'];
            }
            $slots = array_map(fn ($k) => $place($k, $d + 1), $people[$name]['kids']);
            $people[$name]['slot'] = (min($slots) + max($slots)) / 2;

            return $people[$name]['slot'];
        };
        foreach ($roots as $root) {
            $place($root, 0);
        }
        $slotW = $width / max(1, $leaves);
        $boxW = min(40.0, $slotW - 2.5);
        $boxH = 11.0;
        $levelH = 19.0;
        $h = ($depth + 1) * $levelH - ($levelH - $boxH);
        foreach ($people as $name => $p) {
            if (! isset($p['depth'])) {
                continue;
            }
            $cx = ($p['slot'] + 0.5) * $slotW;
            $y = $p['depth'] * $levelH;
            if ($p['kids'] && $p['depth'] < 4) {
                $midY = $y + $boxH + ($levelH - $boxH) / 2;
                $this->line($cx, $y + $boxH, $cx, $midY, '#B9C0CB', 0.35);
                $kidX = array_map(fn ($k) => ($people[$k]['slot'] + 0.5) * $slotW, $p['kids']);
                $this->line(min($kidX), $midY, max($kidX), $midY, '#B9C0CB', 0.35);
                foreach ($kidX as $kx) {
                    $this->line($kx, $midY, $kx, $y + $levelH, '#B9C0CB', 0.35);
                }
            }
            $root = $p['depth'] === 0;
            $this->rect($cx - $boxW / 2, $y, $boxW, $boxH, $root ? $this->colors['accent'] : $this->colors['accent_tint']);
            $this->rect($cx - $boxW / 2, $y, $boxW, 0.9, $root ? $this->colors['secondary'] : $this->colors['accent']);
            $this->label($cx - $boxW / 2 + 1, $y + ($p['role'] !== '' ? 2.1 : 3.8), $boxW - 2,
                '<b>'.e($name).'</b>'.($p['role'] !== '' ? '<br>'.e($p['role']) : ''), 'center', $root ? 'cl-inv cl-two' : 'cl-two');
        }

        return ['w' => $width, 'h' => $h];
    }

    // ======================================================= finance & stats

    private function drawWaterfall(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $running = 0.0;
        $bars = [];
        foreach ($rows as $r) {
            $isTotal = preg_match('/^(total|net|end|closing|=)/i', strip_tags($r['label'])) || trim($r['raw'][1] ?? '') === '=';
            if ($isTotal) {
                $bars[] = [$r, 0.0, $running, 'total'];
            } else {
                $v = $r['signed'][0] ?? 0;
                $bars[] = [$r, $running, $running + $v, $v >= 0 ? 'up' : 'down'];
                $running += $v;
            }
        }
        $lo = min(0, ...array_map(fn ($b) => min($b[1], $b[2]), $bars));
        $hi = max(0, ...array_map(fn ($b) => max($b[1], $b[2]), $bars));
        [$y0, $y1, $step] = $this->niceRange($lo, $hi);
        $axis = 13.0;
        $h = $ctx['landscape'] ? 54.0 : 62.0;
        $pw = $width - $axis;
        $ph = $h - 9;
        $Y = fn ($v) => 4 + (1 - ($v - $y0) / ($y1 - $y0)) * ($ph - 4);
        $this->grid($axis, $pw, $Y, $y0, $y1, $step, $chart);
        $band = $pw / max(1, count($bars));
        $bw = min($band * 0.6, 14);
        $colors = ['up' => '#16A34A', 'down' => '#E5484D', 'total' => $this->colors['accent']];
        foreach ($bars as $i => [$r, $from, $to, $kind]) {
            $x = $axis + $band * $i + ($band - $bw) / 2;
            $top = $Y(max($from, $to));
            $this->rect($x, $top, $bw, max(0.3, abs($Y($from) - $Y($to))), $colors[$kind]);
            if ($i < count($bars) - 1) {
                $this->line($x + $bw, $Y($to), $x + $band, $Y($to), '#9AA3B2', 0.25, '1,1');
            }
            $text = $kind === 'total' ? $chart['prefix'].$this->compact($to, $y1).$chart['suffix'] : strip_tags($r['display'][0] ?? '');
            $this->label($axis + $band * $i, ($kind === 'down' ? $Y(min($from, $to)) + 0.6 : $top - 4.2), $band, e($text), 'center', 'cl-val');
            $this->label($axis + $band * $i, $ph + 1.4, $band, $r['label'], 'center', 'cl-cat');
        }

        return ['w' => $width, 'h' => $h, 'legend_override' => [
            ['color' => '#16A34A', 'label' => 'Increase'], ['color' => '#E5484D', 'label' => 'Decrease'], ['color' => $this->colors['accent'], 'label' => 'Total'],
        ]];
    }

    private function drawCandlestick(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $lows = array_map(fn ($r) => $r['values'][2] ?? 0, $rows);
        $highs = array_map(fn ($r) => $r['values'][1] ?? 0, $rows);
        [$y0, $y1, $step] = $this->niceRange(min($lows) * 0.98, max($highs));
        if ($y0 === 0.0 && min($lows) > 0) { // zoom to the trading range
            $span = max($highs) - min($lows);
            [, $step] = $this->scale($span / 1.2);
            $y0 = floor(min($lows) / $step) * $step;
            $y1 = $y0 + ceil((max($highs) - $y0) / $step) * $step;
        }
        $axis = 13.0;
        $h = 58.0;
        $pw = $width - $axis;
        $ph = $h - 8;
        $Y = fn ($v) => 2 + (1 - ($v - $y0) / ($y1 - $y0)) * ($ph - 2);
        $this->grid($axis, $pw, $Y, $y0, $y1, $step, $chart);
        $band = $pw / max(1, count($rows));
        $every = max(1, (int) ceil(count($rows) / 10));
        foreach ($rows as $i => $r) {
            [$o, $hi, $lo, $c] = array_pad($r['values'], 4, 0);
            $x = $axis + $band * ($i + 0.5);
            $up = $c >= $o;
            $color = $up ? '#16A34A' : '#E5484D';
            $this->line($x, $Y($hi), $x, $Y($lo), $color, 0.35);
            $bw = min($band * 0.6, 6);
            $this->rect($x - $bw / 2, $Y(max($o, $c)), $bw, max(0.3, abs($Y($o) - $Y($c))), $color);
            if ($i % $every === 0) {
                $this->label($x - $band * $every / 2, $ph + 1.2, $band * $every, $r['label'], 'center', 'cl-cat');
            }
        }

        return ['w' => $width, 'h' => $h, 'legend_override' => [['color' => '#16A34A', 'label' => 'Close above open'], ['color' => '#E5484D', 'label' => 'Close below open']]];
    }

    private function drawBoxplot(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $all = array_merge(...array_map(fn ($r) => array_slice($r['signed'], 0, 5) ?: [0], $rows));
        [$y0, $y1, $step] = $this->niceRange(min(0, min($all)), max($all));
        $axis = 13.0;
        $h = 58.0;
        $pw = $width - $axis;
        $ph = $h - 8;
        $Y = fn ($v) => 2 + (1 - ($v - $y0) / ($y1 - $y0)) * ($ph - 2);
        $this->grid($axis, $pw, $Y, $y0, $y1, $step, $chart);
        $band = $pw / max(1, count($rows));
        foreach ($rows as $i => $r) {
            [$min, $q1, $med, $q3, $max] = array_pad($r['signed'], 5, 0);
            $x = $axis + $band * ($i + 0.5);
            $bw = min($band * 0.5, 14);
            $color = $this->color($this->pal, $i);
            $this->line($x, $Y($max), $x, $Y($q3), $color, 0.4);
            $this->line($x, $Y($q1), $x, $Y($min), $color, 0.4);
            $this->line($x - $bw / 4, $Y($max), $x + $bw / 4, $Y($max), $color, 0.5);
            $this->line($x - $bw / 4, $Y($min), $x + $bw / 4, $Y($min), $color, 0.5);
            $this->rect($x - $bw / 2, $Y($q3), $bw, max(0.3, $Y($q1) - $Y($q3)), $color, 0.25);
            $this->outline([[$x - $bw / 2, $Y($q3)], [$x + $bw / 2, $Y($q3)], [$x + $bw / 2, $Y($q1)], [$x - $bw / 2, $Y($q1)]], $color, 0.5);
            $this->line($x - $bw / 2, $Y($med), $x + $bw / 2, $Y($med), $color, 0.9);
            $this->label($x - $band / 2, $ph + 1.2, $band, $r['label'], 'center', 'cl-cat');
        }

        return ['w' => $width, 'h' => $h];
    }

    // ========================================================= indicators

    private function drawThermometer(array $chart, array $series, float $width, array $ctx): array
    {
        $items = array_slice($chart['rows'], 0, 6);
        $cell = $width / max(1, count($items));
        $h = 52.0;
        foreach ($items as $i => $r) {
            [$pct] = $this->ratio($r);
            $cx = $cell * ($i + 0.5);
            $tubeTop = 6.0;
            $tubeBot = 38.0;
            $color = $this->color($this->pal, $i);
            $this->rect($cx - 2.2, $tubeTop, 4.4, $tubeBot - $tubeTop + 2, $this->colors['accent_tint']);
            $this->circle($cx, $tubeTop, 2.2, $this->colors['accent_tint']);
            $level = $tubeBot - ($tubeBot - $tubeTop) * $pct / 100;
            $this->rect($cx - 1.3, $level, 2.6, $tubeBot - $level + 2, $color);
            $this->circle($cx, $tubeBot + 3, 4.4, $color);
            for ($t = 0; $t <= 4; $t++) {
                $ty = $tubeBot - ($tubeBot - $tubeTop) * $t / 4;
                $this->line($cx + 3, $ty, $cx + 4.6, $ty, '#B9C0CB', 0.3);
            }
            $this->label($cx - $cell / 2, 0, $cell, $r['display'][0] ?? '', 'center', 'cl-val');
            $this->label($cx - $cell / 2, $h - 6, $cell, $r['label'], 'center', 'cl-cat');
        }

        return ['w' => $width, 'h' => $h];
    }

    private function drawBullet(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $labelW = min(40.0, $width * 0.25);
        $valueW = 22.0;
        $bw = $width - $labelW - $valueW;
        $rowH = 10.0;
        foreach ($rows as $i => $r) {
            [$v, $target, $max] = array_pad($r['values'], 3, 0);
            $max = $max > 0 ? $max : $this->scale(max($v, $target) * 1.1)[0];
            $y = $i * $rowH;
            $X = fn ($val) => $labelW + min(1, $val / $max) * $bw;
            foreach ([[1.0, 0.92], [0.85, 0.82], [0.6, 0.7]] as [$f, $mix]) {
                $this->rect($labelW, $y + 1.5, $bw * $f, $rowH - 3, Palette::mix($this->colors['accent'], '#FFFFFF', $mix));
            }
            $this->rect($labelW, $y + $rowH / 2 - 1.4, $X($v) - $labelW, 2.8, $this->colors['accent_dark']);
            if ($target > 0) {
                $this->rect($X($target) - 0.45, $y + 2.2, 0.9, $rowH - 4.4, $this->colors['secondary']);
            }
            $this->label(0, $y + $rowH / 2 - 1.6, $labelW - 3, $r['label'], 'left', 'cl-cat');
            $this->label($labelW + $bw + 2, $y + $rowH / 2 - 3, $valueW - 2,
                '<b>'.($r['display'][0] ?? '').'</b>'.($target > 0 ? '<br><span class="muted">target '.($r['display'][1] ?? '').'</span>' : ''), 'left', 'cl-two');
        }

        return ['w' => $width, 'h' => count($rows) * $rowH, 'legend_override' => [
            ['color' => $this->colors['accent_dark'], 'label' => 'Actual'], ['color' => $this->colors['secondary'], 'label' => 'Target'],
            ['color' => $this->colors['accent_soft'], 'label' => 'Ranges: 60%, 85%, 100%'],
        ]];
    }

    private function drawGantt(array $chart, array $series, float $width, array $ctx): array
    {
        $rows = $chart['rows'];
        $isDate = fn ($s) => (bool) preg_match('/^\d{4}-\d{2}-\d{2}$/', trim($s)) && strtotime(trim($s)) !== false;
        $dates = $rows && $isDate($rows[0]['raw'][1] ?? '');
        $parse = fn ($s) => $dates ? (int) floor(strtotime(trim($s)) / 86400) : (float) preg_replace('/[^\d.\-]/', '', $s);
        $tasks = [];
        foreach ($rows as $r) {
            $start = $parse($r['raw'][1] ?? '0');
            $end = $parse($r['raw'][2] ?? ($r['raw'][1] ?? '0'));
            $tasks[] = [$r['label'], min($start, $end), max($start, $end) + ($dates ? 1 : 0)];
        }
        $lo = min(array_column($tasks, 1));
        $hi = max(array_column($tasks, 2));
        $span = max(1, $hi - $lo);
        $labelW = min(44.0, $width * 0.28);
        $bw = $width - $labelW;
        $rowH = 7.0;
        $head = 6.0;
        $X = fn ($v) => $labelW + ($v - $lo) / $span * $bw;
        $ticks = [];
        if ($dates) {
            $m = strtotime(date('Y-m-01', $lo * 86400));
            while ($m / 86400 <= $hi) {
                $ticks[] = [$m / 86400, date('M y', $m)];
                $m = strtotime('+1 month', $m);
            }
            if (count($ticks) > 12) {
                $ticks = array_values(array_filter($ticks, fn ($t, $k) => $k % 2 === 0, ARRAY_FILTER_USE_BOTH));
            }
        } else {
            $step = max(1, $this->scale($span / 1.6)[1] / 2);
            $unit = strtolower(strip_tags($chart['series'][0] ?? ''));
            $prefix = str_contains($unit, 'week') ? 'Wk ' : (str_contains($unit, 'day') ? 'Day ' : (str_contains($unit, 'month') ? 'Mo ' : ''));
            for ($v = ceil($lo / $step) * $step; $v <= $hi; $v += $step) {
                $ticks[] = [$v, $prefix.$this->trim($v)];
            }
        }
        $h = $head + count($tasks) * $rowH + 1;
        foreach ($ticks as [$v, $text]) {
            if ($v < $lo) {
                continue;
            }
            $this->line($X($v), $head - 0.5, $X($v), $h, '#E3E6EB', 0.25);
            $this->label($X($v) + 0.8, 0.6, 22, e(trim($text)), 'left', 'cl-axis');
        }
        foreach ($tasks as $i => [$label, $s, $e]) {
            $y = $head + $i * $rowH;
            if ($i % 2) {
                $this->rect(0, $y, $width, $rowH, '#F7F8FA');
            }
            $this->label(1, $y + $rowH / 2 - 1.6, $labelW - 3, $label, 'left', 'cl-cat');
            $this->roundRect($X($s), $y + 1.6, max(1.4, $X($e) - $X($s)), $rowH - 3.2, 1.2, $this->color($this->pal, $i));
        }

        return ['w' => $width, 'h' => $h];
    }

    private function drawMap(array $chart, array $series, float $width, array $ctx): array
    {
        $world = require dirname(__DIR__, 2).'/resources/data/world-dots.php';
        $aliases = ['usa' => 'united states of america', 'us' => 'united states of america', 'united states' => 'united states of america',
            'america' => 'united states of america', 'uk' => 'united kingdom', 'britain' => 'united kingdom', 'great britain' => 'united kingdom',
            'england' => 'united kingdom', 'uae' => 'united arab emirates', 'korea' => 'south korea', 'czech republic' => 'czechia',
            'ivory coast' => "côte d'ivoire", 'drc' => 'dem. rep. congo', 'democratic republic of the congo' => 'dem. rep. congo',
            'bosnia' => 'bosnia and herz.', 'north macedonia' => 'macedonia', 'south sudan' => 's. sudan', 'dominican republic' => 'dominican rep.',
            'central african republic' => 'central african rep.', 'swaziland' => 'eswatini', 'burma' => 'myanmar', 'holland' => 'netherlands',
            'americas' => null];
        $byCountry = [];
        $byRegion = [];
        $countryIndex = array_flip(array_map('mb_strtolower', $world['countries']));
        $regions = array_unique($world['regions']);
        $regionLower = array_combine(array_map('mb_strtolower', $regions), $regions);
        $table = [];
        foreach ($chart['rows'] as $r) {
            $key = mb_strtolower(trim($r['raw'][0]));
            $key = $aliases[$key] ?? $key;
            $v = $r['values'][0] ?? 0;
            if ($key !== null && isset($countryIndex[$key])) {
                $byCountry[$countryIndex[$key]] = $v;
            } elseif ($key !== null && isset($regionLower[$key])) {
                $byRegion[$regionLower[$key]] = $v;
            } else {
                $table[] = ['label' => $r['label'].' <span class="muted">(not on map)</span>', 'display' => $r['display'][0] ?? ''];

                continue;
            }
            $table[] = ['label' => $r['label'], 'display' => $r['display'][0] ?? ''];
        }
        $max = max(array_merge(array_values($byCountry), array_values($byRegion), [1e-9]));
        $shades = [Palette::mix($this->colors['accent'], '#FFFFFF', 0.58), Palette::mix($this->colors['accent'], '#FFFFFF', 0.3),
            $this->colors['accent'], $this->colors['accent_deep'], $this->colors['accent_dark']];
        $cell = $width / $world['cols'];
        $h = $world['rows'] * $cell;
        foreach (explode(' ', $world['dots']) as $dot) {
            [$c, $r, $i] = array_map('intval', explode(',', $dot));
            $v = $byCountry[$i] ?? $byRegion[$world['regions'][$i]] ?? null;
            $fill = $v === null ? '#ECEFF3' : $shades[min(4, (int) floor($v / $max * 4.999))];
            $this->circle(($c + 0.5) * $cell, ($r + 0.5) * $cell, $cell * 0.4, $fill);
        }
        $legend = [];
        foreach ($shades as $k => $color) {
            $legend[] = ['color' => $color, 'label' => e($chart['prefix'].$this->compact($max * $k / 5).' to '.$this->compact($max * ($k + 1) / 5).$chart['suffix'])];
        }
        $legend[] = ['color' => '#ECEFF3', 'label' => 'No data'];

        return ['w' => $width, 'h' => $h, 'legend_override' => $legend, 'table' => $table];
    }

    private function drawHeatmap(array $chart, array $series, float $width, array $ctx): array
    {
        $all = array_merge(...array_map(fn ($r) => $r['values'] ?: [0], $chart['rows']));
        $lo = min($all);
        $hi = max($all);
        $rows = [];
        foreach ($chart['rows'] as $r) {
            $cells = [];
            foreach ($r['values'] as $k => $v) {
                $f = $hi > $lo ? ($v - $lo) / ($hi - $lo) : 0.5;
                $bg = Palette::mix($this->colors['accent'], '#FFFFFF', 0.92 - 0.92 * $f);
                $cells[] = ['text' => $r['display'][$k] ?? '', 'bg' => $bg, 'fg' => $f > 0.55 ? '#FFFFFF' : '#1D2330'];
            }
            $rows[] = ['label' => $r['label'], 'cells' => $cells];
        }

        return ['kind' => 'heatmap', 'head' => $chart['series'], 'rows' => $rows,
            'scale' => [Palette::mix($this->colors['accent'], '#FFFFFF', 0.92), $this->colors['accent']],
            'low' => e($chart['prefix'].$this->compact($lo).$chart['suffix']), 'high' => e($chart['prefix'].$this->compact($hi).$chart['suffix'])];
    }

    // ============================================================ helpers

    /** Horizontal grid lines and left tick labels for a value axis. */
    private function grid(float $axis, float $pw, callable $Y, float $y0, float $y1, float $step, array $chart): void
    {
        for ($v = $y0; $v <= $y1 + 1e-9; $v += $step) {
            $y = $Y($v);
            abs($v) < 1e-9
                ? $this->line($axis, $y, $axis + $pw, $y, '#B9C0CB', 0.35)
                : $this->line($axis, $y, $axis + $pw, $y, '#E3E6EB', 0.25, '1.2,1.2');
            $this->label(0, $y - 1.6, $axis - 2, e($chart['prefix'].$this->compact($v, max(abs($y0), abs($y1))).$chart['suffix']), 'right', 'cl-axis');
        }
    }

    /** Annular sector between radii r0..r1 from angle a0 to a1 (degrees, 0 = 3 o'clock). */
    private function sector(float $cx, float $cy, float $r0, float $r1, float $a0, float $a1, string $fill, float $opacity = 1, ?string $stroke = null): void
    {
        if ($a1 - $a0 >= 359.99) {
            $a1 = $a0 + 359.99;
        }
        $p = fn ($r, $a) => [$cx + $r * cos(deg2rad($a)), $cy + $r * sin(deg2rad($a))];
        [$x1, $y1] = $p($r1, $a0);
        [$x2, $y2] = $p($r1, $a1);
        $large = ($a1 - $a0) > 180 ? 1 : 0;
        if ($r0 <= 0) {
            $d = sprintf('M %s %s L %s %s A %s %s 0 %d 1 %s %s Z', $this->n($cx), $this->n($cy), $this->n($x1), $this->n($y1), $this->n($r1), $this->n($r1), $large, $this->n($x2), $this->n($y2));
        } else {
            [$x3, $y3] = $p($r0, $a1);
            [$x4, $y4] = $p($r0, $a0);
            $d = sprintf('M %s %s A %s %s 0 %d 1 %s %s L %s %s A %s %s 0 %d 0 %s %s Z', $this->n($x1), $this->n($y1), $this->n($r1), $this->n($r1), $large,
                $this->n($x2), $this->n($y2), $this->n($x3), $this->n($y3), $this->n($r0), $this->n($r0), $large, $this->n($x4), $this->n($y4));
        }
        $this->parts[] = sprintf('<path d="%s" fill="%s"%s%s/>', $d, $fill, $opacity < 1 ? ' fill-opacity="'.$this->n($opacity).'"' : '',
            $stroke ? ' stroke="'.$stroke.'" stroke-width="0.5"' : '');
    }

    private function label(float $x, float $y, float $w, string $html, string $align = 'left', string $class = 'cl'): void
    {
        $this->labels[] = ['x' => round($x, 2), 'y' => round($y, 2), 'w' => round(max(1, $w), 2), 't' => $html, 'a' => $align, 'c' => $class];
    }

    private function rect(float $x, float $y, float $w, float $h, string $fill, float $opacity = 1): void
    {
        $this->parts[] = sprintf('<rect x="%s" y="%s" width="%s" height="%s" fill="%s"%s/>', $this->n($x), $this->n($y), $this->n($w), $this->n($h), $fill,
            $opacity < 1 ? ' fill-opacity="'.$this->n($opacity).'"' : '');
    }

    private function roundRect(float $x, float $y, float $w, float $h, float $r, string $fill): void
    {
        $this->parts[] = sprintf('<rect x="%s" y="%s" width="%s" height="%s" rx="%s" fill="%s"/>', $this->n($x), $this->n($y), $this->n($w), $this->n($h), $this->n(min($r, $w / 2)), $fill);
    }

    private function circle(float $cx, float $cy, float $r, string $fill, float $opacity = 1): void
    {
        $this->parts[] = sprintf('<circle cx="%s" cy="%s" r="%s" fill="%s"%s/>', $this->n($cx), $this->n($cy), $this->n($r), $fill,
            $opacity < 1 ? ' fill-opacity="'.$this->n($opacity).'"' : '');
    }

    private function ring(float $cx, float $cy, float $r, string $stroke, float $width): void
    {
        $this->parts[] = sprintf('<circle cx="%s" cy="%s" r="%s" fill="none" stroke="%s" stroke-width="%s"/>', $this->n($cx), $this->n($cy), $this->n($r), $stroke, $this->n($width));
    }

    private function line(float $x1, float $y1, float $x2, float $y2, string $stroke, float $width, ?string $dash = null): void
    {
        $this->parts[] = sprintf('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%s"%s/>', $this->n($x1), $this->n($y1), $this->n($x2), $this->n($y2),
            $stroke, $this->n($width), $dash ? ' stroke-dasharray="'.$dash.'"' : '');
    }

    private function polyline(array $pts, string $stroke, float $width): void
    {
        $this->parts[] = sprintf('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round"/>',
            implode(' ', array_map(fn ($p) => $this->n($p[0]).','.$this->n($p[1]), $pts)), $stroke, $this->n($width));
    }

    private function poly(array $pts, string $fill, float $opacity = 1): void
    {
        $this->parts[] = sprintf('<polygon points="%s" fill="%s"%s/>', implode(' ', array_map(fn ($p) => $this->n($p[0]).','.$this->n($p[1]), $pts)), $fill,
            $opacity < 1 ? ' fill-opacity="'.$this->n($opacity).'"' : '');
    }

    private function outline(array $pts, string $stroke, float $width): void
    {
        $this->parts[] = sprintf('<polygon points="%s" fill="none" stroke="%s" stroke-width="%s"/>', implode(' ', array_map(fn ($p) => $this->n($p[0]).','.$this->n($p[1]), $pts)), $stroke, $this->n($width));
    }
}
