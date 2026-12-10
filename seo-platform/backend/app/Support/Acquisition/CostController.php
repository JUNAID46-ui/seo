<?php

namespace App\Support\Acquisition;

/**
 * Centralized API Cost Controller — acquisition spec Section 18.
 *
 * One gate for every billable / quota-limited provider call in the
 * Multi-Source Data Acquisition Engine. Adapters do NOT call providers
 * directly: they ask this controller to authorize() the call, execute it,
 * then recordCall() the outcome. Every decision is recorded in
 * storage/app/acquisition/cost-usage.json (daily + monthly counters), so
 * costReport() returns MEASURED totals from real recorded usage — never
 * invented provider prices and never an untested "runs for free" claim.
 *
 * Honest-cost rules enforced here:
 *  - Free sources (cost_model free / free_self_hosted) cost 0.0 per call.
 *  - Paid sources (pay_per_use_free_tier / pay_as_you_go) have NO price in
 *    the registry, so cost_per_request is UNKNOWN until the operator sets
 *    it from real provider billing (constructor $costPerRequest, e.g.
 *    ['google_places' => 0.017]). Unknown-cost billable calls are counted
 *    separately (unknown_cost_requests) and EXCLUDED from measured cost
 *    totals — never guessed into the report.
 *  - Key-gated sources with enabled_status=false return 'needs_key'.
 *    No fake data is ever returned in place of a real provider response.
 *  - Quotas come from the registry (backend/resources/data/sources.json),
 *    which states plainly where a quota is a published provider limit and
 *    where it is our own deployment cap. Exceeding one returns
 *    'quota_exceeded'.
 *
 * Features: response caching (cache key = source_id + request hash),
 * domain-level dedup (same domain + source twice in one run = one billable
 * call), API request batching where the provider supports it (see
 * BATCH_SUPPORT), field masks (recorded per source), incremental retrieval
 * (lastRetrievedAt), conditional refresh (delegates the freshness policy
 * check to FreshnessEngine), provider-level rate limiting (min interval
 * parsed from the registry's rate_limit string), monthly spending limits,
 * cost alerts at 50/80/100% of the monthly cap, optional-source controls
 * (paid sources toggled off per run via disabled_sources).
 *
 * Modes (per-run setting):
 *  - FREE_FIRST: only no-cost, enabled sources (existing crawler, public
 *    official sources, free datasets, authorized no-cost API access).
 *  - BALANCED: FREE_FIRST + selected paid providers for high-value
 *    research (google_places only — see BALANCED_PAID_SOURCES).
 *  - PREMIUM: FREE_FIRST + all enabled paid providers (google_places,
 *    dataforseo) for expanded licensed research.
 *
 * Pure PHP (no Laravel facades) so it is unit-testable without a booted
 * app. Inject $now (fn(): int) in tests to control the clock, and pass
 * temp $registryPath / $usagePath to keep tests off the real files.
 */
final class CostController
{
    public const MODE_FREE_FIRST = 'FREE_FIRST';
    public const MODE_BALANCED = 'BALANCED';
    public const MODE_PREMIUM = 'PREMIUM';
    public const MODES = [self::MODE_FREE_FIRST, self::MODE_BALANCED, self::MODE_PREMIUM];

    /** Cost-alert thresholds, as fractions of the monthly cap. */
    public const ALERT_THRESHOLDS = [0.5, 0.8, 1.0];

    public const FREE_COST_MODELS = ['free', 'free_self_hosted'];
    public const PAID_COST_MODELS = ['pay_per_use_free_tier', 'pay_as_you_go'];

    /**
     * Paid sources added by BALANCED mode. DataForSEO is PREMIUM-only:
     * it bills every call with no free tier (registry), so it is reserved
     * for expanded licensed research, not the default paid tier.
     */
    public const BALANCED_PAID_SOURCES = ['google_places'];

    /**
     * Which providers support batching multiple items into one billable
     * request, and how. Providers NOT listed here bill one request per
     * item — callers must not assume batching exists for them.
     *
     *  - dataforseo: bulk endpoints accept many keywords / URLs per call.
     *  - google_places: Text Search returns up to 20 places per call
     *    (discovery batching); Place Details is one place per call.
     *  - search_console: one query aggregates a whole date range / set of
     *    dimensions — batch by widening the query, not by repeating it.
     *  - company_registry (SEC EDGAR): bulk submissions/companyfacts files
     *    cover many companies in one download; per-company API is 1:1.
     *  - pagespeed / bing_webmaster / common_crawl / website_crawler /
     *    social_discovery: no batching — one URL / site per request.
     */
    public const BATCH_SUPPORT = [
        'dataforseo' => 'bulk endpoints: many keywords/URLs per billable call',
        'google_places' => 'Text Search returns up to 20 places per call; Place Details is 1 place per call',
        'search_console' => 'one query aggregates a whole date range; batch by widening the query',
        'company_registry' => 'bulk EDGAR submissions/companyfacts files cover many companies per download',
        'pagespeed' => 'none: one URL per request',
        'bing_webmaster' => 'none: one site/query per request',
        'common_crawl' => 'none: one URL pattern per index lookup',
        'website_crawler' => 'none: one crawl per site (1 concurrent crawl)',
        'social_discovery' => 'none: one homepage fetch per site',
        'review_sources' => 'none: no provider wired',
    ];

    public const MAX_CACHE_ENTRIES = 500;

    /** Authentication types that require a key/credential to be configured. */
    private const KEY_GATED_AUTH = ['api_key', 'basic_auth', 'oauth2_service_account'];

    private string $registryPath;
    private string $usagePath;
    private float $monthlyCap;
    /** @var array<string,float> source_id => measured cost per billable request (operator-set from real billing). */
    private array $costPerRequest;
    /** @var callable():int */
    private $nowFn;
    private FreshnessEngine $freshness;
    /** @var array|null decoded registry, lazy-loaded */
    private ?array $registry = null;
    /** @var array|null decoded usage store, lazy-loaded */
    private ?array $usage = null;

    /**
     * @param string|null $registryPath  sources.json (default: backend/resources/data/sources.json)
     * @param string|null $usagePath     cost-usage.json (default: storage/app/acquisition/cost-usage.json)
     * @param float       $monthlyCap    Monthly spending cap in the billing currency. 0 = no cap configured.
     * @param array       $costPerRequest source_id => cost per billable request, from REAL provider
     *                                    billing only. Free sources default to 0.0; paid sources
     *                                    with no entry here are reported as unknown-cost, never guessed.
     * @param callable|null $now         fn(): int unix timestamp (tests inject a fake clock)
     */
    public function __construct(
        ?string $registryPath = null,
        ?string $usagePath = null,
        float $monthlyCap = 0.0,
        array $costPerRequest = [],
        ?callable $now = null,
        ?FreshnessEngine $freshness = null
    ) {
        $this->registryPath = $registryPath ?? __DIR__ . '/../../../resources/data/sources.json';
        $this->usagePath = $usagePath ?? __DIR__ . '/../../../storage/app/acquisition/cost-usage.json';
        $this->monthlyCap = $monthlyCap;
        $this->costPerRequest = $costPerRequest;
        $this->nowFn = $now ?? function (): int { return time(); };
        $this->freshness = $freshness ?? new FreshnessEngine();
    }

    public function now(): int
    {
        return ($this->nowFn)();
    }

    // ------------------------------------------------------------------
    // Registry (read-only — owned by the Source Registry sibling)
    // ------------------------------------------------------------------

    /** @return array<int,array> the registry's source entries (empty if the file is missing) */
    public function loadRegistry(): array
    {
        if ($this->registry !== null) {
            return $this->registry;
        }
        $this->registry = [];
        if (is_file($this->registryPath)) {
            $decoded = json_decode((string) file_get_contents($this->registryPath), true);
            if (is_array($decoded) && isset($decoded['sources']) && is_array($decoded['sources'])) {
                $this->registry = $decoded['sources'];
            }
        }
        return $this->registry;
    }

    /** @return array<string,array> source_id => registry entry */
    public function registryById(): array
    {
        $byId = [];
        foreach ($this->loadRegistry() as $entry) {
            if (isset($entry['source_id'])) {
                $byId[$entry['source_id']] = $entry;
            }
        }
        return $byId;
    }

    public function sourceConfig(string $sourceId): ?array
    {
        $byId = $this->registryById();
        return $byId[$sourceId] ?? null;
    }

    public function isPaid(string $sourceId): bool
    {
        $cfg = $this->sourceConfig($sourceId);
        return $cfg !== null && in_array($cfg['cost_model'] ?? '', self::PAID_COST_MODELS, true);
    }

    public function isFree(string $sourceId): bool
    {
        $cfg = $this->sourceConfig($sourceId);
        return $cfg !== null && in_array($cfg['cost_model'] ?? '', self::FREE_COST_MODELS, true);
    }

    /**
     * Minimum seconds between two calls to this provider, parsed from the
     * registry's rate_limit string ("10 requests/second", "1,200
     * queries/minute", "25,000 requests/day"). Returns 0.0 when the
     * registry states a concurrency limit instead ("1 concurrent crawl")
     * or no limit at all.
     */
    public function minIntervalSeconds(string $sourceId): float
    {
        $cfg = $this->sourceConfig($sourceId);
        if ($cfg === null) {
            return 0.0;
        }
        $limit = (string) ($cfg['rate_limit'] ?? '');
        if (!preg_match('/([\d,]+)\s*(?:requests|queries)\s*\/\s*(second|minute|hour|day)/i', $limit, $m)) {
            return 0.0;
        }
        $per = (float) str_replace(',', '', $m[1]);
        if ($per <= 0) {
            return 0.0;
        }
        $unitSeconds = ['second' => 1, 'minute' => 60, 'hour' => 3600, 'day' => 86400][strtolower($m[2])];
        return $unitSeconds / $per;
    }

    // ------------------------------------------------------------------
    // Modes + optional-source controls
    // ------------------------------------------------------------------

    /**
     * Source ids available under a mode, minus any per-run disabled sources.
     * Unknown mode falls back to FREE_FIRST (never silently upgrades to paid).
     *
     * @param string[] $disabledSources source ids toggled off for this run
     * @return string[]
     */
    public function modeSources(string $mode, array $disabledSources = []): array
    {
        $out = [];
        foreach ($this->loadRegistry() as $entry) {
            $id = $entry['source_id'] ?? null;
            if ($id === null || in_array($id, $disabledSources, true)) {
                continue;
            }
            if (!($entry['enabled_status'] ?? false)) {
                continue; // key-gated / unwired sources are never in any mode until enabled
            }
            $isFree = in_array($entry['cost_model'] ?? '', self::FREE_COST_MODELS, true);
            if ($mode === self::MODE_FREE_FIRST) {
                if ($isFree) {
                    $out[] = $id;
                }
            } elseif ($mode === self::MODE_BALANCED) {
                if ($isFree || in_array($id, self::BALANCED_PAID_SOURCES, true)) {
                    $out[] = $id;
                }
            } elseif ($mode === self::MODE_PREMIUM) {
                $out[] = $id; // every enabled source, free or paid
            } else {
                if ($isFree) {
                    $out[] = $id; // unknown mode -> FREE_FIRST behaviour
                }
            }
        }
        return $out;
    }

    // ------------------------------------------------------------------
    // Authorization gate — the single decision point before any provider call
    // ------------------------------------------------------------------

    /**
     * Decide whether a provider call may proceed.
     *
     * $request is the adapter's request payload (used for the cache hash).
     * $options: mode (default FREE_FIRST), disabled_sources (string[]),
     *   domain (string, for domain-level dedup), field_mask (string|string[]),
     *   data_type + retrieved_at + freshness_context (conditional refresh:
     *   skip the fetch when FreshnessEngine says the cached data is fresh),
     *   business_key (string, for cost-per-business + incremental retrieval).
     *
     * Returns a decision array; status is one of:
     *   ok | hit | dedup | fresh_skip | rate_limited | quota_exceeded |
     *   budget_exceeded | mode_excluded | source_disabled | needs_key |
     *   not_configured | unknown_source
     * 'billable' is true only for status 'ok'. Nothing else ever bills.
     */
    public function authorize(string $sourceId, string $runId, array $request, array $options = []): array
    {
        $cfg = $this->sourceConfig($sourceId);
        if ($cfg === null) {
            return $this->decision($sourceId, $runId, 'unknown_source', false, 'No such source_id in the registry.');
        }

        // Key-gated / unwired sources: never fake a response.
        if (!($cfg['enabled_status'] ?? false)) {
            $auth = (string) ($cfg['authentication_type'] ?? '');
            if (in_array($auth, self::KEY_GATED_AUTH, true)) {
                return $this->decision($sourceId, $runId, 'needs_key', false, 'Source needs a key/credential in backend/.env; none is configured.');
            }
            return $this->decision($sourceId, $runId, 'not_configured', false, 'No provider is wired for this source.');
        }

        $disabled = $options['disabled_sources'] ?? [];
        if (in_array($sourceId, $disabled, true)) {
            return $this->decision($sourceId, $runId, 'source_disabled', false, 'Source toggled off for this run.');
        }

        $mode = (string) ($options['mode'] ?? self::MODE_FREE_FIRST);
        if (!in_array($sourceId, $this->modeSources($mode, $disabled), true)) {
            return $this->decision($sourceId, $runId, 'mode_excluded', false, "Source is not in mode {$mode}.");
        }

        // Monthly spending limit: exceeding it disables PAID sources only.
        if ($this->isPaid($sourceId) && $this->monthlyCap > 0 && $this->monthlySpend() >= $this->monthlyCap) {
            return $this->decision($sourceId, $runId, 'budget_exceeded', false, 'Monthly spending cap reached; paid sources are disabled.');
        }

        // Quotas from the registry (0 = no quota configured for this source).
        $remaining = $this->quotaRemaining($sourceId);
        if (($remaining['daily'] !== null && $remaining['daily'] <= 0)
            || ($remaining['monthly'] !== null && $remaining['monthly'] <= 0)) {
            return $this->decision($sourceId, $runId, 'quota_exceeded', false, 'Registry quota exhausted for this source.', ['quota_remaining' => $remaining]);
        }

        // Provider-level rate limiting: too soon returns rate_limited, never a fake response.
        $interval = $this->minIntervalSeconds($sourceId);
        $usage = $this->loadUsage();
        $lastAt = $usage['last_call_at'][$sourceId] ?? null;
        if ($interval > 0 && $lastAt !== null) {
            $elapsed = $this->now() - (int) $lastAt;
            if ($elapsed < $interval) {
                $retryAfter = (int) ceil($interval - $elapsed);
                return $this->decision($sourceId, $runId, 'rate_limited', false, "Called too soon; retry after {$retryAfter}s.", ['retry_after' => $retryAfter]);
            }
        }

        // Conditional refresh: skip the fetch when cached data is within the freshness policy.
        if (isset($options['data_type'], $options['retrieved_at'])) {
            $context = $options['freshness_context'] ?? [];
            if ($this->freshness->isFresh((string) $options['data_type'], (int) $options['retrieved_at'], $context)) {
                return $this->decision($sourceId, $runId, 'fresh_skip', false, 'Cached data is within the freshness policy; fetch skipped.');
            }
        }

        // Response cache: cache key = source_id + hash of the request.
        $hash = $this->requestHash($request);
        $cacheKey = $this->cacheKey($sourceId, $hash);
        $cached = $this->cacheGet($cacheKey);
        if ($cached !== null) {
            return $this->decision($sourceId, $runId, 'hit', false, 'Cached response returned; no billable call.', [
                'cache_status' => 'hit',
                'cache_key' => $cacheKey,
                'cached_data' => $cached['data'] ?? null,
                'cached_at' => $cached['retrieved_at'] ?? null,
            ]);
        }

        // Domain-level dedup: same domain + source twice in one run = one billable call.
        $domain = isset($options['domain']) ? $this->normalizeDomain((string) $options['domain']) : null;
        if ($domain !== null && $domain !== '') {
            $seen = $usage['runs'][$runId]['domains'][$domain][$sourceId] ?? null;
            if ($seen !== null) {
                return $this->decision($sourceId, $runId, 'dedup', false, 'Domain already fetched for this source in this run; no second billable call.', [
                    'cache_status' => 'dedup',
                    'original_request_hash' => $seen['request_hash'] ?? null,
                ]);
            }
        }

        if (isset($options['field_mask'])) {
            $this->recordFieldMask($sourceId, $options['field_mask']);
        }

        return $this->decision($sourceId, $runId, 'ok', true, 'Authorized.', [
            'cache_status' => 'miss',
            'cache_key' => $cacheKey,
            'request_hash' => $hash,
            'quota_remaining' => $remaining,
        ]);
    }

    /**
     * Authorize + execute + record in one call. $executor performs the real
     * adapter call and must return ['success' => bool, 'data' => mixed,
     * 'cost' => ?float, 'error' => ?string]. The executor is only invoked
     * when authorize() returns status 'ok'.
     */
    public function execute(string $sourceId, string $runId, array $request, callable $executor, array $options = []): array
    {
        $decision = $this->authorize($sourceId, $runId, $request, $options);
        if ($decision['status'] !== 'ok') {
            return $decision;
        }
        $result = $executor($request);
        $this->recordCall($sourceId, $runId, $decision, [
            'success' => (bool) ($result['success'] ?? false),
            'error' => $result['error'] ?? null,
            'cost' => $result['cost'] ?? null,
            'response' => $result['data'] ?? null,
            'request' => $request,
            'domain' => $options['domain'] ?? null,
            'business_key' => $options['business_key'] ?? null,
        ]);
        $decision['result'] = $result;
        return $decision;
    }

    // ------------------------------------------------------------------
    // Recording (every authorized call lands here — this is the measured data)
    // ------------------------------------------------------------------

    /**
     * Record the outcome of an authorized call. Updates daily + monthly
     * counters, last_call_at, cache, domain-seen map, business keys and
     * last_retrieved_at (incremental retrieval). Cost is the executor's
     * reported cost if given, else the operator-configured costPerRequest,
     * else null (unknown-cost: counted, never guessed).
     */
    public function recordCall(string $sourceId, string $runId, array $decision, array $meta = []): void
    {
        $usage = $this->loadUsage();
        $now = $this->now();
        $day = gmdate('Y-m-d', $now);
        $month = gmdate('Y-m', $now);

        $usage['daily'][$day][$sourceId] = $this->bumpCounters(
            $usage['daily'][$day][$sourceId] ?? null, $sourceId, $decision, $meta
        );
        $usage['monthly'][$month][$sourceId] = $this->bumpCounters(
            $usage['monthly'][$month][$sourceId] ?? null, $sourceId, $decision, $meta
        );

        $usage['last_call_at'][$sourceId] = $now;

        if (!empty($meta['business_key'])) {
            $key = (string) $meta['business_key'];
            if (!in_array($key, $usage['businesses'][$month] ?? [], true)) {
                $usage['businesses'][$month][] = $key;
            }
            $usage['last_retrieved_at'][$sourceId . '|' . $key] = $now;
        }

        if (!empty($meta['domain'])) {
            $domain = $this->normalizeDomain((string) $meta['domain']);
            $usage['runs'][$runId]['domains'][$domain][$sourceId] = [
                'request_hash' => $decision['request_hash'] ?? $this->requestHash($meta['request'] ?? []),
                'at' => $now,
            ];
        }

        // Cache the response so the next identical request is a hit.
        if (array_key_exists('response', $meta) && $meta['response'] !== null && isset($decision['cache_key'])) {
            $this->cachePutIn($usage, (string) $decision['cache_key'], $sourceId, $decision['request_hash'] ?? '', $meta['response'], $now);
        }

        $this->usage = $usage;
        $this->saveUsage();
    }

    /** @return array requests, billable_requests, cache_hits, cost, unknown_cost_requests, errors */
    private function bumpCounters(?array $counters, string $sourceId, array $decision, array $meta): array
    {
        $c = $counters ?? ['requests' => 0, 'billable_requests' => 0, 'cache_hits' => 0, 'cost' => 0.0, 'unknown_cost_requests' => 0, 'errors' => 0];
        $c['requests']++;
        if (($decision['status'] ?? '') === 'hit') {
            $c['cache_hits']++;
        }
        if (!empty($decision['billable'])) {
            $c['billable_requests']++;
            $cost = $meta['cost'] ?? $this->costPerRequest[$sourceId] ?? null;
            if ($cost === null) {
                if ($this->isFree($sourceId)) {
                    $cost = 0.0; // free sources are measured at zero
                } else {
                    $c['unknown_cost_requests']++;
                }
            }
            if ($cost !== null) {
                $c['cost'] = round((float) $c['cost'] + (float) $cost, 6);
            }
        }
        if (isset($meta['success']) && $meta['success'] === false) {
            $c['errors']++;
        }
        return $c;
    }

    /** Record the field mask used for a source (pass-through; no wildcard masks in production). */
    public function recordFieldMask(string $sourceId, $mask): void
    {
        $usage = $this->loadUsage();
        $usage['field_masks'][$sourceId] = is_array($mask) ? array_values($mask) : [$mask];
        $this->usage = $usage;
        $this->saveUsage();
    }

    /** Last time this source was retrieved for a business (incremental retrieval: only fetch what changed since). */
    public function lastRetrievedAt(string $sourceId, ?string $businessKey = null): ?int
    {
        $usage = $this->loadUsage();
        if ($businessKey !== null) {
            return $usage['last_retrieved_at'][$sourceId . '|' . $businessKey] ?? null;
        }
        return $usage['last_call_at'][$sourceId] ?? null;
    }

    /** Conditional refresh, delegated to FreshnessEngine (Section 19). */
    public function shouldRefresh(string $dataType, ?int $retrievedAt, array $context = []): bool
    {
        return !$this->freshness->isFresh($dataType, $retrievedAt, $context);
    }

    // ------------------------------------------------------------------
    // Quotas, budget, alerts, reporting — all from RECORDED usage
    // ------------------------------------------------------------------

    /** @return array{daily:?int,monthly:?int,daily_quota:?int,monthly_quota:?int} remaining calls (null = no quota configured) */
    public function quotaRemaining(string $sourceId): array
    {
        $cfg = $this->sourceConfig($sourceId);
        if ($cfg === null) {
            return ['daily' => null, 'monthly' => null, 'daily_quota' => null, 'monthly_quota' => null];
        }
        $usage = $this->loadUsage();
        $now = $this->now();
        $day = gmdate('Y-m-d', $now);
        $month = gmdate('Y-m', $now);
        $dailyQuota = (int) ($cfg['daily_quota'] ?? 0);
        $monthlyQuota = (int) ($cfg['monthly_quota'] ?? 0);
        $usedDay = (int) ($usage['daily'][$day][$sourceId]['billable_requests'] ?? 0);
        $usedMonth = (int) ($usage['monthly'][$month][$sourceId]['billable_requests'] ?? 0);
        return [
            'daily' => $dailyQuota > 0 ? max(0, $dailyQuota - $usedDay) : null,
            'monthly' => $monthlyQuota > 0 ? max(0, $monthlyQuota - $usedMonth) : null,
            'daily_quota' => $dailyQuota > 0 ? $dailyQuota : null,
            'monthly_quota' => $monthlyQuota > 0 ? $monthlyQuota : null,
        ];
    }

    /** Measured spend this month (known-cost calls only). Unknown-cost calls are excluded, never guessed. */
    public function monthlySpend(): float
    {
        $usage = $this->loadUsage();
        $month = gmdate('Y-m', $this->now());
        $total = 0.0;
        foreach ($usage['monthly'][$month] ?? [] as $counters) {
            $total += (float) ($counters['cost'] ?? 0.0);
        }
        return round($total, 6);
    }

    public function monthlyCap(): float
    {
        return $this->monthlyCap;
    }

    public function setMonthlyCap(float $cap): void
    {
        $this->monthlyCap = $cap;
    }

    /** @return array{cap:float,spend:float,ratio:?float,paid_enabled:bool} */
    public function budgetStatus(): array
    {
        $spend = $this->monthlySpend();
        return [
            'cap' => $this->monthlyCap,
            'spend' => $spend,
            'ratio' => $this->monthlyCap > 0 ? round($spend / $this->monthlyCap, 4) : null,
            'paid_enabled' => !($this->monthlyCap > 0 && $spend >= $this->monthlyCap),
        ];
    }

    /**
     * Check cost alerts. Fires (and records, once per month per threshold)
     * when measured spend crosses 50% / 80% / 100% of the monthly cap.
     * Returns the alerts fired by THIS call (empty when nothing crossed).
     */
    public function checkAlerts(): array
    {
        $fired = [];
        if ($this->monthlyCap <= 0) {
            return $fired;
        }
        $usage = $this->loadUsage();
        $month = gmdate('Y-m', $this->now());
        $spend = $this->monthlySpend();
        // Round the ratio: binary floating point can make 0.04/0.05 come
        // out as 0.7999999999999999, which must still cross the 80% threshold.
        $ratio = round($spend / $this->monthlyCap, 4);
        foreach (self::ALERT_THRESHOLDS as $threshold) {
            if ($ratio < $threshold) {
                continue;
            }
            foreach ($usage['alerts'] ?? [] as $existing) {
                if (($existing['month'] ?? '') === $month && (float) ($existing['threshold'] ?? 0) === (float) $threshold) {
                    continue 2; // already recorded this month
                }
            }
            $alert = ['month' => $month, 'threshold' => $threshold, 'spend' => $spend, 'cap' => $this->monthlyCap, 'at' => $this->now()];
            $usage['alerts'][] = $alert;
            $fired[] = $alert;
        }
        if ($fired !== []) {
            $this->usage = $usage;
            $this->saveUsage();
        }
        return $fired;
    }

    /**
     * Measured cost report — totals come ONLY from recorded usage in
     * cost-usage.json. No live provider billing was tested here; where a
     * paid call's cost is unknown it is counted under
     * unknown_cost_requests and excluded from measured_cost_total.
     *
     * @return array{month:string,measured_cost_total:float,unknown_cost_requests:int,total_requests:int,billable_requests:int,cache_hits:int,cache_hit_rate:?float,businesses_analysed:int,cost_per_business:?float,providers:array,alerts:array}
     */
    public function costReport(): array
    {
        $usage = $this->loadUsage();
        $month = gmdate('Y-m', $this->now());
        $providers = [];
        $totalRequests = 0;
        $totalBillable = 0;
        $totalHits = 0;
        $measuredCost = 0.0;
        $unknownCost = 0;
        foreach ($usage['monthly'][$month] ?? [] as $sourceId => $c) {
            $requests = (int) ($c['requests'] ?? 0);
            $billable = (int) ($c['billable_requests'] ?? 0);
            $hits = (int) ($c['cache_hits'] ?? 0);
            $cost = (float) ($c['cost'] ?? 0.0);
            $totalRequests += $requests;
            $totalBillable += $billable;
            $totalHits += $hits;
            $measuredCost += $cost;
            $unknownCost += (int) ($c['unknown_cost_requests'] ?? 0);
            $cfg = $this->sourceConfig($sourceId);
            $providers[$sourceId] = [
                'requests_per_analysis' => $billable, // billable calls recorded this month
                'monthly_usage' => $billable,
                'daily_usage' => (int) ($usage['daily'][gmdate('Y-m-d', $this->now())][$sourceId]['billable_requests'] ?? 0),
                'cost_per_request' => $this->costPerRequest[$sourceId] ?? ($this->isFree($sourceId) ? 0.0 : null),
                'measured_cost' => round($cost, 6),
                'unknown_cost_requests' => (int) ($c['unknown_cost_requests'] ?? 0),
                'cache_hits' => $hits,
                'cache_hit_rate' => $requests > 0 ? round($hits / $requests, 4) : null,
                'quota_remaining' => $this->quotaRemaining($sourceId),
                'provider_errors' => (int) ($c['errors'] ?? 0),
                'cost_model' => $cfg['cost_model'] ?? 'unknown',
            ];
        }
        $businesses = count($usage['businesses'][$month] ?? []);
        return [
            'month' => $month,
            'measured_cost_total' => round($measuredCost, 6),
            'unknown_cost_requests' => $unknownCost,
            'total_requests' => $totalRequests,
            'billable_requests' => $totalBillable,
            'cache_hits' => $totalHits,
            'cache_hit_rate' => $totalRequests > 0 ? round($totalHits / $totalRequests, 4) : null,
            'businesses_analysed' => $businesses,
            // Measured cost per business — null until at least one business
            // AND at least one known-cost call have been recorded.
            'cost_per_business' => ($businesses > 0 && $measuredCost > 0) ? round($measuredCost / $businesses, 6) : null,
            'providers' => $providers,
            'alerts' => array_values(array_filter($usage['alerts'] ?? [], function ($a) use ($month) {
                return ($a['month'] ?? '') === $month;
            })),
        ];
    }

    /** Cache hit rate across all recorded requests (null when nothing recorded yet). */
    public function cacheHitRate(?string $sourceId = null): ?float
    {
        $usage = $this->loadUsage();
        $month = gmdate('Y-m', $this->now());
        $requests = 0;
        $hits = 0;
        foreach ($usage['monthly'][$month] ?? [] as $id => $c) {
            if ($sourceId !== null && $id !== $sourceId) {
                continue;
            }
            $requests += (int) ($c['requests'] ?? 0);
            $hits += (int) ($c['cache_hits'] ?? 0);
        }
        return $requests > 0 ? round($hits / $requests, 4) : null;
    }

    // ------------------------------------------------------------------
    // Cache + hashing helpers
    // ------------------------------------------------------------------

    public function requestHash(array $request): string
    {
        return md5((string) json_encode($this->sortKeysRecursive($request)));
    }

    public function cacheKey(string $sourceId, string $requestHash): string
    {
        return $sourceId . ':' . $requestHash;
    }

    public function cacheGet(string $cacheKey): ?array
    {
        $usage = $this->loadUsage();
        return $usage['cache'][$cacheKey] ?? null;
    }

    public function cachePut(string $cacheKey, string $sourceId, string $requestHash, $data): void
    {
        $usage = $this->loadUsage();
        $this->cachePutIn($usage, $cacheKey, $sourceId, $requestHash, $data, $this->now());
        $this->usage = $usage;
        $this->saveUsage();
    }

    private function cachePutIn(array &$usage, string $cacheKey, string $sourceId, string $requestHash, $data, int $at): void
    {
        $usage['cache'][$cacheKey] = [
            'source_id' => $sourceId,
            'request_hash' => $requestHash,
            'retrieved_at' => $at,
            'data' => $data,
        ];
        // Simple FIFO eviction so the usage file cannot grow without bound.
        while (count($usage['cache']) > self::MAX_CACHE_ENTRIES) {
            array_shift($usage['cache']);
        }
    }

    private function normalizeDomain(string $domain): string
    {
        $domain = strtolower(trim($domain));
        $domain = (string) preg_replace('#^https?://#', '', $domain);
        $domain = (string) preg_replace('#^www\.#', '', $domain);
        $domain = explode('/', $domain)[0];
        return $domain;
    }

    private function sortKeysRecursive(array $value): array
    {
        ksort($value);
        foreach ($value as $k => $v) {
            if (is_array($v)) {
                $value[$k] = $this->sortKeysRecursive($v);
            }
        }
        return $value;
    }

    private function decision(string $sourceId, string $runId, string $status, bool $billable, string $reason, array $extra = []): array
    {
        return array_merge([
            'source_id' => $sourceId,
            'run_id' => $runId,
            'status' => $status,
            'billable' => $billable,
            'reason' => $reason,
            'cache_status' => 'miss',
            'at' => $this->now(),
        ], $extra);
    }

    // ------------------------------------------------------------------
    // Usage persistence (storage/app/acquisition/cost-usage.json)
    // ------------------------------------------------------------------

    private function emptyUsage(): array
    {
        return [
            'version' => 1,
            'daily' => [],
            'monthly' => [],
            'businesses' => [],
            'last_call_at' => [],
            'last_retrieved_at' => [],
            'field_masks' => [],
            'cache' => [],
            'runs' => [],
            'alerts' => [],
        ];
    }

    private function loadUsage(): array
    {
        if ($this->usage !== null) {
            return $this->usage;
        }
        $this->usage = $this->emptyUsage();
        if (is_file($this->usagePath)) {
            $decoded = json_decode((string) file_get_contents($this->usagePath), true);
            if (is_array($decoded)) {
                $this->usage = array_merge($this->emptyUsage(), $decoded);
            }
        }
        return $this->usage;
    }

    private function saveUsage(): void
    {
        $dir = dirname($this->usagePath);
        if (!is_dir($dir)) {
            mkdir($dir, 0775, true);
        }
        $handle = fopen($this->usagePath, 'c+');
        if ($handle === false) {
            return;
        }
        if (flock($handle, LOCK_EX)) {
            ftruncate($handle, 0);
            fwrite($handle, (string) json_encode($this->loadUsage(), JSON_PRETTY_PRINT));
            fflush($handle);
            flock($handle, LOCK_UN);
        }
        fclose($handle);
    }
}
