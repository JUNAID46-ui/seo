<?php

namespace App\Support;

use App\Support\Mlops\ModelRegistry;
use App\Support\Mlops\MlopsLogger;

/**
 * Statistical anomaly detection on numeric time-series data.
 *
 * This is statistics, not a trained detector: z-score (|z| >= 2.5) and
 * IQR (outside Q1 − 1.5·IQR … Q3 + 1.5·IQR) flag spikes/dips. An IQR flag
 * additionally needs a material deviation (>= 0.25 of |median|) so a
 * near-constant series stops flagging ordinary values when its IQR
 * collapses (MLOps integrity audit F2, 2026-11-30). Every
 * finding carries the actual value + date as evidence; any
 * plain-language explanation is written by the LLM from those numbers
 * (or a templated line when the LLM is unavailable) — causes are never
 * invented.
 *
 * The same math lives in frontend/src/lib/anomaly.js so it is unit-tested
 * in Node. Keep the two in sync.
 */
final class AnomalyDetector
{
    public const MIN_POINTS = 7;

    public const Z_THRESHOLD = 2.5;

    public const IQR_MULTIPLIER = 1.5;

    /** An IQR-fence breach must also deviate this much (fraction of |median|) to count. */
    public const IQR_MIN_REL_DEV = 0.25;

    public const MAX_FINDINGS = 10;

    /**
     * Detect anomalies in one series.
     *
     * @param array<int, array{date?: string|null, value: float|int|string}> $points
     * @return array<int, array{date: string|null, field: string, value: float, median: float, mean: float, z: float, method: string, direction: string}>
     */
    public static function detect(array $points, string $field = 'value'): array
    {
        $start = microtime(true);
        // Thresholds come from the MLOps registry (models.json); the class
        // constants stay as fallbacks when the registry is absent.
        $zThreshold = (float) ModelRegistry::threshold('anomaly_detector', 'z_threshold', self::Z_THRESHOLD);
        $iqrMultiplier = (float) ModelRegistry::threshold('anomaly_detector', 'iqr_multiplier', self::IQR_MULTIPLIER);
        $iqrMinRelDev = (float) ModelRegistry::threshold('anomaly_detector', 'iqr_min_relative_deviation', self::IQR_MIN_REL_DEV);
        $maxFindings = (int) ModelRegistry::threshold('anomaly_detector', 'max_findings', self::MAX_FINDINGS);
        $minPoints = (int) ModelRegistry::threshold('anomaly_detector', 'min_points', self::MIN_POINTS);
        $findings = self::detectInner($points, $field, $zThreshold, $iqrMultiplier, $iqrMinRelDev, $maxFindings, $minPoints);
        MlopsLogger::log([
            'kind' => 'anomaly',
            'model' => 'statistical-anomaly-detector',
            'model_version' => ModelRegistry::model('anomaly_detector')['version'] ?? '1.0.0',
            'input_hash' => MlopsLogger::inputHash(json_encode(array_map(fn ($p) => $p['value'] ?? null, $points))),
            'latency_ms' => (int) round((microtime(true) - $start) * 1000),
            'outcome' => 'ok',
            'findings' => count($findings),
        ]);
        return $findings;
    }

    private static function detectInner(array $points, string $field, float $zThreshold, float $iqrMultiplier, float $iqrMinRelDev, int $maxFindings, int $minPoints): array
    {
        $values = [];
        $clean = [];
        foreach ($points as $p) {
            if (! isset($p['value']) || ! is_numeric($p['value'])) continue;
            $v = (float) $p['value'];
            $values[] = $v;
            $clean[] = ['date' => $p['date'] ?? null, 'value' => $v];
        }
        $n = count($values);
        if ($n < $minPoints) return [];
        sort($values);
        $mean = array_sum($values) / $n;
        $var = 0.0;
        foreach ($values as $v) $var += ($v - $mean) * ($v - $mean);
        $std = sqrt($var / $n);
        $median = self::median($values);
        $q1 = self::quantile($values, 0.25);
        $q3 = self::quantile($values, 0.75);
        $iqr = $q3 - $q1;
        $lo = $q1 - $iqrMultiplier * $iqr;
        $hi = $q3 + $iqrMultiplier * $iqr;

        $findings = [];
        foreach ($clean as $p) {
            $v = $p['value'];
            $z = $std > 0 ? ($v - $mean) / $std : 0.0;
            $byZ = abs($z) >= $zThreshold;
            // IQR fence breach counts only when the value also deviates
            // materially from the typical level; on a near-constant series
            // the fence collapses and would otherwise flag ordinary values
            // (audit F2). Median 0 means no relative floor is computable.
            $byIqr = ($v < $lo || $v > $hi)
                && ($median == 0.0 || abs($v - $median) >= $iqrMinRelDev * abs($median));
            if (! $byZ && ! $byIqr) continue;
            $findings[] = [
                'date' => $p['date'],
                'field' => $field,
                'value' => $v,
                'median' => round($median, 2),
                'mean' => round($mean, 2),
                'z' => round($z, 2),
                'method' => $byZ && $byIqr ? 'z-score + IQR' : ($byZ ? 'z-score' : 'IQR'),
                'direction' => $v > $median ? 'spike' : 'dip',
            ];
        }
        usort($findings, fn ($a, $b) => abs($b['z']) <=> abs($a['z']));
        return array_slice($findings, 0, $maxFindings);
    }

    /** Detect across several series: [['field' => string, 'points' => [...]], ...]. */
    public static function detectSeries(array $series): array
    {
        $out = [];
        foreach ($series as $s) {
            if (empty($s['field']) || empty($s['points']) || ! is_array($s['points'])) continue;
            foreach (self::detect($s['points'], (string) $s['field']) as $f) $out[] = $f;
        }
        usort($out, fn ($a, $b) => abs($b['z']) <=> abs($a['z']));
        return array_slice($out, 0, self::MAX_FINDINGS);
    }

    /**
     * Pull numeric time series out of pasted text: JSON (array of objects,
     * or {daily_sales|monthly|rows|data} arrays — the Nova Traders shape)
     * or tabular text (a date column + numeric columns).
     *
     * @return array<int, array{field: string, points: array<int, array{date: string|null, value: float}>}>
     */
    public static function extractSeriesFromText(string $text): array
    {
        $text = trim($text);
        if ($text === '') return [];
        $decoded = json_decode($text, true);
        if (is_array($decoded)) {
            $series = self::seriesFromDecoded($decoded);
            if ($series !== []) return $series;
        }
        return self::seriesFromTabular($text);
    }

    private static function seriesFromDecoded(array $decoded): array
    {
        $out = [];
        $candidates = [];
        if (isset($decoded[0]) && is_array($decoded[0])) $candidates[] = $decoded;
        foreach (['daily_sales', 'monthly', 'rows', 'data', 'items'] as $key) {
            if (isset($decoded[$key]) && is_array($decoded[$key]) && isset($decoded[$key][0]) && is_array($decoded[$key][0])) {
                $candidates[] = $decoded[$key];
            }
        }
        foreach ($candidates as $rows) {
            $first = $rows[0];
            $dateKey = null;
            foreach (['date', 'day', 'month', 'period', 'week'] as $k) {
                if (array_key_exists($k, $first)) { $dateKey = $k; break; }
            }
            if ($dateKey === null) continue;
            foreach (array_keys($first) as $col) {
                if ($col === $dateKey || ! is_numeric($first[$col] ?? null)) continue;
                $points = [];
                foreach ($rows as $r) {
                    if (! isset($r[$col]) || ! is_numeric($r[$col])) continue;
                    $points[] = ['date' => isset($r[$dateKey]) ? (string) $r[$dateKey] : null, 'value' => (float) $r[$col]];
                }
                if (count($points) >= self::MIN_POINTS) $out[] = ['field' => (string) $col, 'points' => $points];
            }
        }
        return $out;
    }

    private static function seriesFromTabular(string $text): array
    {
        $lines = array_values(array_filter(array_map('trim', preg_split('/\r?\n/', $text)), fn ($l) => $l !== ''));
        if (count($lines) < self::MIN_POINTS + 1) return [];
        $delims = [",", "\t", '|', ';'];
        $best = null;
        foreach ($delims as $d) {
            $counts = array_map(fn ($l) => count(self::splitRow($l, $d)), $lines);
            $mode = array_count_values($counts);
            arsort($mode);
            $cols = (int) array_key_first($mode);
            if ($cols >= 2 && $mode[$cols] >= count($lines) - 1) { $best = $d; break; }
        }
        if ($best === null) return [];
        $rows = array_map(fn ($l) => self::splitRow($l, $best), $lines);
        $header = $rows[0];
        $dateCol = null;
        foreach ($header as $i => $h) {
            if (preg_match('/date|day|month|period|week/i', (string) $h)) { $dateCol = $i; break; }
        }
        if ($dateCol === null) {
            // First column holds dates like 2026-01-01?
            if (preg_match('/^\d{4}-\d{2}-\d{2}$/', (string) ($rows[1][0] ?? ''))) $dateCol = 0;
            else return [];
        }
        $out = [];
        foreach ($header as $i => $h) {
            if ($i === $dateCol) continue;
            $numeric = 0;
            foreach (array_slice($rows, 1) as $r) if (isset($r[$i]) && is_numeric(str_replace([',', ' '], '', (string) $r[$i]))) $numeric++;
            if ($numeric < self::MIN_POINTS) continue;
            $points = [];
            foreach (array_slice($rows, 1) as $r) {
                if (! isset($r[$i]) || ! is_numeric(str_replace([',', ' '], '', (string) $r[$i]))) continue;
                $points[] = ['date' => (string) ($r[$dateCol] ?? ''), 'value' => (float) str_replace([',', ' '], '', (string) $r[$i])];
            }
            if (count($points) >= self::MIN_POINTS) $out[] = ['field' => trim((string) $h) !== '' ? trim((string) $h) : 'column '.($i + 1), 'points' => $points];
        }
        return $out;
    }

    private static function splitRow(string $line, string $delim): array
    {
        if ($delim === ',') return str_getcsv($line);
        return array_map('trim', explode($delim, $line));
    }

    private static function median(array $sorted): float
    {
        $n = count($sorted);
        if ($n % 2 === 1) return (float) $sorted[intdiv($n, 2)];
        return ($sorted[$n / 2 - 1] + $sorted[$n / 2]) / 2;
    }

    private static function quantile(array $sorted, float $q): float
    {
        $n = count($sorted);
        if ($n === 1) return (float) $sorted[0];
        $pos = ($n - 1) * $q;
        $base = (int) floor($pos);
        $frac = $pos - $base;
        if ($base + 1 >= $n) return (float) $sorted[$n - 1];
        return (float) ($sorted[$base] + $frac * ($sorted[$base + 1] - $sorted[$base]));
    }

    /** One report section for the findings (values + dates, no invented causes). */
    public static function findingsToSection(array $findings): array
    {
        $lines = [];
        foreach ($findings as $f) {
            $when = $f['date'] ? $f['date'].': ' : '';
            $lines[] = '- '.$when.$f['field'].' was '.number_format($f['value'], 0).' — '.($f['direction'] === 'spike' ? 'unusually high' : 'unusually low').' vs a typical '.number_format($f['median'], 0).' (z = '.$f['z'].', '.$f['method'].').';
        }
        return ['heading' => 'Findings — Unusual Values', 'body' => implode("\n", $lines)];
    }

    /** Plain-language line for one finding, grounded only in its numbers. */
    public static function templatedExplanation(array $f): string
    {
        $when = $f['date'] ? 'On '.$f['date'].', ' : '';
        return $when.$f['field'].' was '.number_format($f['value'], 0).' — '.($f['direction'] === 'spike' ? 'well above' : 'well below').' the typical '.number_format($f['median'], 0).' (z = '.$f['z'].').';
    }
}
