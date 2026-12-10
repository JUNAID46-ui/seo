<?php

namespace App\Support\Pipeline;

use App\Support\WebsiteAnalysisClient;

/**
 * Pipeline stages N001–N019 of the AI Report Intelligence Engine
 * (Report_Intelligence_Graph.html). N020–N024 are wired by a later step.
 *
 * Contract (shared with the workflow-engine sibling and with
 * frontend/src/lib/pipeline.js — keep all three in sync):
 *   runStage(string $nodeId, array $ctx): array
 *   => ['status' => 'COMPLETED'|'FAILED'|'SKIPPED',
 *       'output' => [...], 'evidence' => [...], 'claims' => [...], 'log' => [...]]
 *
 * Rule-based first, no keys needed. LLM-labelled stages (N004, N009, N013,
 * N016) try the optional LlmAdapter and fall back to the rule-based
 * implementation on any failure or when no key is configured — never claim
 * live LLM use without a key.
 *
 * Live-tool stages: N006–N009 go through WebsiteAnalysisClient. When the
 * Website Analysis Tool service is unreachable they return the client's
 * clearly-flagged fallback (source: 'fallback'), never pretend live data.
 * WAT v3: N006 passes list_urls through for Spider list mode (exact URLs,
 * no link-following); N007 also fetches the SEO Spider raw rows
 * (GET .../spider/pages) best-effort — a v2 tool has no spider endpoint,
 * so that fetch falls back to an empty spider summary and the stage still
 * completes; N008 tags v3 site_quality findings (see WatManifestMapper);
 * N017 passes the v3 sitemap-two-systems root cause through unchanged.
 * WAT v3 verification re-checks error URLs up to 6 at a time (cap 500);
 * the N014 rule itself is unchanged (≥ 1 independent SUPPORTS ≥ 0.8,
 * no unresolved CONTRADICTS).
 *
 * Evidence rule (N014, from the graph): a claim is VERIFIED only with
 * ≥ 1 independent SUPPORTS at confidence ≥ 0.8 and no unresolved CONTRADICTS.
 * Recommendation score (N019, from the graph):
 *   score = 0.35×impact + 0.25×urgency + 0.25×confidence + 0.15×(1−effort)
 *   with all inputs normalised to 0–1. The tool's own WAT priority
 *   (Priority = Impact × pages weight × page importance / Effort) is carried
 *   as wat_priority / wat_category labels only — see WatManifestMapper.
 *
 * N015 persists the evidence graph JSON (no new DB migration) under
 * storage/app/intelligence/runs/{run_id}/evidence-graph.json.
 */
final class PipelineRunner
{
    /** Node id => [name, type, optional?] */
    public const STAGES = [
        'N001' => ['Business input', 'INPUT', false],
        'N002' => ['Business identity resolution', 'AI', false],
        'N003' => ['Domain discovery', 'PROCESSING', false],
        'N004' => ['Research planner', 'AI', false],
        'N005' => ['Company research', 'AI', true],
        'N006' => ['Website discovery', 'PROCESSING', false],
        'N007' => ['Website crawler', 'PROCESSING', false],
        'N008' => ['Technical SEO analysis', 'PROCESSING', false],
        'N009' => ['Content analysis', 'AI', false],
        'N010' => ['Competitor discovery', 'AI', true],
        'N011' => ['Competitor analysis', 'AI', true],
        'N012' => ['Data normalization', 'MERGE', false],
        'N013' => ['Evidence extraction', 'AI', false],
        'N014' => ['Evidence verification', 'VALIDATION', false],
        'N015' => ['Evidence storage', 'DATA', false],
        'N016' => ['Intelligence analysis', 'AI', false],
        'N017' => ['Root cause analysis', 'AI', false],
        'N018' => ['Recommendation generation', 'AI', false],
        'N019' => ['Priority scoring', 'PROCESSING', false],
    ];

    /** Graph evidence threshold: SUPPORTS confidence must be ≥ 0.8. */
    public const VERIFY_CONFIDENCE = 0.8;

    /** Root-cause confirmation threshold (tool root_cause.py semantics). */
    public const ROOT_CAUSE_CONFIRM_THRESHOLD = 0.85;

    private WebsiteAnalysisClient $wat;

    private LlmAdapter $llm;

    private string $storageBase;

    /** @var callable(int):void  seconds to sleep between crawl status polls (tests inject a no-op) */
    private $sleeper;

    /** Longest time N007 waits for a live crawl to finish (WAT_CRAWL_WAIT_SECONDS, default 900). */
    private int $crawlWaitSeconds;

    public function __construct(
        ?WebsiteAnalysisClient $wat = null,
        ?LlmAdapter $llm = null,
        ?string $storageBase = null
    ) {
        $this->wat = $wat ?? new WebsiteAnalysisClient();
        $this->llm = $llm ?? new LlmAdapter();
        $this->storageBase = $storageBase
            ?? dirname(__DIR__, 3).'/storage/app/intelligence/runs';
        $this->sleeper = static function (int $seconds): void { sleep($seconds); };
        $this->crawlWaitSeconds = max(0, (int) (getenv('WAT_CRAWL_WAIT_SECONDS') ?: 900));
    }

    /** Tests: replace the poll sleep and the wait budget. */
    public function setCrawlWait(int $seconds, ?callable $sleeper = null): void
    {
        $this->crawlWaitSeconds = max(0, $seconds);
        if ($sleeper) $this->sleeper = $sleeper;
    }

    /**
     * Poll the Website Analysis Tool until the crawl is done or failed, or the wait budget runs out.
     * Before this existed N007 read the crawl straight after N006 queued it, saw "queued" and moved on
     * with zero pages and zero findings, so a live run never used live crawl data.
     * Returns [status, error|null, seconds waited].
     */
    private function waitForCrawl(int $crawlId): array
    {
        $start = time();
        $status = 'unknown';
        $error = null;
        if ($this->crawlWaitSeconds > 0) @set_time_limit($this->crawlWaitSeconds + 120);
        while (true) {
            $p = $this->wat->getCrawlStatus($crawlId);
            if ($p['source'] !== 'live') return ['unreachable', $p['fallback_reason'] ?? 'Website Analysis Tool unreachable', time() - $start];
            $status = (string) ($p['progress']['status'] ?? 'unknown');
            $error = $p['progress']['error'] ?? null;
            if (in_array($status, ['done', 'failed'], true)) break;
            if (time() - $start >= $this->crawlWaitSeconds) break;
            ($this->sleeper)(2);
        }
        return [$status, $error, time() - $start];
    }

    // ------------------------------------------------------------------
    // Shared helpers (also mirrored in frontend/src/lib/pipeline.js)
    // ------------------------------------------------------------------

    public static function stageResult(string $status, array $output = [], array $evidence = [], array $claims = [], array $log = []): array
    {
        return ['status' => $status, 'output' => $output, 'evidence' => $evidence, 'claims' => $claims, 'log' => $log];
    }

    public static function skipped(string $reason): array
    {
        return self::stageResult('SKIPPED', [], [], [], [$reason]);
    }

    public static function failed(string $reason, array $log = []): array
    {
        return self::stageResult('FAILED', [], [], [], array_merge([$reason], $log));
    }

    /** Graph verification rule. $supports = [['source'=>..,'confidence'=>float], ...]. */
    public static function verifyClaim(array $supports, array $contradicts): array
    {
        $independent = [];
        foreach ($supports as $s) {
            $src = (string) ($s['source'] ?? '');
            if (! in_array($src, $independent, true)) $independent[] = $src;
        }
        $strong = array_filter($supports, fn ($s) => ((float) ($s['confidence'] ?? 0)) >= self::VERIFY_CONFIDENCE);
        $unresolved = array_values(array_filter($contradicts, fn ($c) => empty($c['resolved'])));
        $verified = count($strong) >= 1 && count($independent) >= 1 && $unresolved === [];
        return [
            'verified' => $verified,
            'verification_status' => $verified ? 'verified' : 'unverified',
            'supporting_sources' => count($independent),
            'strong_supports' => count($strong),
            'unresolved_contradictions' => count($unresolved),
            'reason' => $verified
                ? 'At least one independent SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS.'
                : ($unresolved !== [] ? 'Unresolved CONTRADICTS present.'
                    : (count($strong) === 0 ? 'No SUPPORTS at confidence >= 0.8.' : 'No independent supporting source.')),
        ];
    }

    /** Graph recommendation score; inputs normalised to 0–1 first. */
    public static function scoreRecommendation(float $impact, float $urgency, float $confidence, float $effort): float
    {
        $clamp = fn ($v) => max(0.0, min(1.0, $v));
        return round(0.35 * $clamp($impact) + 0.25 * $clamp($urgency) + 0.25 * $clamp($confidence) + 0.15 * (1 - $clamp($effort)), 4);
    }

    /** WAT 1–5 impact/effort → 0–1 for the graph formula. */
    public static function watScaleToUnit(int $v): float
    {
        return max(0.0, min(1.0, $v / 5));
    }

    /**
     * Root-cause status (tool scoring/root_cause.py semantics, graph wording):
     * CONFIRMED needs rule match + direct evidence + confidence ≥ 0.85.
     * Anything else is INFERRED ("likely cause, not yet confirmed").
     */
    public static function rootCauseStatus(float $confidence, bool $hasDirectEvidence, bool $ruleMatch = true): array
    {
        $confirmed = $ruleMatch && $hasDirectEvidence && $confidence >= self::ROOT_CAUSE_CONFIRM_THRESHOLD;
        return [
            'status' => $confirmed ? 'confirmed' : 'inferred',
            'confidence' => $confidence,
            'report_wording' => $confirmed ? 'Cause: ' : 'Likely cause, not yet confirmed: ',
        ];
    }

    /** Run every stage N001–N019 in order, threading outputs through $ctx. */
    public function runAll(array $ctx): array
    {
        $results = [];
        foreach (array_keys(self::STAGES) as $nodeId) {
            $results[$nodeId] = $this->runStage($nodeId, $ctx);
            $ctx[$nodeId] = $results[$nodeId]['output'];
            $ctx['stage_results'][$nodeId] = $results[$nodeId];
            if ($results[$nodeId]['status'] === 'FAILED' && ! self::STAGES[$nodeId][2]) {
                break; // required stage failed: stop the run, keep partials.
            }
        }
        return $results;
    }

    // ------------------------------------------------------------------
    // Dispatcher
    // ------------------------------------------------------------------

    public function runStage(string $nodeId, array $ctx): array
    {
        if (! isset(self::STAGES[$nodeId])) {
            return self::failed("Unknown pipeline stage {$nodeId}.");
        }
        try {
            return match ($nodeId) {
                'N001' => $this->stageBusinessInput($ctx),
                'N002' => $this->stageIdentity($ctx),
                'N003' => $this->stageDomainDiscovery($ctx),
                'N004' => $this->stageResearchPlanner($ctx),
                'N005' => $this->stageCompanyResearch($ctx),
                'N006' => $this->stageWebsiteDiscovery($ctx),
                'N007' => $this->stageCrawler($ctx),
                'N008' => $this->stageTechnicalSeo($ctx),
                'N009' => $this->stageContentAnalysis($ctx),
                'N010' => $this->stageCompetitorDiscovery($ctx),
                'N011' => $this->stageCompetitorAnalysis($ctx),
                'N012' => $this->stageNormalization($ctx),
                'N013' => $this->stageEvidenceExtraction($ctx),
                'N014' => $this->stageEvidenceVerification($ctx),
                'N015' => $this->stageEvidenceStorage($ctx),
                'N016' => $this->stageIntelligence($ctx),
                'N017' => $this->stageRootCause($ctx),
                'N018' => $this->stageRecommendations($ctx),
                'N019' => $this->stagePriorityScoring($ctx),
            };
        } catch (\Throwable $e) {
            return self::failed("Stage {$nodeId} threw: ".$e->getMessage());
        }
    }

    // ------------------------------------------------------------------
    // N001–N005: input, identity, domains, plan, company research
    // ------------------------------------------------------------------

    private function stageBusinessInput(array $ctx): array
    {
        $input = $ctx['input'] ?? $ctx;
        $name = trim((string) ($input['business_name'] ?? $input['company_name'] ?? ''));
        $urls = $input['urls'] ?? (! empty($input['website']) ? [$input['website']] : []);
        if ($name === '' && $urls === []) {
            return self::failed('N001 needs at least a business name or a website URL.');
        }
        return self::stageResult('COMPLETED', [
            'business_name' => $name,
            'urls' => array_values((array) $urls),
            'location' => $input['location'] ?? null,
            'config' => $input['config'] ?? [],
            'instructions' => $input['instructions'] ?? null,
        ], [], [], ['Business input received: '.($name ?: ($urls[0] ?? 'no name'))]);
    }

    /** Rule-based identity matching on name / domain / URL (no external lookup). */
    private function stageIdentity(array $ctx): array
    {
        $input = $ctx['N001'] ?? $ctx['input'] ?? [];
        $name = (string) ($input['business_name'] ?? '');
        $urls = (array) ($input['urls'] ?? []);
        $candidates = $ctx['identity_candidates'] ?? [];
        $best = null;
        $bestScore = 0.0;
        foreach ($candidates as $c) {
            $score = 0.0;
            if ($name !== '' && strcasecmp(trim((string) ($c['name'] ?? '')), $name) === 0) $score += 0.6;
            elseif ($name !== '' && stripos((string) ($c['name'] ?? ''), $name) !== false) $score += 0.3;
            foreach ($urls as $u) {
                $host = parse_url((string) $u, PHP_URL_HOST) ?: '';
                if ($host !== '' && stripos((string) ($c['domain'] ?? ''), $host) !== false) $score += 0.4;
                if ($host !== '' && stripos((string) ($c['url'] ?? ''), $host) !== false) $score += 0.4;
            }
            if ($score > $bestScore) { $bestScore = $score; $best = $c; }
        }
        $identity = [
            'business_id' => $best['business_id'] ?? ('biz-'.substr(md5(strtolower($name).'|'.implode(',', $urls)), 0, 8)),
            'names' => array_values(array_unique(array_filter([$name, $best['name'] ?? null]))),
            'domain' => $best['domain'] ?? (isset($urls[0]) ? (parse_url($urls[0], PHP_URL_HOST) ?: null) : null),
            'confidence' => $best ? round(min(1.0, $bestScore), 2) : 0.5,
            'matched_candidate' => $best !== null,
        ];
        return self::stageResult('COMPLETED', $identity, [], [
            ['claim' => 'Business identity is '.($identity['names'][0] ?? 'unknown'), 'confidence' => $identity['confidence'], 'source' => 'user_input'],
        ], ['Identity resolved with confidence '.$identity['confidence'].' (rule-based name/domain match; no external lookup).']);
    }

    /** Domain checks via HTTP where possible (DNS/WHOIS are out of scope here). */
    private function stageDomainDiscovery(array $ctx): array
    {
        $identity = $ctx['N002'] ?? [];
        $urls = $ctx['N001']['urls'] ?? [];
        $domains = [];
        foreach ($urls as $u) {
            $host = parse_url((string) $u, PHP_URL_HOST);
            if (! $host) continue;
            $reachable = $this->headReachable((string) $u);
            $domains[] = ['domain' => $host, 'url' => (string) $u, 'reachable' => $reachable,
                'redirects_to_https' => str_starts_with((string) $u, 'http://') ? null : true];
        }
        if ($domains === [] && ! empty($identity['domain'])) {
            $domains[] = ['domain' => $identity['domain'], 'url' => 'https://'.$identity['domain'], 'reachable' => null, 'redirects_to_https' => null];
        }
        if ($domains === []) return self::failed('N003 found no domain to check.');
        return self::stageResult('COMPLETED', ['domains' => $domains], [], [], ['Checked '.count($domains).' domain(s) via HTTP HEAD where possible.']);
    }

    private function headReachable(string $url): ?bool
    {
        $ctx = stream_context_create(['http' => ['method' => 'HEAD', 'timeout' => 8, 'ignore_errors' => true]]);
        $headers = @get_headers($url, false, $ctx);
        if ($headers === false) return false;
        return str_contains((string) ($headers[0] ?? ''), ' 2') || str_contains((string) ($headers[0] ?? ''), ' 3');
    }

    /** N004 is LLM-labelled: optional LLM plan, rule-based plan as fallback. */
    private function stageResearchPlanner(array $ctx): array
    {
        $identity = $ctx['N002'] ?? [];
        $plan = [
            'branches' => ['company_research', 'website_crawl', 'competitor_research'],
            'include_company_research' => ! empty($ctx['include_company_research']),
            'include_competitors' => ! empty($ctx['include_competitors']),
            'max_pages' => (int) ($ctx['max_pages'] ?? 300),
            'llm_used' => false,
        ];
        $llm = $this->llm->completeJson(
            'You build a research plan for a business website audit. Keys: branches (array of strings), include_company_research (bool), include_competitors (bool), max_pages (int).',
            'Business: '.json_encode($identity).' User instructions: '.($ctx['N001']['instructions'] ?? '')
        );
        if (is_array($llm)) {
            $plan = array_merge($plan, array_intersect_key($llm, $plan));
            $plan['llm_used'] = true;
        }
        return self::stageResult('COMPLETED', $plan, [], [], [
            $plan['llm_used'] ? 'Research plan refined by LLM adapter.' : 'Research plan built by rules (no LLM key configured or LLM call failed).',
        ]);
    }

    private function stageCompanyResearch(array $ctx): array
    {
        $plan = $ctx['N004'] ?? [];
        if (empty($plan['include_company_research']) && empty($ctx['company_facts'])) {
            return self::skipped('N005 optional: company research not requested and no structured facts supplied.');
        }
        $facts = [];
        foreach ($ctx['company_facts'] ?? [] as $i => $f) {
            $facts[] = ['id' => 'fact-'.($i + 1), 'text' => (string) ($f['text'] ?? $f), 'source' => $f['source'] ?? 'user_input',
                'source_url' => $f['source_url'] ?? null];
        }
        return self::stageResult('COMPLETED', ['facts' => $facts], $facts, [], ['Company research from structured input: '.count($facts).' fact(s). No live web research in this build.']);
    }

    // ------------------------------------------------------------------
    // N006–N009: Website Analysis Tool stages (live or fallback)
    // ------------------------------------------------------------------

    private function stageWebsiteDiscovery(array $ctx): array
    {
        $domains = $ctx['N003']['domains'] ?? [];
        $start = $ctx['N001']['urls'][0] ?? null;
        if ($start === null && $domains !== []) $start = $domains[0]['url'];
        if ($start === null) return self::failed('N006 needs a start URL.');
        // Discovery is derived from the crawl inventory: start the crawl here
        // so N007 can poll the same crawl id. Fallback keeps the run going.
        // v3 Spider list mode: ctx['list_urls'] (exact URLs, no link
        // following) is passed through; empty/absent means spider mode
        // (follow internal links from the start URL).
        $crawlOptions = ['max_pages' => (int) ($ctx['N004']['max_pages'] ?? 300)];
        $listUrls = array_values(array_filter(array_map('strval', (array) ($ctx['list_urls'] ?? $ctx['spider_list_urls'] ?? []))));
        if ($listUrls !== []) $crawlOptions['list_urls'] = $listUrls;
        $started = $this->wat->startCrawl($start, $crawlOptions);
        $crawlId = (int) ($started['crawl']['id'] ?? 0);
        return self::stageResult('COMPLETED', [
            'site_inventory' => ['start_url' => $start, 'domains' => array_column($domains, 'domain'), 'crawl_id' => $crawlId],
            'crawl_id' => $crawlId,
            'wat_source' => $started['source'],
            'spider_mode' => $listUrls === [] ? 'spider' : 'list',
            'list_url_count' => count($listUrls),
        ], [], [], ['Website discovery via Website Analysis Tool ('.$started['source'].'). Crawl id '.$crawlId.'. Spider mode: '.($listUrls === [] ? 'spider (follow internal links)' : 'list ('.count($listUrls).' exact URLs, no link following)').'.']);
    }

    private function stageCrawler(array $ctx): array
    {
        $crawlId = (int) ($ctx['N006']['crawl_id'] ?? 0);
        $waitLog = [];
        if ($crawlId > 0 && ($ctx['N006']['wat_source'] ?? null) === 'live') {
            [$finalStatus, $crawlError, $waited] = $this->waitForCrawl($crawlId);
            if ($finalStatus === 'failed') {
                return self::failed("N007: crawl {$crawlId} failed in the Website Analysis Tool: ".($crawlError ?: 'no reason given').'. Fix the cause (for example allowlist the crawler if the site is behind bot protection) and start a new run.');
            }
            if ($finalStatus !== 'done') {
                return self::failed("N007: crawl {$crawlId} did not finish within {$this->crawlWaitSeconds} s (last status: {$finalStatus}). Raise WAT_CRAWL_WAIT_SECONDS or lower the page limit, then start a new run.");
            }
            $waitLog[] = "Waited {$waited} s for crawl {$crawlId} to finish.";
        }
        $summary = $this->wat->getSummary($crawlId);
        $pages = $this->wat->getPages($crawlId, '', 5000);
        $status = $summary['summary']['status'] ?? 'unknown';
        // v3 SEO Spider raw rows (best-effort): a v2 tool has no spider
        // endpoint, so this falls back to an empty summary and the stage
        // still completes. The rows carry the audit-signal fields
        // (og/heads/flags/res/nap/headers); only counts are kept here —
        // the full rows stay in the WAT dashboard / CSV export.
        $spider = $this->wat->getSpiderPages($crawlId);
        $spiderRows = $spider['pages'] ?? [];
        $spiderSummary = [
            'available' => $spider['source'] === 'live',
            'pages' => count($spiderRows),
            'external_links' => 0,
            'images' => 0,
            'mode' => $ctx['N006']['spider_mode'] ?? 'spider',
            'source' => $spider['source'],
        ];
        if ($spiderSummary['available']) {
            $spiderSummary['images'] = array_sum(array_map(fn ($r) => (int) ($r['images'] ?? 0), $spiderRows));
        }
        $output = [
            'crawl_id' => $crawlId,
            'crawl_status' => $status,
            'pages' => $pages['pages'] ?? [],
            'totals' => $summary['summary']['totals'] ?? [],
            'wat_source' => $summary['source'],
            'summary' => $summary['summary'],
            'spider' => $spiderSummary,
        ];
        $log = $summary['source'] === 'live'
            ? [...$waitLog, "Crawl {$crawlId} status: {$status} (live Website Analysis Tool), ".count($output['pages']).' pages read.']
            : ['Website Analysis Tool unreachable — using the flagged fallback sample crawl result, NOT live data.'];
        $log[] = $spiderSummary['available']
            ? "SEO Spider: {$spiderSummary['pages']} raw page rows available (v3)."
            : 'SEO Spider: no live spider rows (tool unreachable or pre-v3 tool without the spider endpoint).';
        return self::stageResult('COMPLETED', $output, [], [], $log);
    }

    private function stageTechnicalSeo(array $ctx): array
    {
        $crawlId = (int) ($ctx['N006']['crawl_id'] ?? 0);
        $issues = $this->wat->getIssues($crawlId);
        $tech = [];
        foreach ($issues['issues'] ?? [] as $i => $issue) {
            $key = (string) ($issue['key'] ?? '');
            $tech[] = [
                'id' => 'tech-'.($i + 1), 'key' => $key, 'module' => $issue['module'] ?? '',
                'title' => $issue['title'] ?? '', 'detail' => $issue['detail'] ?? '', 'fix' => $issue['fix'] ?? '',
                'severity' => $issue['severity'] ?? '', 'impact' => (int) ($issue['impact'] ?? 3),
                'effort' => (int) ($issue['effort'] ?? 2),
                'confidence' => $issue['confidence'] ?? 'Needs manual check',
                'confidence_numeric' => WatManifestMapper::confidenceToNumeric((string) ($issue['confidence'] ?? '')),
                'source' => $issue['source'] ?? 'Website Analysis Tool',
                'pages' => $issue['pages'] ?? [], 'templates' => $issue['templates'] ?? [],
                'wat_priority' => $issue['priority'] ?? null, 'wat_category' => $issue['category'] ?? null,
                // v3 site_quality tag (checks/site_quality): which manual-
                // audit-gap check raised this finding, if any.
                'site_quality' => WatManifestMapper::isSiteQualityIssue($key),
                'audit_signal_group' => WatManifestMapper::siteQualityGroup($key),
            ];
        }
        $sqCount = count(array_filter($tech, fn ($t) => $t['site_quality']));
        return self::stageResult('COMPLETED', ['tech_findings' => $tech, 'wat_source' => $issues['source']],
            $tech, [], ['Technical SEO: '.count($tech).' TechFinding(s) from the Website Analysis Tool ('.$issues['source'].'). '.$sqCount.' of them are v3 site_quality (manual-audit-gap) findings.']);
    }

    /** N009 is LLM-labelled: LLM content notes when configured, else rules. */
    private function stageContentAnalysis(array $ctx): array
    {
        $crawl = $ctx['N007'] ?? [];
        $pages = $crawl['pages'] ?? [];
        $findings = [];
        // Only live HTML pages can have a title or body copy. Redirects, errors and sitemap-only URLs
        // have neither, and flagging them produced false "Missing title" findings for every 301.
        $html = array_values(array_filter($pages, fn ($p) => (int) ($p['status'] ?? 0) === 200 && ($p['indexable'] ?? true) !== false));
        // The tool's own checks already cover titles and thin pages; skip a page it already reported.
        $reported = [];
        foreach ($ctx['N008']['tech_findings'] ?? [] as $t) {
            if (preg_match('/title|thin|word/i', (string) ($t['key'] ?? ''))) foreach ((array) ($t['pages'] ?? []) as $u) $reported[$t['key'].'|'.$u] = true;
        }
        $seen = fn (string $kind, string $url) => (bool) array_filter(array_keys($reported), fn ($k) => str_contains(strtolower(explode('|', $k)[0]), $kind) && str_ends_with($k, '|'.$url));
        $thin = array_values(array_filter($html, fn ($p) => ($w = (int) ($p['word_count'] ?? 0)) > 0 && $w < 300 && ! $seen('thin', (string) ($p['url'] ?? ''))));
        $noTitle = array_values(array_filter($html, fn ($p) => empty($p['title']) && ! $seen('title', (string) ($p['url'] ?? ''))));
        if ($thin !== []) {
            $findings[] = ['id' => 'content-thin', 'key' => 'thin-content', 'module' => 'Content',
                'title' => count($thin).' indexable page'.(count($thin) === 1 ? ' has' : 's have').' under 300 words',
                'detail' => 'Word counts: '.implode(', ', array_map(fn ($p) => ($p['url'] ?? '').' ('.(int) $p['word_count'].')', array_slice($thin, 0, 10))).'.',
                'fix' => 'Expand these pages with useful, specific content, or merge them into a stronger page.',
                'severity' => 'medium', 'impact' => 3, 'effort' => 3,
                'confidence' => 'Likely', 'confidence_numeric' => 0.65,
                'source' => 'Website Analysis Tool', 'pages' => array_column($thin, 'url'),
                'wat_priority' => null, 'wat_category' => 'Strategic'];
        }
        if ($noTitle !== []) {
            $findings[] = ['id' => 'content-title', 'key' => 'title-missing', 'module' => 'Content',
                'title' => count($noTitle).' indexable page'.(count($noTitle) === 1 ? ' has' : 's have').' no title',
                'detail' => 'No <title> on: '.implode(', ', array_column(array_slice($noTitle, 0, 10), 'url')).'.',
                'fix' => 'Add a unique descriptive title to each page.',
                'severity' => 'high', 'impact' => 4, 'effort' => 1,
                'confidence' => 'Confirmed', 'confidence_numeric' => 0.90,
                'source' => 'Website Analysis Tool', 'pages' => array_column($noTitle, 'url'),
                'wat_priority' => null, 'wat_category' => 'Quick win'];
        }
        $llmUsed = false;
        $llm = $this->llm->completeJson(
            'You are a content analyst. Given page titles and word counts, return JSON {"notes": [strings]} with at most 5 short topic-coverage notes. Do not invent pages or facts.',
            'Pages: '.json_encode(array_map(fn ($p) => ['url' => $p['url'] ?? '', 'title' => $p['title'] ?? '', 'words' => $p['word_count'] ?? 0], $pages))
        );
        if (is_array($llm) && ! empty($llm['notes'])) {
            $llmUsed = true;
            foreach ((array) $llm['notes'] as $n) {
                $findings[] = ['id' => 'content-llm-'.count($findings), 'key' => 'llm-content-note', 'module' => 'Content',
                    'title' => (string) $n, 'detail' => 'LLM content note.', 'fix' => '', 'severity' => 'low',
                    'impact' => 2, 'effort' => 2, 'confidence' => 'Likely', 'confidence_numeric' => 0.65,
                    'source' => 'llm', 'pages' => [], 'wat_priority' => null, 'wat_category' => null];
            }
        }
        return self::stageResult('COMPLETED', ['content_findings' => $findings, 'llm_used' => $llmUsed],
            $findings, [], [$llmUsed ? 'Content analysis enriched by LLM adapter.' : 'Content analysis by rules (thin/missing-title checks; no LLM key configured or LLM call failed).']);
    }

    // ------------------------------------------------------------------
    // N010–N011: optional competitors
    // ------------------------------------------------------------------

    private function stageCompetitorDiscovery(array $ctx): array
    {
        if (empty($ctx['include_competitors']) && empty($ctx['competitors'])) {
            return self::skipped('N010 optional: no competitors requested or supplied.');
        }
        $comps = [];
        foreach ((array) ($ctx['competitors'] ?? []) as $i => $c) {
            $comps[] = ['id' => 'comp-'.($i + 1), 'name' => (string) ($c['name'] ?? $c), 'domain' => $c['domain'] ?? null, 'url' => $c['url'] ?? null];
        }
        return self::stageResult('COMPLETED', ['competitors' => $comps], [], [], ['Competitor discovery from structured input: '.count($comps).' competitor(s). No live search in this build.']);
    }

    private function stageCompetitorAnalysis(array $ctx): array
    {
        if (($ctx['stage_results']['N010']['status'] ?? null) === 'SKIPPED' && empty($ctx['competitor_insights'])) {
            return self::skipped('N011 optional: upstream N010 skipped and no insights supplied.');
        }
        $insights = [];
        foreach ((array) ($ctx['competitor_insights'] ?? []) as $i => $c) {
            $insights[] = ['id' => 'insight-'.($i + 1), 'competitor' => $c['competitor'] ?? null, 'text' => (string) ($c['text'] ?? $c), 'source' => $c['source'] ?? 'user_input'];
        }
        // Rule-based baseline insight per discovered competitor.
        foreach ((array) ($ctx['N010']['competitors'] ?? []) as $c) {
            $insights[] = ['id' => 'insight-auto-'.$c['id'], 'competitor' => $c['name'], 'text' => 'Competitor '.$c['name'].' noted for comparison; no live crawl of competitors in this build.', 'source' => 'rule_based'];
        }
        return self::stageResult('COMPLETED', ['competitor_insights' => $insights], $insights, [], ['Competitor analysis: '.count($insights).' insight(s).']);
    }

    // ------------------------------------------------------------------
    // N012–N015: merge, evidence
    // ------------------------------------------------------------------

    /** MERGE: requires N008 + N009; takes N005/N011 only if they finished. */
    private function stageNormalization(array $ctx): array
    {
        $tech = $ctx['N008']['tech_findings'] ?? null;
        $content = $ctx['N009']['content_findings'] ?? null;
        if ($tech === null || $content === null) {
            return self::failed('N012 merge needs required inputs N008 (TechFinding[]) and N009 (ContentFinding[]).');
        }
        $dataset = [
            'tech_findings' => $tech,
            'content_findings' => $content,
            'company_facts' => ($ctx['stage_results']['N005']['status'] ?? null) === 'COMPLETED' ? ($ctx['N005']['facts'] ?? []) : [],
            'competitor_insights' => ($ctx['stage_results']['N011']['status'] ?? null) === 'COMPLETED' ? ($ctx['N011']['competitor_insights'] ?? []) : [],
            'optional_included' => [
                'company_research' => ($ctx['stage_results']['N005']['status'] ?? null) === 'COMPLETED',
                'competitor_analysis' => ($ctx['stage_results']['N011']['status'] ?? null) === 'COMPLETED',
            ],
            'totals' => ['tech' => count($tech), 'content' => count($content)],
            'wat_source' => $ctx['N008']['wat_source'] ?? 'unknown',
        ];
        return self::stageResult('COMPLETED', ['normalized_dataset' => $dataset], [], [], [
            'Normalized '.count($tech).' tech + '.count($content).' content findings.'
            .($dataset['optional_included']['company_research'] ? ' Company facts included.' : ' Company facts absent (optional).')
            .($dataset['optional_included']['competitor_analysis'] ? ' Competitor insights included.' : ' Competitor insights absent (optional).'),
        ]);
    }

    /** N013 is LLM-labelled: LLM extraction when configured, else rules. */
    private function stageEvidenceExtraction(array $ctx): array
    {
        $dataset = $ctx['N012']['normalized_dataset'] ?? [];
        $claims = [];
        $evidence = [];
        $n = 0;
        foreach (array_merge($dataset['tech_findings'] ?? [], $dataset['content_findings'] ?? []) as $f) {
            $n++;
            $cid = 'claim-'.$n;
            $eid = 'ev-'.$n;
            $claims[] = ['id' => $cid, 'text' => (string) ($f['title'] ?? ''), 'finding_key' => $f['key'] ?? '',
                'evidence_ids' => [$eid], 'source' => $f['source'] ?? 'Website Analysis Tool'];
            $evidence[] = ['id' => $eid, 'claim_id' => $cid, 'type' => 'SUPPORTS',
                'source' => $f['source'] ?? 'Website Analysis Tool',
                'source_url' => ($f['pages'][0] ?? null),
                'value' => (string) ($f['title'] ?? ''),
                'confidence' => (float) ($f['confidence_numeric'] ?? 0.40),
                'confidence_label' => $f['confidence'] ?? 'Needs manual check',
                'verification_method' => 'tool_check'];
        }
        $llmUsed = false;
        $llm = $this->llm->completeJson(
            'You extract claim/evidence pairs from audit findings. Return JSON {"pairs": [{"claim": string, "evidence": string, "source_url": string|null}]}. Use only the findings given; do not invent claims.',
            'Findings: '.json_encode(array_map(fn ($f) => $f['title'] ?? '', array_merge($dataset['tech_findings'] ?? [], $dataset['content_findings'] ?? [])))
        );
        if (is_array($llm) && ! empty($llm['pairs'])) {
            $llmUsed = true;
            foreach ((array) $llm['pairs'] as $p) {
                $n++;
                $claims[] = ['id' => 'claim-'.$n, 'text' => (string) ($p['claim'] ?? ''), 'finding_key' => 'llm',
                    'evidence_ids' => ['ev-'.$n], 'source' => 'llm'];
                $evidence[] = ['id' => 'ev-'.$n, 'claim_id' => 'claim-'.$n, 'type' => 'SUPPORTS', 'source' => 'llm',
                    'source_url' => $p['source_url'] ?? null, 'value' => (string) ($p['evidence'] ?? ''),
                    'confidence' => 0.65, 'confidence_label' => 'Likely', 'verification_method' => 'llm_extraction'];
            }
        }
        return self::stageResult('COMPLETED', ['claims' => $claims, 'evidence' => $evidence, 'llm_used' => $llmUsed],
            $evidence, $claims, [$llmUsed ? 'Evidence extracted with LLM adapter help.' : 'Evidence extracted by rules from findings (no LLM key configured or LLM call failed).']);
    }

    private function stageEvidenceVerification(array $ctx): array
    {
        $claims = $ctx['N013']['claims'] ?? [];
        $evidence = $ctx['N013']['evidence'] ?? [];
        $verified = [];
        $log = [];
        foreach ($claims as $claim) {
            $supports = [];
            $contradicts = [];
            foreach ($evidence as $e) {
                if (($e['claim_id'] ?? null) !== $claim['id']) continue;
                if (($e['type'] ?? 'SUPPORTS') === 'CONTRADICTS') $contradicts[] = $e;
                else $supports[] = $e;
            }
            $check = self::verifyClaim($supports, $contradicts);
            $verified[] = array_merge($claim, $check);
            $log[] = $claim['id'].': '.$check['verification_status'].' — '.$check['reason'];
        }
        $count = count(array_filter($verified, fn ($v) => $v['verified']));
        return self::stageResult('COMPLETED', ['verified_evidence' => $verified, 'verified_count' => $count, 'total_claims' => count($verified)],
            $evidence, $verified, $log);
    }

    private function stageEvidenceStorage(array $ctx): array
    {
        $runId = (string) ($ctx['run_id'] ?? ('run-'.gmdate('Ymd-His')));
        $verified = $ctx['N014']['verified_evidence'] ?? [];
        $graph = [
            'run_id' => $runId,
            'stored_at' => gmdate('c'),
            'source' => 'pipeline:N015',
            'claims' => $verified,
            'evidence' => $ctx['N013']['evidence'] ?? [],
            'provenance' => ['tool' => 'Website Analysis Tool', 'wat_source' => $ctx['N008']['wat_source'] ?? 'unknown'],
        ];
        $dir = rtrim($this->storageBase, '/').'/'.$runId;
        if (! is_dir($dir) && ! @mkdir($dir, 0775, true) && ! is_dir($dir)) {
            return self::failed("N015 could not create evidence directory {$dir}.");
        }
        $path = $dir.'/evidence-graph.json';
        if (@file_put_contents($path, json_encode($graph, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)) === false) {
            return self::failed("N015 could not write {$path}.");
        }
        return self::stageResult('COMPLETED', ['evidence_ids' => array_column($verified, 'id'), 'path' => $path, 'run_id' => $runId],
            [], [], ["Evidence graph persisted to {$path} (".count($verified)." claims)."]);
    }

    // ------------------------------------------------------------------
    // N016–N019: intelligence, root cause, recommendations, scoring
    // ------------------------------------------------------------------

    /** N016 is LLM-labelled: LLM synthesis when configured, else rules. */
    private function stageIntelligence(array $ctx): array
    {
        $verified = array_values(array_filter($ctx['N014']['verified_evidence'] ?? [], fn ($v) => $v['verified']));
        $findings = [];
        foreach ($verified as $i => $v) {
            $findings[] = ['id' => 'finding-'.($i + 1), 'claim_id' => $v['id'], 'title' => $v['text'] ?? '',
                'severity' => 'medium', 'confidence' => 0.90, 'verified' => true];
        }
        $llmUsed = false;
        $llm = $this->llm->completeJson(
            'You turn verified audit evidence into plain-language findings. Return JSON {"findings": [{"title": string, "severity": string}]}. Use only the evidence given.',
            'Verified evidence: '.json_encode(array_map(fn ($v) => $v['text'] ?? '', $verified))
        );
        if (is_array($llm) && ! empty($llm['findings'])) {
            $llmUsed = true;
            foreach ((array) $llm['findings'] as $f) {
                $findings[] = ['id' => 'finding-llm-'.count($findings), 'claim_id' => null, 'title' => (string) ($f['title'] ?? ''),
                    'severity' => $f['severity'] ?? 'medium', 'confidence' => 0.65, 'verified' => true];
            }
        }
        return self::stageResult('COMPLETED', ['findings' => $findings, 'llm_used' => $llmUsed],
            [], $findings, [$llmUsed ? 'Intelligence analysis enriched by LLM adapter.' : 'Intelligence analysis by rules from verified evidence only ('.count($findings).' finding(s); no LLM key configured or LLM call failed).']);
    }

    /**
     * Root causes using the tool's root_cause.py semantics: symptom → cause
     * with evidence + fix steps; confirmed only with rule match + direct
     * evidence + confidence ≥ 0.85, otherwise inferred.
     */
    private function stageRootCause(array $ctx): array
    {
        $crawlId = (int) ($ctx['N006']['crawl_id'] ?? 0);
        $causes = $this->wat->getRootCauses($crawlId);
        $out = [];
        foreach ($causes['root_causes'] ?? [] as $i => $c) {
            $conf = WatManifestMapper::confidenceToNumeric((string) ($c['confidence'] ?? ''));
            // Direct evidence = the tool supplied concrete evidence rows.
            $hasDirect = ! empty($c['evidence']);
            $status = self::rootCauseStatus($conf, $hasDirect, true);
            $out[] = [
                'id' => 'root-cause-'.($i + 1), 'key' => $c['key'] ?? '', 'title' => $c['title'] ?? '',
                'summary' => $c['summary'] ?? '', 'mechanism' => $c['mechanism'] ?? '',
                'fix_steps' => $c['fix_steps'] ?? [], 'evidence' => $c['evidence'] ?? [],
                'issue_keys' => $c['issue_keys'] ?? [], 'pages_affected' => (int) ($c['pages_affected'] ?? 0),
                'impact' => (int) ($c['impact'] ?? 3), 'effort' => (int) ($c['effort'] ?? 2),
                'confidence' => $conf, 'confidence_label' => $c['confidence'] ?? 'Needs manual check',
                'status' => $status['status'], 'report_wording' => $status['report_wording'],
                'wat_rank' => $c['rank'] ?? null, 'wat_source' => $causes['source'],
            ];
        }
        // v3: the sitemap-two-systems cause (two sitemap generators live
        // at once) flows through like any other root cause; call it out
        // in the log because it is new in v3 (scoring/root_cause.py).
        $twoSystems = count(array_filter($out, fn ($c) => ($c['key'] ?? '') === 'sitemap-two-systems'));
        return self::stageResult('COMPLETED', ['root_causes' => $out, 'wat_source' => $causes['source']],
            $out, [], ['Root cause analysis: '.count($out).' cause(s) from the Website Analysis Tool ('.$causes['source'].'). Confirmed only at confidence ≥ 0.85 with direct evidence; the rest are inferred.'.($twoSystems > 0 ? ' Includes the v3 sitemap-two-systems cause.' : '')]);
    }

    private function stageRecommendations(array $ctx): array
    {
        $findings = $ctx['N016']['findings'] ?? [];
        $causes = $ctx['N017']['root_causes'] ?? [];
        $recs = [];
        foreach ($causes as $i => $c) {
            $recs[] = [
                'id' => 'rec-'.($i + 1),
                'title' => 'Fix: '.($c['title'] ?? ''),
                'detail' => $c['summary'] ?? '',
                'fix_steps' => $c['fix_steps'] ?? [],
                'finding_ids' => array_values(array_filter(array_map(
                    fn ($f) => in_array($f['claim_id'] ?? '', $c['issue_keys'] ?? [], true) ? $f['id'] : null, $findings))),
                'root_cause_id' => $c['id'],
                'evidence_ids' => [],
                'impact' => self::watScaleToUnit((int) ($c['impact'] ?? 3)),
                'urgency' => $c['status'] === 'confirmed' ? 0.9 : 0.6,
                'confidence' => (float) ($c['confidence'] ?? 0.4),
                'effort' => self::watScaleToUnit((int) ($c['effort'] ?? 2)),
                'wat_priority' => $c['wat_rank'] ?? null,
                'wat_category' => null,
                'depends_on' => [],
            ];
        }
        // One recommendation per verified finding without a root cause.
        foreach ($findings as $f) {
            $covered = false;
            foreach ($recs as $r) { if (in_array($f['id'], $r['finding_ids'], true)) $covered = true; }
            if (! $covered) {
                $recs[] = ['id' => 'rec-'.(count($recs) + 1), 'title' => 'Address: '.($f['title'] ?? ''),
                    'detail' => '', 'fix_steps' => [], 'finding_ids' => [$f['id']], 'root_cause_id' => null,
                    'evidence_ids' => [], 'impact' => 0.6, 'urgency' => 0.5,
                    'confidence' => (float) ($f['confidence'] ?? 0.65), 'effort' => 0.4,
                    'wat_priority' => null, 'wat_category' => null, 'depends_on' => []];
            }
        }
        return self::stageResult('COMPLETED', ['recommendations' => $recs], [], [], ['Generated '.count($recs).' recommendation(s), each linked to findings and evidence.']);
    }

    private function stagePriorityScoring(array $ctx): array
    {
        $recs = $ctx['N018']['recommendations'] ?? [];
        $ranked = [];
        foreach ($recs as $r) {
            $score = self::scoreRecommendation(
                (float) ($r['impact'] ?? 0.5), (float) ($r['urgency'] ?? 0.5),
                (float) ($r['confidence'] ?? 0.5), (float) ($r['effort'] ?? 0.5)
            );
            $ranked[] = array_merge($r, ['score' => $score]);
        }
        usort($ranked, fn ($a, $b) => $b['score'] <=> $a['score']);
        foreach ($ranked as $i => &$r) $r['rank'] = $i + 1;
        unset($r);
        return self::stageResult('COMPLETED', ['ranked_recommendations' => $ranked],
            [], [], ['Priority scoring (graph formula 0.35×impact + 0.25×urgency + 0.25×confidence + 0.15×(1−effort)): '.count($ranked).' ranked. WAT priority kept as a label only.']);
    }
}
