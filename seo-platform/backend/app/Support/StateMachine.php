<?php

namespace App\Support;

/**
 * Node execution state machine for the AI Report Intelligence Engine.
 *
 * Source of truth: backend/resources/data/intelligence-graph.json, copied
 * from Report_Intelligence_Graph.html. Only the transitions declared there
 * are valid. Cancellation is valid from every non-terminal state; terminal
 * states are COMPLETED, SKIPPED and CANCELLED. FAILED is NOT terminal — it
 * can go to RETRYING (and to CANCELLED, like any other non-terminal state).
 *
 * Any undeclared transition is rejected with an error, never silently
 * applied. The JS mirror is frontend/src/lib/workflowEngine.js.
 */
final class StateMachine
{
    public const PENDING = 'PENDING';
    public const READY = 'READY';
    public const RUNNING = 'RUNNING';
    public const COMPLETED = 'COMPLETED';
    public const FAILED = 'FAILED';
    public const RETRYING = 'RETRYING';
    public const BLOCKED = 'BLOCKED';
    public const SKIPPED = 'SKIPPED';
    public const CANCELLED = 'CANCELLED';
    public const WAITING_FOR_APPROVAL = 'WAITING_FOR_APPROVAL';

    /** All ten states, in the order declared in the HTML. */
    public const STATES = [
        self::PENDING,
        self::READY,
        self::RUNNING,
        self::COMPLETED,
        self::FAILED,
        self::RETRYING,
        self::BLOCKED,
        self::SKIPPED,
        self::CANCELLED,
        self::WAITING_FOR_APPROVAL,
    ];

    /** Terminal states: no outgoing transition, including no cancellation. */
    public const TERMINAL = [
        self::COMPLETED,
        self::SKIPPED,
        self::CANCELLED,
    ];

    /**
     * Declared transitions, from => [to => when]. Loaded from the registry
     * when available so the JSON stays the single source of truth; the
     * literal below is the same list, used as a fallback if the file is
     * unreadable (e.g. in a test that constructs the class standalone).
     */
    private static function declaredTransitions(): array
    {
        $path = dirname(__DIR__, 2) . '/resources/data/intelligence-graph.json';
        if (is_readable($path)) {
            $data = json_decode((string) file_get_contents($path), true);
            if (is_array($data) && isset($data['states']['transitions'])) {
                $out = [];
                foreach ($data['states']['transitions'] as $t) {
                    $out[$t['from']][$t['to']] = $t['when'];
                }
                return $out;
            }
        }
        return [
            'PENDING' => [
                'READY' => 'all required dependencies completed',
                'BLOCKED' => 'a required upstream node is failing or waiting',
                'SKIPPED' => 'incoming condition false, or optional deadline passed',
            ],
            'BLOCKED' => ['READY' => 'upstream recovered'],
            'READY' => ['RUNNING' => 'worker takes the lease (idempotency key checked)'],
            'RUNNING' => [
                'COMPLETED' => 'output passes output_schema',
                'FAILED' => 'error or timeout',
                'WAITING_FOR_APPROVAL' => 'human approval node reached',
                'CANCELLED' => 'run cancelled by operator',
            ],
            'WAITING_FOR_APPROVAL' => [
                'COMPLETED' => 'approved',
                'CANCELLED' => 'rejected or expired after 72h',
            ],
            'FAILED' => ['RETRYING' => 'attempts below max'],
            'RETRYING' => ['READY' => 'backoff elapsed'],
        ];
    }

    public static function isState(string $state): bool
    {
        return in_array($state, self::STATES, true);
    }

    public static function isTerminal(string $state): bool
    {
        return in_array($state, self::TERMINAL, true);
    }

    /**
     * True only for a declared transition, plus cancellation from any
     * non-terminal state. Note the HTML's own checker script excludes
     * FAILED from its generic-cancel check; the spec text ("Cancellation
     * is valid from every non terminal state") and FAILED's non-terminal
     * status govern here, so FAILED -> CANCELLED is valid.
     */
    public static function canTransition(string $from, string $to): bool
    {
        if (!self::isState($from) || !self::isState($to)) {
            return false;
        }
        if ($from === $to) {
            return false;
        }
        $declared = self::declaredTransitions();
        if (isset($declared[$from][$to])) {
            return true;
        }
        if ($to === self::CANCELLED && !self::isTerminal($from)) {
            return true;
        }
        return false;
    }

    /** Human-readable reason for a transition, or null when it is not declared. */
    public static function transitionReason(string $from, string $to): ?string
    {
        $declared = self::declaredTransitions();
        if (isset($declared[$from][$to])) {
            return $declared[$from][$to];
        }
        if ($to === self::CANCELLED && self::isState($from) && !self::isTerminal($from)) {
            return 'cancellation from a non terminal state';
        }
        return null;
    }

    /**
     * Validate a transition. Returns ['ok' => true] or
     * ['ok' => false, 'error' => '...']. Never silently applies anything.
     */
    public static function validate(string $from, string $to): array
    {
        if (!self::isState($from)) {
            return ['ok' => false, 'error' => "Unknown from-state '{$from}'."];
        }
        if (!self::isState($to)) {
            return ['ok' => false, 'error' => "Unknown to-state '{$to}'."];
        }
        if (self::canTransition($from, $to)) {
            return ['ok' => true];
        }
        return ['ok' => false, 'error' => "{$from} -> {$to} is not a declared transition."];
    }

    /**
     * Apply a transition, throwing on an undeclared one.
     *
     * @throws \InvalidArgumentException when the transition is not declared.
     */
    public static function transition(string $from, string $to): string
    {
        $check = self::validate($from, $to);
        if (!$check['ok']) {
            throw new \InvalidArgumentException($check['error']);
        }
        return $to;
    }
}
