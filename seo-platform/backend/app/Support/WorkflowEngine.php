<?php

namespace App\Support;

/**
 * Workflow engine for the AI Report Intelligence Engine.
 *
 * Runs the 28-node / 37-edge workflow graph from
 * backend/resources/data/intelligence-graph.json (copied from
 * Report_Intelligence_Graph.html). Deterministic: no LLM, no network, no
 * API key. The pipeline stages themselves are NOT here — the caller
 * supplies a $stageRunner callable fn(string $nodeId, array $ctx): array
 * returning ['status' => 'completed'|'failed'|'skipped', 'output' => [...],
 * 'evidence' => [...], 'claims' => [...], 'log' => '...',
 * 'error' => '...', 'error_class' => 'transient'|'recoverable'|'fatal',
 * 'min_confidence' => float, 'pass' => bool, 'flagged_claims' => [...],
 * 'verification_status' => 'verified'|'partial'|..., 'repair_target' => ...].
 * The engine works with a stub runner too.
 *
 * Semantics implemented (all from the HTML):
 * - Topological levels over control edges only (FEEDBACK, ERROR and
 *   REFERENCE edges carry no forward control). Nodes in one level run
 *   in parallel conceptually; this synchronous engine runs them in
 *   level order.
 * - PARALLEL fan-out at N004 (E004/E005/E011); N005, N010, N011 optional.
 * - MERGE join at N012: requires N008 + N009 COMPLETED; optional inputs
 *   N005/N011 are taken only if COMPLETED before the 600s soft deadline.
 *   The deadline is supplied in the run context as opts['deadline']
 *   (bool true = passed, or a timestamp/seconds value compared with
 *   opts['now']) or opts['deadline_passed']. This synchronous engine
 *   cannot wait: at merge time it evaluates the deadline flag, marks a
 *   missing optional input SKIPPED when the deadline has passed, and
 *   proceeds. A future async runner would wait until the deadline.
 * - FEEDBACK loops with max attempts parsed from the edge condition:
 *   E031 max 2, E037 max 3. Exceeding the max marks the node FAILED;
 *   the engine never loops forever (a 500-iteration guard also applies).
 * - ERROR classification (transient / recoverable / fatal) via the
 *   runner's error_class, else an opts['classifyError'] hook
 *   fn($nodeId, $error): string, else a default rule (timeout-like
 *   errors are transient, invalid/unsupported are fatal, the rest
 *   recoverable). Transient -> N025 -> N028 -> E037 retries only the
 *   failed node. Recoverable -> N025 -> N026; a repair targeting
 *   rendering follows E031 back to N021. Fatal ends the run as FAILED
 *   with partial artifacts kept.
 * - CONDITIONAL edges are followed only when their condition is true
 *   (conditions may be overridden via opts['conditions'][edgeId]).
 * - QA gate N023: min_confidence >= 0.8 is required to proceed to N024.
 *   QA pass with flagged claims or min_confidence < 0.8 routes to N027
 *   (E034); the run then PAUSES with status WAITING_FOR_APPROVAL until
 *   approve() resumes it. QA failure routes to N026 (E030).
 * - Publishing N024: only verified claims are labelled verified — the
 *   runner for N024 receives only verified claims in ctx['verified_claims'].
 * - Every node state change goes through StateMachine and is recorded in
 *   the run log and in an outbox event list
 *   {event, node_id, from, to, at} kept as data on the run result. A real
 *   queue table is out of scope for this step.
 *
 * Two engine-internal loop mechanics are logged explicitly rather than
 * forced through the declared machine (the HTML simulation does the same):
 * feedback re-run of a previously COMPLETED node (E031 targets N021) is
 * recorded as a 'feedback_rerun' event, and downstream nodes reset for a
 * re-run are recorded as 'reset_for_feedback' events.
 * The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class WorkflowEngine
{
    private const MERGE_NODE = 'N012';
    private const MERGE_DEADLINE_SECONDS = 600;
    private const QA_MIN_CONFIDENCE = 0.8;
    private const ITERATION_GUARD = 500;

    private static ?array $registryCache = null;

    /** @var array<string, string> node id => state */
    private array $states = [];
    /** @var array<string, mixed> node id => runner output */
    private array $outputs = [];
    /** @var array<int, array> claims collected from runners */
    private array $claims = [];
    /** @var array<int, array> evidence collected from runners */
    private array $evidence = [];
    /** @var array<string, int> feedback edge id => retries performed */
    private array $attempts = [];
    /** @var array<int, string> human-readable run log */
    private array $log = [];
    /** @var array<int, array{event: string, node_id: string|null, from: string|null, to: string|null, at: string}> */
    private array $outbox = [];
    private string $status = 'PENDING';
    private bool $paused = false;
    private ?string $pausedNode = null;
    private ?string $error = null;
    /** @var callable|null */
    private $runner = null;
    private array $opts = [];
    private array $ctx = [];

    // ------------------------------------------------------------------
    // Registry (canonical JSON)
    // ------------------------------------------------------------------

    public static function registryPath(): string
    {
        return dirname(__DIR__, 2) . '/resources/data/intelligence-graph.json';
    }

    public static function registry(): array
    {
        if (self::$registryCache === null) {
            $path = self::registryPath();
            if (!is_readable($path)) {
                throw new \RuntimeException("Intelligence graph registry not found: {$path}");
            }
            $data = json_decode((string) file_get_contents($path), true);
            if (!is_array($data)) {
                throw new \RuntimeException("Intelligence graph registry is not valid JSON: {$path}");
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

    /** Edges that pass control forward. FEEDBACK, ERROR and REFERENCE do not. */
    public static function controlEdges(): array
    {
        return array_values(array_filter(self::edges(), static function (array $e): bool {
            return !in_array($e['edge_type'], ['FEEDBACK', 'ERROR', 'REFERENCE'], true);
        }));
    }

    public static function feedbackMaxAttempts(string $edgeId): ?int
    {
        $edge = self::edge($edgeId);
        if ($edge === null || $edge['edge_type'] !== 'FEEDBACK') {
            return null;
        }
        if (preg_match('/max (\d+)/', $edge['condition'], $m)) {
            return (int) $m[1];
        }
        return null;
    }

    /**
     * Topological levels over control edges. Nodes in one level have no
     * dependency on each other and run in parallel.
     *
     * @throws \RuntimeException when the graph (with feedback edges
     *   included, if requested) contains a cycle.
     * @return array<int, array<int, string>> level index => node ids
     */
    public static function topologicalLevels(bool $includeFeedback = false): array
    {
        $edges = $includeFeedback
            ? array_values(array_filter(self::edges(), static fn (array $e): bool => $e['edge_type'] !== 'ERROR' && $e['edge_type'] !== 'REFERENCE'))
            : self::controlEdges();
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
            throw new \RuntimeException('Workflow graph has a cycle involving: ' . implode(', ', $left) . '. Only declared FEEDBACK edges may form cycles.');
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

    /** Registry self-checks: counts, dangling edges, feedback limits. */
    public static function validateRegistry(): array
    {
        $errors = [];
        $reg = self::registry();
        if (count($reg['nodes'] ?? []) !== 28) {
            $errors[] = 'Expected 28 nodes, found ' . count($reg['nodes'] ?? []) . '.';
        }
        if (count($reg['edges'] ?? []) !== 37) {
            $errors[] = 'Expected 37 edges, found ' . count($reg['edges'] ?? []) . '.';
        }
        if (count($reg['states']['states'] ?? []) !== 10) {
            $errors[] = 'Expected 10 states.';
        }
        if (count($reg['knowledge_graph']['entities'] ?? []) !== 20) {
            $errors[] = 'Expected 20 knowledge entities.';
        }
        if (count($reg['knowledge_graph']['relationships'] ?? []) !== 25) {
            $errors[] = 'Expected 25 knowledge relationships.';
        }
        $nodeIds = array_map(static fn (array $n): string => $n['id'], $reg['nodes']);
        foreach ($reg['edges'] as $e) {
            if (!in_array($e['source'], $nodeIds, true) || !in_array($e['target'], $nodeIds, true)) {
                $errors[] = "Edge {$e['id']} points at an unregistered node.";
            }
            if ($e['edge_type'] === 'FEEDBACK' && self::feedbackMaxAttempts($e['id']) === null) {
                $errors[] = "Feedback edge {$e['id']} carries no max attempt limit.";
            }
        }
        try {
            self::topologicalLevels(false);
        } catch (\RuntimeException $ex) {
            $errors[] = $ex->getMessage();
        }
        try {
            self::topologicalLevels(true);
            $errors[] = 'Expected a cycle when feedback edges are included; none found.';
        } catch (\RuntimeException $ex) {
            // Expected: cycles exist only through declared FEEDBACK edges.
        }
        return $errors;
    }

    // ------------------------------------------------------------------
    // Execution
    // ------------------------------------------------------------------

    /**
     * Run the workflow.
     *
     * @param array $input business input (AnalysisRequest fields; may carry
     *   'plan' => ['includes_company_research' => bool, 'includes_competitors' => bool]
     *   and 'claims' => [...]).
     * @param callable $stageRunner fn(string $nodeId, array $ctx): array
     * @param array $opts ['deadline'|'deadline_passed'|'now', 'conditions' => [edgeId => bool|callable],
     *   'classifyError' => callable($nodeId, $error): string]
     */
    public function run(array $input, callable $stageRunner, array $opts = []): array
    {
        $this->runner = $stageRunner;
        $this->opts = $opts;
        $this->states = [];
        foreach (self::nodes() as $n) {
            $this->states[$n['id']] = StateMachine::PENDING;
        }
        $this->outputs = [];
        $this->claims = $input['claims'] ?? [];
        $this->evidence = $input['evidence'] ?? [];
        $this->attempts = [];
        $this->log = [];
        $this->outbox = [];
        $this->status = 'RUNNING';
        $this->paused = false;
        $this->pausedNode = null;
        $this->error = null;
        $this->ctx = ['input' => $input];
        $this->log[] = 'Run started.';
        $this->drive();
        return $this->result();
    }

    /**
     * Resume a run paused at N027 (human approval). $approved=true
     * completes the approval and continues to publishing; false rejects
     * it and cancels the run.
     */
    public function approve(bool $approved = true, ?string $by = null): array
    {
        if (!$this->paused || $this->pausedNode === null) {
            return ['ok' => false, 'error' => 'No run is waiting for approval.'];
        }
        $nodeId = $this->pausedNode;
        $this->paused = false;
        $this->pausedNode = null;
        if ($approved) {
            $this->transition($nodeId, StateMachine::COMPLETED, 'approved' . ($by !== null ? " by {$by}" : ''));
            $this->log[] = "{$nodeId} Human approval: approved" . ($by !== null ? " by {$by}" : '') . '.';
            $this->drive();
        } else {
            $this->transition($nodeId, StateMachine::CANCELLED, 'rejected' . ($by !== null ? " by {$by}" : ''));
            $this->status = 'CANCELLED';
            $this->log[] = "{$nodeId} Human approval: rejected; run CANCELLED.";
        }
        return array_merge(['ok' => true], $this->result());
    }

    /** Cancel a paused run (approval expired / operator cancelled). */
    public function cancelPaused(?string $reason = null): array
    {
        if (!$this->paused || $this->pausedNode === null) {
            return ['ok' => false, 'error' => 'No run is waiting for approval.'];
        }
        $nodeId = $this->pausedNode;
        $this->paused = false;
        $this->pausedNode = null;
        $this->transition($nodeId, StateMachine::CANCELLED, $reason ?? 'approval expired after 72h');
        $this->status = 'CANCELLED';
        return array_merge(['ok' => true], $this->result());
    }

    public function result(): array
    {
        return [
            'status' => $this->status,
            'states' => $this->states,
            'outputs' => $this->outputs,
            'claims' => $this->claims,
            'published_claims' => EvidenceGraph::verifiedClaimsOnly($this->claims),
            'attempts' => $this->attempts,
            'paused_node' => $this->pausedNode,
            'error' => $this->error,
            'log' => $this->log,
            'outbox' => $this->outbox,
        ];
    }

    public function states(): array
    {
        return $this->states;
    }

    /**
     * Snapshot the whole run state (for persistence across HTTP requests).
     * The controller stores this JSON with the run record so a run paused
     * at N027 can be resumed later via restore() + approve(): the engine
     * object itself does not survive the request. All fields are plain
     * arrays/scalars, so the snapshot JSON-encodes cleanly. Added for the
     * intelligence-run API; it changes no existing engine behaviour.
     */
    public function snapshot(): array
    {
        return [
            'states' => $this->states,
            'outputs' => $this->outputs,
            'claims' => $this->claims,
            'evidence' => $this->evidence,
            'attempts' => $this->attempts,
            'log' => $this->log,
            'outbox' => $this->outbox,
            'status' => $this->status,
            'paused' => $this->paused,
            'paused_node' => $this->pausedNode,
            'error' => $this->error,
            'ctx' => $this->ctx,
        ];
    }

    /**
     * Restore a snapshot taken by snapshot(). The caller supplies the
     * stageRunner again (a fresh IntelligenceRunner bound to the same run
     * directory) and the run opts; the engine then continues exactly where
     * it paused, e.g. approve() resumes a WAITING_FOR_APPROVAL run.
     */
    public function restore(array $snapshot, callable $stageRunner, array $opts = []): void
    {
        $this->runner = $stageRunner;
        $this->opts = $opts;
        $this->states = $snapshot['states'] ?? [];
        $this->outputs = $snapshot['outputs'] ?? [];
        $this->claims = $snapshot['claims'] ?? [];
        $this->evidence = $snapshot['evidence'] ?? [];
        $this->attempts = $snapshot['attempts'] ?? [];
        $this->log = $snapshot['log'] ?? [];
        $this->outbox = $snapshot['outbox'] ?? [];
        $this->status = $snapshot['status'] ?? 'PENDING';
        $this->paused = (bool) ($snapshot['paused'] ?? false);
        $this->pausedNode = $snapshot['paused_node'] ?? null;
        $this->error = $snapshot['error'] ?? null;
        $this->ctx = $snapshot['ctx'] ?? [];
    }

    public function log(): array
    {
        return $this->log;
    }

    public function outbox(): array
    {
        return $this->outbox;
    }

    public function isPaused(): bool
    {
        return $this->paused;
    }

    // ------------------------------------------------------------------
    // Drive loop
    // ------------------------------------------------------------------

    private function drive(): void
    {
        $guard = 0;
        while ($guard++ < self::ITERATION_GUARD) {
            if ($this->paused || $this->status === 'FAILED' || $this->status === 'CANCELLED') {
                return;
            }
            $progress = false;
            foreach (self::topologicalOrder() as $id) {
                if ($this->paused || $this->status === 'FAILED' || $this->status === 'CANCELLED') {
                    return;
                }
                if ($this->states[$id] !== StateMachine::PENDING && $this->states[$id] !== StateMachine::READY) {
                    continue;
                }
                if ($id === 'N025') {
                    continue; // ERROR edges only: N025 runs from the failure handler.
                }
                if ($this->hasFalseRequiredCondition($id)) {
                    $this->transition($id, StateMachine::SKIPPED, 'incoming condition false');
                    $progress = true;
                    break;
                }
                if ($this->hasFailedRequiredPredecessor($id)) {
                    if ($this->isOptionalNode($id)) {
                        $this->transition($id, StateMachine::SKIPPED, 'optional branch skipped: required upstream failed');
                    } else {
                        $this->transition($id, StateMachine::BLOCKED, 'a required upstream node failed');
                        $this->failRun("Node {$id} BLOCKED: a required upstream node failed.");
                    }
                    $progress = true;
                    break;
                }
                if ($this->hasSkippedRequiredPredecessor($id)) {
                    $this->transition($id, StateMachine::SKIPPED, 'required upstream skipped');
                    $progress = true;
                    break;
                }
                if (!$this->isEligible($id)) {
                    continue;
                }
                $this->runNode($id);
                $progress = true;
                break; // Re-scan from the top: eligibility changed.
            }
            if (!$progress) {
                break;
            }
        }
        if ($guard >= self::ITERATION_GUARD) {
            $this->failRun('Iteration guard reached; possible loop in the workflow.');
            return;
        }
        if ($this->paused || $this->status === 'FAILED' || $this->status === 'CANCELLED') {
            return;
        }
        if (($this->states['N024'] ?? null) === StateMachine::COMPLETED) {
            // Nodes never triggered (error path, approval) end SKIPPED,
            // as in the HTML simulation ('condition not met').
            foreach (self::topologicalOrder() as $id) {
                if ($this->states[$id] === StateMachine::PENDING) {
                    $this->transition($id, StateMachine::SKIPPED, 'condition not met');
                }
            }
            $this->status = 'COMPLETED';
            $this->log[] = 'Run COMPLETED: report published (N024).';
        } elseif (in_array(StateMachine::FAILED, $this->states, true)) {
            $this->status = 'FAILED';
        } elseif (in_array(StateMachine::BLOCKED, $this->states, true)) {
            $this->status = 'BLOCKED';
            $this->failRun('Run BLOCKED: a required node could not proceed.');
        } else {
            $this->status = 'BLOCKED';
            $this->error = 'Run stalled: N024 never completed and no node failed.';
            $this->log[] = $this->error;
        }
    }

    private function failRun(string $error): void
    {
        $this->status = 'FAILED';
        $this->error = $error;
        $this->log[] = $error . ' Partial artifacts kept.';
    }

    // ------------------------------------------------------------------
    // Eligibility
    // ------------------------------------------------------------------

    private function isOptionalNode(string $id): bool
    {
        $node = self::node($id);
        return $node !== null && !empty($node['optional']);
    }

    /** Required incoming control edges (DATA/DEPENDENCY/PARALLEL, MERGE required). */
    private function requiredIncoming(string $id): array
    {
        $out = [];
        foreach (self::incoming($id) as $e) {
            if (in_array($e['edge_type'], ['FEEDBACK', 'ERROR', 'REFERENCE'], true)) {
                continue;
            }
            if ($e['edge_type'] === 'MERGE' && str_contains($e['condition'], 'optional')) {
                continue;
            }
            if (in_array($e['edge_type'], ['DATA', 'DEPENDENCY', 'PARALLEL', 'MERGE'], true)) {
                $out[] = $e;
            }
        }
        return $out;
    }

    /** CONDITIONAL / APPROVAL incoming edges (alternative paths, OR). */
    private function conditionalIncoming(string $id): array
    {
        $out = [];
        foreach (self::incoming($id) as $e) {
            if (in_array($e['edge_type'], ['CONDITIONAL', 'APPROVAL'], true)) {
                $out[] = $e;
            }
        }
        return $out;
    }

    private function hasFailedRequiredPredecessor(string $id): bool
    {
        foreach ($this->requiredIncoming($id) as $e) {
            if (($this->states[$e['source']] ?? null) === StateMachine::FAILED) {
                return true;
            }
        }
        return false;
    }

    /** A required incoming edge whose condition is false (e.g. plan excludes the branch). */
    private function hasFalseRequiredCondition(string $id): bool
    {
        foreach ($this->requiredIncoming($id) as $e) {
            if (($this->states[$e['source']] ?? null) === StateMachine::COMPLETED && !$this->evaluateCondition($e)) {
                return true;
            }
        }
        return false;
    }

    private function hasSkippedRequiredPredecessor(string $id): bool
    {
        foreach ($this->requiredIncoming($id) as $e) {
            if (($this->states[$e['source']] ?? null) === StateMachine::SKIPPED) {
                return true;
            }
        }
        return false;
    }

    private function isEligible(string $id): bool
    {
        $required = $this->requiredIncoming($id);
        foreach ($required as $e) {
            if (($this->states[$e['source']] ?? null) !== StateMachine::COMPLETED) {
                return false;
            }
            if (!$this->evaluateCondition($e)) {
                return false;
            }
        }
        $conditional = $this->conditionalIncoming($id);
        if (count($required) === 0 && count($conditional) > 0) {
            foreach ($conditional as $e) {
                if (($this->states[$e['source']] ?? null) === StateMachine::COMPLETED && $this->evaluateCondition($e)) {
                    return true;
                }
            }
            return false;
        }
        return true;
    }

    /**
     * Evaluate an edge condition. Known edges read the QA result, the
     * error class, the verification status or the research plan; any edge
     * may be overridden via opts['conditions'][edgeId] (bool or callable).
     */
    private function evaluateCondition(array $edge): bool
    {
        $id = $edge['id'];
        $overrides = $this->opts['conditions'] ?? [];
        if (array_key_exists($id, $overrides)) {
            $value = $overrides[$id];
            return is_callable($value) ? (bool) $value($edge, $this->ctx) : (bool) $value;
        }
        $qa = $this->ctx['qa'] ?? [];
        switch ($id) {
            case 'E004':
                return ($this->ctx['input']['plan']['includes_company_research'] ?? true) !== false;
            case 'E011':
                return ($this->ctx['input']['plan']['includes_competitors'] ?? true) !== false;
            case 'E018':
                $status = $this->ctx['verification_status'] ?? null;
                return $status === null || in_array($status, ['verified', 'partial'], true);
            case 'E027':
                return !empty($qa['pass']) && ((float) ($qa['min_confidence'] ?? 0)) >= self::QA_MIN_CONFIDENCE;
            case 'E030':
                return array_key_exists('pass', $qa) && empty($qa['pass']);
            case 'E032':
                return ($this->ctx['error_class'] ?? null) === 'recoverable';
            case 'E034':
                return !empty($qa['pass'])
                    && (!empty($qa['flagged_claims']) || ((float) ($qa['min_confidence'] ?? 1)) < self::QA_MIN_CONFIDENCE);
            case 'E036':
                return ($this->ctx['error_class'] ?? null) === 'transient';
            default:
                return true;
        }
    }

    private function deadlinePassed(): bool
    {
        if (array_key_exists('deadline_passed', $this->opts)) {
            return (bool) $this->opts['deadline_passed'];
        }
        if (array_key_exists('deadline', $this->opts)) {
            $deadline = $this->opts['deadline'];
            if ($deadline === true) {
                return true;
            }
            if (is_numeric($deadline) && isset($this->opts['now'])) {
                return (float) $this->opts['now'] >= (float) $deadline;
            }
        }
        return false;
    }

    // ------------------------------------------------------------------
    // Node execution
    // ------------------------------------------------------------------

    private function transition(string $nodeId, string $to, ?string $reason = null): void
    {
        $from = $this->states[$nodeId];
        $to = StateMachine::transition($from, $to); // Throws on undeclared transitions.
        $this->states[$nodeId] = $to;
        $this->record($nodeId, $from, $to, $reason);
    }

    private function record(string $nodeId, ?string $from, ?string $to, ?string $reason = null): void
    {
        $at = gmdate('Y-m-d\TH:i:s\Z');
        $this->outbox[] = ['event' => 'node_state_changed', 'node_id' => $nodeId, 'from' => $from, 'to' => $to, 'at' => $at];
        $this->log[] = "{$nodeId} {$from} -> {$to}" . ($reason !== null ? " ({$reason})" : '') . '.';
    }

    /** An engine-internal event that is not a declared state transition (feedback re-run / reset). */
    private function recordEvent(string $event, ?string $nodeId, ?string $from, ?string $to): void
    {
        $at = gmdate('Y-m-d\TH:i:s\Z');
        $this->outbox[] = ['event' => $event, 'node_id' => $nodeId, 'from' => $from, 'to' => $to, 'at' => $at];
        $this->log[] = "{$event}: {$nodeId} {$from} -> {$to}.";
    }

    private function runNode(string $id): void
    {
        if ($this->states[$id] === StateMachine::PENDING) {
            $this->transition($id, StateMachine::READY);
        }
        $this->transition($id, StateMachine::RUNNING);

        // MERGE join at N012: required inputs must be COMPLETED; optional
        // inputs are taken only if COMPLETED, else SKIPPED once the soft
        // deadline has passed. The run proceeds without them either way.
        $merge = null;
        if ($id === self::MERGE_NODE) {
            $merge = $this->prepareMerge();
        }
        // Publishing: only verified claims are labelled verified.
        if ($id === 'N024') {
            $this->ctx['verified_claims'] = EvidenceGraph::verifiedClaimsOnly($this->claims);
        }
        // Human approval: pause instead of running a stage.
        if ($id === 'N027') {
            $this->transition($id, StateMachine::WAITING_FOR_APPROVAL, 'QA pass but flagged claims or low confidence remain');
            $this->paused = true;
            $this->pausedNode = $id;
            $this->status = 'WAITING_FOR_APPROVAL';
            $this->log[] = 'Run PAUSED: waiting for human approval at N027.';
            return;
        }

        $ctx = array_merge($this->ctx, [
            'outputs' => $this->outputs,
            'claims' => $this->claims,
            'evidence' => $this->evidence,
            'attempts' => $this->attempts,
            'deadline_passed' => $this->deadlinePassed(),
            'merge' => $merge,
        ]);
        $runner = $this->runner;
        try {
            $result = $runner($id, $ctx);
        } catch (\Throwable $ex) {
            $result = ['status' => 'failed', 'error' => $ex->getMessage()];
        }
        if (!is_array($result)) {
            $result = ['status' => 'completed', 'output' => $result];
        }
        $status = $result['status'] ?? 'completed';
        if (!empty($result['log'])) {
            $this->log[] = "{$id}: {$result['log']}";
        }
        if ($status === 'skipped') {
            // No RUNNING -> SKIPPED transition is declared; a stage that
            // reports nothing to do is reset to PENDING (logged as an
            // engine-internal event, like a feedback reset) and then
            // skipped from PENDING, which is declared.
            $this->recordEvent('stage_skipped', $id, StateMachine::RUNNING, StateMachine::PENDING);
            $this->states[$id] = StateMachine::PENDING;
            $this->transition($id, StateMachine::SKIPPED, $result['error'] ?? 'stage skipped');
            return;
        }
        if ($status === 'failed') {
            $this->transition($id, StateMachine::FAILED, $result['error'] ?? 'stage failed');
            $this->handleFailure($id, $result);
            return;
        }
        if (isset($result['output'])) {
            $this->outputs[$id] = $result['output'];
        }
        if (!empty($result['claims']) && is_array($result['claims'])) {
            $this->claims = array_merge($this->claims, $result['claims']);
        }
        if (!empty($result['evidence']) && is_array($result['evidence'])) {
            $this->evidence = array_merge($this->evidence, $result['evidence']);
        }
        if ($id === 'N014' && isset($result['output']['verification_status'])) {
            $this->ctx['verification_status'] = $result['output']['verification_status'];
        }
        if ($id === 'N014' && isset($result['verification_status'])) {
            $this->ctx['verification_status'] = $result['verification_status'];
        }
        if ($id === 'N023' && isset($result['output'])) {
            $this->ctx['qa'] = $result['output'];
        }
        if ($id === 'N025' && isset($result['output']['error_class'])) {
            $this->ctx['error_class'] = $result['output']['error_class'];
        }
        $this->transition($id, StateMachine::COMPLETED, 'output passes output_schema');

        // N014 completed but nothing verified: route to the error path.
        if ($id === 'N014') {
            $vs = $this->ctx['verification_status'] ?? null;
            if ($vs !== null && !in_array($vs, ['verified', 'partial'], true)) {
                $this->log[] = "N014 verification_status is '{$vs}'; routing to error classification.";
                $this->handleFailure($id, ['error' => "verification_status is '{$vs}'", 'error_class' => $result['error_class'] ?? 'recoverable']);
                return;
            }
        }
        // QA failed (completed with pass=false): recovery via N026.
        if ($id === 'N023' && !empty($this->ctx['qa']) && empty($this->ctx['qa']['pass'])) {
            $this->log[] = 'N023 QA failed; routing to targeted recovery (N026).';
        }
        // Targeted recovery produced a rendering repair: loop back to N021.
        if ($id === 'N026') {
            $this->afterRecovery($result);
        }
    }

    private function prepareMerge(): array
    {
        $included = [];
        $deadlinePassed = $this->deadlinePassed();
        foreach (['N005', 'N011'] as $optionalId) {
            if (($this->states[$optionalId] ?? null) === StateMachine::COMPLETED) {
                $included[] = $optionalId;
            } elseif (($this->states[$optionalId] ?? null) === StateMachine::PENDING) {
                if ($deadlinePassed) {
                    $this->transition($optionalId, StateMachine::SKIPPED, 'merge soft deadline (600s) passed; optional input skipped');
                } else {
                    $this->log[] = "N012 merge: optional input {$optionalId} not ready; proceeding without it.";
                }
            }
        }
        return [
            'required' => ['N008', 'N009'],
            'optional_included' => $included,
            'deadline_seconds' => self::MERGE_DEADLINE_SECONDS,
            'deadline_passed' => $deadlinePassed,
        ];
    }

    private function classifyError(string $nodeId, ?string $error, ?string $given): string
    {
        if ($given !== null && in_array($given, ['transient', 'recoverable', 'fatal'], true)) {
            return $given;
        }
        $hook = $this->opts['classifyError'] ?? null;
        if (is_callable($hook)) {
            $class = $hook($nodeId, $error ?? '');
            if (in_array($class, ['transient', 'recoverable', 'fatal'], true)) {
                return $class;
            }
        }
        $message = strtolower($error ?? '');
        if (str_contains($message, 'timeout') || str_contains($message, 'temporar') || str_contains($message, 'rate limit') || str_contains($message, '503') || str_contains($message, '502') || str_contains($message, 'connection')) {
            return 'transient';
        }
        if (str_contains($message, 'invalid') || str_contains($message, 'unsupported') || str_contains($message, 'not found') || str_contains($message, 'fatal')) {
            return 'fatal';
        }
        return 'recoverable';
    }

    private function handleFailure(string $failedId, array $result): void
    {
        // Optional branches fail quietly: the merge proceeds without them.
        if ($this->isOptionalNode($failedId)) {
            $this->log[] = "{$failedId} is optional; continuing without it.";
            return;
        }
        // Error-path nodes themselves failing ends the run.
        if (in_array($failedId, ['N025', 'N026', 'N028'], true)) {
            $this->failRun("Error-path node {$failedId} failed.");
            return;
        }
        // QA failure is a recovery case, not an error-classification case.
        if ($failedId === 'N023' && isset($result['output']['pass']) && empty($result['output']['pass'])) {
            $this->ctx['qa'] = $result['output'];
            $this->log[] = 'N023 QA failed; routing to targeted recovery (N026).';
            return;
        }
        $errorClass = $this->classifyError($failedId, $result['error'] ?? null, $result['error_class'] ?? null);
        $this->ctx['error_class'] = $errorClass;
        $this->ctx['failed_node'] = $failedId;
        $this->log[] = "{$failedId} classified as {$errorClass}.";
        if ($errorClass === 'fatal') {
            $this->failRun("Node {$failedId} failed (fatal).");
            return;
        }
        // Classify through N025 (E028/E029), then branch on the class.
        $this->runNode('N025');
        if ($this->status === 'FAILED') {
            return;
        }
        $errorClass = $this->ctx['error_class'] ?? $errorClass;
        if ($errorClass === 'transient') {
            $this->runNode('N028');
            if ($this->status === 'FAILED') {
                return;
            }
            if (!$this->requeueNode($failedId, 'E037')) {
                $this->failRun("Node {$failedId} failed: feedback E037 max 3 attempts exceeded.");
            }
            return;
        }
        // Recoverable: targeted recovery (N026); its completed branch
        // follows E031 when the repair targets rendering.
        $this->runNode('N026');
        if ($this->status === 'FAILED') {
            return;
        }
        if (!isset($this->attempts['E031']) || $this->attempts['E031'] === 0) {
            // N026 ran but produced no rendering repair: no path forward.
            $this->failRun("Node {$failedId} failed (recoverable) and no rendering repair was produced.");
        }
    }

    /** After N026 completes: a rendering repair loops back to N021 (E031, max 2). */
    private function afterRecovery(array $result): void
    {
        $target = $result['output']['repair_target'] ?? $result['repair_target'] ?? null;
        if ($target === 'rendering') {
            if (($this->states['N021'] ?? null) !== StateMachine::COMPLETED) {
                $this->failRun('Repair targets rendering but N021 has not run; cannot loop back.');
                return;
            }
            if (!$this->requeueNode('N021', 'E031')) {
                $this->failRun('Repair loop E031 max 2 attempts exceeded.');
            }
            return;
        }
        $this->log[] = 'N026 repair target is not rendering; no feedback path applies.';
    }

    /**
     * Requeue a node for another attempt via a FEEDBACK edge.
     * Returns false when the edge's max attempts are exceeded.
     */
    private function requeueNode(string $nodeId, string $edgeId): bool
    {
        $max = self::feedbackMaxAttempts($edgeId);
        $this->attempts[$edgeId] = ($this->attempts[$edgeId] ?? 0) + 1;
        if ($max !== null && $this->attempts[$edgeId] >= $max) {
            return false;
        }
        $from = $this->states[$nodeId];
        if ($from === StateMachine::FAILED) {
            $this->transition($nodeId, StateMachine::RETRYING, "feedback {$edgeId} attempt {$this->attempts[$edgeId]} of {$max}");
            $this->transition($nodeId, StateMachine::READY, 'backoff elapsed');
        } elseif ($from === StateMachine::COMPLETED) {
            // Engine-internal loop step (see class docblock): the HTML
            // simulation re-runs N021 as RETRYING after it completed.
            $this->recordEvent('feedback_rerun', $nodeId, $from, StateMachine::RETRYING);
            $this->states[$nodeId] = StateMachine::RETRYING;
            $this->transition($nodeId, StateMachine::READY, 'backoff elapsed');
        } else {
            $this->states[$nodeId] = StateMachine::READY;
            $this->recordEvent('feedback_rerun', $nodeId, $from, StateMachine::READY);
        }
        $this->resetDownstream($nodeId);
        unset($this->ctx['error_class'], $this->ctx['failed_node'], $this->ctx['qa'], $this->ctx['verification_status']);
        return true;
    }

    /** Reset nodes downstream of a requeued node so they run again. */
    private function resetDownstream(string $nodeId): void
    {
        $seen = [$nodeId => true];
        $queue = [$nodeId];
        while (count($queue) > 0) {
            $current = array_shift($queue);
            foreach (self::outgoing($current) as $e) {
                // FEEDBACK edges loop back to earlier stages and REFERENCE
                // edges pass no control: neither is a downstream reset.
                if (in_array($e['edge_type'], ['FEEDBACK', 'REFERENCE'], true)) {
                    continue;
                }
                $target = $e['target'];
                if (isset($seen[$target])) {
                    continue;
                }
                $seen[$target] = true;
                $queue[] = $target;
                $state = $this->states[$target] ?? null;
                if (in_array($state, [StateMachine::FAILED, StateMachine::COMPLETED, StateMachine::BLOCKED, StateMachine::SKIPPED], true)) {
                    $this->recordEvent('reset_for_feedback', $target, $state, StateMachine::PENDING);
                    $this->states[$target] = StateMachine::PENDING;
                }
            }
        }
    }
}
