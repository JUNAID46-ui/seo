<?php

namespace App\Support;

/**
 * Recommendation graph: score + dependency order.
 *
 * Score (from Report_Intelligence_Graph.html):
 *   score = 0.35 * impact + 0.25 * urgency + 0.25 * evidence confidence
 *         + 0.15 * (1 - effort)
 * Order is a topological sort over DEPENDS_ON only; ties are broken by
 * score descending. SUPPORTS and CONTRIBUTES_TO never block.
 * The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class RecommendationGraph
{
    public const WEIGHTS = ['impact' => 0.35, 'urgency' => 0.25, 'confidence' => 0.25, 'effort' => 0.15];

    public static function scoreRecommendation(array $rec): float
    {
        $impact = (float) ($rec['impact'] ?? 0);
        $urgency = (float) ($rec['urgency'] ?? 0);
        $confidence = (float) ($rec['confidence'] ?? 0);
        $effort = (float) ($rec['effort'] ?? 0);
        return 0.35 * $impact + 0.25 * $urgency + 0.25 * $confidence + 0.15 * (1 - $effort);
    }

    /** @return array<int, array> the recommendations with a 'score' key added. */
    public static function scoreAll(array $recs): array
    {
        return array_map(static function (array $r): array {
            $r['score'] = self::scoreRecommendation($r);
            return $r;
        }, $recs);
    }

    /**
     * Order recommendations topologically over DEPENDS_ON only.
     *
     * Each recommendation is ['id' => string, ..., 'depends_on' => [ids]].
     * Ties among ready recommendations are broken by score descending.
     *
     * @throws \RuntimeException when DEPENDS_ON contains a cycle.
     * @return array<int, array> ordered recommendations, each with 'score'.
     */
    public static function orderRecommendations(array $recs): array
    {
        $scored = [];
        foreach (self::scoreAll($recs) as $r) {
            $scored[$r['id']] = $r;
        }
        $ordered = [];
        $done = [];
        $remaining = array_keys($scored);
        while (count($remaining) > 0) {
            $ready = array_values(array_filter($remaining, static function (string $id) use ($scored, $done): bool {
                foreach ($scored[$id]['depends_on'] ?? [] as $dep) {
                    if (!in_array($dep, $done, true)) {
                        return false;
                    }
                }
                return true;
            }));
            if (count($ready) === 0) {
                throw new \RuntimeException(
                    'Recommendation DEPENDS_ON cycle among: ' . implode(', ', $remaining) . '.'
                );
            }
            usort($ready, static function (string $a, string $b) use ($scored): int {
                return $scored[$b]['score'] <=> $scored[$a]['score'];
            });
            $next = $ready[0];
            $ordered[] = $scored[$next];
            $done[] = $next;
            $remaining = array_values(array_diff($remaining, [$next]));
        }
        return $ordered;
    }
}
