// Node tests for the workflow engine + six graphs
// (frontend/src/lib/workflowEngine.js, backend/app/Support/* mirrors).
// Run:  node test-workflow.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  INTELLIGENCE_GRAPH, STATES, TERMINAL_STATES, canTransition, validateTransition,
  transitionReason, NODES, EDGES, getNode, getEdge, feedbackMaxAttempts,
  topologicalLevels, topologicalOrder, validateRegistry,
  knowledgeEntities, knowledgeRelationships, knowledgeOutgoing,
  validateKnowledgeGraph, makeKnowledgeRelationship,
  verifyClaim, verifiedClaimsOnly, inferRootCause,
  scoreRecommendation, orderRecommendations, WorkflowEngine,
} from './src/lib/workflowEngine.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------------------------------------------------------------- helpers
// Default stub runner: every stage completes. N025 echoes the error class
// the engine classified; N026 offers a rendering repair; N023 passes QA.
function okRunner(overrides = {}) {
  const calls = {};
  const runner = (nodeId, ctx) => {
    calls[nodeId] = (calls[nodeId] ?? 0) + 1;
    if (overrides[nodeId]) return overrides[nodeId](nodeId, ctx, calls[nodeId]);
    switch (nodeId) {
      case 'N014': return { status: 'completed', output: { verification_status: 'verified' } };
      case 'N023': return { status: 'completed', output: { pass: true, min_confidence: 0.95, issues: [], flagged_claims: [] } };
      case 'N025': return { status: 'completed', output: { error_class: ctx.error_class ?? 'recoverable' } };
      case 'N026': return { status: 'completed', output: { repair_target: 'rendering' } };
      case 'N028': return { status: 'completed', output: {} };
      case 'N024': return { status: 'completed', output: { published: true } };
      default: return { status: 'completed', output: {} };
    }
  };
  runner.calls = calls;
  return runner;
}

const sampleLinks = [
  { evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.86, source_id: 'S01' },
  { evidence_id: 'EV03', relation: 'SUPPORTS', confidence: 0.97, source_id: 'S03' },
  { evidence_id: 'EV02', relation: 'CONTRADICTS', confidence: 0.41, source_id: 'S02' },
  { evidence_id: 'EV03', relation: 'SUPERSEDES', target_evidence_id: 'EV02' },
  { evidence_id: 'EV04', relation: 'DUPLICATES', target_evidence_id: 'EV01' },
];

// ---------------------------------------------------------------- 1. registry
check('registry: counts 28 nodes / 37 edges / 10 states / 20 entities / 25 relationships', () => {
  assert.equal(NODES.length, 28);
  assert.equal(EDGES.length, 37);
  assert.equal(STATES.length, 10);
  assert.equal(knowledgeEntities().length, 20);
  assert.equal(knowledgeRelationships().length, 25);
  assert.deepEqual(validateRegistry(), []);
});

check('registry: JS snapshot is identical to backend/resources/data/intelligence-graph.json', () => {
  const json = JSON.parse(readFileSync('../backend/resources/data/intelligence-graph.json', 'utf8'));
  assert.deepEqual(INTELLIGENCE_GRAPH, json);
});

check('registry: node ids N001-N028 and edge ids E001-E037 exact', () => {
  assert.deepEqual(NODES.map((n) => n.id), [
    'N001', 'N002', 'N003', 'N004', 'N005', 'N006', 'N007', 'N008', 'N009',
    'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016', 'N017', 'N018',
    'N019', 'N020', 'N021', 'N022', 'N023', 'N027', 'N024', 'N028', 'N025', 'N026',
  ]);
  assert.deepEqual(EDGES.map((e) => e.id), Array.from({ length: 37 }, (_, i) => `E${String(i + 1).padStart(3, '0')}`));
});

check('registry: N012 merge node, E027 QA gate, feedback limits E031=2 / E037=3', () => {
  const n012 = getNode('N012');
  assert.equal(n012.node_type, 'MERGE');
  assert.equal(n012.execution_type, 'barrier.join');
  assert.equal(n012.timeout, '600s soft deadline for optional inputs');
  assert.equal(getEdge('E027').condition, 'QA pass and min_confidence ≥ 0.8');
  assert.equal(getEdge('E027').execution_rule, 'on_condition_true');
  assert.equal(feedbackMaxAttempts('E031'), 2);
  assert.equal(feedbackMaxAttempts('E037'), 3);
  assert.equal(getNode('N005').optional, true);
  assert.equal(getNode('N010').optional, true);
  assert.equal(getNode('N011').optional, true);
  assert.equal(getNode('N027').node_type, 'HUMAN_APPROVAL');
});

// ---------------------------------------------------------------- 2. levels
check('levels: N001 level 0, N008/N009 same level, N012 after them, N024 last', () => {
  const levels = topologicalLevels();
  const levelOf = {};
  levels.forEach((ns, i) => ns.forEach((n) => { levelOf[n] = i; }));
  assert.equal(levelOf.N001, 0);
  assert.equal(levelOf.N008, levelOf.N009);
  assert.ok(levelOf.N012 > levelOf.N008 && levelOf.N012 > levelOf.N009);
  assert.ok(levelOf.N013 > levelOf.N012);
  assert.equal(levelOf.N024, levels.length - 1);
  assert.equal(levelOf.N024, levelOf.N023 + 2); // N024 waits on N023 and on N027
});

check('levels: including FEEDBACK edges throws (cycles only through feedback)', () => {
  assert.throws(() => topologicalLevels(true), /cycle/i);
  assert.equal(topologicalOrder().length, 28);
});

// ---------------------------------------------------------------- 3. state machine
check('state machine: all 13 declared transitions are valid', () => {
  for (const t of INTELLIGENCE_GRAPH.states.transitions) {
    assert.equal(canTransition(t.from, t.to), true, `${t.from} -> ${t.to}`);
    assert.equal(validateTransition(t.from, t.to).ok, true);
    assert.ok(transitionReason(t.from, t.to));
  }
  assert.deepEqual(TERMINAL_STATES, ['COMPLETED', 'SKIPPED', 'CANCELLED']);
});

check('state machine: undeclared transitions are rejected', () => {
  for (const [from, to] of [
    ['COMPLETED', 'RUNNING'], ['PENDING', 'COMPLETED'], ['SKIPPED', 'READY'],
    ['CANCELLED', 'READY'], ['FAILED', 'COMPLETED'], ['RUNNING', 'READY'],
    ['COMPLETED', 'PENDING'], ['READY', 'COMPLETED'],
  ]) {
    assert.equal(canTransition(from, to), false, `${from} -> ${to}`);
    assert.equal(validateTransition(from, to).ok, false);
  }
});

check('state machine: cancel valid from every non-terminal, invalid from terminal', () => {
  for (const s of ['PENDING', 'READY', 'RUNNING', 'BLOCKED', 'RETRYING', 'WAITING_FOR_APPROVAL', 'FAILED']) {
    assert.equal(canTransition(s, 'CANCELLED'), true, `${s} -> CANCELLED`);
  }
  for (const s of ['COMPLETED', 'SKIPPED', 'CANCELLED']) {
    assert.equal(canTransition(s, 'CANCELLED'), false, `${s} -> CANCELLED`);
  }
  assert.equal(canTransition('FAILED', 'RETRYING'), true, 'FAILED is not terminal');
});

// ---------------------------------------------------------------- 4. happy path
check('engine happy path: run COMPLETED, N024 published, untriggered nodes SKIPPED', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner();
  const result = engine.run({ business_name: 'Acme' }, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.states.N024, 'COMPLETED');
  assert.equal(result.states.N012, 'COMPLETED');
  assert.equal(result.states.N027, 'SKIPPED');
  assert.equal(result.states.N025, 'SKIPPED');
  assert.equal(result.states.N026, 'SKIPPED');
  assert.equal(result.states.N028, 'SKIPPED');
  assert.ok(result.log.length > 28);
  assert.ok(result.outbox.length > 28);
});

check('engine happy path: every outbox transition is a declared transition', () => {
  const engine = new WorkflowEngine();
  const result = engine.run({}, okRunner());
  assert.equal(result.status, 'COMPLETED');
  for (const ev of result.outbox) {
    assert.equal(ev.event, 'node_state_changed', JSON.stringify(ev));
    assert.equal(canTransition(ev.from, ev.to), true, `${ev.node_id}: ${ev.from} -> ${ev.to}`);
  }
});

// ---------------------------------------------------------------- 5. merge / deadline
check('merge: N012 proceeds without N011 after the soft deadline', () => {
  const engine = new WorkflowEngine();
  let seenMerge = null;
  const runner = okRunner({
    N011: () => ({ status: 'skipped', error: 'competitor branch timed out' }),
    N012: (id, ctx) => { seenMerge = ctx.merge; return { status: 'completed', output: {} }; },
  });
  const result = engine.run({}, runner, { deadline_passed: true });
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.states.N012, 'COMPLETED');
  assert.equal(result.states.N011, 'SKIPPED');
  // The merge evaluated the deadline flag: the optional input is absent
  // and the run proceeded without it instead of waiting.
  assert.equal(seenMerge.deadline_passed, true);
  assert.equal(seenMerge.deadline_seconds, 600);
  assert.ok(!seenMerge.optional_included.includes('N011'));
});

check('merge: optional N005 included when it completes before the deadline', () => {
  const engine = new WorkflowEngine();
  let seenMerge = null;
  const runner = okRunner({
    N012: (id, ctx) => { seenMerge = ctx.merge; return { status: 'completed', output: {} }; },
  });
  const result = engine.run({}, runner, { deadline_passed: false });
  assert.equal(result.status, 'COMPLETED');
  assert.deepEqual(seenMerge.optional_included, ['N005', 'N011']);
  assert.equal(seenMerge.deadline_seconds, 600);
});

check('merge: blocks without N008 — fatal failure, run FAILED, N012 never completes', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N008: () => ({ status: 'failed', error: 'crawl data missing', error_class: 'fatal' }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'FAILED');
  assert.notEqual(result.states.N012, 'COMPLETED');
  assert.equal(result.states.N008, 'FAILED');
});

// ---------------------------------------------------------------- 6. feedback
check('feedback E037: transient N014 failure retries and then succeeds', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N014: (id, ctx, n) => (n <= 2
      ? { status: 'failed', error: 'source timeout during cross check', error_class: 'transient' }
      : { status: 'completed', output: { verification_status: 'verified' } }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.attempts.E037, 2);
  assert.equal(result.states.N014, 'COMPLETED');
  assert.equal(runner.calls.N014, 3);
  assert.equal(runner.calls.N028, 2);
  assert.ok(result.outbox.some((e) => e.node_id === 'N014' && e.from === 'FAILED' && e.to === 'RETRYING'));
});

check('feedback E037: max 3 attempts exceeded marks N014 FAILED, never loops forever', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N014: () => ({ status: 'failed', error: 'source timeout', error_class: 'transient' }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'FAILED');
  assert.equal(result.attempts.E037, 3);
  assert.equal(result.states.N014, 'FAILED');
  assert.equal(runner.calls.N014, 3);
});

check('feedback E031: recoverable render failure repairs and re-renders', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N022: (id, ctx, n) => (n === 1
      ? { status: 'failed', error: 'renderer returned an error', error_class: 'recoverable' }
      : { status: 'completed', output: { artifact_id: 'art-2' } }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.attempts.E031, 1);
  assert.equal(result.states.N022, 'COMPLETED');
  assert.equal(runner.calls.N021, 2);
  assert.equal(runner.calls.N022, 2);
});

check('feedback E031: max 2 attempts exceeded marks the run FAILED', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N022: () => ({ status: 'failed', error: 'renderer returned an error', error_class: 'recoverable' }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'FAILED');
  assert.equal(result.attempts.E031, 2);
  assert.equal(runner.calls.N021, 2);
  assert.equal(runner.calls.N022, 2);
});

// ---------------------------------------------------------------- 7. errors
check('error classification: classifyError hook classifies a thrown timeout as transient', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N014: (id, ctx, n) => {
      if (n === 1) throw new Error('source timeout during cross check');
      return { status: 'completed', output: { verification_status: 'verified' } };
    },
  });
  const result = engine.run({}, runner, {
    classifyError: (nodeId, error) => (error.includes('timeout') ? 'transient' : 'recoverable'),
  });
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.attempts.E037, 1);
  assert.ok(runner.calls.N028 >= 1);
});

check('error classification: fatal ends the run FAILED with partial artifacts kept', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N022: () => ({ status: 'failed', error: 'unsupported chart type', error_class: 'fatal' }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'FAILED');
  assert.ok(result.error.includes('fatal'));
  assert.equal(result.states.N022, 'FAILED');
  assert.ok(result.outputs.N021, 'partial artifacts (N021 output) kept');
});

check('error classification: N014 unverified status routes to failure, no render loop', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N014: () => ({ status: 'completed', output: { verification_status: 'unverified' } }),
    N026: () => ({ status: 'completed', output: { repair_target: 're-verify' } }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'FAILED');
  assert.equal(runner.calls.N021 ?? 0, 0, 'must not loop back to rendering before it ran');
});

// ---------------------------------------------------------------- 8. QA + approval
check('QA gate: clean pass (conf 0.95) publishes directly, no pause', () => {
  const engine = new WorkflowEngine();
  const result = engine.run({}, okRunner());
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.paused_node, null);
  assert.equal(result.states.N027, 'SKIPPED');
});

check('QA gate: low confidence pauses at N027; approve(true) resumes to publish', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N023: () => ({ status: 'completed', output: { pass: true, min_confidence: 0.7, issues: [], flagged_claims: ['C01'] } }),
  });
  const paused = engine.run({}, runner);
  assert.equal(paused.status, 'WAITING_FOR_APPROVAL');
  assert.equal(paused.paused_node, 'N027');
  assert.equal(paused.states.N027, 'WAITING_FOR_APPROVAL');
  assert.notEqual(paused.states.N024, 'COMPLETED');
  const resumed = engine.approve(true, 'operator@example.test');
  assert.equal(resumed.ok, true);
  assert.equal(resumed.status, 'COMPLETED');
  assert.equal(resumed.states.N027, 'COMPLETED');
  assert.equal(resumed.states.N024, 'COMPLETED');
});

check('QA gate: approve(false) rejects and cancels the run', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N023: () => ({ status: 'completed', output: { pass: true, min_confidence: 0.7, issues: [], flagged_claims: ['C01'] } }),
  });
  const paused = engine.run({}, runner);
  assert.equal(paused.status, 'WAITING_FOR_APPROVAL');
  const resumed = engine.approve(false);
  assert.equal(resumed.status, 'CANCELLED');
  assert.equal(resumed.states.N027, 'CANCELLED');
  assert.notEqual(resumed.states.N024, 'COMPLETED');
});

check('QA gate: QA failure routes to recovery (N026) and re-renders', () => {
  const engine = new WorkflowEngine();
  const runner = okRunner({
    N023: (id, ctx, n) => (n === 1
      ? { status: 'completed', output: { pass: false, min_confidence: 0.4, issues: ['missing section'], flagged_claims: [] } }
      : { status: 'completed', output: { pass: true, min_confidence: 0.95, issues: [], flagged_claims: [] } }),
  });
  const result = engine.run({}, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.attempts.E031, 1);
  assert.equal(runner.calls.N023, 2);
});

// ---------------------------------------------------------------- 9. publishing
check('publishing: only verified claims are labelled verified', () => {
  const engine = new WorkflowEngine();
  let seenVerified = null;
  const runner = okRunner({
    N024: (id, ctx) => { seenVerified = ctx.verified_claims; return { status: 'completed', output: { published: true } }; },
  });
  const result = engine.run({
    claims: [
      { id: 'C01', verification_status: 'verified' },
      { id: 'C02', verification_status: 'unverified' },
    ],
  }, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.deepEqual(seenVerified.map((c) => c.id), ['C01']);
  assert.deepEqual(result.published_claims.map((c) => c.id), ['C01']);
});

// ---------------------------------------------------------------- 10. evidence
check('evidence: sample case verified — 2 independent supports, contradiction superseded, duplicate once', () => {
  const r = verifyClaim('C01', sampleLinks);
  assert.equal(r.verified, true);
  assert.equal(r.status, 'verified');
  assert.equal(r.independent_supports, 2);
  assert.deepEqual(r.unresolved_contradicts, []);
});

check('evidence: unresolved CONTRADICTS blocks verification', () => {
  const r = verifyClaim('C01', [
    { evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.86, source_id: 'S01' },
    { evidence_id: 'EV02', relation: 'CONTRADICTS', confidence: 0.41, source_id: 'S02' },
  ]);
  assert.equal(r.verified, false);
  assert.deepEqual(r.unresolved_contradicts, ['EV02']);
});

check('evidence: SUPERSEDES resolves the contradiction', () => {
  const r = verifyClaim('C01', [
    { evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.86, source_id: 'S01' },
    { evidence_id: 'EV02', relation: 'CONTRADICTS', confidence: 0.41, source_id: 'S02' },
    { evidence_id: 'EV03', relation: 'SUPERSEDES', target_evidence_id: 'EV02' },
    { evidence_id: 'EV03', relation: 'SUPPORTS', confidence: 0.97, source_id: 'S03' },
  ]);
  assert.equal(r.verified, true);
  assert.deepEqual(r.unresolved_contradicts, []);
});

check('evidence: DUPLICATES counted once — same source twice is one independent support', () => {
  const r = verifyClaim('C01', [
    { evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.86, source_id: 'S01' },
    { evidence_id: 'EV04', relation: 'SUPPORTS', confidence: 0.86, source_id: 'S01' },
    { evidence_id: 'EV04', relation: 'DUPLICATES', target_evidence_id: 'EV01' },
  ]);
  assert.equal(r.verified, true);
  assert.equal(r.independent_supports, 1);
});

check('evidence: support below 0.8 does not verify; verifiedClaimsOnly filters', () => {
  const r = verifyClaim('C01', [
    { evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.5, source_id: 'S01' },
  ]);
  assert.equal(r.verified, false);
  assert.equal(r.independent_supports, 0);
  assert.deepEqual(
    verifiedClaimsOnly([{ id: 'C01', verification_status: 'verified' }, { id: 'C02', verification_status: 'partial' }]).map((c) => c.id),
    ['C01'],
  );
});

// ---------------------------------------------------------------- 11. root cause
check('root cause: inferred at 0.62 without direct evidence; confirmed at 0.91 with it', () => {
  const inferred = inferRootCause({ finding: 'MISSING_TITLE', cause: 'METADATA_CONFIGURATION', rule_match: true, direct_evidence: null, confidence: 0.62 });
  assert.equal(inferred.status, 'INFERRED');
  assert.equal(inferred.wording, 'Likely cause, not yet confirmed');
  const confirmed = inferRootCause({ finding: 'MISSING_TITLE', cause: 'METADATA_CONFIGURATION', rule_match: true, direct_evidence: 'template config file shows an empty title field', confidence: 0.91 });
  assert.equal(confirmed.status, 'CONFIRMED');
  assert.equal(confirmed.wording, 'Cause: METADATA_CONFIGURATION');
});

check('root cause: 0.84 with direct evidence stays INFERRED (threshold 0.85); no rule match stays INFERRED', () => {
  assert.equal(inferRootCause({ rule_match: true, direct_evidence: 'x', confidence: 0.84 }).status, 'INFERRED');
  assert.equal(inferRootCause({ rule_match: false, direct_evidence: 'x', confidence: 0.99 }).status, 'INFERRED');
  assert.equal(inferRootCause({ rule_match: true, direct_evidence: 'x', confidence: 0.85 }).status, 'CONFIRMED');
});

// ---------------------------------------------------------------- 12. recommendations
check('recommendation: score R001 = 0.875', () => {
  const r001 = INTELLIGENCE_GRAPH.recommendation_graph.sample[0];
  assert.equal(scoreRecommendation(r001).toFixed(3), '0.875');
});

check('recommendation: order is topological over DEPENDS_ON only, ties by score', () => {
  const sample = INTELLIGENCE_GRAPH.recommendation_graph.sample;
  const withDep = orderRecommendations(sample.map((r) => (r.id === 'R001' ? { ...r, depends_on: ['R002'] } : { ...r, depends_on: [] })));
  assert.deepEqual(withDep.map((r) => r.id), ['R002', 'R001', 'R005', 'R003', 'R004']);
  const noDep = orderRecommendations(sample.map((r) => ({ ...r, depends_on: [] })));
  assert.deepEqual(noDep.map((r) => r.id), ['R001', 'R002', 'R005', 'R003', 'R004']);
  assert.throws(() => orderRecommendations([
    { id: 'A', impact: 1, urgency: 1, confidence: 1, effort: 0, depends_on: ['B'] },
    { id: 'B', impact: 1, urgency: 1, confidence: 1, effort: 0, depends_on: ['A'] },
  ]), /cycle/i);
});

// ---------------------------------------------------------------- 13. knowledge
check('knowledge: 20 entities in 4 groups, 25 relationships, all endpoints registered', () => {
  assert.deepEqual(validateKnowledgeGraph(), []);
  assert.equal(knowledgeOutgoing('Business').length, 8);
  assert.ok(knowledgeOutgoing('Business').some((r) => r.relationship === 'BUSINESS_OWNS_DOMAIN'));
  assert.ok(knowledgeRelationships().some((r) => r.relationship === 'RECOMMENDATION_DEPENDS_ON' && r.source === 'Recommendation' && r.target === 'Recommendation'));
  const rel = makeKnowledgeRelationship('Evidence', 'Finding', 'EVIDENCE_SUPPORTS_FINDING', { source_id: 'S01', created_by_node: 'N015' });
  assert.equal(rel.ok, true);
  assert.equal(rel.provenance.created_by_node, 'N015');
  assert.ok(rel.timestamps.created_at);
  assert.equal(makeKnowledgeRelationship('Nope', 'Finding', 'X').ok, false);
});

console.log(results.join('\n'));
console.log(`\nworkflow: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
