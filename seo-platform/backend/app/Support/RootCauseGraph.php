<?php

namespace App\Support;

/**
 * Root cause graph: finding -> page -> template -> component -> root cause.
 *
 * Rule (from Report_Intelligence_Graph.html): a root cause is CONFIRMED
 * only with a rule match plus direct evidence and confidence >= 0.85;
 * otherwise it is INFERRED. Shared connectivity alone never confirms a
 * cause. Sample: three pages share SERVICE_TEMPLATE, all three have
 * MISSING_TITLE, 0 of 14 other pages do — inferred at confidence 0.62,
 * confirmed at 0.91 once the template config shows an empty title field.
 * The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class RootCauseGraph
{
    public const CONFIRMED_THRESHOLD = 0.85;

    /**
     * Infer (or confirm) a root cause for one finding.
     *
     * $finding: ['rule_match' => bool, 'rule_match_detail' => string|null,
     *   'direct_evidence' => bool|string|null, 'confidence' => float,
     *   'cause' => string, 'finding' => string]
     *
     * @return array{status: string, confidence: float, rule_match: bool, direct_evidence: bool, wording: string, cause: string|null}
     */
    public static function inferRootCause(array $finding): array
    {
        $ruleMatch = (bool) ($finding['rule_match'] ?? false);
        $directEvidence = !empty($finding['direct_evidence']);
        $confidence = (float) ($finding['confidence'] ?? 0);
        $cause = $finding['cause'] ?? null;
        $confirmed = $ruleMatch && $directEvidence && $confidence >= self::CONFIRMED_THRESHOLD;
        return [
            'status' => $confirmed ? 'CONFIRMED' : 'INFERRED',
            'confidence' => $confidence,
            'rule_match' => $ruleMatch,
            'direct_evidence' => $directEvidence,
            'cause' => $cause,
            'wording' => $confirmed
                ? 'Cause: ' . ($cause ?? 'root cause confirmed')
                : 'Likely cause, not yet confirmed',
        ];
    }
}
