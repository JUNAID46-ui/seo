// Node tests for the chat-only frontend: the thin chat client talks to
// the backend (POST /api/ai-chat, mocked fetch) and applies the returned
// patch. No local parser, no local RAG, no local design engine exists
// any more, so nothing here tests them.
// Run:  node test-aichat.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { fetchAiChat, fetchAiChatStatus, sendFeedback } from './src/lib/api.js';
import {
  shouldAutoApply, sourceLabel, retrievalLabel, formatCitation,
  applyAiPatch, EXAMPLE_PROMPTS,
} from './src/lib/aiChat.js';
import { newDocument } from './src/lib/document.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}
async function checkAsync(name, fn) {
  try { await fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

const realFetch = globalThis.fetch;
function stubFetch(handler) { globalThis.fetch = handler; }
function restoreFetch() { globalThis.fetch = realFetch; }

// ---------- 1. Server path: AI patch + retrieval pass through ----------
await checkAsync('AI chat: mocked /ai-chat returns a patch with sections, applied by the client', async () => {
  stubFetch(async (url, opts) => {
    assert.ok(String(url).includes('/api/ai-chat'));
    assert.ok(opts.body.includes('January'));
    return {
      ok: true,
      json: async () => ({
        reply: 'AI (Gemini) built your document: Sales Report.',
        patch: {
          category: 'report', title: 'Sales Report', full_build: true,
          sections: [
            { heading: 'Executive Summary', body: 'Sales totalled $4,550 across 3 months.' },
            { heading: 'Data Table', body: '| Month | Sales |' },
          ],
          evidence: [{ field: 'total_sales', value: '4550', source: 'user' }],
        },
        summary: ['Type: Business Report'], needs_more: false, full_build: true,
        source: 'ai', llm_configured: true, provider: 'Gemini', model: 'gemini-3.6-flash',
        retrieval: { mode: 'ml', items: [{ id: 'des-00042', kind: 'design', source: 'generated', license: null, score: 0.81, boosted: false, text: 'Design des-00042' }] },
        anomalies: [],
      }),
    };
  });
  try {
    const r = await fetchAiChat('Month,Sales\nJanuary,1200\nFebruary,1540\nMarch,1810', {});
    assert.equal(r.source, 'ai');
    assert.equal(r.provider, 'Gemini');
    assert.equal(r.patch.title, 'Sales Report');
    assert.equal(r.patch.sections[0].heading, 'Executive Summary');
    assert.equal(r.patch.evidence[0].source, 'user');
    assert.equal(r.retrieval.mode, 'ml');
    assert.equal(r.retrieval.items[0].id, 'des-00042');
    assert.equal(shouldAutoApply(r), true);
    const doc = applyAiPatch(newDocument('proposal'), r.patch);
    assert.equal(doc.title, 'Sales Report');
    assert.equal(doc.sections[0].heading, 'Executive Summary');
  } finally { restoreFetch(); }
});

await checkAsync('AI chat: retrieval citations pass through intact', async () => {
  stubFetch(async () => ({
    ok: true,
    json: async () => ({
      reply: 'ok', patch: { title: 'T', full_build: true }, summary: [],
      needs_more: false, full_build: true, source: 'ai', llm_configured: true, provider: 'Gemini',
      retrieval: { mode: 'keyword', items: [{ id: 'des-1', score: 0.9, source: 'generated', license: null }] },
      anomalies: [],
    }),
  }));
  try {
    const r = await fetchAiChat('proposal for Acme', {});
    assert.equal(r.retrieval.items[0].id, 'des-1');
    assert.equal(retrievalLabel(r.retrieval.mode), 'keyword search, not ML embeddings');
  } finally { restoreFetch(); }
});

// ---------- 2. Server down: honest error, no local parse, nothing applied ----------
await checkAsync('Server down + no key: reply names the key, patch is empty, nothing applies', async () => {
  stubFetch(async (url) => {
    if (String(url).includes('/api/ai-chat/status')) {
      return { ok: true, json: async () => ({ llm_configured: false, provider: 'Gemini', rag: { indexed: false } }) };
    }
    throw new Error('network down');
  });
  try {
    const r = await fetchAiChat('Make an invoice for Acme, bill to Sara, items: Design 2 x $500', {});
    assert.equal(r.source, 'error');
    assert.equal(r.llmConfigured, false);
    assert.deepEqual(r.patch, {});
    assert.ok(r.reply.includes('AI_API_KEY'), 'reply must name the key');
    assert.ok(r.reply.includes('backend/.env'), 'reply must say where the key goes');
    assert.equal(shouldAutoApply(r), false);
    assert.notEqual(sourceLabel(r), 'AI (Gemini)');
  } finally { restoreFetch(); }
});

await checkAsync('Server down, status unreachable: reply says the server could not be reached', async () => {
  stubFetch(async () => { throw new Error('network down'); });
  try {
    const r = await fetchAiChat('Proposal for XYZ, client ABC', {});
    assert.equal(r.source, 'error');
    assert.deepEqual(r.patch, {});
    assert.ok(r.reply.includes('could not be reached'));
  } finally { restoreFetch(); }
});

await checkAsync('Server error (500): honest error reply, empty patch', async () => {
  stubFetch(async (url) => {
    if (String(url).includes('/api/ai-chat/status')) throw new Error('down');
    return { ok: false, status: 500, json: async () => ({ message: 'boom' }) };
  });
  try {
    const r = await fetchAiChat('hello', {});
    assert.equal(r.source, 'error');
    assert.deepEqual(r.patch, {});
    assert.ok(r.reply.includes('could not be reached'));
  } finally { restoreFetch(); }
});

// ---------- 3. Status endpoint ----------
await checkAsync('Status: llm_configured and provider pass through', async () => {
  stubFetch(async (url) => {
    assert.ok(String(url).includes('/api/ai-chat/status'));
    return { ok: true, json: async () => ({ llm_configured: true, provider: 'Gemini', model: 'gemini-3.6-flash' }) };
  });
  try {
    const s = await fetchAiChatStatus();
    assert.equal(s.llm_configured, true);
    assert.equal(s.provider, 'Gemini');
  } finally { restoreFetch(); }
});

// ---------- 4. Auto-apply + source labels ----------
check('shouldAutoApply: full build yes, partial no, empty no', () => {
  assert.equal(shouldAutoApply({ patch: { title: 'T', full_build: true }, fullBuild: true, needsMore: false }), true);
  assert.equal(shouldAutoApply({ patch: { title: 'T' }, fullBuild: false, needsMore: true }), false);
  assert.equal(shouldAutoApply({ patch: { evidence: [] }, fullBuild: false, needsMore: true }), false);
  assert.equal(shouldAutoApply({ patch: {}, fullBuild: false, needsMore: true }), false);
});

check('sourceLabel: AI vs parser vs error are never confused', () => {
  assert.equal(sourceLabel({ source: 'ai', provider: 'Gemini' }), 'AI (Gemini)');
  assert.equal(sourceLabel({ source: 'rule' }), 'built-in parser (AI key not set)');
  assert.equal(sourceLabel({ source: 'local' }), 'built-in parser (server unreachable)');
  assert.equal(sourceLabel({ source: 'error' }), 'server error');
});

// ---------- 5. Citation helpers (backend data only) ----------
check('Citation format carries id, score and provenance', () => {
  const c = formatCitation({ id: 'src-00001', score: 0.9, source: 'coververse', license: 'MIT', boosted: false });
  assert.ok(c.includes('src-00001') && c.includes('0.9') && c.includes('MIT'));
  assert.equal(retrievalLabel('ml'), 'ML embeddings');
  assert.equal(retrievalLabel('keyword'), 'keyword search, not ML embeddings');
  assert.equal(retrievalLabel('none'), 'no retrieval');
});

// ---------- 6. applyAiPatch: merge, replace, starter, invoice ----------
check('applyAiPatch: title and sections merge without wiping existing sections', () => {
  const doc = newDocument('proposal');
  doc.sections = [{ id: 'sec_1', heading: 'Existing', body: 'keep me' }];
  const out = applyAiPatch(doc, { title: 'New Title', sections: [{ heading: 'Added', body: 'new' }] });
  assert.equal(out.title, 'New Title');
  assert.equal(out.sections.length, 2);
  assert.equal(out.sections[0].heading, 'Existing');
  assert.equal(out.sections[1].heading, 'Added');
});

check('applyAiPatch: replace_sections wipes, category change loads starter content', () => {
  const doc = newDocument('proposal');
  doc.sections = [{ id: 'sec_1', heading: 'Old', body: 'old' }];
  const out = applyAiPatch(doc, { category: 'report', replace_sections: true, sections: [{ heading: 'Only', body: 'one' }] });
  assert.equal(out.category, 'report');
  assert.equal(out.sections.length, 1);
  assert.equal(out.sections[0].heading, 'Only');
});

check('applyAiPatch: full build with use_starter loads the type preset', () => {
  const doc = newDocument('proposal');
  const out = applyAiPatch(doc, { category: 'report', use_starter: true, full_build: true });
  assert.equal(out.category, 'report');
  assert.ok(out.sections.length > 0, 'starter sections loaded');
});

check('applyAiPatch: invoice items merge, replace_items replaces', () => {
  const doc = newDocument('invoice');
  const merged = applyAiPatch(doc, { invoice: { items: [{ description: 'Design', quantity: '2', unit_price: '500' }] } });
  assert.ok(merged.invoice.items.some((i) => i.description === 'Design'));
  const replaced = applyAiPatch(merged, { invoice: { replace_items: true, items: [{ description: 'Hosting', quantity: '1', unit_price: '200' }] } });
  assert.equal(replaced.invoice.items.length, 1);
  assert.equal(replaced.invoice.items[0].description, 'Hosting');
});

check('applyAiPatch: empty patch leaves the document unchanged, missing patch returns it as-is', () => {
  const doc = newDocument('proposal');
  assert.deepEqual(applyAiPatch(doc, {}), doc);
  assert.equal(applyAiPatch(doc, null), doc);
  assert.equal(applyAiPatch(doc, { design_tokens: { id: 'x' }, design: { id: 'x' } }).design_tokens.id, 'x');
});

// ---------- 7. Example prompts are plain prompts, no local logic ----------
check('Example prompts exist and are non-empty strings', () => {
  assert.ok(Array.isArray(EXAMPLE_PROMPTS) && EXAMPLE_PROMPTS.length >= 5);
  for (const p of EXAMPLE_PROMPTS) assert.equal(typeof p, 'string');
  assert.ok(EXAMPLE_PROMPTS.some((p) => p.includes('invoice')));
});

// ---------- 8. Feedback endpoint is fire-and-forget ----------
await checkAsync('Feedback: sendFeedback posts and never throws', async () => {
  stubFetch(async (url, opts) => {
    assert.ok(String(url).includes('/api/ai-chat/feedback'));
    const body = JSON.parse(opts.body);
    assert.equal(body.kind, 'chat_apply');
    return { ok: true, json: async () => ({ ok: true }) };
  });
  try {
    assert.equal(await sendFeedback({ kind: 'chat_apply', message: 'hi', patch: { title: 'T' }, design_id: 'des-1' }), true);
  } finally { restoreFetch(); }
  stubFetch(async () => { throw new Error('down'); });
  try {
    assert.equal(await sendFeedback({ kind: 'chat_apply' }), false);
  } finally { restoreFetch(); }
});

console.log(results.join('\n'));
console.log(`\n${pass} passed, ${fail} failed`);
if (fail) process.exit(1);
