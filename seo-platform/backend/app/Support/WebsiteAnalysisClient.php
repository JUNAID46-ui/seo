<?php

namespace App\Support;

/**
 * HTTP client for the REAL Website Analysis Tool (Python FastAPI service).
 *
 * The tool lives outside this repo at
 * ~/workspace/paperform/website-analysis-tool/website-analysis-tool/
 * (FastAPI + Celery/Redis + PostgreSQL, httpx + Playwright crawler).
 * This class does NOT re-implement its crawler, checks, scoring or PDF
 * report — it calls the tool's REST API and maps the results.
 *
 * WAT v3 (wired here, tool tree copied in after testing): SEO Spider
 * (GET /api/crawls/{id}/spider/* + POST .../spider/custom), site_quality
 * checks (checks/site_quality — sitemap systems, leaked shortcodes,
 * heading hygiene, Open Graph/brand, alt quality, URL hygiene, local
 * NAP, development, security headers, GEO/AI-search readiness), audit
 * signals (new Page columns og/heads/flags/res/nap/headers + page_html
 * compressed-HTML store, migration deaac81a81d0; verification re-checks
 * now run up to 6 in parallel, capped at 500 URLs; root_cause.py adds
 * the sitemap-two-systems cause), and the designed PDF
 * (GET /api/crawls/{id}/report-designed.pdf + /api/pdf-studio/options),
 * which the tool renders by calling a Paperform service over HTTP
 * (PAPERFORM_URL). In the merged platform that Paperform is the
 * platform's own paperform-api on host 8000 — NOT the tool's bundled
 * pdf-studio/ copy, which is excluded from the platform copy.
 *
 * Base URL comes from env WAT_API_URL (default http://localhost:8000).
 * No API key is needed for the tool itself; the Google keys the tool uses
 * (PSI_API_KEY, GSC_SERVICE_ACCOUNT) live in the tool's own .env, never
 * here and never hardcoded.
 *
 * Legal protection: POST /api/crawls REQUIRES confirm_permission: true.
 * Every startCrawl() call sends it — a crawl must only be started for a
 * site the business owns or has the owner's permission to audit.
 *
 * Unreachable service: every method returns a clearly-flagged fallback
 * result with source: 'fallback' (built from the structured input or a
 * small built-in sample crawl result). Fallback data is NEVER presented
 * as live crawl data.
 *
 * Pure PHP (stream-context HTTP, no Laravel facades) so it is unit-testable
 * without a booted app. Pass a custom $fetcher callable in tests:
 *   fn (string $method, string $url, ?array $body): array{status:int, body:mixed, raw:string}
 */
final class WebsiteAnalysisClient
{
    public const DEFAULT_BASE_URL = 'http://localhost:8000';

    /** @var callable(string,string,?array):array */
    private $fetcher;

    private string $baseUrl;

    public function __construct(?string $baseUrl = null, ?callable $fetcher = null)
    {
        $raw = $baseUrl ?? (string) (getenv('WAT_API_URL') ?: self::DEFAULT_BASE_URL);
        $this->baseUrl = rtrim($raw, '/');
        $this->fetcher = $fetcher ?? [$this, 'httpFetch'];
    }

    public function baseUrl(): string
    {
        return $this->baseUrl;
    }

    /**
     * POST /api/crawls — always sends confirm_permission: true.
     * $options mirrors the tool's CrawlIn model (max_pages, render_count,
     * psi_pages, gsc_inspect, respect_robots, rendering, client_name.
     * v3: pass list_urls for Spider LIST mode - the tool crawls exactly
     * those URLs and follows no links (spider mode, the default, follows
     * internal links from the start URL). See startSpiderCrawl().
     * Returns ['source' => 'live'|'fallback', 'crawl' => array].
     */
    public function startCrawl(string $url, array $options = []): array
    {
        $body = array_merge([
            'url' => $url,
            'max_pages' => 300,
            'render_count' => 10,
            'psi_pages' => 3,
            'gsc_inspect' => 30,
            'respect_robots' => true,
            'confirm_permission' => true, // REQUIRED by the tool; never omit.
        ], $options);
        $body['confirm_permission'] = true; // options must not override this.

        $res = $this->request('POST', '/api/crawls', $body);
        if ($res['ok']) {
            return ['source' => 'live', 'crawl' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'crawl' => self::sampleCrawl($url)];
    }

    /**
     * Spider / list-mode crawl (v3 CrawlIn.list_urls).
     * $listUrls empty => spider mode: follow internal links from $url.
     * $listUrls given => list mode: fetch exactly those URLs, follow no
     * links. confirm_permission: true is forced by startCrawl().
     */
    public function startSpiderCrawl(string $url, array $listUrls = [], array $options = []): array
    {
        if ($listUrls !== []) $options['list_urls'] = array_values($listUrls);
        $options['spider_mode'] = $listUrls === [] ? 'spider' : 'list';
        return $this->startCrawl($url, $options);
    }

    /** GET /api/crawls/{id}/progress?since=n */
    public function getCrawlStatus(int $crawlId, int $since = 0): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/progress?since={$since}");
        if ($res['ok']) {
            return ['source' => 'live', 'progress' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'progress' => ['status' => 'unknown', 'error' => $res['error'], 'lines' => [], 'next' => 0]];
    }

    public function getProgress(int $crawlId, int $since = 0): array
    {
        return $this->getCrawlStatus($crawlId, $since);
    }

    /** GET /api/crawls/{id} — summary, totals, templates, PSI, GSC, diff. */
    public function getSummary(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}");
        if ($res['ok']) {
            return ['source' => 'live', 'summary' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'summary' => self::sampleSummary($crawlId)];
    }

    /** GET /api/crawls/{id}/issues?category=&module= — prioritized issues. */
    public function getIssues(int $crawlId, ?string $category = null, ?string $module = null): array
    {
        $q = [];
        if ($category !== null) $q['category'] = $category;
        if ($module !== null) $q['module'] = $module;
        $suffix = $q ? '?'.http_build_query($q) : '';
        $res = $this->request('GET', "/api/crawls/{$crawlId}/issues{$suffix}");
        if ($res['ok']) {
            return ['source' => 'live', 'issues' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'issues' => self::sampleIssues()];
    }

    /** GET /api/crawls/{id}/pages?q=&limit=&offset= */
    public function getPages(int $crawlId, string $q = '', int $limit = 200, int $offset = 0): array
    {
        $suffix = '?'.http_build_query(['q' => $q, 'limit' => $limit, 'offset' => $offset]);
        $res = $this->request('GET', "/api/crawls/{$crawlId}/pages{$suffix}");
        if ($res['ok']) {
            return ['source' => 'live', 'pages' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'pages' => self::samplePages()];
    }

    /** GET /api/crawls/{id}/root-causes — root causes with evidence + fix steps. */
    public function getRootCauses(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/root-causes");
        if ($res['ok']) {
            return ['source' => 'live', 'root_causes' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'root_causes' => self::sampleRootCauses()];
    }

    /** GET /api/crawls/{id}/report.pdf — raw PDF bytes (or fallback marker). */
    public function getReportPdf(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/report.pdf");
        if ($res['ok']) {
            return ['source' => 'live', 'pdf' => $res['raw'], 'content_type' => 'application/pdf'];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'pdf' => null,
            'note' => 'No live PDF: the Website Analysis Tool service is unreachable. Use the Paperform renderer instead.'];
    }

    /** GET /api/crawls/{id}/report.html */
    public function getReportHtml(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/report.html");
        if ($res['ok']) {
            return ['source' => 'live', 'html' => $res['raw']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'html' => null];
    }

    /** GET /api/crawls/{id}/tasks.csv — developer task list CSV text. */
    public function getTasksCsv(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/tasks.csv");
        if ($res['ok']) {
            return ['source' => 'live', 'csv' => $res['raw']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'],
            'csv' => "title,category,priority,fix\nFallback task — live crawl unavailable,Review the site manually,,\n"];
    }

    // ------------------------------------------------------------------
    // SEO Spider (v3: api/spider.py) — raw per-URL data, no re-fetch.
    // Custom search/extraction run over the zlib-compressed HTML stored
    // during the crawl (page_html table), so no page is fetched again.
    // ------------------------------------------------------------------

    /** GET /api/crawls/{id}/spider/pages — one raw row per crawled URL (~20 tabs' fields). */
    public function getSpiderPages(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/spider/pages");
        if ($res['ok']) {
            return ['source' => 'live', 'pages' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'pages' => self::sampleSpiderPages()];
    }

    /** GET /api/crawls/{id}/spider/external — external links with status, anchors, nofollow. */
    public function getSpiderExternal(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/spider/external");
        if ($res['ok']) {
            return ['source' => 'live', 'external' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'external' => []];
    }

    /** GET /api/crawls/{id}/spider/images — images aggregated across pages (alt, size, lazy). */
    public function getSpiderImages(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/spider/images");
        if ($res['ok']) {
            return ['source' => 'live', 'images' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'images' => []];
    }

    /** GET /api/crawls/{id}/spider/sitemaps — sitemap URLs + files (status, indexable, linked). */
    public function getSpiderSitemaps(int $crawlId): array
    {
        $res = $this->request('GET', "/api/crawls/{$crawlId}/spider/sitemaps");
        if ($res['ok']) {
            return ['source' => 'live', 'sitemaps' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'sitemaps' => ['urls' => [], 'files' => []]];
    }

    /**
     * POST /api/crawls/{id}/spider/custom — Custom Search / Custom Extraction.
     * $kind 'search'|'extract'; $mode 'contains'|'not_contains'|'regex'|'css'|'xpath';
     * $scope 'html'|'text'; $attribute for extraction (e.g. 'content', 'href').
     */
    public function customSpiderSearch(int $crawlId, string $query, string $mode = 'contains', string $kind = 'search', string $scope = 'html', ?string $attribute = null): array
    {
        $body = ['kind' => $kind, 'mode' => $mode, 'query' => $query, 'scope' => $scope];
        if ($attribute !== null) $body['attribute'] = $attribute;
        $res = $this->request('POST', "/api/crawls/{$crawlId}/spider/custom", $body);
        if ($res['ok']) {
            return ['source' => 'live', 'results' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'results' => []];
    }

    // ------------------------------------------------------------------
    // Designed PDF (v3: reports/paperform.py via /api/pdf-studio/options
    // and /api/crawls/{id}/report-designed.pdf). The tool renders it by
    // POSTing crawl data to a Paperform service over HTTP (PAPERFORM_URL);
    // in the merged platform that is the platform's own Paperform API
    // (host 8000, http://paperform-api in compose) — never the tool's
    // bundled pdf-studio/ copy, which is excluded from the platform copy.
    // ------------------------------------------------------------------

    /** GET /api/pdf-studio/options — templates, cover styles, typography, chart palettes, paper. */
    public function getPdfStudioOptions(): array
    {
        $res = $this->request('GET', '/api/pdf-studio/options');
        if ($res['ok']) {
            return ['source' => 'live', 'options' => $res['body']];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'options' => null,
            'note' => 'Designed-PDF options unavailable: the Website Analysis Tool (or its Paperform service) is unreachable.'];
    }

    /**
     * GET /api/crawls/{id}/report-designed.pdf — designed PDF bytes.
     * $options: template_id, cover_style, accent, typography,
     * chart_palette, status, paper, company, author. NOTE: chart_palette
     * here is the WAT report's own choice; the platform manifest keeps
     * the fixed STANDARD_CHART_COLORS for its own charts.
     */
    public function getDesignedReportPdf(int $crawlId, array $options = []): array
    {
        $params = array_merge([
            'template_id' => 'northstar', 'cover_style' => 'template', 'accent' => '#1F4BD8',
            'typography' => 'Modern Sans', 'chart_palette' => 'brand', 'status' => 'none', 'paper' => 'A4',
        ], $options);
        $suffix = '?'.http_build_query($params);
        $res = $this->request('GET', "/api/crawls/{$crawlId}/report-designed.pdf{$suffix}");
        if ($res['ok']) {
            return ['source' => 'live', 'pdf' => $res['raw'], 'content_type' => 'application/pdf', 'options' => $params];
        }
        return ['source' => 'fallback', 'fallback_reason' => $res['error'], 'pdf' => null, 'options' => $params,
            'note' => 'No live designed PDF: the Website Analysis Tool service (or its Paperform service) is unreachable, or the crawl has not finished. Use the Paperform renderer instead.'];
    }

    /** GET /api/health — true when the service answers. */
    public function isReachable(): bool
    {
        $res = $this->request('GET', '/api/health');
        return $res['ok'];
    }

    // ------------------------------------------------------------------
    // HTTP plumbing
    // ------------------------------------------------------------------

    /** @return array{ok:bool, status:int, body:mixed, raw:string, error:?string} */
    private function request(string $method, string $path, ?array $body = null): array
    {
        try {
            $res = ($this->fetcher)($method, $this->baseUrl.$path, $body);
            $status = (int) ($res['status'] ?? 0);
            $ok = $status >= 200 && $status < 300;
            return [
                'ok' => $ok,
                'status' => $status,
                'body' => $res['body'] ?? null,
                'raw' => (string) ($res['raw'] ?? ''),
                'error' => $ok ? null : ('Website Analysis Tool returned HTTP '.$status.' for '.$method.' '.$path),
            ];
        } catch (\Throwable $e) {
            return ['ok' => false, 'status' => 0, 'body' => null, 'raw' => '',
                'error' => 'Website Analysis Tool unreachable at '.$this->baseUrl.': '.$e->getMessage()];
        }
    }

    /** Default fetcher: stream-context HTTP, 15s connect / 60s total timeout. */
    private function httpFetch(string $method, string $url, ?array $body = null): array
    {
        $headers = ['Accept: application/json'];
        $content = null;
        if ($body !== null) {
            $content = json_encode($body);
            $headers[] = 'Content-Type: application/json';
        }
        $ctx = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $headers),
            'content' => $content,
            'timeout' => 60,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($url, false, $ctx);
        if ($raw === false) {
            throw new \RuntimeException('Connection failed (service down or DNS/connection refused).');
        }
        $status = 0;
        foreach ($http_response_header ?? [] as $h) {
            if (preg_match('#^HTTP/\S+\s+(\d+)#', $h, $m)) $status = (int) $m[1];
        }
        $decoded = json_decode($raw, true);
        return ['status' => $status, 'body' => $decoded ?? $raw, 'raw' => $raw];
    }

    // ------------------------------------------------------------------
    // Built-in fallback sample (clearly labelled, never live data)
    // ------------------------------------------------------------------

    public static function sampleCrawl(string $url = 'https://example.com'): array
    {
        return [
            'id' => 0, 'site_id' => 0, 'status' => 'fallback',
            'source' => 'fallback',
            'note' => 'Sample crawl result: the Website Analysis Tool service was unreachable, so no live crawl ran.',
            'site' => ['domain' => parse_url($url, PHP_URL_HOST) ?: $url, 'start_url' => $url],
        ];
    }

    public static function sampleSummary(int $crawlId = 0): array
    {
        return [
            'id' => $crawlId, 'status' => 'fallback', 'source' => 'fallback',
            'note' => 'Sample summary: the Website Analysis Tool service was unreachable, so no live crawl ran.',
            'site' => ['domain' => 'example.com', 'start_url' => 'https://example.com'],
            'totals' => ['crawled' => 12, 'indexable' => 10, 'redirects' => 1, 'errors' => 1, 'sitemap' => 12, 'templates' => 3],
            'templates' => [
                ['id' => 1, 'name' => 'Homepage', 'pattern' => '/', 'page_count' => 1, 'sample_url' => 'https://example.com/'],
                ['id' => 2, 'name' => '/services/ pages', 'pattern' => '/services/*', 'page_count' => 6, 'sample_url' => 'https://example.com/services/'],
            ],
            'psi' => [], 'gsc' => null, 'diff' => null,
            'stats' => ['health' => 82, 'counts' => ['Critical' => 0, 'Quick win' => 2, 'Strategic' => 1, 'Nice to have' => 1], 'root_causes' => 2],
        ];
    }

    /** Sample issues in the tool's Issue shape (see db/models.py Issue). */
    public static function sampleIssues(): array
    {
        return [
            ['id' => 1, 'key' => 'title-missing', 'module' => 'On-page', 'title' => '2 pages have no title',
                'detail' => 'Pages without a <title> cannot rank properly.', 'fix' => 'Add a unique descriptive title to each page.',
                'severity' => 'high', 'impact' => 4, 'effort' => 1, 'confidence' => 'Confirmed', 'source' => 'Crawler',
                'pages' => ['https://example.com/services/a', 'https://example.com/services/b'],
                'templates' => ['all' => [], 'fix' => []], 'evidence' => [], 'priority' => 12.0, 'category' => 'Quick win'],
            ['id' => 2, 'key' => 'broken-internal', 'module' => 'On-page', 'title' => '1 broken internal link',
                'detail' => 'A link points to a page that returns 404.', 'fix' => 'Update or remove the link.',
                'severity' => 'medium', 'impact' => 3, 'effort' => 1, 'confidence' => 'Confirmed', 'source' => 'Crawler',
                'pages' => ['https://example.com/old-page'],
                'templates' => ['all' => [], 'fix' => []], 'evidence' => [], 'priority' => 7.5, 'category' => 'Quick win'],
            ['id' => 3, 'key' => 'slow-ttfb', 'module' => 'Performance', 'title' => 'Slow server response on 3 pages',
                'detail' => 'Median response over 800 ms.', 'fix' => 'Enable full page caching.',
                'severity' => 'medium', 'impact' => 3, 'effort' => 3, 'confidence' => 'Likely', 'source' => 'Crawler',
                'pages' => ['https://example.com/services/a'],
                'templates' => ['all' => [], 'fix' => []], 'evidence' => [], 'priority' => 3.1, 'category' => 'Strategic'],
        ];
    }

    public static function samplePages(): array
    {
        return [
            ['url' => 'https://example.com/', 'status' => 200, 'depth' => 0, 'inlinks' => 11, 'outlinks' => 8,
                'word_count' => 640, 'title' => 'Example — Home', 'title_len' => 14, 'meta_len' => 120,
                'h1_count' => 1, 'canonical' => 'self', 'indexable' => true, 'response_ms' => 320, 'source' => 'crawl', 'template' => 'Homepage'],
            ['url' => 'https://example.com/services/a', 'status' => 200, 'depth' => 1, 'inlinks' => 3, 'outlinks' => 4,
                'word_count' => 210, 'title' => '', 'title_len' => 0, 'meta_len' => 0,
                'h1_count' => 1, 'canonical' => 'self', 'indexable' => true, 'response_ms' => 940, 'source' => 'crawl', 'template' => '/services/ pages'],
        ];
    }

    /** Sample spider page rows (api/spider.py page_row shape, audit-signal fields included). */
    public static function sampleSpiderPages(): array
    {
        return [
            ['url' => 'https://example.com/', 'status' => 200, 'content_type' => 'text/html', 'source' => 'crawl',
                'indexable' => true, 'depth' => 0, 'inlinks' => 11, 'outlinks' => 8, 'template' => 'Homepage',
                'response_ms' => 320, 'title' => 'Example — Home', 'title_len' => 14, 'meta' => '', 'meta_len' => 0,
                'h1' => ['Example'], 'h1_count' => 1, 'h2_count' => 2, 'words' => 640,
                'canonical' => 'self', 'hreflang' => [], 'schema' => [], 'schema_invalid' => false,
                'images' => 2, 'images_no_alt' => 0, 'og_title' => '', 'og_type' => 'website', 'og_site_name' => '',
                'generator' => '', 'scripts' => 3, 'third_party' => 1, 'heavy' => [], 'flags' => [],
                'phones' => [], 'addresses' => [], 'hours' => [], 'hsts' => true, 'xcto' => true,
                'referrer' => true, 'csp' => false, 'server' => '', 'content_hash' => ''],
        ];
    }

    /** Sample root causes in the tool's RootCause shape (scoring/root_cause.py). */
    public static function sampleRootCauses(): array
    {
        return [
            ['id' => 1, 'key' => 'template-gap-2', 'title' => 'The "/services/ pages" template does not output: title tag',
                'summary' => '6 pages use this template. Editing that one template file fixes the issue on all of them.',
                'mechanism' => 'When the same element is missing on most pages of one template, the cause is the template file, not the individual pages.',
                'fix_steps' => ['Open the template that renders /services/* and add a title tag.'],
                'evidence' => [['Missing' => 'title tag', 'Pages affected' => 2, 'Of' => 6]],
                'issue_keys' => ['title-missing'], 'pages_affected' => 6, 'impact' => 4, 'effort' => 2,
                'confidence' => 'Likely', 'rank' => 5.6],
        ];
    }
}
