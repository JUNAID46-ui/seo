<?php

namespace App\Support\Mlops;

/**
 * Drift monitoring — reads the run log (MlopsLogger) + the latest eval
 * scores and checks them against the bands in the registry
 * (models.json -> drift_bands). Writes a drift report + a status flag
 * (storage/mlops/drift-status.json) and lists ALERTS when a metric
 * moves beyond its band.
 *
 * Alerts are REPORTS ONLY. There is NO silent auto-retraining and NO
 * auto-promotion anywhere in this codebase: a drift alert means a human
 * looks at the eval harness and decides — see backend/MLOPS.md.
 */
final class DriftMonitor
{
    public static function percentile(array $values, float $p): ?float
    {
        if ($values === []) return null;
        sort($values);
        $pos = ($p / 100) * (count($values) - 1);
        $base = (int) floor($pos);
        $frac = $pos - $base;
        if ($base + 1 >= count($values)) return (float) $values[count($values) - 1];
        return (float) ($values[$base] + $frac * ($values[$base + 1] - $values[$base]));
    }

    /** Compute drift metrics from run records + optional eval scores. Pure function — unit-testable. */
    public static function analyze(array $runs, array $evalScores = [], array $bands = []): array
    {
        $byKind = [];
        foreach ($runs as $r) $byKind[(string) ($r['kind'] ?? 'unknown')][] = $r;

        $lat = fn (string $kind) => array_values(array_filter(array_map(
            fn ($r) => isset($r['latency_ms']) && is_numeric($r['latency_ms']) ? (float) $r['latency_ms'] : null,
            $byKind[$kind] ?? []
        )));
        $errors = fn (string $kind) => count(array_filter($byKind[$kind] ?? [], fn ($r) => ($r['outcome'] ?? '') === 'error'));

        $retrievalScores = [];
        foreach ($byKind['rag_retrieval'] ?? [] as $r) {
            foreach (is_array($r['retrieval_scores'] ?? null) ? $r['retrieval_scores'] : [] as $s) {
                if (is_numeric($s)) $retrievalScores[] = (float) $s;
            }
        }
        $anomalyRuns = $byKind['anomaly'] ?? [];
        $anomalyAlerts = 0;
        $anomalyTotal = 0;
        foreach ($anomalyRuns as $r) {
            $anomalyTotal++;
            $anomalyAlerts += (int) ($r['findings'] ?? 0);
        }

        $metrics = [
            'total_runs' => count($runs),
            'runs_by_kind' => array_map('count', $byKind),
            'llm_latency_p50_ms' => self::percentile($lat('llm_chat'), 50),
            'llm_latency_p95_ms' => self::percentile($lat('llm_chat'), 95),
            'rag_latency_p95_ms' => self::percentile($lat('rag_retrieval'), 95),
            'llm_error_count' => $errors('llm_chat'),
            'rag_error_count' => $errors('rag_retrieval'),
            'mean_retrieval_score' => $retrievalScores === [] ? null : round(array_sum($retrievalScores) / count($retrievalScores), 3),
            'retrieval_score_count' => count($retrievalScores),
            'anomaly_runs' => $anomalyTotal,
            'anomaly_alerts_total' => $anomalyAlerts,
            'anomaly_alert_rate_per_run' => $anomalyTotal > 0 ? round($anomalyAlerts / $anomalyTotal, 2) : null,
            'eval_scores' => $evalScores,
        ];

        $alerts = [];
        $llmP95 = $metrics['llm_latency_p95_ms'];
        if ($llmP95 !== null && isset($bands['llm_latency_p95_ms']['max']) && $llmP95 > (float) $bands['llm_latency_p95_ms']['max']) {
            $alerts[] = "LLM p95 latency {$llmP95} ms exceeds band max {$bands['llm_latency_p95_ms']['max']} ms.";
        }
        $ragP95 = $metrics['rag_latency_p95_ms'];
        if ($ragP95 !== null && isset($bands['rag_latency_p95_ms']['max']) && $ragP95 > (float) $bands['rag_latency_p95_ms']['max']) {
            $alerts[] = "RAG p95 latency {$ragP95} ms exceeds band max {$bands['rag_latency_p95_ms']['max']} ms.";
        }
        $mean = $metrics['mean_retrieval_score'];
        if ($mean !== null && isset($bands['mean_retrieval_score']['min']) && $mean < (float) $bands['mean_retrieval_score']['min']) {
            $alerts[] = "Mean retrieval score {$mean} is below band min {$bands['mean_retrieval_score']['min']} — retrieval quality may have drifted.";
        }
        $rate = $metrics['anomaly_alert_rate_per_run'];
        if ($rate !== null && isset($bands['anomaly_alert_rate_per_run']['max']) && $rate > (float) $bands['anomaly_alert_rate_per_run']['max']) {
            $alerts[] = "Anomaly alert rate {$rate} per run exceeds band max {$bands['anomaly_alert_rate_per_run']['max']} — check for a data shift or a threshold problem.";
        }
        $maxDrop = (float) ($bands['eval_score_drop_vs_baseline']['max_drop'] ?? 0.05);
        foreach ($evalScores as $key => $score) {
            $baseline = ModelRegistry::evalBaselines()[$key] ?? null;
            if ($baseline !== null && is_numeric($score) && (float) $score < (float) $baseline - 0.0001) {
                $alerts[] = "Eval score {$key} = {$score} is below baseline {$baseline} (allowed drop {$maxDrop}).";
            }
        }

        return [
            'generated_at' => gmdate('Y-m-d\TH:i:s\Z'),
            'status' => $alerts === [] ? 'ok' : 'alert',
            'metrics' => $metrics,
            'alerts' => $alerts,
            'note' => 'Alerts are reports only. No auto-retraining, no auto-promotion — a human reviews the eval harness before any model/threshold/dataset change ships.',
        ];
    }

    /** Run the full check: read the log, analyze, write drift-status.json. Returns the report. */
    public static function run(?string $runsPath = null, ?string $outPath = null, ?string $evalPath = null): array
    {
        $runs = MlopsLogger::readAll($runsPath);
        $evalScores = [];
        $evalPath ??= \App\Support\Paths::storage('mlops/eval-latest.json');
        if (is_file($evalPath)) {
            $decoded = json_decode((string) file_get_contents($evalPath), true);
            if (is_array($decoded['scores'] ?? null)) $evalScores = $decoded['scores'];
        }
        $report = self::analyze($runs, $evalScores, ModelRegistry::driftBands());
        $outPath ??= \App\Support\Paths::storage('mlops/drift-status.json');
        $dir = dirname($outPath);
        if (! is_dir($dir)) mkdir($dir, 0777, true);
        file_put_contents($outPath, json_encode($report, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)."\n");
        return $report;
    }
}
