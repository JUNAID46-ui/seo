<?php

namespace App\Support;

/**
 * Business knowledge graph: 20 entity types, 25 relationships.
 *
 * From backend/resources/data/intelligence-graph.json (copied from
 * Report_Intelligence_Graph.html). Cycles are allowed here — Finding and
 * RootCause point at each other, and Recommendation depends on itself.
 * Every relationship is stored with provenance and timestamps.
 * The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class KnowledgeGraph
{
    /** @var array<int, array{type: string, group: string}> */
    private array $entities;
    /** @var array<int, array> */
    private array $relationships;

    public function __construct(?array $registry = null)
    {
        $registry = $registry ?? WorkflowEngine::registry();
        $this->entities = $registry['knowledge_graph']['entities'] ?? [];
        $this->relationships = $registry['knowledge_graph']['relationships'] ?? [];
    }

    /** @return array<int, array{type: string, group: string}> */
    public function entities(): array
    {
        return $this->entities;
    }

    public function entityTypes(): array
    {
        return array_map(static fn (array $e): string => $e['type'], $this->entities);
    }

    public function entityGroup(string $type): ?string
    {
        foreach ($this->entities as $e) {
            if ($e['type'] === $type) {
                return $e['group'];
            }
        }
        return null;
    }

    /** @return array<int, array> */
    public function relationships(): array
    {
        return $this->relationships;
    }

    /** @return array<int, array> */
    public function outgoing(string $type): array
    {
        return array_values(array_filter(
            $this->relationships,
            static fn (array $r): bool => $r['source'] === $type
        ));
    }

    /** @return array<int, array> */
    public function incoming(string $type): array
    {
        return array_values(array_filter(
            $this->relationships,
            static fn (array $r): bool => $r['target'] === $type
        ));
    }

    public function findRelationship(string $name): ?array
    {
        foreach ($this->relationships as $r) {
            if ($r['relationship'] === $name) {
                return $r;
            }
        }
        return null;
    }

    /**
     * Add a relationship instance (a concrete edge between two entity
     * instances), stored with provenance and timestamps. Returns the
     * stored record, or ['ok' => false, 'error' => ...] when either end
     * is not a known entity type.
     */
    public function addRelationship(string $sourceType, string $targetType, string $relationship, array $provenance = []): array
    {
        if ($this->entityGroup($sourceType) === null) {
            return ['ok' => false, 'error' => "Unknown entity type '{$sourceType}'."];
        }
        if ($this->entityGroup($targetType) === null) {
            return ['ok' => false, 'error' => "Unknown entity type '{$targetType}'."];
        }
        $now = gmdate('Y-m-d\TH:i:s\Z');
        $record = [
            'source' => $sourceType,
            'target' => $targetType,
            'relationship' => $relationship,
            'provenance' => array_merge([
                'source_id' => null,
                'evidence_id' => null,
                'created_by_node' => null,
                'analysis_id' => null,
            ], $provenance),
            'timestamps' => [
                'observed_at' => $now,
                'valid_from' => $now,
                'valid_to' => null,
                'created_at' => $now,
            ],
        ];
        $this->relationships[] = $record;
        return array_merge(['ok' => true], $record);
    }

    /** Every relationship must point at registered entity types. */
    public function validate(): array
    {
        $errors = [];
        $types = $this->entityTypes();
        foreach ($this->relationships as $r) {
            if (!in_array($r['source'], $types, true)) {
                $errors[] = "Relationship {$r['relationship']} has unknown source {$r['source']}.";
            }
            if (!in_array($r['target'], $types, true)) {
                $errors[] = "Relationship {$r['relationship']} has unknown target {$r['target']}.";
            }
        }
        return $errors;
    }
}
