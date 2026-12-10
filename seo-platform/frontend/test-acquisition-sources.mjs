// Node tests for the acquisition engine — Source Registry, 11 adapters,
// IdentityResolver, CompetitorDiscovery (frontend/src/lib/acquisitionSources.js
// mirrors backend/app/Support/Acquisition/*).
// Run:  node test-acquisition-sources.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  SOURCES, REGISTRY_FIELDS, ADAPTER_IDS, ADAPTER_ENV_VARS,
  validateRegistry, getSource, enabledSources,
  quotaRemaining, isOverQuota,
  commonResponse, needsKeyResponse, validateCommonResponse, decideAdapterStatus,
  normalizeFact, normalizedEntity, ENTITY_TYPES, QUALITY_STATUSES,
  IDENTITY_THRESHOLD, IDENTITY_WEIGHTS, scoreIdentity, identityNeedsConfirmation,
  PLACES_DISCOVERY_FIELD_MASK, PLACES_ENRICHMENT_FIELD_MASK,
  validatePlacesFieldMask, placesUsage,
  DNS_RECORD_TYPES, RDAP_PREFERRED, DNS_OWNERSHIP_NOTE, validateDomainDns,
  SERP_EVIDENCE_TYPES, tagSerpMetric, validateSerpPayload,
  scoreCompetitorCandidate, classifyCompetitor, discoverCompetitors,
  applyReviewRetention, markHistorical,
} from './src/lib/acquisitionSources.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------------------------------------------------------------- 1. registry
check('registry: 11 sources, all 18 fields, snapshot identical to backend JSON', () => {
  const json = JSON.parse(readFileSync('../backend/resources/data/sources.json', 'utf8'));
  assert.equal(SOURCES.length, 11);
  assert.deepEqual(SOURCES, json.sources);
  assert.deepEqual(validateRegistry(SOURCES), []);
  for (const s of SOURCES) {
    for (const f of REGISTRY_FIELDS) assert.ok(f in s, `${s.source_id} missing ${f}`);
  }
});

check('registry: fallback ids resolve, priorities 1-11 unique, 4 enabled (free/no-key)', () => {
  assert.deepEqual(validateRegistry(SOURCES), []);
  const ids = SOURCES.map((s) => s.source_id);
  assert.deepEqual([...ids].sort(), [...ADAPTER_IDS].sort());
  assert.deepEqual([...SOURCES.map((s) => s.priority)].sort((a, b) => a - b), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  assert.deepEqual(enabledSources(SOURCES).map((s) => s.source_id),
    ['company_registry', 'domain_dns', 'website_crawler', 'common_crawl', 'social_discovery']);
  assert.equal(getSource(SOURCES, 'domain_dns').provider, 'RDAP (rdap.org) + public DNS + TLS');
});

check('registry: key-gated sources disabled with the right env vars', () => {
  const gated = { google_places: ['GOOGLE_API_KEY'], pagespeed: ['PSI_API_KEY'], search_console: ['GSC_SERVICE_ACCOUNT', 'GSC_ACCESS_TOKEN'], bing_webmaster: ['BING_API_KEY'], dataforseo: ['DATAFORSEO_LOGIN', 'DATAFORSEO_PASSWORD'], review_sources: ['GOOGLE_API_KEY'] };
  for (const [id, vars] of Object.entries(gated)) {
    assert.equal(getSource(SOURCES, id).enabled_status, false, id);
    assert.deepEqual(ADAPTER_ENV_VARS[id], vars, id);
  }
  assert.deepEqual(ADAPTER_ENV_VARS.domain_dns, []);
  assert.deepEqual(ADAPTER_ENV_VARS.common_crawl, []);
});

// ---------------------------------------------------------------- 2. identity scoring
check('identity: full-signal exact match = 1.0, resolves at the 0.80 threshold', () => {
  const all = { exact_name: true, domain_contains_name: true, location: true, phone: true, address: true, website_title: true, multi_source: true };
  assert.equal(scoreIdentity(all), 1.0);
  assert.equal(identityNeedsConfirmation(scoreIdentity(all)), false);
  assert.equal(IDENTITY_THRESHOLD, 0.80);
  assert.deepEqual(IDENTITY_WEIGHTS, { exact_name: 0.3, domain_contains_name: 0.2, location: 0.15, phone: 0.1, address: 0.1, website_title: 0.1, multi_source: 0.05 });
});

check('identity: name-only = 0.30, below threshold — needs confirmation', () => {
  assert.equal(scoreIdentity({ exact_name: true }), 0.30);
  assert.equal(identityNeedsConfirmation(0.30), true);
});

check('identity: exact match + domain + title + multi-source = 0.65, still below threshold', () => {
  assert.equal(scoreIdentity({ exact_name: true, domain_contains_name: true, website_title: true, multi_source: true }), 0.65);
  assert.equal(identityNeedsConfirmation(0.65), true);
});

check('identity: conflicting location lowers the score (0.80 -> 0.65)', () => {
  const withLocation = { exact_name: true, domain_contains_name: true, location: true, website_title: true, multi_source: true };
  const withoutLocation = { ...withLocation, location: false };
  assert.equal(scoreIdentity(withLocation), 0.80);
  assert.equal(scoreIdentity(withoutLocation), 0.65);
  assert.equal(identityNeedsConfirmation(scoreIdentity(withoutLocation)), true);
});

check('identity: score never exceeds 1.0', () => {
  assert.ok(scoreIdentity({ exact_name: true, domain_contains_name: true, location: true, phone: true, address: true, website_title: true, multi_source: true }) <= 1.0);
});

// ---------------------------------------------------------------- 3. common response
check('common response: ok shape validates; needs_key shape validates', () => {
  assert.deepEqual(validateCommonResponse(commonResponse('google_places', 'ok', { name: 'Acme' },
    [{ fact: 'name', value: 'Acme', confidence: 0.9 }], [], 1)), []);
  assert.deepEqual(validateCommonResponse(needsKeyResponse('dataforseo', 'DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD')), []);
  const nk = needsKeyResponse('dataforseo', 'DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD');
  assert.equal(nk.status, 'needs_key');
  assert.equal(nk.quota_used, 0);
  assert.ok(nk.errors[0].includes('DATAFORSEO_LOGIN'));
});

check('common response: missing field / bad status / bad confidence fail validation', () => {
  assert.ok(validateCommonResponse({ status: 'ok' }).length > 0);
  assert.ok(validateCommonResponse(commonResponse('x', 'bogus')).length > 0);
  assert.ok(validateCommonResponse(commonResponse('x', 'ok', {}, [{ fact: 'f', value: 'v', confidence: 1.5 }])).length > 0);
});

check('common response: skipped status validates (Section 14 extension) and is rejected when disallowed', () => {
  assert.deepEqual(validateCommonResponse(commonResponse('common_crawl', 'skipped', { needed: false }, [], ['not needed'], 0)), []);
  assert.ok(validateCommonResponse(commonResponse('common_crawl', 'skipped', {}, [], [], 0), { allowSkipped: false }).length > 0);
});

check('adapter status table: no key -> needs_key; fallback -> partial; not needed -> skipped', () => {
  assert.equal(decideAdapterStatus({ hasKey: false, httpOk: true, isFallback: false }), 'needs_key');
  assert.equal(decideAdapterStatus({ hasKey: true, httpOk: true, isFallback: true }), 'partial');
  assert.equal(decideAdapterStatus({ hasKey: true, httpOk: true, isFallback: false, needed: false }), 'skipped');
  assert.equal(decideAdapterStatus({ hasKey: true, httpOk: false, isFallback: false }), 'failed');
  assert.equal(decideAdapterStatus({ hasKey: true, httpOk: true, isFallback: false }), 'ok');
});

// ---------------------------------------------------------------- 4. quotas
check('quota math: remaining daily/monthly, over-quota at the cap', () => {
  const places = getSource(SOURCES, 'google_places');
  assert.deepEqual(quotaRemaining(places, 0, 0), { daily: 100, monthly: 3000, daily_used: 0, monthly_used: 0 });
  assert.deepEqual(quotaRemaining(places, 99, 2999), { daily: 1, monthly: 1, daily_used: 99, monthly_used: 2999 });
  assert.equal(isOverQuota(places, 100, 0), true);
  assert.equal(isOverQuota(places, 0, 3000), true);
  assert.equal(isOverQuota(places, 99, 2999), false);
  assert.deepEqual(quotaRemaining(getSource(SOURCES, 'review_sources'), 0, 0), { daily: 0, monthly: 0, daily_used: 0, monthly_used: 0 });
  assert.equal(isOverQuota(getSource(SOURCES, 'review_sources'), 0, 0), true);
});

// ---------------------------------------------------------------- 5. normalization (Section 15/16)
check('normalization: fact shape + entity types + quality statuses', () => {
  const f = normalizeFact('phone', '+1 555 0100', 'google_places', 0.85);
  assert.equal(f.field, 'phone');
  assert.equal(f.source_id, 'google_places');
  assert.equal(f.confidence, 0.85);
  assert.ok(f.fetched_at);
  assert.deepEqual(ENTITY_TYPES, ['business', 'website', 'service', 'product', 'review', 'keyword', 'competitor', 'social_profile']);
  assert.equal(normalizedEntity('competitor', { name: 'X' }, [f]).type, 'competitor');
  assert.throws(() => normalizedEntity('nope', {}, []), /unknown entity type/);
  assert.deepEqual(QUALITY_STATUSES, ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE']);
});

// ---------------------------------------------------------------- 6. Places (Section 5)
check('places: field masks explicit, no wildcard, discovery != enrichment', () => {
  assert.deepEqual(validatePlacesFieldMask(PLACES_DISCOVERY_FIELD_MASK), []);
  assert.deepEqual(validatePlacesFieldMask(PLACES_ENRICHMENT_FIELD_MASK), []);
  assert.ok(validatePlacesFieldMask('places.*').length > 0);
  assert.ok(validatePlacesFieldMask('*').length > 0);
  assert.notEqual(PLACES_DISCOVERY_FIELD_MASK, PLACES_ENRICHMENT_FIELD_MASK);
  for (const f of ['places.id', 'places.displayName', 'places.formattedAddress', 'places.primaryType', 'places.businessStatus', 'places.location']) {
    assert.ok(PLACES_DISCOVERY_FIELD_MASK.split(',').includes(f), `discovery mask missing ${f}`);
  }
  for (const f of ['internationalPhoneNumber', 'websiteUri', 'rating', 'userRatingCount', 'regularOpeningHours']) {
    assert.ok(PLACES_ENRICHMENT_FIELD_MASK.split(',').includes(f), `enrichment mask missing ${f}`);
    assert.ok(!PLACES_DISCOVERY_FIELD_MASK.includes(f), `discovery mask must not include ${f}`);
  }
});

check('places: usage block — 2 text searches cost $0.064, cache + status tracked', () => {
  const usage = placesUsage([
    { sku: 'text_search', status: 200, cache: 'miss' },
    { sku: 'text_search', status: 200, cache: 'hit' },
  ]);
  assert.equal(usage.requests, 2);
  assert.equal(usage.quota_consumed, 2);
  assert.equal(usage.cost_estimate_usd, 0.064);
  assert.deepEqual(usage.sku_category, ['text_search', 'text_search']);
  assert.deepEqual(usage.cache_status, ['miss', 'hit']);
  assert.deepEqual(usage.response_status, [200, 200]);
  const oneDetail = placesUsage([{ sku: 'place_details', status: 200, cache: 'miss' }]);
  assert.equal(oneDetail.cost_estimate_usd, 0.017);
});

// ---------------------------------------------------------------- 7. Domain + DNS (Section 7)
check('domain_dns: RDAP preferred, all record types, ownership note required', () => {
  assert.equal(RDAP_PREFERRED, true);
  assert.deepEqual(DNS_RECORD_TYPES, ['A', 'AAAA', 'CNAME', 'MX', 'TXT', 'NS']);
  assert.equal(DNS_OWNERSHIP_NOTE, 'DNS/hosting is NOT proof of company ownership.');
  const data = {
    domain: 'acme.com', registrar: 'Example Registrar', registration_date: '2010-01-01T00:00:00Z',
    expiry_date: '2030-01-01T00:00:00Z', nameservers: ['ns1.example.com'],
    dns: { A: [{ ip: '93.184.216.34' }], AAAA: [], CNAME: [], MX: [], TXT: [], NS: [{ target: 'ns1.example.com' }] },
    tls: { valid_from: '2026-01-01T00:00:00Z', valid_to: '2027-01-01T00:00:00Z', issuer: 'Example CA', valid: true, days_remaining: 100 },
    http: { status: 200, final_url: 'https://acme.com/', redirect_chain: [], headers: [] },
    canonical_host: 'acme.com', redirect_destination: null, ownership_note: DNS_OWNERSHIP_NOTE,
  };
  assert.deepEqual(validateDomainDns(data), []);
  assert.ok(validateDomainDns({ ...data, ownership_note: 'ownership proven by DNS' }).length > 0);
  assert.ok(validateDomainDns({ ...data, dns: { A: [] } }).length > 0);
});

// ---------------------------------------------------------------- 8. SERP evidence types (Section 10)
check('serp: three evidence types kept separate; provider metrics tagged; GSC never from DataForSEO', () => {
  assert.deepEqual(SERP_EVIDENCE_TYPES, ['observed_serp', 'provider_estimated', 'first_party_gsc']);
  const m = tagSerpMetric('search_volume', 12000, 'dataforseo', 'DataForSEO Google Ads search volume (provider estimate)', 'provider_estimated');
  assert.equal(m.provider, 'dataforseo');
  assert.equal(m.evidence_type, 'provider_estimated');
  assert.ok(m.retrieved_at);
  const good = {
    observed_serp_results: [{ position: 1, url: 'https://acme.com/', evidence_type: 'observed_serp' }],
    provider_estimated_metrics: { search_volume: m },
    first_party_gsc_metrics: null,
  };
  assert.deepEqual(validateSerpPayload(good, 'dataforseo'), []);
  assert.ok(validateSerpPayload({ ...good, first_party_gsc_metrics: { clicks: 5 } }, 'dataforseo').length > 0);
  assert.ok(validateSerpPayload({
    ...good,
    provider_estimated_metrics: { search_volume: { ...m, evidence_type: 'observed_serp' } },
  }, 'dataforseo').length > 0);
  assert.ok(validateSerpPayload({
    ...good,
    provider_estimated_metrics: { search_volume: { ...m, provider: 'guesswork', methodology: '' } },
  }, 'dataforseo').length > 0);
});

// ---------------------------------------------------------------- 9. Competitors (Section 11)
check('competitor: direct when service + geography overlap; traffic/revenue never inferred', () => {
  const business = { industry: 'SEO services', services: ['technical seo', 'content', 'link building'], location: 'Austin, Texas', keywords: ['seo audit', 'technical seo'], categories: ['marketing'] };
  const rival = scoreCompetitorCandidate(business, {
    name: 'Rival SEO', domain: 'rival.example', industry: 'SEO services',
    services: ['technical seo', 'content'], location: 'Austin, Texas',
    keywords: ['seo audit'], categories: ['marketing'], discovery_source: 'serp',
    evidence: ['Observed in SERP for "seo audit" at position 2'],
  });
  assert.equal(rival.classification, 'direct');
  assert.ok(rival.competitor_confidence >= 0.6);
  assert.equal(rival.traffic, null);
  assert.equal(rival.revenue, null);
  assert.equal(rival.conversions, null);
  assert.equal(rival.discovery_source, 'serp');
});

check('competitor: same industry only -> indirect; no signal at all -> informational, never auto-competitor', () => {
  const business = { industry: 'SEO services', services: ['technical seo'], location: 'Austin, Texas', keywords: ['seo audit'], categories: ['marketing'] };
  const far = scoreCompetitorCandidate(business, {
    name: 'Far Away SEO', domain: 'far.example', industry: 'SEO services',
    services: [], location: 'Berlin, Germany', keywords: [], categories: ['marketing'],
    discovery_source: 'serp', evidence: [],
  });
  assert.equal(far.classification, 'indirect');
  const unrelated = scoreCompetitorCandidate(business, {
    name: 'How to bake bread', domain: 'bread.example', industry: 'Cooking',
    services: [], location: 'Paris, France', keywords: [], categories: ['recipes'],
    discovery_source: 'serp', evidence: ['Observed in SERP at position 9'],
  });
  assert.equal(unrelated.classification, 'informational');
  assert.ok(unrelated.competitor_confidence < 0.35);
  assert.equal(classifyCompetitor({ service_overlap: 0, location_overlap: 0, shared_keywords: 0 }, 0), 'informational');
});

check('competitor: discover() splits direct/indirect/informational and ranks by confidence', () => {
  const business = { industry: 'SEO services', services: ['technical seo', 'content'], location: 'Austin, Texas', keywords: ['seo audit'], categories: ['marketing'] };
  const out = discoverCompetitors(business, [
    { name: 'Rival', domain: 'rival.example', industry: 'SEO services', services: ['technical seo'], location: 'Austin, Texas', keywords: ['seo audit'], categories: ['marketing'], discovery_source: 'serp', evidence: [] },
    { name: 'Directory', domain: 'dir.example', industry: 'SEO services', services: [], location: 'Dallas, Texas', keywords: [], categories: [], discovery_source: 'serp', evidence: [] },
    { name: 'Bread', domain: 'bread.example', industry: 'Cooking', services: [], location: 'Paris', keywords: [], categories: [], discovery_source: 'serp', evidence: [] },
  ]);
  assert.equal(out.counts.direct, 1);
  assert.equal(out.counts.indirect, 1);
  assert.equal(out.counts.informational, 1);
  assert.equal(out.candidates[0].classification, 'direct');
});

// ---------------------------------------------------------------- 10. Reviews (Section 13)
check('review retention: aggregates-only by default; full text only when terms allow', () => {
  const reviews = [{ source: 'google', url: 'https://example.test/r/1', rating: 5, date: '2026-11-01', text: 'Great service!', business_response: 'Thanks!' }];
  const agg = applyReviewRetention(reviews);
  assert.equal(agg[0].text, null);
  assert.equal(agg[0].business_response, null);
  assert.equal(agg[0].retention_rule, 'aggregates_only');
  assert.equal(agg[0].rating, 5);
  assert.ok(agg[0].retrieved_at);
  const oneSided = applyReviewRetention(reviews, { retainFullText: true, termsAllowFullText: false });
  assert.equal(oneSided[0].text, null);
  assert.equal(oneSided[0].retention_rule, 'aggregates_only');
  const kept = applyReviewRetention(reviews, { retainFullText: true, termsAllowFullText: true });
  assert.equal(kept[0].text, 'Great service!');
  assert.equal(kept[0].retention_rule, 'full_text_retained_terms_allow');
});

// ---------------------------------------------------------------- 11. Historical data (Section 14)
check('historical: captures marked historical with collection id + timestamp, never current', () => {
  const rec = markHistorical({ url: 'https://acme.com/', timestamp: '20240115000000', status: 200 }, 'CC-MAIN-2024-10');
  assert.equal(rec.collection_id, 'CC-MAIN-2024-10');
  assert.equal(rec.historical, true);
  assert.equal(rec.is_current, false);
  assert.equal(rec.timestamp, '20240115000000');
  assert.ok(rec.note.includes('not proof of current status'));
});

console.log(results.join('\n'));
console.log(`\nacquisition-sources: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
