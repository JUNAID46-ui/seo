# Multi-Source Data Acquisition Engine — COMPLETE spec from Johna (2026-11-29)

Johna re-sent the full MASTER ENGINEERING PROMPT (sections 1–23). The earlier
message was truncated at Section 4H; this file now holds the whole spec.

## Objective
Complete Multi-Source Business Intelligence Data Acquisition Engine for the
existing AI Report Intelligence Platform. Collect business info from multiple
legitimate sources, verify it, normalize it, preserve provenance, connect to
the Business Knowledge Graph and Evidence Graph.

Support: business research by company name only; by name + location; by known
website URL; authorized website analysis; public company info discovery;
technical SEO analysis; keyword and search intelligence; competitor discovery;
public brand and reputation research; first-party search performance integration
when authorized. Target workload: initial 300 businesses/month; scale target
3,000/month. Do not assume all sources are free or all data publicly
accessible. Provider-independent architecture with configurable API connectors.

## 1. Data Acquisition Graph — G_ACQUISITION = (V, E)
Nodes (26): N001 BUSINESS_INPUT_NODE, N002 BUSINESS_IDENTITY_RESOLUTION_NODE,
N003 SOURCE_PLANNING_NODE, N004 COMPANY_REGISTRY_CONNECTOR_NODE, N005
GOOGLE_PLACES_CONNECTOR_NODE, N006 DOMAIN_DISCOVERY_NODE, N007
WEBSITE_CRAWLER_NODE, N008 TECHNICAL_SEO_CONNECTOR_NODE, N009
GOOGLE_SEARCH_CONSOLE_CONNECTOR_NODE, N010 BING_WEBMASTER_CONNECTOR_NODE, N011
SERP_RESEARCH_CONNECTOR_NODE, N012 KEYWORD_RESEARCH_CONNECTOR_NODE, N013
COMPETITOR_DISCOVERY_NODE, N014 SOCIAL_PROFILE_DISCOVERY_NODE, N015
REVIEW_SOURCE_CONNECTOR_NODE, N016 HISTORICAL_WEB_DATA_NODE, N017
DATA_NORMALIZATION_NODE, N018 ENTITY_RESOLUTION_NODE, N019 DEDUPLICATION_NODE,
N020 DATA_QUALITY_VALIDATION_NODE, N021 EVIDENCE_GENERATION_NODE, N022
SOURCE_VERIFICATION_NODE, N023 DATA_PERSISTENCE_NODE, N024
DATA_COMPLETENESS_NODE, N025 ACQUISITION_FAILURE_NODE, N026
FALLBACK_SOURCE_NODE.
Edges: N001→N002, N002→N003, N003→N004, N003→N005, N002→N006, N003→N009,
N003→N010, N003→N011, N003→N012, N003→N014, N003→N015, N003→N016, N006→N007,
N007→N008, N011→N013. All branches feed N017: N004→N017, N005→N017, N007→N017,
N008→N017, N009→N017, N010→N017, N011→N017, N012→N017, N013→N017, N014→N017,
N015→N017, N016→N017. Then N017→N018→N019→N020→N021→N022→N023→N024.
Failure: all external connector nodes → N025 on failure; N025→N026 when a
fallback is available; N026→ the appropriate alternative source node.
Conditional edges. Optional source failures must not stop unrelated branches.
A mandatory source failure must follow an explicit policy. Never publish a
partially collected dataset as a complete dataset.

## 2. Source Registry
Centralized registry. Every provider: source_id, source_name, source_type,
provider, base_url, authentication_type, supported_data_types,
supported_regions, cost_model, rate_limit, daily_quota, monthly_quota,
attribution_requirements, retention_policy, licensing_constraints,
reliability_score, enabled_status, priority, fallback_sources. No
provider-specific logic hardcoded into intelligence agents; independent
connector adapters: GooglePlacesAdapter, PageSpeedAdapter,
SearchConsoleAdapter, BingWebmasterAdapter, DataForSEOAdapter,
CompanyRegistryAdapter, WebsiteCrawlerAdapter, CommonCrawlAdapter,
SocialDiscoveryAdapter, ReviewSourceAdapter. Each adapter returns a common
response structure.

## 3. Business Identity Discovery
Inputs: company name alone, name + location, or known website URL. Example:
{"company_name": "Example Business", "location": "Austin, Texas, USA",
"website": null, "industry": null}. 8 steps: (1) search official company
websites through permitted search providers; (2) search business directories
and supported discovery APIs; (3) use location, phone, address, business
name, domain to resolve identity; (4) identify likely official domains; (5)
validate the candidate website; (6) compare candidate info across sources;
(7) assign identity confidence score from deterministic matching signals; (8)
store alternative candidates when ambiguous. Do not auto-select a domain if
multiple businesses share similar names. Below-threshold confidence → human
confirmation. Store: business_name, legal_name_when_verified, official_domain,
alternate_domains, location, address, business_category, phone,
official_email_when_public, website, source_ids, identity_confidence,
verification_status. Do not invent missing contact information.

## 4. Data Source 1: Official Website (reuse the existing Website Analysis Tool crawler)
A. Identity: name, logo, brand name, tagline, about info, description.
B. Contact: public phone, public email, contact page, address, locations,
contact form URLs. C. Services: names, descriptions, URLs, categories,
geographic service areas. D. Products: names, descriptions, URLs, public
prices when available. E. Structure: sitemap, robots.txt, internal URLs,
navigation, breadcrumbs, canonical URLs, redirects, HTTP status codes,
internal links, external links. F. SEO: title tags, meta descriptions, H1–H6,
canonical tags, robots meta, Open Graph tags, schema markup, image alt text,
word counts, duplicate content, broken links, indexability signals.
G. Technical: HTML response, response headers, mobile rendering, JS rendering,
performance measurements, image formats, page templates. H. Conversion
signals: CTA buttons, contact links, phone links, quote forms, booking links,
lead capture forms. Use the crawler's robots handling, sitemap discovery,
concurrency limits, explicit permission mechanism. Do not bypass auth,
paywalls, or access restrictions. No SSRF — validate arbitrary URLs.

## 5. Data Source 2: Google Places API (New) — optional discovery
Text Search by name/industry/location; Place Details only when more fields
needed. Fields: Place ID, display name, formatted address, primary type,
business status, website URI, phone, location, rating, user rating count,
opening hours where needed. Explicit FieldMask values; no wildcard fields in
production. Separate discovery from enrichment calls. Track: request count, SKU
category, cost estimate, quota consumption, response status, cache status.
Follow Places policies/retention restrictions. Do not treat Places data as an
unrestricted permanent database.

## 6. Data Source 3: Company Registries
Adapter. Sources: OpenCorporates (per API terms/licensing), official
government corporate registries, state registries, national registration
databases, other legitimate regional providers. Collect only available/relevant:
legal name, registration number, jurisdiction, registration status,
incorporation date, registered address, public filing references. Do not assume
every company is in every registry. Do not confuse registered address with
operating location. Preserve source + retrieval timestamps.

## 7. Data Source 4: Domain and DNS Intelligence
Methods: DNS A/AAAA, CNAME, MX, TXT, NS; TLS certificate info; RDAP
registration info; HTTP response headers; redirect chain. Prefer RDAP over
legacy WHOIS. Collect: domain, registrar when available, registration dates
when available, expiration when available, nameservers, DNS records, TLS
validity, website response status, canonical host, redirect destination. Do not
interpret DNS/hosting as proof of company ownership.

## 8. Data Source 5: Google Search Console — OAuth connector
Only for properties the authorized user can access. Collect: clicks,
impressions, CTR, average position, search queries, landing pages, country,
device, date, sitemap info, URL inspection info where available. Configurable
date ranges. Store raw responses + normalized metrics. Label clearly as
first-party property data. If authorization unavailable: mark unavailable, do
NOT estimate real clicks/impressions, continue with public research, explain
the limitation in the report. Respect API limits; Search Analytics may not
return every row.

## 9. Data Source 6: Bing Webmaster Tools — OAuth connector
Collect authorized info where available: search performance, keyword data,
crawl info, link details, indexing info, sitemap info. Current REST API only;
no legacy SOAP/POX. Label all metrics Bing-specific. Never merge Bing and
Google metrics without identifying their search engine source.

## 10. Data Source 7: SERP and Keyword Research — provider-independent adapter
Evaluate: DataForSEO, other legitimate licensed SERP providers, keyword
research APIs, search trend providers. Collect where available: keyword, search
engine, country, location, language, device, search intent, search volume,
keyword difficulty, CPC, competition, SERP features, ranking URLs, competitor
domains, result position, retrieval timestamp. Store provider + methodology
with every metric. Do not invent volume/difficulty. No unauthorized SERP
scraping. Do not present estimated metrics as actual website performance.
Separate: observed SERP results, provider-estimated keyword metrics,
first-party Search Console metrics — three different evidence types.

## 11. Data Source 8: Competitor Discovery
Signals: industry, service overlap, geographic overlap, shared search
keywords, public search results, related service pages, public business
categories. Competitor Candidate Node: candidate name, domain, industry,
service overlap, location overlap, discovery source, evidence, competitor
confidence. Do not auto-classify every search result as a competitor. Separate
direct, indirect competitors and informational websites. After verification,
crawl public competitor websites only within permissions, site terms, robots
policies. Do not infer competitor traffic, revenue, or conversion rates
without valid data.

## 12. Data Source 9: Social Profile Discovery
Via: official website outbound links, authorized platform APIs, public search
provider results, user-provided social URLs. Platforms: Facebook, Instagram,
LinkedIn, YouTube, TikTok, X. Collect only permitted info: profile URL, public
name, public description, public category, public website link, public follower
count if officially accessible, public post info where API/terms permit. No
scraping private profiles, no bypassing auth, no assuming free access, no
browser automation to evade rate limits.

## 13. Data Source 10: Reviews and Reputation
Review Source Registry. Integrations: authorized Google Business Profile
access, approved review platform APIs, permitted directory APIs, user-provided
review exports, other licensed providers. Collect where permitted: review
source, review URL/identifier, rating, review date, review text, business
response, aggregate rating, review count. Do not assume GBP API gives
unrestricted access to arbitrary businesses' reviews. Do not copy/permanently
store third-party review text unless terms allow. Support aggregate insights
when full content cannot be retained. Keep rating source + retrieval date.

## 14. Data Source 11: Historical Web Data — Common Crawl (optional)
Common Crawl Index Server, CDX URL index, WARC/WAT/WET files when necessary.
Uses: historical page discovery, previously published URLs, historical content
comparison, historical domain references. Do not use historical snapshots as
proof of current status. Store crawl collection id + capture timestamp. Use
only when it materially improves the analysis.

## 15. Data Normalization and Entity Resolution
Common normalized schema for all connectors. Entities: Business,
BusinessLocation, BusinessDomain, Website, WebsitePage, BusinessService,
BusinessProduct, SocialProfile, Competitor, Keyword, SearchMetric,
ReviewAggregate, ResearchSource, RawSourceRecord, BusinessFact, Evidence,
AcquisitionJob. Every record: tenant_id, business_id, source_id,
source_record_id, retrieved_at, source_timestamp, data_version,
verification_status, provenance. Deduplication: "Company A", "Company A LLC",
"Company A Services" may be the same business but must NOT be merged solely
because names look similar. Deterministic matching signals; preserve originals.

## 16. Source Quality and Data Confidence — Data Quality Engine
Evaluate: source authority, directness, recency, consistency, identity match,
verification method, data completeness. Keep source reliability, claim
confidence, and data completeness as SEPARATE measurements. Do not treat an
LLM's self-reported confidence as verification. Statuses: VERIFIED,
PARTIALLY_VERIFIED, UNVERIFIED, CONFLICTING, STALE, REJECTED, NOT_AVAILABLE.
Conflicts: (1) preserve both records, (2) record timestamps, (3) compare
source authority, (4) check direct evidence, (5) apply documented resolution
policy, (6) escalate unresolved conflicts. Never silently overwrite conflicts.

## 17. Source Fallback Engine — configurable fallback chains
Business identity: Official website → Company registry → Google Places →
Licensed business data provider → Manual confirmation. Website discovery:
User-provided domain → Official website search result → Business directory
result → Manual confirmation. Search intelligence: Authorized Search Console →
Authorized Bing Webmaster → Licensed SERP/keyword provider →
Unavailable-data status. A fallback must not silently change the meaning of
the data (e.g. estimated keyword volume cannot replace actual Search Console
clicks).

## 18. Cost and Quota Engine — centralized API Cost Controller
Per provider: requests per analysis, daily usage, monthly usage, cost per
request, estimated cost per business, cache hit rate, quota consumption,
provider errors. Implement: response caching, domain-level dedup, API request
batching where supported, field masks, incremental retrieval, conditional
refresh, provider-level rate limiting, monthly spending limits, cost alerts,
optional-source controls. Modes: MODE A FREE-FIRST (existing crawler, public
official sources, free datasets, authorized no-cost API access); MODE B
BALANCED (selected paid providers for high-value research); MODE C PREMIUM
(expanded licensed providers, deeper research). Do not claim the whole system
can operate for free without testing actual quotas, access restrictions, costs.

## 19. Data Freshness Engine
Per-data-type freshness policy (no universal cache duration): website content —
refresh on new analysis; technical SEO — measure during current audit; DNS —
cache for appropriate TTL; company registration — refresh by
jurisdiction/use case; SERP — defined observation window; Search Console —
selected date range; historical data — immutable snapshot with capture date;
review aggregates — refresh per source availability/permitted use. Mark stale
data clearly.

## 20. Graph Relationships — Business Knowledge Graph
BUSINESS → IDENTIFIED_BY → COMPANY_REGISTRY_RECORD;
BUSINESS → DISCOVERED_THROUGH → GOOGLE_PLACES_RECORD;
BUSINESS → OWNS_DOMAIN → DOMAIN; DOMAIN → RESOLVES_TO → WEBSITE;
WEBSITE → CONTAINS → WEBSITE_PAGE; WEBSITE_PAGE → DESCRIBES →
BUSINESS_SERVICE; WEBSITE_PAGE → TARGETS → KEYWORD;
BUSINESS → HAS_PROFILE → SOCIAL_PROFILE; BUSINESS → HAS_COMPETITOR →
COMPETITOR; SOURCE → SUPPORTS → BUSINESS_FACT; SOURCE → PRODUCED →
RAW_SOURCE_RECORD; RAW_SOURCE_RECORD → NORMALIZED_TO → BUSINESS_FACT;
BUSINESS_FACT → VERIFIED_BY → EVIDENCE. Every relationship carries provenance
where appropriate. Workflow edges control execution; knowledge graph edges
represent facts. Do not mix the two graph systems.

## 21. Data Acquisition API
POST /api/business-research; POST /api/business-identity/resolve; POST
/api/data-acquisition; GET /api/data-acquisition/{id}; GET
/api/businesses/{id}/sources; GET /api/businesses/{id}/facts; GET
/api/businesses/{id}/evidence; GET /api/businesses/{id}/data-completeness; GET
/api/providers; GET /api/providers/usage; GET /api/graph/{analysis_id}.
Authenticated access + tenant-level authorization. No API credentials exposed
to the frontend.

## 22. Operator Dashboard — Data Acquisition Monitor
Display: source nodes, active connectors, completed requests, failed requests,
data records collected, verified records, conflicting records, missing fields,
source response times, API consumption, estimated costs, cache hits, fallback
usage, acquisition completeness. Operators can inspect provenance of any
important business fact. No cross-tenant data exposure.

## 23. Final Acceptance Criteria
Complete only when: (1) company-name-only research works with ambiguity
handling; (2) website crawling integrates with the existing crawler; (3)
business source adapters work independently; (4) Search Console supports
authorized properties; (5) Bing Webmaster supports authorized properties; (6)
PageSpeed returns validated performance data; (7) SERP data has a clearly
identified provider; (8) competitor discovery provides evidence + confidence;
(9) social and review sources obey access rules; (10) every important fact has
provenance; (11) conflicting facts are preserved; (12) data freshness is
tracked; (13) fallback sources work; (14) provider costs and quotas are
tracked; (15) partial failures do not destroy successful results; (16) graph
execution can resume after interruption; (17) tenant isolation is tested; (18)
the final normalized dataset can feed the AI Report Intelligence Engine.
Implementation order: repository inspection; Source Registry + common adapter
contract first; then identity resolution, official website crawling, Places
integration, data normalization; other connectors incrementally. No fake
integrations or mocked successful API responses in production. Do not declare
production-ready until integration tests, security tests, and measured load
tests pass.
