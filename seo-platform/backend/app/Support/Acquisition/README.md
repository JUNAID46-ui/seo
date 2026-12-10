# Multi-Source Data Acquisition Engine — Acquisition support code

Spec: `~/workspace/paperform/acquisition-spec.md` (full prompt, sections 1–23,
Johna, 2026-11-29). This directory implements the Source Registry (Section 2),
the 10 connector adapters + DomainDnsAdapter (Sections 2, 5–14), Business
Identity Discovery (Section 3) and Competitor Discovery (Section 11).

## Files

| File | What it is |
|---|---|
| `backend/resources/data/sources.json` | Centralized Source Registry — 11 sources, all 18 fields each, plus meta (fallback chains, cost modes, review source registry, quality statuses, evidence types). |
| `SourceRegistry.php` | Loads the registry, `validate()`, `get()`, `enabledSources()`, quota tracking persisted to `backend/storage/app/acquisition/quotas.json`. |
| `IdentityResolver.php` | 8-step identity pipeline, deterministic scoring (weights in code), threshold 0.80 default (`IDENTITY_CONFIDENCE_THRESHOLD`). |
| `CompetitorDiscovery.php` | Competitor Candidate scoring + direct/indirect/informational split. Traffic/revenue/conversions stay null — never inferred. |
| `Adapters/AdapterInterface.php` | The common-response contract (see below). |
| `Adapters/GooglePlacesAdapter.php` | Places API (New). Discovery vs enrichment, explicit FieldMasks, per-call usage block. |
| `Adapters/PageSpeedAdapter.php` | PageSpeed Insights (CrUX field + Lighthouse lab). |
| `Adapters/SearchConsoleAdapter.php` | Search Console, authorized properties only. |
| `Adapters/BingWebmasterAdapter.php` | Bing Webmaster REST API only (no SOAP/POX). |
| `Adapters/DataForSEOAdapter.php` | SERP + keyword metrics; three evidence types kept separate. |
| `Adapters/CompanyRegistryAdapter.php` | SEC EDGAR (free) + OpenCorporates (token-gated). |
| `Adapters/WebsiteCrawlerAdapter.php` | Real Website Analysis Tool via `WebsiteAnalysisClient`. |
| `Adapters/CommonCrawlAdapter.php` | Common Crawl index/CDX; `needed` flag; historical marking. |
| `Adapters/SocialDiscoveryAdapter.php` | Official-site links + authorized APIs + Wikipedia + user URLs. |
| `Adapters/ReviewSourceAdapter.php` | Review Source Registry; aggregates-only retention by default. |
| `Adapters/DomainDnsAdapter.php` | DNS/TLS/RDAP/HTTP (RDAP preferred over WHOIS). |

## Common response contract (graph executor consumes this — do not change)

```json
{ "status": "ok|partial|failed|needs_key|skipped", "source_id": "...",
  "fetched_at": "ISO8601", "data": {}, "evidence": [{ "fact": "...", "value": "...", "confidence": 0.9 }],
  "errors": ["..."], "quota_used": 1 }
```

**Contract deviation (explicit):** the original contract listed four
statuses (`ok|partial|failed|needs_key`). Spec Section 14 requires
CommonCrawlAdapter to return status `'skipped'` when historical data is not
needed for the analysis, so the enum is extended with `'skipped'`. The JS
mirror (`frontend/src/lib/acquisitionSources.js`) validates it as an extended
status. Everything else matches the contract exactly.

Normalized fact: `{field, value, source_id, fetched_at, confidence 0..1}`.
Normalized entity: `{type, fields, facts: [fact]}` — types: business, website,
service, product, review, keyword, competitor, social_profile.

## Env vars (keys are never in the repo — backend/.env only)

| Adapter | Env var | Notes |
|---|---|---|
| GooglePlacesAdapter | `GOOGLE_API_KEY` | Also feeds Knowledge Graph in CompanyResearch. |
| PageSpeedAdapter | `PSI_API_KEY` | Google free quota: 25,000 requests/day. |
| SearchConsoleAdapter | `GSC_SERVICE_ACCOUNT`, `GSC_ACCESS_TOKEN` | Service-account JSON pointer + OAuth access token (token exchange is a deployment step). |
| BingWebmasterAdapter | `BING_API_KEY` | |
| DataForSEOAdapter | `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` | Basic auth. Pay-as-you-go, no free tier. |
| CompanyRegistryAdapter | `OPENCORPORATES_API_TOKEN` | SEC leg needs no key. |
| WebsiteCrawlerAdapter | `WAT_API_URL` | Default `http://localhost:8000`. |
| DomainDnsAdapter / CommonCrawlAdapter / SocialDiscoveryAdapter | — | Free, no key. |
| ReviewSourceAdapter | `GOOGLE_API_KEY` | Via GooglePlacesAdapter for GBP aggregates; no dedicated review provider is wired. |
| IdentityResolver | `IDENTITY_CONFIDENCE_THRESHOLD` | Default 0.80. |

## Rules that must not be silently changed

- **Places retention (Section 5):** Places data must not be retained more
  than 30 days and must not be treated as an unrestricted permanent
  database. The adapter cache is per-run/in-memory only and is never
  persisted. FieldMasks are explicit on every request; no wildcards.
  Discovery (Text Search) and enrichment (Place Details) are separate calls.
- **Registered ≠ operating address (Section 6):** registry records keep
  `registered_address` and `operating_address` as separate fields; the
  latter is never filled from a registry.
- **DNS ≠ ownership (Section 7):** DNS/hosting/registrar/TLS say nothing
  about who owns the business. RDAP is preferred; no WHOIS scraping.
- **First-party data (Sections 8–9):** Search Console and Bing Webmaster
  are queried only for authorized properties. Unauthorized → `failed` /
  `not authorized` + `NOT_AVAILABLE`; clicks/impressions are never
  estimated. Bing metrics are labelled Bing-specific and never merged with
  Google metrics without identifying the engine.
- **Three SERP evidence types (Section 10):** `observed_serp` (ranking
  URLs/positions actually observed), `provider_estimated` (volume /
  difficulty / CPC / competition — never actual performance, never
  invented), `first_party_gsc` (only from SearchConsoleAdapter). Every
  metric stores provider + methodology + evidence type + retrieval time.
- **Competitors (Section 11):** not every search result is a competitor.
  Direct/indirect/informational split is explicit; competitor public sites
  are crawled only within permissions/terms/robots.
- **Social (Section 12):** no private-profile scraping, no auth bypass, no
  browser automation to evade limits. Follower counts only if officially
  accessible.
- **Reviews (Section 13):** default retention is **aggregates only**.
  Full review text is stored only when `retain_full_text=true` AND
  `terms_allow_full_text=true`; the rule applied is recorded on every
  record. GBP does not give unrestricted review access.
- **Historical data (Section 14):** every Common Crawl record carries
  collection id + capture timestamp and is marked historical
  (`historical: true, is_current: false`). Never proof of current status.
- **Identity (Section 3):** below-threshold confidence → human
  confirmation, never auto-select. Contact info is never invented.
- **Fallbacks (Section 17):** identity: official website → registry →
  Places → licensed provider → manual confirmation. Search intelligence:
  authorized GSC → authorized Bing → licensed SERP provider → unavailable
  status. A fallback must not silently change what the data means
  (estimated volume ≠ actual clicks).
- **Cost modes (Section 18):** FREE-FIRST / BALANCED / PREMIUM (see
  registry meta). Quotas in the registry are honest deployment caps; where
  a provider bills per request with no free daily cap, the daily/monthly
  quotas are our own caps, not provider promises.

## Tests

- Node (actually run here): `cd frontend && node test-acquisition-sources.mjs`
- PHPUnit (written, NOT run here — no PHP in this VM):
  `cd backend && vendor/bin/phpunit tests/Unit/AcquisitionSourcesTest.php tests/Unit/IdentityResolverTest.php tests/Unit/AcquisitionAdaptersTest.php`

## What is NOT done here (out of scope for this step)

Sections 15–22 are now built by sibling agents in this same source tree
(graph + pipeline + quality engine + cost/freshness engines + API +
operator dashboard — see the source README's "Multi-Source Data
Acquisition Engine" section). Still NOT done: live integration tests
against real provider keys, security tests, measured load tests
(300 → 3,000 businesses/month), and real auth — tenant isolation is
enforced at the data layer via `X-Tenant-Id` only. Do not declare the
platform production-ready until those pass.
