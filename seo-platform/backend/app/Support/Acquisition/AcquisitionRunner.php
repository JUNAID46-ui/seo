<?php

namespace App\Support\Acquisition;

use App\Support\StateMachine;

/**
 * Acquisition runner: executes G_ACQUISITION.
 *
 * How it runs (mirrors WorkflowEngine's drive/transition/outbox shape):
 * - N001 validates the business input.
 * - N002 resolves identity through the configurable identity fallback
 *   chain (spec section 17): official website -> company registry ->
 *   Google Places -> licensed provider -> manual confirmation. The
 *   identity work itself is the sibling agent's adapter: the runner
 *   calls adapters['identity'] (or per-step adapters
 *   'identity.official_website', 'identity.company_registry',
 *   'identity.google_places', 'identity.licensed_provider') and never
 *   contains provider-specific logic. Below-threshold confidence pauses
 *   the run in 'pending_identity' (N002 WAITING_FOR_APPROVAL);
 *   resumeWithConfirmedIdentity() continues it. A hard identity
 *   failure (adapter status 'failed') fails the run.
 * - N003 plans the branches; N006 discovers the domain through the
 *   website-discovery chain (user domain -> search result -> directory
 *   -> manual).
 * - Branches fan out from N003 and run independently: an optional
 *   branch failure never stops unrelated branches.
 * - Any connector failure goes through N025 (classification) -> N026
 *   (fallback). The fallback walks the node's configured fallback
 *   chain step by step (e.g. search intelligence: Search Console ->
 *   Bing -> licensed SERP -> unavailable-data status). A fallback must
 *   never silently change data meaning: guardFallbackMeaning() checks
 *   the evidence type, and estimated keyword volume can never fill
 *   first-party clicks/impressions fields -- those are left
 *   NOT_AVAILABLE instead.
 * - N017 merge join waits for all non-failed branches and requires
 *   identity (N002) plus at least one successful source branch.
 * - N017-N024 run through AcquisitionPipeline. N024 is the
 *   completeness gate: the run is 'PARTIAL', never 'COMPLETED', when
 *   a mandatory branch/field is missing or the website branch is
 *   missing. Partial runs are stored and labelled partial, never
 *   published as complete.
 *
 * The runner takes an adapter map: source_id => fn(array $input):
 * array returning the COMMON ADAPTER RESPONSE. It contains no
 * provider-specific logic. 'needs_key' means the source is key-gated
 * and unconfigured -- never fake data in that case. 'skipped' (contract
 * update from the sibling adapter agent) means the adapter cleanly
 * declined -- e.g. Common Crawl historical data not needed for the run:
 * a clean non-failure, the branch contributes nothing, and it is not
 * counted as missing data at N024.
 *
 * Resume after interruption (spec section 23 criterion 16): state is
 * persisted to the run JSON after EVERY node transition (see
 * transition()), and resume($runId, $adapters) / run() on a restored
 * runner continues from the last completed node instead of
 * restarting -- completed branch adapters are not called again.
 * opts['interrupt_after_node'] simulates an interruption after a
 * node completes (used by tests).
 *
 * Runs are stored as JSON under storage/app/acquisition/runs/{run_id}/
 * (run.json + pipeline.json), like IntelligenceRunner does for
 * storage/app/intelligence/runs/{id}/.
 *
 * The JS mirror is frontend/src/lib/acquisitionEngine.js.
 */
final class AcquisitionRunner
{
    public const MERGE_NODE = 'N017';

    private string $runId;
    private array $input;
    private string $runDir;
    private array $opts;

    /** @var array<string, string> node id => state */
    private array $states = [];
    /** @var array<string, mixed> node id => output */
    private array $outputs = [];
    /** @var array<string, array> node id => adapter response (successful branches) */
    private array $branchResults = [];
    /** @var array<string, array> node id => failure info */
    private array $failures = [];
    /** @var array<int, string> branches whose adapter cleanly returned status 'skipped' (not failures, not missing data) */
    private array $cleanSkipped = [];
    private ?array $identity = null;
    private ?string $domain = null;
    private ?string $domainStep = null;
    private array $plan = [];
    private array $attempts = [];
    private array $log = [];
    /** @var array<int, array{event: string, node_id: string|null, from: string|null, to: string|null, at: string}> */
    private array $outbox = [];
    private string $status = 'PENDING';
    private bool $paused = false;
    private ?string $pausedNode = null;
    private ?string $error = null;
    private bool $started = false;
    private ?array $completeness = null;
    private ?array $verification = null;
    private ?array $persistence = null;
    /** @var array<string, callable> */
    private array $adapters = [];

    public function __construct(string $runId, array $input, ?string $runDir = null, array $opts = [])
    {
        $this->runId = $runId;
        $this->input = $input;
        $this->runDir = rtrim($runDir ?? self::defaultRunDir($runId), '/');
        $this->opts = $opts;
        foreach (AcquisitionGraph::nodes() as $n) {
            $this->states[$n['id']] = StateMachine::PENDING;
        }
    }

    public static function defaultRunDir(string $runId): string
    {
        return dirname(__DIR__, 3) . '/storage/app/acquisition/runs/' . $runId;
    }

    public function runId(): string
    {
        return $this->runId;
    }

    public function runDir(): string
    {
        return $this->runDir;
    }

    public function states(): array
    {
        return $this->states;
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

    public function identity(): ?array
    {
        return $this->identity;
    }

    // ------------------------------------------------------------------
    // Run / resume
    // ------------------------------------------------------------------

    /**
     * Run (or continue) the acquisition. Re-entrant: on a restored or
     * interrupted runner it continues from the last completed node;
     * completed branch adapters are not called again. Terminal runs
     * return their stored result unchanged.
     *
     * @param array<string, callable> $adapters source_id => fn(array $input): array
     */
    public function run(array $adapters, array $opts = []): array
    {
        $this->adapters = array_merge($this->adapters, $adapters);
        $this->opts = array_merge($this->opts, $opts);
        if (in_array($this->status, ['COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'], true)) {
            return $this->result();
        }
        if (!$this->started) {
            $this->started = true;
            $this->status = 'RUNNING';
            $this->log[] = 'Acquisition run started.';
        } elseif ($this->status === 'INTERRUPTED') {
            $this->status = 'RUNNING';
            $this->log[] = 'Acquisition run resumed after interruption.';
        }
        $this->drive();
        $this->persistRun();
        return $this->result();
    }

    /**
     * Resume a run paused at N002 with a human-confirmed identity.
     * $identity: the confirmed identity record (business_name required;
     * identity_confidence defaults to 1.0, verification_status to
     * 'human_confirmed'). The confirmation endpoint itself is built by
     * another agent; this is the runner side of it.
     */
    public function resumeWithConfirmedIdentity(array $identity, array $adapters = []): array
    {
        if (!$this->paused || $this->pausedNode !== 'N002') {
            return ['ok' => false, 'error' => 'No run is waiting for identity confirmation.'];
        }
        if (empty($identity['business_name']) && empty($identity['company_name'])) {
            return ['ok' => false, 'error' => 'Confirmed identity needs a business_name.'];
        }
        $this->identity = array_merge($identity, [
            'business_name' => $identity['business_name'] ?? $identity['company_name'],
            'identity_confidence' => (float) ($identity['identity_confidence'] ?? 1.0),
            'verification_status' => $identity['verification_status'] ?? 'human_confirmed',
            'confirmed_by' => 'human',
        ]);
        $this->paused = false;
        $this->pausedNode = null;
        $this->transition('N002', StateMachine::COMPLETED, 'identity confirmed by human');
        $this->status = 'RUNNING';
        $this->log[] = 'N002 identity confirmed by human; continuing.';
        $this->adapters = array_merge($this->adapters, $adapters);
        $this->drive();
        $this->persistRun();
        return array_merge(['ok' => true], $this->result());
    }

    /**
     * Resume an interrupted run from its persisted run JSON.
     * Continues from the last completed node; completed branches are
     * not re-fetched. Returns the run result, or ['ok' => false,
     * 'error' => ...] when no persisted run exists.
     */
    public static function resume(string $runId, array $adapters, array $opts = []): array
    {
        $runDir = $opts['run_dir'] ?? self::defaultRunDir($runId);
        $path = rtrim($runDir, '/') . '/run.json';
        if (!is_readable($path)) {
            return ['ok' => false, 'error' => "No persisted acquisition run found: {$path}"];
        }
        $data = json_decode((string) file_get_contents($path), true);
        if (!is_array($data) || !isset($data['snapshot'])) {
            return ['ok' => false, 'error' => "Persisted acquisition run is unreadable: {$path}"];
        }
        $runner = new self($runId, $data['input'] ?? [], $runDir, $opts);
        $runner->restore($data['snapshot']);
        return $runner->run($adapters, $opts);
    }

    public function snapshot(): array
    {
        return [
            'states' => $this->states,
            'outputs' => $this->outputs,
            'branch_results' => $this->branchResults,
            'failures' => $this->failures,
            'clean_skipped' => $this->cleanSkipped,
            'identity' => $this->identity,
            'domain' => $this->domain,
            'domain_step' => $this->domainStep,
            'plan' => $this->plan,
            'attempts' => $this->attempts,
            'log' => $this->log,
            'outbox' => $this->outbox,
            'status' => $this->status,
            'paused' => $this->paused,
            'paused_node' => $this->pausedNode,
            'error' => $this->error,
            'started' => $this->started,
            'completeness' => $this->completeness,
            'verification' => $this->verification,
            'persistence' => $this->persistence,
        ];
    }

    public function restore(array $snapshot): void
    {
        $this->states = $snapshot['states'] ?? $this->states;
        $this->outputs = $snapshot['outputs'] ?? [];
        $this->branchResults = $snapshot['branch_results'] ?? [];
        $this->failures = $snapshot['failures'] ?? [];
        $this->cleanSkipped = $snapshot['clean_skipped'] ?? [];
        $this->identity = $snapshot['identity'] ?? null;
        $this->domain = $snapshot['domain'] ?? null;
        $this->domainStep = $snapshot['domain_step'] ?? null;
        $this->plan = $snapshot['plan'] ?? [];
        $this->attempts = $snapshot['attempts'] ?? [];
        $this->log = $snapshot['log'] ?? [];
        $this->outbox = $snapshot['outbox'] ?? [];
        $this->status = $snapshot['status'] ?? 'PENDING';
        $this->paused = (bool) ($snapshot['paused'] ?? false);
        $this->pausedNode = $snapshot['paused_node'] ?? null;
        $this->error = $snapshot['error'] ?? null;
        $this->started = (bool) ($snapshot['started'] ?? false);
        $this->completeness = $snapshot['completeness'] ?? null;
        $this->verification = $snapshot['verification'] ?? null;
        $this->persistence = $snapshot['persistence'] ?? null;
    }

    public function result(): array
    {
        $complete = $this->completeness['complete'] ?? null;
        return [
            'run_id' => $this->runId,
            'status' => $this->status,
            'completeness' => $complete === null ? null : ($complete ? 'complete' : 'partial'),
            'completeness_report' => $this->completeness,
            'states' => $this->states,
            'outputs' => $this->outputs,
            'branch_results' => $this->branchResults,
            'failures' => $this->failures,
            'clean_skipped' => $this->cleanSkipped,
            'identity' => $this->identity,
            'domain' => $this->domain,
            'domain_step' => $this->domainStep,
            'plan' => $this->plan,
            'verification' => $this->verification,
            'persistence' => $this->persistence,
            'attempts' => $this->attempts,
            'paused_node' => $this->pausedNode,
            'error' => $this->error,
            'log' => $this->log,
            'outbox' => $this->outbox,
            'run_dir' => $this->runDir,
        ];
    }

    // ------------------------------------------------------------------
    // Drive loop (ordered steps; resume skips completed nodes)
    // ------------------------------------------------------------------

    private function drive(): void
    {
        $steps = ['N001', 'N002', 'N003', 'N006'];
        foreach (AcquisitionGraph::topologicalOrder() as $id) {
            if (AcquisitionGraph::isBranch($id)) {
                $steps[] = $id;
            }
        }
        foreach (AcquisitionGraph::PIPELINE_CHAIN as $id) {
            $steps[] = $id;
        }
        foreach ($steps as $nodeId) {
            if ($this->status === 'FAILED' || $this->status === 'CANCELLED' || $this->paused) {
                return;
            }
            if ($this->status === 'INTERRUPTED') {
                return;
            }
            $state = $this->states[$nodeId] ?? StateMachine::PENDING;
            if (in_array($state, [StateMachine::COMPLETED, StateMachine::SKIPPED], true)) {
                continue; // Resume: never redo completed work.
            }
            $this->runStep($nodeId);
            if (($this->opts['interrupt_after_node'] ?? null) === $nodeId
                && ($this->states[$nodeId] ?? null) === StateMachine::COMPLETED
                && !in_array($this->status, ['FAILED', 'COMPLETED', 'PARTIAL'], true)) {
                $this->status = 'INTERRUPTED';
                $this->log[] = "Run INTERRUPTED after {$nodeId} (simulated interruption; state persisted).";
                $this->persistRun();
                return;
            }
        }
        if ($this->paused || $this->status === 'FAILED' || $this->status === 'INTERRUPTED') {
            return;
        }
        // Nodes never triggered (error path) end SKIPPED.
        foreach (['N025', 'N026'] as $id) {
            if (($this->states[$id] ?? null) === StateMachine::PENDING) {
                $this->transition($id, StateMachine::SKIPPED, 'condition not met');
            }
        }
        if (($this->states['N024'] ?? null) === StateMachine::COMPLETED) {
            $this->status = ($this->completeness['complete'] ?? false) ? 'COMPLETED' : 'PARTIAL';
            $this->log[] = $this->status === 'COMPLETED'
                ? 'Run COMPLETED: acquisition complete.'
                : 'Run PARTIAL: acquisition finished with missing mandatory data; labelled partial, never published as complete.';
        } elseif ($this->status === 'RUNNING') {
            $this->failRun('Run stalled: N024 never completed and no node failed.');
        }
    }

    private function runStep(string $nodeId): void
    {
        match ($nodeId) {
            'N001' => $this->stepInput(),
            'N002' => $this->stepIdentity(),
            'N003' => $this->stepPlanning(),
            'N006' => $this->stepDomainDiscovery(),
            'N017' => $this->stepNormalize(),
            'N018' => $this->stepResolve(),
            'N019' => $this->stepDedup(),
            'N020' => $this->stepQuality(),
            'N021' => $this->stepEvidence(),
            'N022' => $this->stepVerify(),
            'N023' => $this->stepPersist(),
            'N024' => $this->stepCompleteness(),
            default => $this->stepBranch($nodeId),
        };
    }

    // ------------------------------------------------------------------
    // Steps N001-N006
    // ------------------------------------------------------------------

    private function stepInput(): void
    {
        $this->beginNode('N001');
        $name = $this->input['company_name'] ?? $this->input['business_name'] ?? null;
        $website = $this->input['website'] ?? null;
        if ((empty($name) || !is_string($name)) && (empty($website) || !is_string($website))) {
            $this->transition('N001', StateMachine::FAILED, 'input needs company_name or website');
            $this->failRun('N001 input invalid: company_name or website is required.');
            return;
        }
        $this->outputs['N001'] = ['company_name' => $name, 'website' => $website, 'location' => $this->input['location'] ?? null];
        $this->transition('N001', StateMachine::COMPLETED, 'input valid');
    }

    private function stepIdentity(): void
    {
        $this->beginNode('N002');
        // A confirmed identity supplied with the input skips resolution.
        if (!empty($this->input['confirmed_identity']) && is_array($this->input['confirmed_identity'])) {
            $confirmed = $this->input['confirmed_identity'];
            $this->identity = array_merge($confirmed, [
                'business_name' => $confirmed['business_name'] ?? $confirmed['company_name'] ?? null,
                'identity_confidence' => (float) ($confirmed['identity_confidence'] ?? 1.0),
                'verification_status' => $confirmed['verification_status'] ?? 'human_confirmed',
            ]);
            $this->outputs['N002'] = $this->identity;
            $this->transition('N002', StateMachine::COMPLETED, 'identity supplied pre-confirmed');
            return;
        }
        $threshold = (float) ($this->opts['identity_threshold'] ?? AcquisitionGraph::IDENTITY_THRESHOLD_DEFAULT);
        $chain = $this->opts['identity_chain'] ?? AcquisitionGraph::fallbackChain('identity');
        $candidates = [];
        $lastError = null;
        $attempted = [];
        // Generic 'identity' adapter is the sibling resolver: try it first as the official-website step.
        $steps = [];
        if (isset($this->adapters['identity'])) {
            $steps[] = ['step' => 'official_website', 'adapter' => 'identity'];
        }
        foreach ($chain as $step) {
            if ($step === 'manual_confirmation') {
                continue;
            }
            $key = 'identity.' . $step;
            if (isset($this->adapters[$key])) {
                $steps[] = ['step' => $step, 'adapter' => $key];
            }
        }
        foreach ($steps as $attempt) {
            $attempted[] = $attempt['step'];
            $call = $this->invokeAdapter($attempt['adapter'], 'N002');
            if ($call['response'] === null) {
                $lastError = $call['error'];
                continue;
            }
            $response = $call['response'];
            if (($response['status'] ?? '') === 'skipped') {
                // A clean decline, not a failure: try the next chain step.
                $lastError = 'identity source skipped at step ' . $attempt['step'];
                continue;
            }
            if (($response['status'] ?? '') === 'failed') {
                $lastError = implode('; ', $response['errors'] ?? ['identity adapter failed']);
                // A hard failure on the first step ends identity resolution as FAILED;
                // a later step failing just moves to the next chain step.
                if ($attempt === $steps[0] && count($steps) === 1) {
                    $this->transition('N002', StateMachine::FAILED, $lastError);
                    $this->failRun("N002 identity resolution failed: {$lastError}");
                    return;
                }
                continue;
            }
            if (!in_array($response['status'] ?? '', ['ok', 'partial'], true)) {
                $lastError = 'identity source needs_key / unavailable at step ' . $attempt['step'];
                continue;
            }
            $data = $response['data'] ?? [];
            $confidence = (float) ($data['identity_confidence'] ?? 0.5);
            $candidate = array_merge($data, [
                'business_name' => $data['business_name'] ?? $data['company_name'] ?? $data['name'] ?? $this->input['company_name'] ?? null,
                'identity_confidence' => $confidence,
                'verification_status' => $data['verification_status'] ?? 'unverified',
                'identity_step' => $attempt['step'],
                'source_ids' => array_merge($data['source_ids'] ?? [], [$response['source_id']]),
            ]);
            $candidates[] = $candidate;
            if ($confidence >= $threshold) {
                $this->identity = $candidate;
                $this->outputs['N002'] = $candidate;
                $this->transition('N002', StateMachine::COMPLETED, "identity resolved at step {$attempt['step']} (confidence {$confidence})");
                return;
            }
            $lastError = "identity confidence {$confidence} below threshold {$threshold} at step {$attempt['step']}";
        }
        if ($candidates === [] && $lastError !== null && str_contains($lastError, 'failed') && count($steps) <= 1) {
            $this->transition('N002', StateMachine::FAILED, $lastError);
            $this->failRun("N002 identity resolution failed: {$lastError}");
            return;
        }
        // Chain exhausted below threshold (or with no usable adapter):
        // manual confirmation, the last chain step. Pause, do not fail.
        $this->outputs['N002'] = ['candidates' => $candidates, 'attempted_steps' => $attempted, 'threshold' => $threshold];
        $this->transition('N002', StateMachine::WAITING_FOR_APPROVAL, 'identity confidence below threshold; manual confirmation required');
        $this->paused = true;
        $this->pausedNode = 'N002';
        $this->status = 'PENDING_IDENTITY';
        $this->log[] = 'Run PAUSED: pending_identity at N002 (candidates: ' . count($candidates) . ', attempted: ' . implode(', ', $attempted) . ').';
    }

    private function stepPlanning(): void
    {
        $this->beginNode('N003');
        $disabled = $this->opts['disabled_branches'] ?? [];
        $planned = [];
        foreach (AcquisitionGraph::BRANCH_NODES as $branch) {
            if (in_array($branch, $disabled, true)) {
                continue;
            }
            if ($branch === 'N013') {
                if (in_array('N011', $planned, true)) {
                    $planned[] = $branch;
                }
                continue;
            }
            $sourceId = AcquisitionGraph::sourceId($branch);
            if ($sourceId !== null && isset($this->adapters[$sourceId])) {
                $planned[] = $branch;
            }
        }
        $this->plan = [
            'branches' => $planned,
            'cost_mode' => $this->opts['cost_mode'] ?? 'FREE-FIRST',
            'identity' => $this->identity['business_name'] ?? null,
        ];
        $this->outputs['N003'] = $this->plan;
        $this->transition('N003', StateMachine::COMPLETED, 'planned ' . count($planned) . ' branches');
    }

    private function stepDomainDiscovery(): void
    {
        $this->beginNode('N006');
        // Website-discovery chain (spec section 17): user domain ->
        // search result -> directory -> manual.
        $steps = [
            'user_domain' => $this->input['website'] ?? null,
            'search_result' => $this->identity['official_domain'] ?? $this->identity['website'] ?? null,
            'directory' => $this->identity['directory_website'] ?? $this->identity['place_website'] ?? null,
        ];
        foreach ($steps as $step => $value) {
            $domain = AcquisitionPipeline::normalizeDomain((string) ($value ?? ''));
            if ($domain !== '') {
                $this->domain = $domain;
                $this->domainStep = $step;
                $this->outputs['N006'] = ['domain' => $domain, 'discovery_step' => $step];
                $this->transition('N006', StateMachine::COMPLETED, "domain {$domain} via {$step}");
                return;
            }
        }
        $this->domain = null;
        $this->domainStep = 'manual';
        $this->outputs['N006'] = ['domain' => null, 'discovery_step' => 'manual', 'note' => 'No domain found; manual confirmation needed. Website branch will be skipped and the run marked partial.'];
        $this->transition('N006', StateMachine::SKIPPED, 'no domain found in any discovery step');
        $this->log[] = 'N006 domain discovery: no domain; website branch skipped (manual step outstanding).';
    }

    // ------------------------------------------------------------------
    // Branch steps
    // ------------------------------------------------------------------

    private function stepBranch(string $nodeId): void
    {
        $this->beginNode($nodeId);
        if (!in_array($nodeId, $this->plan['branches'] ?? [], true)) {
            $this->cleanSkipNode($nodeId, 'not planned (no adapter configured or branch disabled)');
            return;
        }
        if ($nodeId === 'N007' && ($this->states['N006'] ?? null) !== StateMachine::COMPLETED) {
            $this->skipNode($nodeId, 'requires completed N006 domain discovery');
            return;
        }
        if ($nodeId === 'N008' && ($this->states['N007'] ?? null) !== StateMachine::COMPLETED) {
            $this->skipNode($nodeId, 'requires completed N007 crawl');
            return;
        }
        if ($nodeId === 'N013') {
            $this->stepCompetitorDiscovery();
            return;
        }
        $sourceId = AcquisitionGraph::sourceId($nodeId);
        if ($sourceId === null || !isset($this->adapters[$sourceId])) {
            $this->cleanSkipNode($nodeId, 'no adapter configured');
            return;
        }
        $call = $this->invokeAdapter($sourceId, $nodeId);
        if ($call['response'] !== null && in_array($call['response']['status'] ?? '', ['ok', 'partial'], true)) {
            $this->completeBranch($nodeId, $call['response'], null);
            return;
        }
        if ($call['response'] !== null && ($call['response']['status'] ?? '') === 'skipped') {
            // Contract update (sibling adapter agent): 'skipped' is a
            // clean non-failure -- the branch contributes nothing, the
            // run continues, it is NOT a failure and NOT missing data.
            $this->cleanSkipped[] = $nodeId;
            $this->cleanSkipNode($nodeId, 'source skipped: not needed for this run');
            return;
        }
        $error = $call['error'] ?? implode('; ', $call['response']['errors'] ?? ['source failed']);
        $errorClass = AcquisitionGraph::classifyError($error, ($call['response']['status'] ?? null) === 'needs_key' ? 'recoverable' : null);
        $this->handleBranchFailure($nodeId, $error, $errorClass);
    }

    /** N013 is derived from N011 SERP output: classify candidates, do not auto-classify every result. */
    private function stepCompetitorDiscovery(): void
    {
        $serp = $this->branchResults['N011'] ?? null;
        $candidates = $serp['data']['competitors'] ?? [];
        if (!is_array($candidates) || $candidates === []) {
            $this->skipNode('N013', 'no competitor candidates in N011 SERP output');
            return;
        }
        $classified = [];
        foreach ($candidates as $c) {
            if (!is_array($c) || empty($c['name'])) {
                continue;
            }
            $overlap = (float) ($c['service_overlap'] ?? 0);
            $classified[] = array_merge($c, [
                'competitor_type' => $overlap >= 0.5 ? 'direct' : 'indirect',
                'competitor_confidence' => (float) ($c['confidence'] ?? $c['competitor_confidence'] ?? 0.5),
                'evidence' => $c['discovery_source'] ?? 'serp_research',
            ]);
        }
        if ($classified === []) {
            $this->skipNode('N013', 'no classifiable competitor candidates');
            return;
        }
        $this->outputs['N013'] = ['competitors' => $classified];
        $this->transition('N013', StateMachine::COMPLETED, count($classified) . ' competitor candidate(s) classified with evidence + confidence');
    }

    private function completeBranch(string $nodeId, array $response, ?array $fallbackInfo): void
    {
        $this->branchResults[$nodeId] = $response;
        $this->outputs[$nodeId] = [
            'source_id' => $response['source_id'],
            'status' => $response['status'],
            'quota_used' => $response['quota_used'] ?? 0,
            'fallback_from' => $fallbackInfo['fallback_node_id'] ?? null,
            'fallback_chain' => $fallbackInfo['chain'] ?? null,
            'meaning_guard' => $fallbackInfo['meaning_guard'] ?? null,
        ];
        $reason = $fallbackInfo !== null
            ? "completed via fallback {$fallbackInfo['fallback_node_id']}"
            : 'output received';
        $this->transition($nodeId, StateMachine::COMPLETED, $reason);
    }

    private function skipNode(string $nodeId, string $reason): void
    {
        // A RUNNING node cannot go straight to SKIPPED in the declared
        // machine; reset to PENDING first (engine-internal event, as
        // WorkflowEngine does for stage_skipped) and skip from there.
        $this->recordEvent('stage_skipped', $nodeId, StateMachine::RUNNING, StateMachine::PENDING);
        $this->states[$nodeId] = StateMachine::PENDING;
        $this->transition($nodeId, StateMachine::SKIPPED, $reason);
        $this->failures[$nodeId] = ['error' => $reason, 'error_class' => 'skipped', 'route' => 'skip'];
    }

    /**
     * Clean skip: the branch is not part of this run (not planned, no
     * adapter, or the adapter cleanly returned 'skipped'). Unlike
     * skipNode() it records NOTHING in failures: a clean skip is not a
     * failure and not missing data.
     */
    private function cleanSkipNode(string $nodeId, string $reason): void
    {
        $this->recordEvent('stage_skipped', $nodeId, StateMachine::RUNNING, StateMachine::PENDING);
        $this->states[$nodeId] = StateMachine::PENDING;
        $this->transition($nodeId, StateMachine::SKIPPED, $reason);
        $this->log[] = "{$nodeId} cleanly skipped ({$reason}); not a failure and not missing data.";
    }

    /**
     * Failure path: N025 classifies, N026 routes. Walks the node's
     * configured fallback chain step by step (visited set guards the
     * N004<->N005 cycle). A fallback success completes the branch;
     * exhaustion skips it. Search-intelligence exhaustion records an
     * unavailable-data status instead of inventing metrics.
     */
    private function handleBranchFailure(string $nodeId, string $error, string $errorClass): void
    {
        $this->runErrorPathNode('N025', ['error_class' => $errorClass, 'failed_node' => $nodeId]);
        $this->failures[$nodeId] = ['error' => $error, 'error_class' => $errorClass];
        $visited = [$nodeId];
        $current = $nodeId;
        $currentClass = $errorClass;
        $chain = [];
        while (true) {
            $decision = AcquisitionGraph::decideFallback($current, $currentClass);
            if ($decision['route'] !== 'fallback' || $decision['fallback_node_id'] === null) {
                $this->failures[$nodeId]['route'] = $decision['route'];
                $this->failures[$nodeId]['reason'] = $decision['reason'];
                break;
            }
            $fallbackNode = $decision['fallback_node_id'];
            if (in_array($fallbackNode, $visited, true)) {
                $this->failures[$nodeId]['route'] = 'skip';
                $this->failures[$nodeId]['reason'] = "Fallback chain loops back to {$fallbackNode}; stopping.";
                break;
            }
            $visited[] = $fallbackNode;
            $chain[] = $fallbackNode;
            $this->runErrorPathNode('N026', ['error_class' => $currentClass, 'failed_node' => $current, 'fallback_node' => $fallbackNode]);
            $fallbackSource = $decision['fallback_source_id'];
            if ($fallbackSource === null || !isset($this->adapters[$fallbackSource])) {
                $this->failures[$nodeId]['route'] = 'skip';
                $this->failures[$nodeId]['reason'] = "Fallback {$fallbackNode} has no configured adapter.";
                break;
            }
            $guard = self::guardFallbackMeaning($current, $fallbackNode);
            $call = $this->invokeAdapter($fallbackSource, $fallbackNode);
            if ($call['response'] !== null && ($call['response']['status'] ?? '') === 'skipped') {
                // The fallback cleanly declined: the branch contributes
                // nothing, but that is not a failure either.
                $this->cleanSkipped[] = $nodeId;
                $this->cleanSkipNode($nodeId, "fallback {$fallbackNode} skipped; no data needed from this branch");
                return;
            }
            if ($call['response'] !== null && in_array($call['response']['status'] ?? '', ['ok', 'partial'], true)) {
                $response = $call['response'];
                if ($guard['downgraded_fields'] !== []) {
                    $response['meaning_guard'] = $guard;
                }
                $this->completeBranch($nodeId, $response, [
                    'fallback_node_id' => $fallbackNode,
                    'chain' => $chain,
                    'meaning_guard' => $guard['downgraded_fields'] !== [] ? $guard : null,
                ]);
                $this->log[] = "{$nodeId} recovered via fallback chain: " . implode(' -> ', $chain) . '.';
                return;
            }
            $nextError = $call['error'] ?? implode('; ', $call['response']['errors'] ?? ['fallback source failed']);
            $currentClass = AcquisitionGraph::classifyError($nextError, ($call['response']['status'] ?? null) === 'needs_key' ? 'recoverable' : null);
            $current = $fallbackNode;
            if ($currentClass === 'fatal') {
                $this->failures[$nodeId]['route'] = 'skip';
                $this->failures[$nodeId]['reason'] = "Fallback {$fallbackNode} failed fatally.";
                break;
            }
        }
        if (in_array($nodeId, ['N009', 'N010', 'N011'], true)) {
            $this->outputs[$nodeId] = ['search_intelligence_status' => 'unavailable', 'note' => 'Search-intelligence chain exhausted; no metrics estimated.'];
        }
        $this->skipNode($nodeId, $this->failures[$nodeId]['reason'] ?? "source failed ({$errorClass}); branch skipped");
        if ($nodeId === 'N007') {
            $this->log[] = 'N007 website crawl failed; run continues as partial with the website branch marked missing.';
        }
    }

    /**
     * Meaning guard (spec section 17): a fallback must never silently
     * change data meaning. Returns ['allowed' => bool,
     * 'downgraded_fields' => [...], 'note' => string].
     * - GSC (N009) -> Bing (N010): allowed; both are first-party, but
     *   the metrics are Bing-specific and labelled as such.
     * - First-party (N009/N010) -> licensed SERP (N011): allowed only
     *   with downgrade -- clicks / impressions / CTR are first-party
     *   fields and are left NOT_AVAILABLE; SERP supplies observed
     *   rankings and estimated volumes under their own evidence type.
     * - Everything else: allowed with no downgrade.
     */
    public static function guardFallbackMeaning(string $failedNodeId, string $fallbackNodeId): array
    {
        $firstParty = ['N009', 'N010'];
        if (in_array($failedNodeId, $firstParty, true) && $fallbackNodeId === 'N011') {
            return [
                'allowed' => true,
                'downgraded_fields' => ['clicks', 'impressions', 'ctr'],
                'note' => 'Fallback supplies estimated/observed SERP metrics only. First-party clicks, impressions and CTR are NOT_AVAILABLE; estimated keyword volume never substitutes for real Search Console clicks.',
            ];
        }
        if ($failedNodeId === 'N009' && $fallbackNodeId === 'N010') {
            return [
                'allowed' => true,
                'downgraded_fields' => [],
                'note' => 'Fallback metrics are Bing-specific first-party data and are labelled as Bing, never merged with Google metrics.',
            ];
        }
        return ['allowed' => true, 'downgraded_fields' => [], 'note' => 'Fallback supplies the same kind of data.'];
    }

    /** Run an error-path node (N025/N026) once; later failures only log an event (the node already completed). */
    private function runErrorPathNode(string $nodeId, array $output): void
    {
        if (($this->states[$nodeId] ?? null) === StateMachine::PENDING) {
            $this->transition($nodeId, StateMachine::READY);
            $this->transition($nodeId, StateMachine::RUNNING);
            $this->outputs[$nodeId] = $output;
            $this->transition($nodeId, StateMachine::COMPLETED, 'error path step done');
            return;
        }
        $this->recordEvent('failure_classified', $nodeId, $this->states[$nodeId] ?? null, $this->states[$nodeId] ?? null);
        $this->log[] = "{$nodeId} already completed; failure recorded as an event.";
    }

    /**
     * Invoke one adapter. Returns ['response' => ?array, 'error' => ?string].
     * Malformed responses and thrown exceptions become errors; the
     * runner never invents data for a failed adapter.
     */
    private function invokeAdapter(string $sourceId, string $nodeId): array
    {
        $callable = $this->adapters[$sourceId] ?? null;
        if (!is_callable($callable)) {
            return ['response' => null, 'error' => "No adapter configured for source '{$sourceId}'."];
        }
        $this->attempts[$nodeId] = ($this->attempts[$nodeId] ?? 0) + 1;
        try {
            $response = $callable([
                'input' => $this->input,
                'identity' => $this->identity,
                'domain' => $this->domain,
                'node_id' => $nodeId,
                'source_id' => $sourceId,
                'run_id' => $this->runId,
            ]);
        } catch (\Throwable $ex) {
            return ['response' => null, 'error' => $ex->getMessage()];
        }
        if (!is_array($response)) {
            return ['response' => null, 'error' => "Adapter '{$sourceId}' returned a non-array response."];
        }
        $errors = AcquisitionPipeline::validateAdapterResponse($response);
        if ($errors !== []) {
            return ['response' => null, 'error' => 'Malformed adapter response: ' . implode('; ', $errors)];
        }
        return ['response' => $response, 'error' => null];
    }

    // ------------------------------------------------------------------
    // Pipeline steps N017-N024
    // ------------------------------------------------------------------

    private function stepNormalize(): void
    {
        $this->beginNode('N017');
        $successful = array_values(array_filter(
            $this->branchResults,
            static fn (array $r): bool => in_array($r['status'] ?? '', ['ok', 'partial'], true)
        ));
        if ($this->identity === null || count($successful) === 0) {
            $this->transition('N017', StateMachine::FAILED, 'merge requires identity plus at least one successful source branch');
            $this->failRun('N017 merge failed: identity plus at least one successful source branch is required.');
            return;
        }
        $normalized = AcquisitionPipeline::normalizeEntities($this->branchResults);
        $this->outputs['N017'] = [
            'entities' => $normalized['entities'],
            'errors' => $normalized['errors'],
            'branches_merged' => count($successful),
        ];
        foreach ($normalized['errors'] as $e) {
            $this->log[] = "N017 normalization warning: {$e}";
        }
        $this->transition('N017', StateMachine::COMPLETED, count($normalized['entities']) . ' entities from ' . count($successful) . ' branch(es)');
    }

    private function stepResolve(): void
    {
        $this->beginNode('N018');
        $resolved = AcquisitionPipeline::resolveEntities($this->outputs['N017']['entities'] ?? []);
        $this->outputs['N018'] = $resolved;
        $this->transition('N018', StateMachine::COMPLETED, $resolved['merges'] . ' entit(ies) merged on deterministic signals');
    }

    private function stepDedup(): void
    {
        $this->beginNode('N019');
        $deduped = AcquisitionPipeline::dedupFacts($this->outputs['N018']['entities'] ?? []);
        $this->outputs['N019'] = $deduped;
        $this->transition('N019', StateMachine::COMPLETED, $deduped['duplicates_removed'] . ' duplicate fact(s) removed (counted once)');
    }

    private function stepQuality(): void
    {
        $this->beginNode('N020');
        $checked = AcquisitionPipeline::validateQuality($this->outputs['N019']['entities'] ?? []);
        $this->outputs['N020'] = $checked;
        if (!$checked['valid']) {
            $this->log[] = 'N020 quality: ' . count($checked['rejected']) . ' fact(s) rejected: ' . implode('; ', $checked['issues']);
        }
        $this->transition('N020', StateMachine::COMPLETED, $checked['valid'] ? 'all facts pass quality' : count($checked['rejected']) . ' fact(s) rejected');
    }

    private function stepEvidence(): void
    {
        $this->beginNode('N021');
        $evidence = AcquisitionPipeline::generateEvidence($this->outputs['N020']['entities'] ?? []);
        $this->outputs['N021'] = ['evidence' => $evidence];
        $this->transition('N021', StateMachine::COMPLETED, count($evidence) . ' evidence record(s)');
    }

    private function stepVerify(): void
    {
        $this->beginNode('N022');
        $verification = AcquisitionPipeline::verifySources(
            $this->outputs['N020']['entities'] ?? [],
            $this->outputs['N021']['evidence'] ?? []
        );
        $this->verification = $verification;
        $this->outputs['N022'] = [
            'verified' => count($verification['verified']),
            'unverified' => count($verification['unverified']),
            'conflicts' => count($verification['conflicts']),
        ];
        $this->transition('N022', StateMachine::COMPLETED, count($verification['verified']) . ' verified, ' . count($verification['unverified']) . ' unverified, ' . count($verification['conflicts']) . ' conflict(s)');
    }

    private function stepPersist(): void
    {
        $this->beginNode('N023');
        $persistence = AcquisitionPipeline::persist(
            $this->outputs['N020']['entities'] ?? [],
            $this->outputs['N021']['evidence'] ?? [],
            $this->verification ?? ['results' => []],
            [
                'run_id' => $this->runId,
                'tenant_id' => $this->opts['tenant_id'] ?? $this->input['tenant_id'] ?? 'default',
                'business_id' => $this->identity['business_id'] ?? $this->identity['business_name'] ?? 'unknown',
                'identity' => $this->identity,
                'branch_results' => $this->branchResults,
            ]
        );
        $this->persistence = $persistence;
        $this->outputs['N023'] = [
            'relationships' => count($persistence['relationships']),
            'relationship_errors' => $persistence['relationship_errors'],
            'schema_records' => array_map(static fn (array $rs): int => count($rs), $persistence['schema_records']),
        ];
        $this->writeJson('pipeline.json', [
            'entities' => $this->outputs['N020']['entities'] ?? [],
            'evidence' => $this->outputs['N021']['evidence'] ?? [],
            'verification' => $this->verification,
            'persistence' => $persistence,
        ]);
        $this->transition('N023', StateMachine::COMPLETED, count($persistence['relationships']) . ' knowledge relationship(s) persisted');
    }

    private function stepCompleteness(): void
    {
        $this->beginNode('N024');
        $branchStates = [];
        foreach (AcquisitionGraph::BRANCH_NODES as $branch) {
            $branchStates[$branch] = $this->states[$branch] ?? StateMachine::PENDING;
        }
        $websiteMissing = ($this->states['N007'] ?? null) !== StateMachine::COMPLETED
            && !in_array('N007', $this->cleanSkipped, true);
        $report = AcquisitionPipeline::completeness(
            $this->outputs['N020']['entities'] ?? [],
            $branchStates,
            $this->identity,
            $websiteMissing,
            $this->plan['branches'] ?? [],
            $this->cleanSkipped
        );
        $this->completeness = $report;
        $this->outputs['N024'] = $report;
        $this->transition('N024', StateMachine::COMPLETED, $report['complete'] ? 'complete' : 'partial (missing: ' . implode(', ', $report['missing_mandatory']) . ')');
    }

    // ------------------------------------------------------------------
    // State machine plumbing (every change persists the run JSON)
    // ------------------------------------------------------------------

    private function beginNode(string $nodeId): void
    {
        if (($this->states[$nodeId] ?? null) === StateMachine::PENDING) {
            $this->transition($nodeId, StateMachine::READY);
        }
        $this->transition($nodeId, StateMachine::RUNNING);
    }

    private function transition(string $nodeId, string $to, ?string $reason = null): void
    {
        $from = $this->states[$nodeId];
        $to = StateMachine::transition($from, $to); // Throws on undeclared transitions.
        $this->states[$nodeId] = $to;
        $at = gmdate('Y-m-d\TH:i:s\Z');
        $this->outbox[] = ['event' => 'node_state_changed', 'node_id' => $nodeId, 'from' => $from, 'to' => $to, 'at' => $at];
        $this->log[] = "{$nodeId} {$from} -> {$to}" . ($reason !== null ? " ({$reason})" : '') . '.';
        // Spec 23.16: persist after EVERY node transition so an
        // interruption never loses completed work.
        $this->persistRun();
    }

    private function recordEvent(string $event, ?string $nodeId, ?string $from, ?string $to): void
    {
        $at = gmdate('Y-m-d\TH:i:s\Z');
        $this->outbox[] = ['event' => $event, 'node_id' => $nodeId, 'from' => $from, 'to' => $to, 'at' => $at];
        $this->log[] = "{$event}: {$nodeId} {$from} -> {$to}.";
    }

    private function failRun(string $error): void
    {
        $this->status = 'FAILED';
        $this->error = $error;
        $this->log[] = $error . ' Partial artifacts kept.';
        $this->persistRun();
    }

    private function persistRun(): void
    {
        $data = $this->result();
        $data['input'] = $this->input;
        $data['snapshot'] = $this->snapshot();
        $this->writeJson('run.json', $data);
    }

    private function writeJson(string $name, array $data): void
    {
        if (!is_dir($this->runDir)) {
            mkdir($this->runDir, 0775, true);
        }
        file_put_contents($this->runDir . '/' . $name, json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
    }
}
