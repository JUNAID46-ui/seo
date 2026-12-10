<?php

namespace App\Support;

/** Shared chart maths, number formatting and SVG output (all sizes in mm). */
trait ChartKit
{
    protected function column(float $x, float $yTop, float $w, float $yBase, string $color): string
    {
        $h = $yBase - $yTop;
        if ($h <= 0.05) {
            return '';
        }
        $r = min(1.2, $w / 2, $h);

        return sprintf('<path d="M %1$s %2$s L %1$s %3$s Q %1$s %4$s %5$s %4$s L %6$s %4$s Q %7$s %4$s %7$s %3$s L %7$s %2$s Z" fill="%8$s"/>',
            $this->n($x), $this->n($yBase), $this->n($yTop + $r), $this->n($yTop), $this->n($x + $r),
            $this->n($x + $w - $r), $this->n($x + $w), $color);
    }

    /** value / target as a percentage; target defaults to 100 for percentages and 0..100 data. */
    protected function ratio(array $row): array
    {
        $v = $row['values'][0] ?? 0;
        $target = $row['values'][1] ?? 100.0;
        $target = $target > 0 ? $target : 100.0;

        return [max(0.0, min(100.0, $v / $target * 100)), isset($row['values'][1]) ? ($row['display'][1] ?? null) : null];
    }

    /** Round the axis up to a "nice" maximum with four equal steps. */
    protected function scale(float $max): array
    {
        if ($max <= 0) {
            return [4.0, 1.0];
        }
        $raw = $max / 4;
        $exp = 10 ** floor(log10($raw));
        foreach ([1, 2, 2.5, 5, 10] as $f) {
            if ($raw <= $f * $exp + 1e-9) {
                $step = $f * $exp;
                break;
            }
        }

        return [$step * 4, $step];
    }

    /** Short number. $scale is the largest value on the same axis, so all ticks share one unit. */
    protected function compact(float $v, float $scale = 0): string
    {
        $abs = max(abs($v), $scale >= 1e4 && $v != 0 ? 1e4 : 0);
        if ($scale >= 1e4 && $scale < 1e6 && $v != 0) {
            return $this->trim($v / 1e3).'k';
        }
        if ($abs >= 1e9) {
            return $this->trim($v / 1e9).'B';
        }
        if ($abs >= 1e6) {
            return $this->trim($v / 1e6).'M';
        }
        if ($abs >= 1e4) {
            return $this->trim($v / 1e3).'k';
        }
        if ($abs >= 1000) {
            return number_format($v);
        }

        return $this->trim($v);
    }

    protected function trim(float $v): string
    {
        return rtrim(rtrim(number_format($v, $v < 10 && floor($v) != $v ? 2 : 1, '.', ''), '0'), '.');
    }

    protected function pct(float $v): string
    {
        return ($v > 0 && $v < 1 ? '<1' : (string) round($v)).'%';
    }

    protected function legend(array $series): array
    {
        return array_values(array_filter(array_map(fn ($s) => $s['name'] ? ['color' => $s['color'], 'label' => $s['name']] : null, $series)));
    }

    protected function svg(float $w, float $h, string $body): string
    {
        $svg = sprintf('<svg xmlns="http://www.w3.org/2000/svg" width="%1$s" height="%2$s" viewBox="0 0 %1$s %2$s">%3$s</svg>', $this->n($w), $this->n($h), $body);

        return 'data:image/svg+xml;base64,'.base64_encode($svg);
    }

    protected function n(float $v): string
    {
        return rtrim(rtrim(number_format($v, 2, '.', ''), '0'), '.');
    }

    /** Nice axis covering [min, max] with four steps; includes zero when the data crosses it. */
    protected function niceRange(float $min, float $max): array
    {
        if ($min >= 0) {
            [$top, $step] = $this->scale($max);

            return [0.0, $top, $step];
        }
        $span = max($max, 0) - $min;
        [, $step] = $this->scale($span);
        $lo = floor($min / $step) * $step;
        $hi = ceil(max($max, 0) / $step) * $step;
        while (($hi - $lo) / $step > 6) {
            $step *= 2;
            $lo = floor($min / $step) * $step;
            $hi = ceil(max($max, 0) / $step) * $step;
        }

        return [$lo, $hi, $step];
    }

    protected function color(array $palette, int $i): string
    {
        return $palette[$i % count($palette)];
    }
}
