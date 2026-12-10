<?php

namespace App\Http\Controllers;

use App\Support\Acquisition\AcquisitionGraph;
use App\Support\Acquisition\AcquisitionRunner;
use App\Support\Acquisition\Adapters\BingWebmasterAdapter;
use App\Support\Acquisition\Adapters\CommonCrawlAdapter;
use App\Support\Acquisition\Adapters\CompanyRegistryAdapter;
use App\Support\Acquisition\Adapters\DataForSEOAdapter;
use App\Support\Acquisition\Adapters\GooglePlacesAdapter;
use App\Support\Acquisition\Adapters\PageSpeedAdapter;
use App\Support\Acquisition\Adapters\ReviewSourceAdapter;
use App\Support\Acquisition\Adapters\SearchConsoleAdapter;
use App\Support\Acquisition\Adapters\SocialDiscoveryAdapter;
use App\Support\Acquisition\Adapters\WebsiteCrawlerAdapter;
use App\Support\Acquisition\CostController;
use App\Support\Acquisition\IdentityResolver;
use App\Support\Acquisition\SourceRegistry;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

/**
 * Multi-Source Data Acquisition Engine — HTTP API (spec Section 21).
 *
 *   POST /api/business-research                     identity + plan preview (no adapters run)
 *   POST /api/business-identity/resolve            identity resolution (candidates + confidence)
 *   POST /api/data-acquisition                     start a full acquisition run (G_ACQUISITION)
 *   GET  /api/data-acquisition/{id}                run status: per-node states, log, completeness
 *   POST /api/data-acquisition/{id}/confirm-identity  resume a pending_identity run
 *   GET  /api/businesses/{id}/sources              sources used for a business (latest run)
 *   GET  /api/businesses/{id}/facts                normalized facts with provenance
 *   GET  /api/businesses/{id}/evidence             evidence records with provenance
 *   GET  /api/businesses/{id}/data-completeness    N024 completeness report
 *   GET  /api/providers                            Source Registry list (11 sources)
 *   GET  /api/providers/usage                     cost/quota usage (CostController)
 *   GET  /api/graph/{analysis_id}                 knowledge-graph relationships for a run
 *
 * Runs execute synchronously in the request (same shape as
 * IntelligenceRunController) and are stored as JSON under
 * storage/app/acquisition/runs/{run_id}/ (run.json + pipeline.json),
 * written by AcquisitionRunner itself. A run that ends PARTIAL is
 * stored and labelled partial, never published as complete.
 *
 * TENANT ISOLATION (interim — no auth yet, same trust as the rest of
 * this app): every endpoint requires a tenant_id, sent as the
 * `X-Tenant-Id` header or a `tenant_id` body/query field. Every run
 * record carries that tenant_id, and every read filters by it — a
 * tenant that asks for another tenant's run, business or graph gets
 * 404, exactly as if it did not exist. This is NOT real auth: anyone
 * who can reach the API can send any tenant header, so keep the API
 * private (or put your own auth in front of it) until per-tenant API
 * keys / login are added. That is a production step, not done here.
 * Cost usage (GET /api/providers/usage) is the one exception to
 * per-tenant filtering: CostController persists a single shared
 * cost-usage.json, not partitioned by tenant, so the report is
 * returned flagged as global — see providersUsage().
 *
 * No credentials are ever exposed to the frontend: adapters read keys
 * from backend/.env server-side only (GOOGLE_API_KEY, PSI_API_KEY,
 * GSC_SERVICE_ACCOUNT / GSC_ACCESS_TOKEN, BING_API_KEY,
 * DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD, OPENCORPORATES_API_TOKEN,
 * WAT_API_URL). A key-gated source with no key returns status
 * 'needs_key' and no data is fabricated.
 *
 * Adapter wiring: AcquisitionRunner takes a source_id => callable map
 * and calls each adapter with the runner context
 * {input, identity, domain, node_id, source_id, run_id}. The real
 * adapters' fetch() methods each want their own input shape
 * (company_name / query / url / keyword / domain / site_url ...), so
 * buildAdapters() translates the runner context into each adapter's
 * fetch() input. No provider-specific logic lives in the runner.
 * DomainDnsAdapter has no graph node (no Nxxx maps to domain_dns —
 * domain/DNS intelligence feeds N006 discovery, not a branch), so it
 * is not in the runner map; it is listed by GET /api/providers and
 * remains available to callers that need it directly.
 */
class AcquisitionController extends Controller
{
    private const RUN_ID_PATTERN = '/^acq-[A-Za-z0-9\-]+$/';
    private const BUSINESS_ID_PATTERN = '/^[A-Za-z0-9][A-Za-z0-9._\-]{0,199}$/';
    private const TENANT_ID_PATTERN = '/^[A-Za-z0-9][A-Za-z0-9._\-]{0,99}$/';

    /** The 11 endpoints of spec Section 21 (also asserted by AcquisitionApiTest).
     *  POST /api/data-acquisition/{id}/confirm-identity is an additional
     *  endpoint (the identity-confirmation resume), not one of the 11. */
    public static function endpoints(): array
    {
        return [
            ['method' => 'POST', 'path' => '/api/business-research', 'purpose' => 'Research a business by name / name+location / website: identity resolution + planned source branches (no adapters run).'],
            ['method' => 'POST', 'path' => '/api/business-identity/resolve', 'purpose' => 'Run identity resolution; returns candidates + confidence; below the 0.80 threshold the result needs_confirmation.'],
            ['method' => 'POST', 'path' => '/api/data-acquisition', 'purpose' => 'Start a full acquisition run (business input + mode FREE-FIRST/BALANCED/PREMIUM + tenant_id).'],
            ['method' => 'GET', 'path' => '/api/data-acquisition/{id}', 'purpose' => 'Run status with per-node states, log, completeness.'],
            ['method' => 'GET', 'path' => '/api/businesses/{id}/sources', 'purpose' => 'Sources used for a business (latest run for this tenant).'],
            ['method' => 'GET', 'path' => '/api/businesses/{id}/facts', 'purpose' => 'Normalized facts for a business, each with provenance.'],
            ['method' => 'GET', 'path' => '/api/businesses/{id}/evidence', 'purpose' => 'Evidence records for a business, each with provenance.'],
            ['method' => 'GET', 'path' => '/api/businesses/{id}/data-completeness', 'purpose' => 'N024 completeness report for a business (complete / partial + missing fields).'],
            ['method' => 'GET', 'path' => '/api/providers', 'purpose' => 'Source Registry list (11 sources, all registry fields).'],
            ['method' => 'GET', 'path' => '/api/providers/usage', 'purpose' => 'Cost/quota usage from CostController (measured spend, cache hits, alerts).'],
            ['method' => 'GET', 'path' => '/api/graph/{analysis_id}', 'purpose' => 'Knowledge-graph relationships persisted for a run (spec Section 20).'],
        ];
    }

    // ------------------------------------------------------------------
    // Tenant helpers (public statics so AcquisitionApiTest can call them
    // without booting the app).
    // ------------------------------------------------------------------

    /** Tenant id from the X-Tenant-Id header, else a tenant_id field. */
    public static function tenantIdFrom(Request $request): ?string
    {
        $header = $request->header('X-Tenant-Id');
        if (is_string($header) && trim($header) !== '') {
            return trim($header);
        }
        $body = $request->input('tenant_id');
        return is_string($body) && trim($body) !== '' ? trim($body) : null;
    }

    public static function validTenantId(?string $tenantId): bool
    {
        return $tenantId !== null && (bool) preg_match(self::TENANT_ID_PATTERN, $tenantId);
    }

    /** 422 when no usable tenant id was supplied; otherwise the tenant id. */
    private function requireTenant(Request $request): string|JsonResponse
    {
        $tenantId = self::tenantIdFrom($request);
        if (! self::validTenantId($tenantId)) {
            return response()->json([
                'message' => 'A tenant_id is required (X-Tenant-Id header or tenant_id field). '
                    .'Tenant isolation is enforced at the data layer until real auth is added.',
            ], 422);
        }
        return $tenantId;
    }

    /** Stable business id: the caller's id, else a slug of the company name. */
    public static function businessIdFor(array $input): string
    {
        $given = trim((string) ($input['business_id'] ?? ''));
        if ($given !== '' && preg_match(self::BUSINESS_ID_PATTERN, $given)) {
            return $given;
        }
        $raw = trim((string) ($input['company_name'] ?? $input['business_name'] ?? ''));
        // Same normaliser as identity resolution, so "Acme Studio (Pvt) Ltd" and "Acme Studio"
        // land on one business id instead of two. A name made only of suffixes keeps its raw slug.
        $slug = trim((string) preg_replace('/[^a-z0-9]+/', '-', \App\Support\Acquisition\IdentityResolver::normalizeName($raw)), '-');
        if ($slug === '') $slug = trim((string) preg_replace('/[^a-z0-9]+/', '-', strtolower($raw)), '-');
        return $slug !== '' ? $slug : 'business';
    }

    /** Public view of a run record: the engine snapshot/input stay internal. */
    public static function publicRun(array $record): array
    {
        $out = $record;
        unset($out['snapshot'], $out['input'], $out['run_dir']);
        return $out;
    }

    /** A stored run belongs to this tenant (missing tenant_id = invisible to everyone). */
    public static function runMatchesTenant(array $record, string $tenantId): bool
    {
        return ($record['tenant_id'] ?? null) === $tenantId;
    }

    /**
     * IdentityResolver result -> common adapter response (the shape
     * AcquisitionRunner consumes). 'resolved' -> ok, 'needs_confirmation'
     * -> partial (the runner compares the candidate confidence against
     * the 0.80 threshold and pauses for human confirmation when below
     * it), 'not_found' -> partial with confidence 0.0 so the runner
     * pauses for manual confirmation instead of failing the run — a
     * business the resolver cannot find is an identity question for a
     * human, not a hard failure.
     */
    public static function shapeIdentityResponse(array $resolved): array
    {
        $status = (string) ($resolved['status'] ?? 'not_found');
        $identity = is_array($resolved['identity'] ?? null) ? $resolved['identity'] : [];
        $confidence = (float) ($identity['identity_confidence'] ?? 0.0);
        return [
            'status' => $status === 'resolved' ? 'ok' : 'partial',
            'source_id' => 'identity',
            'fetched_at' => gmdate('c'),
            'data' => array_merge($identity, [
                'business_name' => $identity['business_name'] ?? $identity['company_name'] ?? null,
                'identity_confidence' => $confidence,
                'candidates' => $resolved['candidates'] ?? [],
            ]),
            'evidence' => [],
            'errors' => $status === 'not_found'
                ? ['No matching business found by the identity resolver; manual confirmation is required.']
                : [],
            'quota_used' => 0,
        ];
    }

    // ------------------------------------------------------------------
    // Run storage (JSON, same shape as the intelligence runs)
    // ------------------------------------------------------------------

    private function runDir(string $runId): string
    {
        return storage_path('app/acquisition/runs/'.$runId);
    }

    private function loadRun(string $runId): ?array
    {
        if (! preg_match(self::RUN_ID_PATTERN, $runId)) {
            return null;
        }
        $path = $this->runDir($runId).'/run.json';
        if (! is_readable($path)) {
            return null;
        }
        $data = json_decode((string) file_get_contents($path), true);
        return is_array($data) ? $data : null;
    }

    private function loadPipeline(string $runId): ?array
    {
        $path = $this->runDir($runId).'/pipeline.json';
        if (! is_readable($path)) {
            return null;
        }
        $data = json_decode((string) file_get_contents($path), true);
        return is_array($data) ? $data : null;
    }

    /**
     * Merge tenant/business/mode metadata into the stored run.json.
     * AcquisitionRunner::persistRun() rewrites run.json after every
     * node transition, so this must run AFTER every runner operation
     * (start, resume, confirm-identity) — never before.
     */
    private function stampRunMeta(string $runId, string $tenantId, string $businessId, string $mode): void
    {
        $record = $this->loadRun($runId);
        if ($record === null) {
            return;
        }
        $record['tenant_id'] = $tenantId;
        $record['business_id'] = $businessId;
        $record['cost_mode'] = $mode;
        $record['created_at'] = $record['created_at'] ?? gmdate('c');
        $record['updated_at'] = gmdate('c');
        $dir = $this->runDir($runId);
        if (! is_dir($dir)) {
            mkdir($dir, 0775, true);
        }
        file_put_contents($dir.'/run.json', json_encode($record, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
    }

    /** Latest run for a business within one tenant (newest created_at wins). */
    private function latestRunForBusiness(string $tenantId, string $businessId): ?array
    {
        $base = storage_path('app/acquisition/runs');
        if (! is_dir($base)) {
            return null;
        }
        $best = null;
        foreach (scandir($base) ?: [] as $dir) {
            if ($dir === '.' || $dir === '..' || ! preg_match(self::RUN_ID_PATTERN, $dir)) {
                continue;
            }
            $record = $this->loadRun($dir);
            if ($record === null || ! self::runMatchesTenant($record, $tenantId)) {
                continue;
            }
            if (($record['business_id'] ?? null) !== $businessId) {
                continue;
            }
            if ($best === null || strcmp((string) ($record['created_at'] ?? ''), (string) ($best['created_at'] ?? '')) >= 0) {
                $best = $record;
            }
        }
        return $best;
    }

    // ------------------------------------------------------------------
    // Adapter map: runner context -> each adapter's fetch() input
    // ------------------------------------------------------------------

    /** Canonical website URL for a run: discovered domain, else the input website. */
    private static function runUrl(array $ctx): string
    {
        $domain = trim((string) ($ctx['domain'] ?? ''));
        if ($domain !== '') {
            return str_starts_with($domain, 'http') ? $domain : 'https://'.$domain;
        }
        $website = trim((string) ($ctx['input']['website'] ?? ''));
        if ($website !== '') {
            return str_starts_with($website, 'http') ? $website : 'https://'.$website;
        }
        return '';
    }

    private static function runName(array $ctx): string
    {
        return trim((string) ($ctx['input']['company_name'] ?? $ctx['input']['business_name'] ?? $ctx['identity']['business_name'] ?? ''));
    }

    /**
     * Build the adapter map for AcquisitionRunner. One entry per graph
     * source_id (see AcquisitionGraph::sourceId()). Each closure
     * translates the runner context into that adapter's fetch() input.
     * Key-gated adapters return 'needs_key' themselves when their env
     * key is missing — no data is fabricated and no exception is thrown
     * for an unconfigured source.
     */
    private function buildAdapters(array $input): array
    {
        $places = new GooglePlacesAdapter();
        $registry = new CompanyRegistryAdapter();
        $crawler = new WebsiteCrawlerAdapter();
        $pagespeed = new PageSpeedAdapter();
        $searchConsole = new SearchConsoleAdapter();
        $bing = new BingWebmasterAdapter();
        $dataForSeo = new DataForSEOAdapter();
        $social = new SocialDiscoveryAdapter();
        $reviews = new ReviewSourceAdapter($places);
        $commonCrawl = new CommonCrawlAdapter();
        $identity = new IdentityResolver(null, $registry, $places);

        $keyword = trim((string) ($input['keywords'][0] ?? '')) !== ''
            ? trim((string) $input['keywords'][0])
            : self::runName(['input' => $input]);

        return [
            // N002 identity chain (spec Section 3): the resolver's 8-step
            // pipeline, converted to the common response by
            // shapeIdentityResponse(). The runner pauses below 0.80.
            'identity' => static fn (array $ctx): array => self::shapeIdentityResponse($identity->resolve([
                'company_name' => self::runName($ctx),
                'location' => $ctx['input']['location'] ?? null,
                'website' => $ctx['input']['website'] ?? null,
                'industry' => $ctx['input']['industry'] ?? null,
            ])),
            'company_registry' => static fn (array $ctx): array => $registry->fetch([
                'company_name' => self::runName($ctx),
            ]),
            'google_places' => static fn (array $ctx): array => $places->fetch([
                'query' => self::runName($ctx),
                'location' => $ctx['input']['location'] ?? null,
                'mode' => 'discovery',
            ]),
            'website_crawler' => static fn (array $ctx): array => $crawler->fetch([
                'url' => self::runUrl($ctx),
                'crawl_options' => $ctx['input']['crawl_options'] ?? [],
            ]),
            'pagespeed' => static fn (array $ctx): array => $pagespeed->fetch([
                'url' => self::runUrl($ctx),
                'strategy' => 'desktop',
            ]),
            // Search Console / Bing: authorized properties ONLY. The
            // caller must pass authorized_search_console / authorized_bing
            // (default false); without it the adapter reports
            // NOT_AVAILABLE and no clicks/impressions are estimated.
            'search_console' => static fn (array $ctx): array => $searchConsole->fetch([
                'site_url' => self::runUrl($ctx),
                'authorized' => (bool) ($ctx['input']['authorized_search_console'] ?? false),
            ]),
            'bing_webmaster' => static fn (array $ctx): array => $bing->fetch([
                'site_url' => self::runUrl($ctx),
            ]),
            // N011 + N012 share the one DataForSEO adapter (the registry
            // lists a single 'dataforseo' source serving both nodes).
            // The keyword defaults to the company name; pass keywords[]
            // to research specific terms. SERP and keyword metrics keep
            // their own evidence types inside the adapter.
            'serp_research' => static fn (array $ctx): array => $dataForSeo->fetch([
                'keyword' => $keyword,
                'search_engine' => 'google',
                'country' => $ctx['input']['country'] ?? 'US',
                'language' => 'en',
                'device' => 'desktop',
                'location_name' => $ctx['input']['location'] ?? null,
            ]),
            'keyword_research' => static fn (array $ctx): array => $dataForSeo->fetch([
                'keyword' => $keyword,
                'search_engine' => 'google',
                'country' => $ctx['input']['country'] ?? 'US',
                'language' => 'en',
                'device' => 'desktop',
                'location_name' => $ctx['input']['location'] ?? null,
            ]),
            'social_discovery' => static fn (array $ctx): array => $social->fetch([
                'url' => self::runUrl($ctx),
                'company_name' => self::runName($ctx),
                'social_urls' => $ctx['input']['social_urls'] ?? [],
                'authorized_profiles' => $ctx['input']['authorized_profiles'] ?? [],
            ]),
            // Reviews default to aggregates only (spec Section 13):
            // full text is stored only when the caller passes
            // retain_full_text + terms_allow_full_text, both true.
            'review_source' => static fn (array $ctx): array => $reviews->fetch([
                'query' => self::runName($ctx),
                'place_id' => $ctx['input']['place_id'] ?? null,
                'retain_full_text' => (bool) ($ctx['input']['retain_full_text'] ?? false),
                'terms_allow_full_text' => (bool) ($ctx['input']['terms_allow_full_text'] ?? false),
                'provider_reviews' => $ctx['input']['provider_reviews'] ?? [],
                'export' => $ctx['input']['review_export'] ?? null,
            ]),
            // Historical data only when the caller says it materially
            // improves the analysis (spec Section 14); otherwise the
            // adapter cleanly returns 'skipped', which is not a failure
            // and not missing data at N024.
            'historical_web' => static fn (array $ctx): array => $commonCrawl->fetch([
                'domain' => trim((string) ($ctx['domain'] ?? '')),
                'needed' => (bool) ($ctx['input']['include_historical'] ?? false),
            ]),
        ];
    }

    private function costController(): CostController
    {
        return new CostController(
            null,
            null,
            (float) (env('ACQUISITION_MONTHLY_CAP', 0) ?: 0),
            [],
        );
    }

    /**
     * Record measured usage for branches the adapters actually ran.
     * 'needs_key' / 'skipped' branches never reached a provider, so
     * they are not recorded as requests. 'failed' branches were
     * attempted and count as errors. Paid sources with no operator-set
     * cost-per-request are recorded as unknown-cost, never guessed.
     */
    private function recordUsage(CostController $cost, string $runId, array $result, string $businessId): void
    {
        foreach ($result['branch_results'] ?? [] as $response) {
            if (! is_array($response) || ! in_array($response['status'] ?? '', ['ok', 'partial', 'failed'], true)) {
                continue;
            }
            $sourceId = (string) ($response['source_id'] ?? '');
            if ($sourceId === '') {
                continue;
            }
            $cost->recordCall($sourceId, $runId, [
                'status' => 'ok',
                'billable' => (int) ($response['quota_used'] ?? 0) > 0,
            ], [
                'success' => in_array($response['status'], ['ok', 'partial'], true),
                'business_key' => $businessId,
                'domain' => $result['domain'] ?? null,
            ]);
        }
        // Places field masks are recorded when the Places branch ran.
        if (isset($result['branch_results']['N005'])) {
            $cost->recordFieldMask('google_places', [
                'places.id', 'places.displayName', 'places.formattedAddress',
                'places.primaryType', 'places.businessStatus', 'places.location',
            ]);
        }
    }

    // ------------------------------------------------------------------
    // POST /api/business-research — identity + plan preview, no adapters
    // ------------------------------------------------------------------

    public function research(Request $request): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $data = $request->validate([
            'company_name' => ['nullable', 'string', 'max:200'],
            'business_name' => ['nullable', 'string', 'max:200'],
            'location' => ['nullable', 'string', 'max:200'],
            'website' => ['nullable', 'string', 'max:2000'],
            'industry' => ['nullable', 'string', 'max:200'],
            'mode' => ['nullable', 'string', 'in:FREE-FIRST,BALANCED,PREMIUM'],
        ]);
        $name = trim((string) ($data['company_name'] ?? $data['business_name'] ?? ''));
        $website = trim((string) ($data['website'] ?? ''));
        if ($name === '' && $website === '') {
            return response()->json(['message' => 'Provide at least a company_name or a website URL.'], 422);
        }
        $resolved = (new IdentityResolver())->resolve([
            'company_name' => $name,
            'location' => $data['location'] ?? null,
            'website' => $website !== '' ? $website : null,
            'industry' => $data['industry'] ?? null,
        ]);
        $mode = $data['mode'] ?? 'FREE-FIRST';
        $registry = new SourceRegistry();
        $planned = $this->costController()->modeSources($mode);
        return response()->json([
            'tenant_id' => $tenant,
            'business_id' => self::businessIdFor($data),
            'mode' => $mode,
            'identity_status' => $resolved['status'] ?? 'not_found',
            'identity' => $resolved['identity'] ?? null,
            'candidates' => $resolved['candidates'] ?? [],
            'needs_confirmation' => ($resolved['status'] ?? '') !== 'resolved',
            'identity_threshold' => IdentityResolver::DEFAULT_THRESHOLD,
            'sources_used' => $resolved['sources_used'] ?? [],
            'planned_sources' => $planned,
            'registry_sources' => count($registry->all()),
            'message' => $resolved['message'] ?? '',
            'next_step' => 'POST /api/data-acquisition with the same business input + tenant_id to run the full acquisition.',
        ]);
    }

    // ------------------------------------------------------------------
    // POST /api/business-identity/resolve
    // ------------------------------------------------------------------

    public function resolveIdentity(Request $request): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $data = $request->validate([
            'company_name' => ['nullable', 'string', 'max:200'],
            'business_name' => ['nullable', 'string', 'max:200'],
            'location' => ['nullable', 'string', 'max:200'],
            'website' => ['nullable', 'string', 'max:2000'],
            'industry' => ['nullable', 'string', 'max:200'],
            'phone' => ['nullable', 'string', 'max:50'],
            'address' => ['nullable', 'string', 'max:500'],
        ]);
        $name = trim((string) ($data['company_name'] ?? $data['business_name'] ?? ''));
        $website = trim((string) ($data['website'] ?? ''));
        if ($name === '' && $website === '') {
            return response()->json(['message' => 'Provide at least a company_name or a website URL.'], 422);
        }
        $resolved = (new IdentityResolver())->resolve([
            'company_name' => $name,
            'location' => $data['location'] ?? null,
            'website' => $website !== '' ? $website : null,
            'industry' => $data['industry'] ?? null,
            'phone' => $data['phone'] ?? null,
            'address' => $data['address'] ?? null,
        ]);
        $confidence = (float) (($resolved['identity']['identity_confidence'] ?? 0.0));
        return response()->json([
            'tenant_id' => $tenant,
            'status' => $resolved['status'] ?? 'not_found',
            'identity' => $resolved['identity'] ?? null,
            'candidates' => $resolved['candidates'] ?? [],
            'alternatives' => $resolved['alternatives'] ?? [],
            'signals' => $resolved['signals'] ?? [],
            'sources_used' => $resolved['sources_used'] ?? [],
            'identity_confidence' => $confidence,
            'identity_threshold' => IdentityResolver::DEFAULT_THRESHOLD,
            'needs_confirmation' => $confidence < IdentityResolver::DEFAULT_THRESHOLD,
            'message' => $resolved['message'] ?? '',
        ]);
    }

    // ------------------------------------------------------------------
    // POST /api/data-acquisition — start a full run (synchronous)
    // ------------------------------------------------------------------

    public function store(Request $request): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $data = $request->validate([
            'company_name' => ['nullable', 'string', 'max:200'],
            'business_name' => ['nullable', 'string', 'max:200'],
            'business_id' => ['nullable', 'string', 'max:200'],
            'location' => ['nullable', 'string', 'max:200'],
            'website' => ['nullable', 'string', 'max:2000'],
            'industry' => ['nullable', 'string', 'max:200'],
            'country' => ['nullable', 'string', 'max:10'],
            'mode' => ['nullable', 'string', 'in:FREE-FIRST,BALANCED,PREMIUM'],
            'keywords' => ['nullable', 'array', 'max:10'],
            'keywords.*' => ['string', 'max:200'],
            'disabled_branches' => ['nullable', 'array'],
            'disabled_branches.*' => ['string', 'in:'.implode(',', AcquisitionGraph::BRANCH_NODES)],
            'authorized_search_console' => ['nullable', 'boolean'],
            'authorized_bing' => ['nullable', 'boolean'],
            'include_historical' => ['nullable', 'boolean'],
            'place_id' => ['nullable', 'string', 'max:200'],
            'social_urls' => ['nullable', 'array', 'max:20'],
            'social_urls.*' => ['string', 'max:2000'],
            'authorized_profiles' => ['nullable', 'array'],
            'provider_reviews' => ['nullable', 'array'],
            'review_export' => ['nullable', 'array'],
            'retain_full_text' => ['nullable', 'boolean'],
            'terms_allow_full_text' => ['nullable', 'boolean'],
            'crawl_options' => ['nullable', 'array'],
            'confirmed_identity' => ['nullable', 'array'],
        ]);
        $name = trim((string) ($data['company_name'] ?? $data['business_name'] ?? ''));
        $website = trim((string) ($data['website'] ?? ''));
        if ($name === '' && $website === '') {
            return response()->json(['message' => 'Provide at least a company_name or a website URL.'], 422);
        }
        $mode = $data['mode'] ?? 'FREE-FIRST';
        $businessId = self::businessIdFor($data);
        $runId = 'acq-'.gmdate('Ymd-His').'-'.bin2hex(random_bytes(4));
        $input = array_merge($data, [
            'company_name' => $name,
            'business_id' => $businessId,
            'tenant_id' => $tenant,
            'website' => $website !== '' ? $website : null,
        ]);
        $runner = new AcquisitionRunner($runId, $input, $this->runDir($runId), [
            'tenant_id' => $tenant,
            'cost_mode' => $mode,
            'disabled_branches' => $data['disabled_branches'] ?? [],
        ]);
        $result = $runner->run($this->buildAdapters($input));
        $this->recordUsage($this->costController(), $runId, $result, $businessId);
        $this->stampRunMeta($runId, $tenant, $businessId, $mode);
        $record = $this->loadRun($runId) ?? array_merge($result, [
            'run_id' => $runId, 'tenant_id' => $tenant, 'business_id' => $businessId, 'cost_mode' => $mode,
        ]);
        // 202 when the run paused for identity confirmation; 201 otherwise.
        // PARTIAL is a finished (200-family) outcome, never an error.
        return response()->json(self::publicRun($record), $record['status'] === 'PENDING_IDENTITY' ? 202 : 201);
    }

    // ------------------------------------------------------------------
    // GET /api/data-acquisition/{id}
    // ------------------------------------------------------------------

    public function show(Request $request, string $id): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $record = $this->loadRun($id);
        if ($record === null || ! self::runMatchesTenant($record, $tenant)) {
            return response()->json(['message' => "Acquisition run {$id} not found."], 404);
        }
        return response()->json(self::publicRun($record));
    }

    // ------------------------------------------------------------------
    // POST /api/data-acquisition/{id}/confirm-identity
    // ------------------------------------------------------------------

    public function confirmIdentity(Request $request, string $id): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $data = $request->validate([
            'candidate' => ['required', 'array'],
            'candidate.business_name' => ['nullable', 'string', 'max:200'],
            'candidate.company_name' => ['nullable', 'string', 'max:200'],
            'candidate.website' => ['nullable', 'string', 'max:2000'],
            'candidate.official_domain' => ['nullable', 'string', 'max:2000'],
            'candidate.location' => ['nullable', 'string', 'max:200'],
            'candidate.phone' => ['nullable', 'string', 'max:50'],
            'candidate.address' => ['nullable', 'string', 'max:500'],
            'candidate.identity_confidence' => ['nullable', 'numeric', 'min:0', 'max:1'],
        ]);
        $record = $this->loadRun($id);
        if ($record === null || ! self::runMatchesTenant($record, $tenant)) {
            return response()->json(['message' => "Acquisition run {$id} not found."], 404);
        }
        if (($record['status'] ?? '') !== 'PENDING_IDENTITY' || empty($record['snapshot'])) {
            return response()->json([
                'message' => 'Run is not waiting for identity confirmation.',
                'status' => $record['status'] ?? null,
                'paused_node' => $record['paused_node'] ?? null,
            ], 409);
        }
        $candidate = $data['candidate'];
        if (empty(trim((string) ($candidate['business_name'] ?? $candidate['company_name'] ?? '')))) {
            return response()->json(['message' => 'The confirmed identity needs a business_name.'], 422);
        }
        // Restore the persisted runner and resume from N002 with the
        // human-confirmed identity (AcquisitionRunner::resume() alone
        // cannot resume a paused run — it only resumes interruptions).
        $runner = new AcquisitionRunner($id, $record['input'] ?? [], $this->runDir($id), [
            'tenant_id' => $tenant,
            'cost_mode' => $record['cost_mode'] ?? 'FREE-FIRST',
        ]);
        $runner->restore($record['snapshot']);
        $result = $runner->resumeWithConfirmedIdentity($candidate, $this->buildAdapters($record['input'] ?? []));
        if (empty($result['ok'])) {
            return response()->json(['message' => $result['error'] ?? 'Identity confirmation failed.'], 409);
        }
        $businessId = (string) ($record['business_id'] ?? self::businessIdFor($record['input'] ?? []));
        $this->recordUsage($this->costController(), $id, $result, $businessId);
        $this->stampRunMeta($id, $tenant, $businessId, (string) ($record['cost_mode'] ?? 'FREE-FIRST'));
        $updated = $this->loadRun($id) ?? $result;
        return response()->json(self::publicRun($updated));
    }

    // ------------------------------------------------------------------
    // Business reads (latest run for this tenant + business)
    // ------------------------------------------------------------------

    private function businessRecord(Request $request, string $businessId): array|JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        if (! preg_match(self::BUSINESS_ID_PATTERN, $businessId)) {
            return response()->json(['message' => "Business {$businessId} not found."], 404);
        }
        $record = $this->latestRunForBusiness($tenant, $businessId);
        if ($record === null) {
            return response()->json(['message' => "No acquisition data for business {$businessId} in this tenant."], 404);
        }
        return [$tenant, $record];
    }

    /** GET /api/businesses/{id}/sources */
    public function businessSources(Request $request, string $id): JsonResponse
    {
        $found = $this->businessRecord($request, $id);
        if ($found instanceof JsonResponse) {
            return $found;
        }
        [$tenant, $record] = $found;
        $registry = (new SourceRegistry())->all();
        $byId = [];
        foreach ($registry as $entry) {
            $byId[$entry['source_id']] = $entry;
        }
        $sources = [];
        foreach ($record['branch_results'] ?? [] as $nodeId => $response) {
            if (! is_array($response)) {
                continue;
            }
            $sourceId = (string) ($response['source_id'] ?? $nodeId);
            $sources[] = [
                'node_id' => $nodeId,
                'source_id' => $sourceId,
                'source_name' => $byId[$sourceId]['source_name'] ?? $sourceId,
                'provider' => $byId[$sourceId]['provider'] ?? null,
                'status' => $response['status'] ?? null,
                'fetched_at' => $response['fetched_at'] ?? null,
                'quota_used' => $response['quota_used'] ?? 0,
                'fallback_from' => $record['outputs'][$nodeId]['fallback_from'] ?? null,
                'node_state' => $record['states'][$nodeId] ?? null,
                'errors' => $response['errors'] ?? [],
            ];
        }
        return response()->json([
            'tenant_id' => $tenant,
            'business_id' => $id,
            'run_id' => $record['run_id'] ?? null,
            'run_status' => $record['status'] ?? null,
            'sources' => $sources,
        ]);
    }

    /** GET /api/businesses/{id}/facts — every fact carries provenance. */
    public function businessFacts(Request $request, string $id): JsonResponse
    {
        $found = $this->businessRecord($request, $id);
        if ($found instanceof JsonResponse) {
            return $found;
        }
        [$tenant, $record] = $found;
        $pipeline = $this->loadPipeline((string) ($record['run_id'] ?? ''));
        $facts = [];
        foreach ($pipeline['entities'] ?? [] as $entity) {
            foreach ($entity['facts'] ?? [] as $fact) {
                $facts[] = [
                    'entity_type' => $entity['type'] ?? null,
                    'field' => $fact['field'] ?? null,
                    'value' => $fact['value'] ?? null,
                    'source_id' => $fact['source_id'] ?? $entity['source_id'] ?? null,
                    'retrieved_at' => $fact['fetched_at'] ?? null,
                    'confidence' => $fact['confidence'] ?? null,
                    'verification_status' => $fact['verification_status'] ?? null,
                    'provenance' => [
                        'source_id' => $fact['source_id'] ?? $entity['source_id'] ?? null,
                        'retrieved_at' => $fact['fetched_at'] ?? null,
                        'confidence' => $fact['confidence'] ?? null,
                        'verification_status' => $fact['verification_status'] ?? null,
                    ],
                ];
            }
        }
        return response()->json([
            'tenant_id' => $tenant,
            'business_id' => $id,
            'run_id' => $record['run_id'] ?? null,
            'run_status' => $record['status'] ?? null,
            'facts' => $facts,
            'facts_count' => count($facts),
        ]);
    }

    /** GET /api/businesses/{id}/evidence */
    public function businessEvidence(Request $request, string $id): JsonResponse
    {
        $found = $this->businessRecord($request, $id);
        if ($found instanceof JsonResponse) {
            return $found;
        }
        [$tenant, $record] = $found;
        $pipeline = $this->loadPipeline((string) ($record['run_id'] ?? ''));
        return response()->json([
            'tenant_id' => $tenant,
            'business_id' => $id,
            'run_id' => $record['run_id'] ?? null,
            'run_status' => $record['status'] ?? null,
            'evidence' => $pipeline['evidence'] ?? [],
            'verification' => $pipeline['verification'] ?? null,
        ]);
    }

    /** GET /api/businesses/{id}/data-completeness — the N024 gate. */
    public function businessCompleteness(Request $request, string $id): JsonResponse
    {
        $found = $this->businessRecord($request, $id);
        if ($found instanceof JsonResponse) {
            return $found;
        }
        [$tenant, $record] = $found;
        $report = $record['completeness_report'] ?? $record['outputs']['N024'] ?? null;
        return response()->json([
            'tenant_id' => $tenant,
            'business_id' => $id,
            'run_id' => $record['run_id'] ?? null,
            'run_status' => $record['status'] ?? null,
            'completeness' => $record['completeness'] ?? null,
            'completeness_report' => $report,
            'missing_mandatory' => $report['missing_mandatory'] ?? [],
            'missing_optional' => $report['missing_optional'] ?? [],
            'coverage' => $report['coverage'] ?? null,
            'note' => ($record['completeness'] ?? null) === 'partial'
                ? 'This dataset is PARTIAL: it must never be published as complete.'
                : null,
        ]);
    }

    // ------------------------------------------------------------------
    // GET /api/providers + GET /api/providers/usage
    // ------------------------------------------------------------------

    public function providers(Request $request): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $registry = new SourceRegistry();
        return response()->json([
            'tenant_id' => $tenant,
            'sources' => $registry->all(),
            'count' => count($registry->all()),
            'meta' => $registry->meta(),
            'registry_errors' => $registry->validate(),
            'note' => 'Registry metadata only — no API credentials are stored here or returned by this endpoint.',
        ]);
    }

    public function providersUsage(Request $request): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $cost = $this->costController();
        return response()->json(array_merge($cost->costReport(), [
            'tenant_id' => $tenant,
            'budget_status' => $cost->budgetStatus(),
            // Honest limit: CostController persists one shared
            // cost-usage.json, not partitioned by tenant. The figures
            // below are GLOBAL across tenants until usage is partitioned
            // per tenant (a production step, with real auth).
            'tenant_scope' => 'global',
            'tenant_scope_note' => 'Usage is not yet partitioned per tenant: this report covers all tenants. Do not treat it as one tenant\'s spend.',
        ]));
    }

    // ------------------------------------------------------------------
    // GET /api/graph/{analysis_id} — knowledge-graph relationships
    // ------------------------------------------------------------------

    public function graph(Request $request, string $analysisId): JsonResponse
    {
        $tenant = $this->requireTenant($request);
        if ($tenant instanceof JsonResponse) {
            return $tenant;
        }
        $record = $this->loadRun($analysisId);
        if ($record === null || ! self::runMatchesTenant($record, $tenant)) {
            return response()->json(['message' => "Analysis {$analysisId} not found."], 404);
        }
        $pipeline = $this->loadPipeline($analysisId);
        if ($pipeline === null) {
            return response()->json([
                'message' => 'Knowledge graph not persisted yet for this run.',
                'run_id' => $analysisId,
                'status' => $record['status'] ?? null,
                'relationships' => [],
            ], 409);
        }
        $relationships = $pipeline['persistence']['relationships'] ?? [];
        return response()->json([
            'tenant_id' => $tenant,
            'analysis_id' => $analysisId,
            'run_id' => $analysisId,
            'business_id' => $record['business_id'] ?? null,
            'run_status' => $record['status'] ?? null,
            'relationships' => $relationships,
            'relationship_count' => count($relationships),
            'relationship_errors' => $pipeline['persistence']['relationship_errors'] ?? [],
            'verification' => $pipeline['verification'] ?? null,
            'entities_count' => count($pipeline['entities'] ?? []),
            'evidence_count' => count($pipeline['evidence'] ?? []),
            'note' => 'Workflow edges (execution control) and knowledge-graph edges (facts, spec Section 20) are separate systems; this endpoint returns fact edges only.',
        ]);
    }
}
