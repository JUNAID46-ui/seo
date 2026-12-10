<?php

namespace App\Support;

/**
 * Evidence graph: claim -> evidence -> source.
 *
 * Rule (from Report_Intelligence_Graph.html): a claim is published as
 * verified only with at least one independent SUPPORTS at confidence 0.8
 * or higher and no unresolved CONTRADICTS. SUPERSEDES resolves a
 * contradiction (the superseded evidence no longer counts); DUPLICATES
 * is counted once (the duplicate evidence does not add a second
 * independent support). A claim DERIVED_FROM another claim inherits its
 * verification status.
 * The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class EvidenceGraph
{
    public const MIN_SUPPORT_CONFIDENCE = 0.8;

    /** @var array<string, array> claims by id */
    private array $claims = [];
    /** @var array<string, array> evidence by id */
    private array $evidence = [];
    /** @var array<string, array> sources by id */
    private array $sources = [];
    /** @var array<int, array{source: string, target: string, relation: string}> */
    private array $links = [];

    public function addClaim(string $id, array $fields = []): array
    {
        $this->claims[$id] = array_merge(['id' => $id, 'verification_status' => 'unverified'], $fields);
        return $this->claims[$id];
    }

    public function addEvidence(string $id, array $fields = []): array
    {
        $this->evidence[$id] = array_merge(['id' => $id], $fields);
        return $this->evidence[$id];
    }

    public function addSource(string $id, array $fields = []): array
    {
        $this->sources[$id] = array_merge(['id' => $id], $fields);
        return $this->sources[$id];
    }

    public function link(string $source, string $target, string $relation): void
    {
        $this->links[] = ['source' => $source, 'target' => $target, 'relation' => $relation];
    }

    /** @return array<int, array{source: string, target: string, relation: string}> */
    public function links(): array
    {
        return $this->links;
    }

    /**
     * Verify one claim against its evidence links.
     *
     * Each link is ['evidence_id' => string, 'relation' => 'SUPPORTS' |
     * 'CONTRADICTS' | 'SUPERSEDES' | 'DUPLICATES', 'confidence' => float,
     * 'source_id' => string|null, 'target_evidence_id' => string|null]
     * — for SUPERSEDES/DUPLICATES, target_evidence_id is the evidence
     * being superseded / duplicated. Links whose relation is SUPPORTS or
     * CONTRADICTS carry evidence_id + confidence + source_id.
     *
     * @return array{verified: bool, status: string, independent_supports: int, unresolved_contradicts: array, reasons: array}
     */
    public static function verifyClaim(string $claimId, array $links): array
    {
        $superseded = [];
        $duplicates = [];
        foreach ($links as $link) {
            if (($link['relation'] ?? '') === 'SUPERSEDES' && isset($link['target_evidence_id'])) {
                $superseded[] = $link['target_evidence_id'];
            }
            if (($link['relation'] ?? '') === 'DUPLICATES' && isset($link['target_evidence_id'])) {
                // The duplicate evidence itself is the one counted once:
                // the link's evidence_id duplicates target_evidence_id.
                $duplicates[] = $link['evidence_id'] ?? null;
            }
        }
        $supportSources = [];
        $unresolved = [];
        $reasons = [];
        foreach ($links as $link) {
            $evidenceId = $link['evidence_id'] ?? null;
            if ($evidenceId !== null && in_array($evidenceId, $superseded, true)) {
                $reasons[] = "Evidence {$evidenceId} is superseded and does not count.";
                continue;
            }
            if (($link['relation'] ?? '') === 'SUPPORTS') {
                $confidence = (float) ($link['confidence'] ?? 0);
                if ($confidence >= self::MIN_SUPPORT_CONFIDENCE) {
                    if ($evidenceId !== null && in_array($evidenceId, $duplicates, true)) {
                        $reasons[] = "Evidence {$evidenceId} duplicates another support and is counted once.";
                        continue;
                    }
                    $supportSources[$link['source_id'] ?? $evidenceId] = true;
                } else {
                    $reasons[] = "Evidence {$evidenceId} supports at confidence {$confidence}, below 0.8.";
                }
            } elseif (($link['relation'] ?? '') === 'CONTRADICTS') {
                $unresolved[] = $evidenceId;
            }
        }
        $independentSupports = count($supportSources);
        $verified = $independentSupports >= 1 && count($unresolved) === 0;
        if ($independentSupports < 1) {
            $reasons[] = 'No independent SUPPORTS at confidence >= 0.8.';
        }
        if (count($unresolved) > 0) {
            $reasons[] = 'Unresolved CONTRADICTS: ' . implode(', ', $unresolved) . '.';
        }
        return [
            'verified' => $verified,
            'status' => $verified ? 'verified' : 'unverified',
            'independent_supports' => $independentSupports,
            'unresolved_contradicts' => array_values($unresolved),
            'reasons' => $reasons,
        ];
    }

    /** Keep only claims whose verification_status is 'verified'. */
    public static function verifiedClaimsOnly(array $claims): array
    {
        return array_values(array_filter(
            $claims,
            static fn (array $c): bool => ($c['verification_status'] ?? '') === 'verified'
        ));
    }
}
