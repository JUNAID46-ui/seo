<?php

namespace App\Support\Acquisition;

/**
 * Acquisition graph G_ACQUISITION — registry access + validation.
 *
 * Canonical registry: backend/resources/data/acquisition-graph.json
 * (spec sections 1-2, 15-17). 26 nodes N001-N026, 57 edges:
 * 34 control/conditional edges, 12 failure edges (branch -> N025),
 * 1 route edge N025 -> N026, 10 fallback edges N026 -> alternative source.
 *
 * Edge kinds: control | conditional | failure | fallback. Only
 * control/conditional edges pass control forward, so topologicalLevels()
 * runs over those two kinds only; failure/fallback edges never create
 * cycles in the ordering (the fallback edges loop back to earlier nodes
 * by design). N025/N026 are driven by the failure handler, not by level
 * order.
 *
 * Workflow edges (execution control, declared here) and knowledge-graph
 * edges (facts, spec section 20) are separate systems and are never
 * mixed: this class declares execution edges only.
 *
 * Mirrors the structure of App\Support\WorkflowEngine (registry(),
 * validateRegistry(), topologicalLevels()). The JS mirror is
 * frontend/src/lib/acquisitionEngine.js.
 */
final class AcquisitionGraph
{
    public const MERGE_NODE = 'N017';

    public const IDENTITY_THRESHOLD_DEFAULT = 0.8;

    /** Mandatory nodes (spec section 1 + task failure policy). */
    public const MANDATORY_NODES = [
        'N001', 'N002', 'N003', 'N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024',
    ];

    /** Optional source branches (failure skips only that branch). */
    public const OPTIONAL_BRANCHES = [
        'N004', 'N005', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016',
    ];

    /** Optional-but-preferred: failure degrades the run to partial, never fails it. */
    public const PREFERRED_BRANCHES = ['N007'];

    /** The 12 branch nodes that feed the N017 merge join. */
    public const BRANCH_NODES = [
        'N004', 'N005', 'N007', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016',
    ];

    /** Configurable fallback chains (spec section 17). */
    public const FALLBACK_CHAINS = [
        'identity' => ['official_website', 'company_registry', 'google_places', 'licensed_provider', 'manual_confirmation'],
        'website_discovery' => ['user_domain', 'search_result', 'directory', 'manual'],
        'search_intelligence' => ['search_console', 'bing_webmaster', 'licensed_serp', 'unavailable'],
    ];

    /** Edge kinds allowed in the registry. */
    public const EDGE_KINDS = ['control', 'conditional', 'failure', 'fallback'];

    /** Node ids that form the N017 -> N024 pipeline chain, in order. */
    public const PIPELINE_CHAIN = ['N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024'];

    private static ?array $registryCache = null;

    // ------------------------------------------------------------------
    // Registry
    // ------------------------------------------------------------------

    public static function registryPath(): string
    {
        return dirname(__DIR__, 3) . '/resources/data/acquisition-graph.json';
    }

    public static function registry(): array
    {
        if (self::$registryCache === null) {
            $path = self::registryPath();
            if (!is_readable($path)) {
                throw new \RuntimeException("Acquisition graph registry not found: {$path}");
            }
            $data = json_decode((string) file_get_contents($path), true);
            if (!is_array($data)) {
                throw new \RuntimeException("Acquisition graph registry is not valid JSON: {$path}");
            }
            self::$registryCache = $data;
        }
        return self::$registryCache;
    }

    /** @return array<int, array> */
    public static function nodes(): array
    {
        return self::registry()['nodes'];
    }

    /** @return array<int, array> */
    public static function edges(): array
    {
        return self::registry()['edges'];
    }

    public static function node(string $id): ?array
    {
        foreach (self::nodes() as $n) {
            if ($n['id'] === $id) {
                return $n;
            }
        }
        return null;
    }

    public static function edge(string $id): ?array
    {
        foreach (self::edges() as $e) {
            if ($e['id'] === $id) {
                return $e;
            }
        }
        return null;
    }

    /** @return array<int, array> */
    public static function incoming(string $id): array
    {
        return array_values(array_filter(self::edges(), static fn (array $e): bool => $e['target'] === $id));
    }

    /** @return array<int, array> */
    public static function outgoing(string $id): array
    {
        return array_values(array_filter(self::edges(), static fn (array $e): bool => $e['source'] === $id));
    }

    /** Edges that pass control forward: control + conditional only. */
    public static function controlEdges(): array
    {
        return array_values(array_filter(self::edges(), static function (array $e): bool {
            return in_array($e['kind'], ['control', 'conditional'], true);
        }));
    }

    /** @return array<int, array> failure edges (branch -> N025). */
    public static function failureEdges(): array
    {
        return array_values(array_filter(self::edges(), static fn (array $e): bool => $e['kind'] === 'failure'));
    }

    /** @return array<int, array> fallback edges (N026 -> alternative source). */
    public static function fallbackEdges(): array
    {
        return array_values(array_filter(self::edges(), static fn (array $e): bool => $e['kind'] === 'fallback'));
    }

    /** @return array<int, string> mandatory node ids. */
    public static function mandatoryNodes(): array
    {
        return array_values(array_map(
            static fn (array $n): string => $n['id'],
            array_filter(self::nodes(), static fn (array $n): bool => !empty($n['mandatory']))
        ));
    }

    /** @return array<int, string> optional node ids (branches + N006 domain discovery). */
    public static function optionalNodes(): array
    {
        return array_values(array_map(
            static fn (array $n): string => $n['id'],
            array_filter(self::nodes(), static fn (array $n): bool => !empty($n['optional']))
        ));
    }

    /** @return array<int, string> the 12 branch node ids feeding N017. */
    public static function branchNodes(): array
    {
        return array_values(array_map(
            static fn (array $n): string => $n['id'],
            array_filter(self::nodes(), static fn (array $n): bool => !empty($n['branch']))
        ));
    }

    public static function isMandatory(string $id): bool
    {
        return in_array($id, self::MANDATORY_NODES, true);
    }

    public static function isOptional(string $id): bool
    {
        $node = self::node($id);
        return $node !== null && !empty($node['optional']);
    }

    public static function isBranch(string $id): bool
    {
        return in_array($id, self::BRANCH_NODES, true);
    }

    /** Adapter source_id for a node, or null when the node has no adapter (derived / pipeline / input). */
    public static function sourceId(string $nodeId): ?string
    {
        $node = self::node($nodeId);
        return $node['source_id'] ?? null;
    }

    /** Configured fallback node for a failed node, or null when none is configured. */
    public static function fallbackFor(string $nodeId): ?array
    {
        $node = self::node($nodeId);
        $fallbackId = $node['fallback_source_id'] ?? null;
        if ($fallbackId === null) {
            return null;
        }
        return self::node($fallbackId);
    }

    /** Configured fallback chain for a subsystem ('identity' | 'website_discovery' | 'search_intelligence'). */
    public static function fallbackChain(string $name): array
    {
        $chains = self::registry()['fallback_chains'] ?? [];
        return $chains[$name] ?? self::FALLBACK_CHAINS[$name] ?? [];
    }

    public static function failurePolicy(): array
    {
        return self::registry()['failure_policy'] ?? [];
    }

    /**
     * Topological levels over control/conditional edges only. Nodes in one
     * level have no dependency on each other and run in parallel.
     *
     * @throws \RuntimeException when the control graph contains a cycle.
     * @return array<int, array<int, string>> level index => node ids
     */
    public static function topologicalLevels(): array
    {
        $edges = self::controlEdges();
        $ids = array_map(static fn (array $n): string => $n['id'], self::nodes());
        $inDegree = array_fill_keys($ids, 0);
        $level = array_fill_keys($ids, 0);
        foreach ($edges as $e) {
            $inDegree[$e['target']]++;
        }
        $queue = array_values(array_filter($ids, static fn (string $id): bool => $inDegree[$id] === 0));
        $order = [];
        while (count($queue) > 0) {
            $n = array_shift($queue);
            $order[] = $n;
            foreach ($edges as $e) {
                if ($e['source'] !== $n) {
                    continue;
                }
                $level[$e['target']] = max($level[$e['target']], $level[$n] + 1);
                $inDegree[$e['target']]--;
                if ($inDegree[$e['target']] === 0) {
                    $queue[] = $e['target'];
                }
            }
        }
        if (count($order) !== count($ids)) {
            $left = array_values(array_diff($ids, $order));
            throw new \RuntimeException('Acquisition graph has a cycle in control edges involving: ' . implode(', ', $left) . '.');
        }
        $levels = [];
        foreach ($ids as $id) {
            $levels[$level[$id]][] = $id;
        }
        ksort($levels);
        return array_values($levels);
    }

    /** @return array<int, string> node ids in topological order. */
    public static function topologicalOrder(): array
    {
        $order = [];
        foreach (self::topologicalLevels() as $level) {
            foreach ($level as $id) {
                $order[] = $id;
            }
        }
        return $order;
    }

    /**
     * Classify a connector error. Same rules as WorkflowEngine:
     * timeout-like errors are transient, invalid/unsupported are fatal,
     * the rest are recoverable. A needs_key response is recoverable (the
     * source is unconfigured, not broken). An explicit class wins.
     */
    public static function classifyError(?string $error, ?string $given = null): string
    {
        if ($given !== null && in_array($given, ['transient', 'recoverable', 'fatal'], true)) {
            return $given;
        }
        if ($given === 'needs_key') {
            return 'recoverable';
        }
        $message = strtolower($error ?? '');
        if (str_contains($message, 'timeout') || str_contains($message, 'temporar')
            || str_contains($message, 'rate limit') || str_contains($message, '503')
            || str_contains($message, '502') || str_contains($message, 'connection')) {
            return 'transient';
        }
        if (str_contains($message, 'invalid') || str_contains($message, 'unsupported')
            || str_contains($message, 'not found') || str_contains($message, 'fatal')) {
            return 'fatal';
        }
        return 'recoverable';
    }

    /**
     * Fallback decision for a failed node (pure: no I/O).
     * Returns ['route' => 'fail'|'fallback'|'skip', 'fallback_node_id' => ?string,
     * 'fallback_source_id' => ?string, 'reason' => string].
     *
     * - Mandatory node failure (identity N002) -> 'fail' (unless a human
     *   confirmation resolves it; the runner handles that pause).
     * - Fatal error -> 'skip' (no point retrying an unrecoverable source).
     * - A configured fallback + a non-fatal class -> 'fallback'.
     * - Otherwise -> 'skip' (optional branch skipped, run continues).
     */
    public static function decideFallback(string $nodeId, string $errorClass): array
    {
        if (self::isMandatory($nodeId)) {
            return ['route' => 'fail', 'fallback_node_id' => null, 'fallback_source_id' => null,
                'reason' => "Node {$nodeId} is mandatory; its failure fails the run (subject to the identity-confirmation pause for N002)."];
        }
        if ($errorClass === 'fatal') {
            return ['route' => 'skip', 'fallback_node_id' => null, 'fallback_source_id' => null,
                'reason' => "Node {$nodeId} failed fatally; no fallback is attempted."];
        }
        $fallback = self::fallbackFor($nodeId);
        if ($fallback !== null) {
            return ['route' => 'fallback', 'fallback_node_id' => $fallback['id'],
                'fallback_source_id' => $fallback['source_id'] ?? null,
                'reason' => "Node {$nodeId} failed ({$errorClass}); trying configured fallback {$fallback['id']}."];
        }
        return ['route' => 'skip', 'fallback_node_id' => null, 'fallback_source_id' => null,
            'reason' => "Node {$nodeId} failed ({$errorClass}) and has no configured fallback; branch skipped."];
    }

    /** Registry self-checks. Returns a list of errors; [] means valid. */
    public static function validateRegistry(): array
    {
        $errors = [];
        $reg = self::registry();
        if (count($reg['nodes'] ?? []) !== 26) {
            $errors[] = 'Expected 26 nodes, found ' . count($reg['nodes'] ?? []) . '.';
        }
        if (count($reg['edges'] ?? []) !== 57) {
            $errors[] = 'Expected 57 edges, found ' . count($reg['edges'] ?? []) . '.';
        }
        $nodeIds = array_map(static fn (array $n): string => $n['id'], $reg['nodes']);
        if ($nodeIds !== array_values(array_unique($nodeIds))) {
            $errors[] = 'Duplicate node ids in the registry.';
        }
        $expectedIds = [];
        for ($i = 1; $i <= 26; $i++) {
            $expectedIds[] = 'N' . str_pad((string) $i, 3, '0', STR_PAD_LEFT);
        }
        if ($nodeIds !== $expectedIds) {
            $errors[] = 'Node ids must be exactly N001-N026 in order.';
        }
        foreach ($reg['edges'] as $e) {
            if (!in_array($e['source'], $nodeIds, true) || !in_array($e['target'], $nodeIds, true)) {
                $errors[] = "Edge {$e['id']} points at an unregistered node.";
            }
            if (!in_array($e['kind'] ?? '', self::EDGE_KINDS, true)) {
                $errors[] = "Edge {$e['id']} has an unknown kind '{$e['kind']}'.";
            }
        }
        // Mandatory set must be exactly the 11 declared nodes.
        $mandatory = self::mandatoryNodes();
        sort($mandatory);
        $expectedMandatory = self::MANDATORY_NODES;
        sort($expectedMandatory);
        if ($mandatory !== $expectedMandatory) {
            $errors[] = 'Mandatory nodes must be exactly: ' . implode(', ', self::MANDATORY_NODES) . '.';
        }
        // N017 fan-in: exactly the 12 branch nodes, each with a MERGE edge.
        $fanIn = array_values(array_map(
            static fn (array $e): string => $e['source'],
            array_filter(self::incoming(self::MERGE_NODE), static fn (array $e): bool => $e['kind'] === 'control')
        ));
        sort($fanIn);
        $expectedFanIn = self::BRANCH_NODES;
        sort($expectedFanIn);
        if ($fanIn !== $expectedFanIn) {
            $errors[] = 'N017 must have exactly the 12 branch nodes as incoming control edges; found: ' . implode(', ', $fanIn) . '.';
        }
        // Pipeline chain intact.
        $chain = self::PIPELINE_CHAIN;
        for ($i = 0; $i < count($chain) - 1; $i++) {
            $found = false;
            foreach (self::outgoing($chain[$i]) as $e) {
                if ($e['target'] === $chain[$i + 1] && $e['kind'] === 'control') {
                    $found = true;
                    break;
                }
            }
            if (!$found) {
                $errors[] = "Pipeline chain is broken: no control edge {$chain[$i]} -> {$chain[$i + 1]}.";
            }
        }
        // Failure edges: every branch node -> N025, plus N025 -> N026.
        $failureSources = array_values(array_map(
            static fn (array $e): string => $e['source'],
            self::failureEdges()
        ));
        sort($failureSources);
        if ($failureSources !== $expectedFanIn) {
            $errors[] = 'Every branch node must have a failure edge to N025; found sources: ' . implode(', ', $failureSources) . '.';
        }
        $route = false;
        foreach (self::outgoing('N025') as $e) {
            if ($e['target'] === 'N026') {
                $route = true;
            }
        }
        if (!$route) {
            $errors[] = 'Missing route edge N025 -> N026.';
        }
        // Fallback edges: one N026 -> alternative per node that declares a fallback_source_id.
        foreach (self::nodes() as $n) {
            $fb = $n['fallback_source_id'] ?? null;
            if ($fb === null) {
                continue;
            }
            $found = false;
            foreach (self::fallbackEdges() as $e) {
                if ($e['source'] === 'N026' && $e['target'] === $fb) {
                    $found = true;
                    break;
                }
            }
            if (!$found) {
                $errors[] = "Node {$n['id']} declares fallback {$fb} but no N026 -> {$fb} fallback edge exists.";
            }
        }
        // Branch nodes: every branch except N013 (derived from N011) must have an adapter source_id.
        foreach (self::BRANCH_NODES as $branch) {
            if ($branch === 'N013') {
                continue;
            }
            if (self::sourceId($branch) === null) {
                $errors[] = "Branch node {$branch} has no adapter source_id.";
            }
        }
        // No cycles in control edges.
        try {
            self::topologicalLevels();
        } catch (\RuntimeException $ex) {
            $errors[] = $ex->getMessage();
        }
        return $errors;
    }
}
