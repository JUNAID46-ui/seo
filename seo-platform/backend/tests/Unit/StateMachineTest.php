<?php

namespace Tests\Unit;

use App\Support\StateMachine;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the state-machine checks in frontend/test-workflow.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note).
 */
class StateMachineTest extends TestCase
{
    public function test_all_declared_transitions_are_valid(): void
    {
        $registry = json_decode(
            (string) file_get_contents(dirname(__DIR__, 2) . '/resources/data/intelligence-graph.json'),
            true
        );
        $this->assertCount(10, $registry['states']['states']);
        $this->assertCount(13, $registry['states']['transitions']);
        foreach ($registry['states']['transitions'] as $t) {
            $this->assertTrue(StateMachine::canTransition($t['from'], $t['to']), "{$t['from']} -> {$t['to']}");
            $this->assertTrue(StateMachine::validate($t['from'], $t['to'])['ok']);
            $this->assertNotNull(StateMachine::transitionReason($t['from'], $t['to']));
        }
        $this->assertSame(['COMPLETED', 'SKIPPED', 'CANCELLED'], StateMachine::TERMINAL);
    }

    public function test_undeclared_transitions_are_rejected(): void
    {
        foreach ([
            ['COMPLETED', 'RUNNING'],
            ['PENDING', 'COMPLETED'],
            ['SKIPPED', 'READY'],
            ['CANCELLED', 'READY'],
            ['FAILED', 'COMPLETED'],
            ['RUNNING', 'READY'],
            ['COMPLETED', 'PENDING'],
            ['READY', 'COMPLETED'],
        ] as [$from, $to]) {
            $this->assertFalse(StateMachine::canTransition($from, $to), "{$from} -> {$to}");
            $this->assertFalse(StateMachine::validate($from, $to)['ok']);
        }
        $this->assertFalse(StateMachine::canTransition('NOPE', 'READY'));
        $this->assertFalse(StateMachine::canTransition('READY', 'NOPE'));
    }

    public function test_transition_throws_on_undeclared_transition(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        StateMachine::transition('COMPLETED', 'RUNNING');
    }

    public function test_cancellation_valid_from_every_non_terminal_state(): void
    {
        foreach (['PENDING', 'READY', 'RUNNING', 'BLOCKED', 'RETRYING', 'WAITING_FOR_APPROVAL', 'FAILED'] as $from) {
            $this->assertTrue(StateMachine::canTransition($from, 'CANCELLED'), "{$from} -> CANCELLED");
        }
        foreach (['COMPLETED', 'SKIPPED', 'CANCELLED'] as $from) {
            $this->assertFalse(StateMachine::canTransition($from, 'CANCELLED'), "{$from} -> CANCELLED");
        }
    }

    public function test_failed_is_not_terminal_and_can_retry(): void
    {
        $this->assertFalse(StateMachine::isTerminal('FAILED'));
        $this->assertTrue(StateMachine::canTransition('FAILED', 'RETRYING'));
        $this->assertTrue(StateMachine::canTransition('RETRYING', 'READY'));
        $this->assertTrue(StateMachine::isTerminal('COMPLETED'));
        $this->assertTrue(StateMachine::isTerminal('SKIPPED'));
        $this->assertTrue(StateMachine::isTerminal('CANCELLED'));
    }
}
