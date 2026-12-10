<?php

namespace App\Support\Pipeline;

/**
 * Manifest contract: Website Analysis Tool output → N020 report manifest fields.
 *
 * This is the mapping the N020 report-composition stage consumes. It maps the
 * tool's own shapes (see the tool's api/main.py + db/models.py + pipeline.py):
 *
 *   Tool output                          →  Manifest field
 *   ─────────────────────────────────────────────────────────────────────
 *   GET /api/crawls/{id} summary         →  business + document metadata
 *     .site.domain / .start_url              business.website, document.title
 *     .totals {crawled, indexable,           chart dataset "Site inventory"
 *       redirects, errors, sitemap}
 *     .stats.health (0–100)                  section "Site health" + KPI value
 *     .stats.counts {Critical, Quick win,    chart dataset "Issues by priority"
 *       Strategic, Nice to have}
 *     .psi[] (CrUX field + Lighthouse lab)   section "Performance" (+ note when
 *                                             PSI key absent: field data missing,
 *                                             lab-only = "Likely", never "Confirmed")
 *     .gsc (Search Console rows)             section "Search visibility"
 *     .diff {fixed, new, changed}            section "Changes since last crawl"
 *   GET .../issues[] (Issue)             →  findings + sections
 *     .key/.module/.title/.detail/.fix       finding {id, title, detail, fix}
 *     .impact (1–5), .effort (1–5)           finding impact/effort (1–5 scale)
 *     .confidence Confirmed/Likely/          finding.evidence_confidence
 *       Needs manual check                    (numeric: 0.90 / 0.65 / 0.40)
 *     .priority (WAT formula)                 finding.wat_priority + wat_category
 *     .category Critical/Quick win/           (carried as a LABEL only — see below)
 *       Strategic/Nice to have
 *     .pages[] / .templates.fix               finding.affected_pages / template_fix flag
 *     .evidence {}                            finding.evidence (source URLs/values)
 *   GET .../root-causes[] (RootCause)    →  sections "Root causes" + recommendations
 *     .key/.title/.summary/.mechanism         root_cause {id, title, summary, mechanism}
 *     .fix_steps[]                            root_cause.fix_steps
 *     .evidence[] (rows)                      root_cause.evidence
 *     .issue_keys[]                           root_cause.resolves (finding ids)
 *     .confidence (string)                    root_cause.confidence (numeric mapping)
 *     .rank (WAT rank)                        root_cause.wat_rank (label only)
 *   GET .../pages[] (Page)               →  chart dataset "Pages by status"
 *     .status / .indexable / .depth           (status-code buckets, indexable share)
 *   GET .../tasks.csv                    →  appendix "Developer task list"
 *   GET .../spider/pages|external|      →  spider summary in the manifest
 *     images|sitemaps + POST .../spider/custom (v3, api/spider.py):
 *     raw per-URL rows (status, titles, headings, OG, NAP, security
 *     headers, flags), external links, images, sitemap rows, custom
 *     search/extraction over stored compressed HTML (no re-fetch).
 *     The spider rows carry the v3 audit-signal fields (og, heads,
 *     flags, res, nap, headers) from migration deaac81a81d0.
 *   GET .../report.pdf / .html          →  NOT copied into the manifest; the
 *                                             Paperform renderer builds its own
 *                                             PDF. The tool PDF is a reference.
 *   GET .../report-designed.pdf +       →  manifest 'designed_pdf' (v3,
 *     /api/pdf-studio/options               reports/paperform.py): the tool
 *     renders the designed PDF by POSTing crawl data to the platform's
 *     own Paperform (PAPERFORM_URL=http://paperform-api), never the
 *     bundled pdf-studio/ copy. Carried as availability + options only;
 *     the PDF bytes live beside the run (report-designed.pdf), fetched
 *     at N022 by IntelligenceRunner.
 *
 * v3 site_quality checks (checks/site_quality/__init__.py) run with
 * every crawl and surface as ordinary Issue rows, tagged here:
 *   sitemap-conflict, robots-sitemap-broken, robots-sitemap-wrong,
 *   sitemap-stale-files, content-leak, heading-before-h1,
 *   heading-in-chrome, h2-repeated, og-missing, og-type-article,
 *   brand-inconsistent, alt-quality, url-year, url-format, nap-phones,
 *   nap-hours, nap-address, nap-zip-lists,
 *   schema-localbusiness-incomplete, version-mismatch-*, recaptcha-everywhere,
 *   maps-embed, third-party-heavy, security-headers, server-versions,
 *   ai-bots-blocked, llms-txt, entity-sameas.
 * Each finding carries 'site_quality' (bool) + 'audit_signal_group'
 * (sitemaps|content|headings|og-brand|images-urls|local-nap|development|
 * security|geo|null). They are verified by the same N014 rule as every
 * other finding — a site_quality issue is not verified just because the
 * check ran; it still needs ≥ 1 independent SUPPORTS at ≥ 0.8.
 * v3 verification (scoring/verification.py) re-checks error URLs up to
 * 6 at a time (cap 500 URLs, was sequential / cap 200); the confidence
 * mapping below is unchanged. v3 root_cause.py adds the
 * 'sitemap-two-systems' cause (two sitemap generators live at once).
 *
 * TWO PRIORITY FORMULAS — do not silently replace one with the other:
 *   WAT priority (scoring/priority.py):
 *     Priority = (Impact × pages weight × page importance) / Effort,
 *     pages weight = 1 + log10(pages affected), page importance from crawl
 *     depth + GSC clicks. Categories: Critical (impact ≥ 5), Quick win
 *     (impact ≥ 3, effort ≤ 2), Strategic (impact ≥ 3), Nice to have.
 *     This is an INPUT SIGNAL, carried on every finding/recommendation as
 *     wat_priority + wat_category.
 *   Graph priority (N019, Report_Intelligence_Graph.html):
 *     score = 0.35×impact + 0.25×urgency + 0.25×confidence + 0.15×(1−effort),
 *     all inputs normalised to 0–1. This is the ONLY ordering used for
 *     RankedRecommendation[] in the manifest.
 *
 * Verification confidence (tool → graph):
 *   "Confirmed" → 0.90, "Likely" → 0.65, "Needs manual check" → 0.40.
 *   The graph rule (N014) needs ≥ 0.8, so only "Confirmed" tool evidence
 *   can verify a claim on its own; "Likely" needs a second independent
 *   SUPPORTS or a manual check. CrUX field data counts as Confirmed;
 *   Lighthouse lab-only data counts as Likely (tool checks/performance).
 *
 * Chart datasets in the manifest carry values only; the chart palette is
 * the fixed standard palette owned by the chart-color code (not this class).
 */
final class WatManifestMapper
{
    /** Tool confidence label → numeric confidence (see docblock). */
    public const CONFIDENCE_MAP = [
        'Confirmed' => 0.90,
        'Likely' => 0.65,
        'Needs manual check' => 0.40,
    ];

    /**
     * v3 site_quality issue keys (checks/site_quality/__init__.py).
     * 'version-mismatch-' is a prefix: one key per plugin
     * (version-mismatch-elementor, ...). All other keys are exact.
     */
    public const SITE_QUALITY_KEYS = [
        'sitemap-conflict', 'robots-sitemap-broken', 'robots-sitemap-wrong', 'sitemap-stale-files',
        'content-leak', 'heading-before-h1', 'heading-in-chrome', 'h2-repeated',
        'og-missing', 'og-type-article', 'brand-inconsistent',
        'alt-quality', 'url-year', 'url-format',
        'nap-phones', 'nap-hours', 'nap-address', 'nap-zip-lists', 'schema-localbusiness-incomplete',
        'recaptcha-everywhere', 'maps-embed', 'third-party-heavy',
        'security-headers', 'server-versions',
        'ai-bots-blocked', 'llms-txt', 'entity-sameas',
    ];

    /** site_quality key (or prefix) → audit-signal group. */
    public const SITE_QUALITY_GROUPS = [
        'sitemap-conflict' => 'sitemaps', 'robots-sitemap-broken' => 'sitemaps',
        'robots-sitemap-wrong' => 'sitemaps', 'sitemap-stale-files' => 'sitemaps',
        'content-leak' => 'content',
        'heading-before-h1' => 'headings', 'heading-in-chrome' => 'headings', 'h2-repeated' => 'headings',
        'og-missing' => 'og-brand', 'og-type-article' => 'og-brand', 'brand-inconsistent' => 'og-brand',
        'alt-quality' => 'images-urls', 'url-year' => 'images-urls', 'url-format' => 'images-urls',
        'nap-phones' => 'local-nap', 'nap-hours' => 'local-nap', 'nap-address' => 'local-nap',
        'nap-zip-lists' => 'local-nap', 'schema-localbusiness-incomplete' => 'local-nap',
        'version-mismatch-' => 'development', 'recaptcha-everywhere' => 'development',
        'maps-embed' => 'development', 'third-party-heavy' => 'development',
        'security-headers' => 'security', 'server-versions' => 'security',
        'ai-bots-blocked' => 'geo', 'llms-txt' => 'geo', 'entity-sameas' => 'geo',
    ];

    public static function isSiteQualityIssue(string $key): bool
    {
        if (in_array($key, self::SITE_QUALITY_KEYS, true)) return true;
        return str_starts_with($key, 'version-mismatch-');
    }

    /** Audit-signal group for a site_quality key, or null for other issues. */
    public static function siteQualityGroup(string $key): ?string
    {
        if (isset(self::SITE_QUALITY_GROUPS[$key])) return self::SITE_QUALITY_GROUPS[$key];
        if (str_starts_with($key, 'version-mismatch-')) return 'development';
        return null;
    }

    public static function confidenceToNumeric(string $label): float
    {
        return self::CONFIDENCE_MAP[$label] ?? 0.40;
    }

    /**
     * Map a tool summary + issues + root causes to N020 manifest fields.
     * $wat = ['summary' => [...], 'issues' => [...], 'root_causes' => [...], 'pages' => [...],
     *         'spider' => ['available' => bool, 'pages' => int, 'source' => ...] (v3, optional),
     *         'designed_pdf' => ['available' => bool, 'source' => ..., 'options' => [...]] (v3, optional)]
     * $business = ['company_name' => ..., 'website' => ...]
     * Returns ['business'=>..., 'document'=>..., 'sections'=>..., 'chart_datasets'=>...,
     *          'findings'=>..., 'root_causes'=>..., 'evidence'=>...,
     *          'spider'=>..., 'designed_pdf'=>...]
     */
    public static function mapToManifestFields(array $wat, array $business = []): array
    {
        $summary = $wat['summary'] ?? [];
        $issues = $wat['issues'] ?? [];
        $causes = $wat['root_causes'] ?? [];
        $pages = $wat['pages'] ?? [];
        $site = $summary['site'] ?? [];
        $domain = $site['domain'] ?? ($business['website'] ?? 'example.com');
        $totals = $summary['totals'] ?? [];
        $stats = $summary['stats'] ?? [];
        $counts = $stats['counts'] ?? [];

        $findings = [];
        $evidence = [];
        foreach (array_values($issues) as $i => $issue) {
            $fid = 'finding-'.($i + 1);
            $findings[] = [
                'id' => $fid,
                'key' => $issue['key'] ?? '',
                'module' => $issue['module'] ?? '',
                'title' => $issue['title'] ?? '',
                'detail' => $issue['detail'] ?? '',
                'fix' => $issue['fix'] ?? '',
                'severity' => $issue['severity'] ?? '',
                'impact' => (int) ($issue['impact'] ?? 3),
                'effort' => (int) ($issue['effort'] ?? 2),
                'evidence_confidence' => self::confidenceToNumeric((string) ($issue['confidence'] ?? '')),
                'evidence_confidence_label' => $issue['confidence'] ?? 'Needs manual check',
                // WAT priority is an input signal only — carried as a label.
                'wat_priority' => $issue['priority'] ?? null,
                'wat_category' => $issue['category'] ?? null,
                'affected_pages' => $issue['pages'] ?? [],
                'affected_page_count' => count($issue['pages'] ?? []),
                'template_fix' => ! empty($issue['templates']['fix']),
                'templates' => $issue['templates'] ?? [],
                // v3 site_quality tag: which manual-audit-gap check raised this.
                'site_quality' => self::isSiteQualityIssue((string) ($issue['key'] ?? '')),
                'audit_signal_group' => self::siteQualityGroup((string) ($issue['key'] ?? '')),
            ];
            $evidence[] = [
                'id' => 'ev-'.($i + 1),
                'field' => 'finding',
                'value' => $fid,
                'source' => 'website_analysis_tool',
                'detail' => $issue['evidence'] ?? [],
                'confidence' => self::confidenceToNumeric((string) ($issue['confidence'] ?? '')),
            ];
        }

        $rootCauses = [];
        foreach (array_values($causes) as $i => $cause) {
            $rootCauses[] = [
                'id' => 'root-cause-'.($i + 1),
                'key' => $cause['key'] ?? '',
                'title' => $cause['title'] ?? '',
                'summary' => $cause['summary'] ?? '',
                'mechanism' => $cause['mechanism'] ?? '',
                'fix_steps' => $cause['fix_steps'] ?? [],
                'evidence' => $cause['evidence'] ?? [],
                'resolves' => $cause['issue_keys'] ?? [],
                'pages_affected' => (int) ($cause['pages_affected'] ?? 0),
                'impact' => (int) ($cause['impact'] ?? 3),
                'effort' => (int) ($cause['effort'] ?? 2),
                'confidence' => self::confidenceToNumeric((string) ($cause['confidence'] ?? '')),
                'confidence_label' => $cause['confidence'] ?? 'Needs manual check',
                'wat_rank' => $cause['rank'] ?? null,
            ];
        }

        $statusBuckets = [];
        foreach ($pages as $p) {
            $bucket = ($p['status'] ?? 0) >= 200 && ($p['status'] ?? 0) < 300 ? '2xx'
                : (($p['status'] ?? 0) >= 300 && ($p['status'] ?? 0) < 400 ? '3xx'
                : (($p['status'] ?? 0) >= 400 ? '4xx/5xx' : 'other'));
            $statusBuckets[$bucket] = ($statusBuckets[$bucket] ?? 0) + 1;
        }

        // When the Website Analysis Tool was unreachable the pipeline runs on a bundled sample crawl
        // (example.com). Say so first, in the document itself, so it can never pass as a real audit.
        $isSample = ($wat['source'] ?? 'live') === 'fallback';
        $sections = [];
        if ($isSample) {
            $sections[] = ['heading' => 'Sample data notice', 'body' => '**This document was built from sample data, not from a crawl of '.($business['website'] ?? 'the requested website').'.** The Website Analysis Tool could not be reached when the run started, so every figure below comes from the bundled example.com sample. Start the Website Analysis Tool and run the analysis again before sharing this report.', 'evidence_refs' => []];
        }
        $sections = [...$sections,
            ['heading' => 'Executive summary', 'body' => self::summaryBody($domain, $totals, $stats), 'evidence_refs' => []],
            ['heading' => 'Site health', 'body' => 'Health score '.($stats['health'] ?? 'unknown').' / 100 across '.($totals['crawled'] ?? 0).' crawled pages.', 'evidence_refs' => []],
            ['heading' => 'Technical findings', 'body' => self::findingsBody($findings), 'evidence_refs' => array_column($evidence, 'id')],
            ['heading' => 'Root causes', 'body' => self::rootCausesBody($rootCauses), 'evidence_refs' => []],
            ['heading' => 'Performance', 'body' => self::performanceBody($summary['psi'] ?? []), 'evidence_refs' => []],
            ['heading' => 'Search visibility', 'body' => self::gscBody($summary['gsc'] ?? null), 'evidence_refs' => []],
            ['heading' => 'Action plan', 'body' => 'Recommendations ranked by the graph priority score (N019). WAT priority is shown as a label only.', 'evidence_refs' => []],
        ];

        return [
            'business' => [
                'company_name' => $business['company_name'] ?? '',
                'website' => $domain,
            ],
            'document' => [
                'category' => 'seo',
                'title' => ($isSample ? 'SAMPLE DATA, not a real audit: ' : 'Website Technical Audit: ').$domain,
                'template_id' => null,
            ],
            'sections' => $sections,
            'chart_datasets' => [
                ['id' => 'issues-by-priority', 'type' => 'bar', 'title' => 'Issues by priority category',
                    'labels' => ['Critical', 'Quick win', 'Strategic', 'Nice to have'],
                    'values' => [(int) ($counts['Critical'] ?? 0), (int) ($counts['Quick win'] ?? 0), (int) ($counts['Strategic'] ?? 0), (int) ($counts['Nice to have'] ?? 0)],
                    'chart_palette' => 'standard'],
                ['id' => 'site-inventory', 'type' => 'bar', 'title' => 'Site inventory',
                    'labels' => ['Crawled', 'Indexable', 'Redirects', 'Errors', 'In sitemap'],
                    'values' => [(int) ($totals['crawled'] ?? 0), (int) ($totals['indexable'] ?? 0), (int) ($totals['redirects'] ?? 0), (int) ($totals['errors'] ?? 0), (int) ($totals['sitemap'] ?? 0)],
                    'chart_palette' => 'standard'],
                ['id' => 'pages-by-status', 'type' => 'pie', 'title' => 'Pages by status code',
                    'labels' => array_keys($statusBuckets), 'values' => array_values($statusBuckets),
                    'chart_palette' => 'standard'],
            ],
            'findings' => $findings,
            'root_causes' => $rootCauses,
            'evidence' => $evidence,
            'wat_source' => ($wat['source'] ?? 'live') === 'fallback' ? 'fallback' : 'live',
            // v3: SEO Spider raw-data summary (spider pages fetched at N007;
            // the full rows stay in the WAT dashboard / CSV export).
            'spider' => [
                'available' => (bool) ($wat['spider']['available'] ?? false),
                'pages' => (int) ($wat['spider']['pages'] ?? 0),
                'external_links' => (int) ($wat['spider']['external_links'] ?? 0),
                'images' => (int) ($wat['spider']['images'] ?? 0),
                'mode' => $wat['spider']['mode'] ?? null,
                'source' => $wat['spider']['source'] ?? 'fallback',
            ],
            // v3: designed PDF (WAT → platform Paperform). Availability +
            // options only; the bytes live beside the run (N022).
            'designed_pdf' => [
                'available' => (bool) ($wat['designed_pdf']['available'] ?? false),
                'source' => $wat['designed_pdf']['source'] ?? 'fallback',
                'options' => $wat['designed_pdf']['options'] ?? null,
                'path' => $wat['designed_pdf']['path'] ?? null,
            ],
        ];
    }

    /**
     * The section used to say "N root causes, each with evidence and fix steps" and then list none.
     * Now it lists them: title, pages, confidence, what is happening and the first fix steps.
     */
    private static function rootCausesBody(array $causes): string
    {
        if ($causes === []) return 'No root causes were found in this crawl.';
        $out = [count($causes).' root cause'.(count($causes) === 1 ? '' : 's').' found. Each one explains several findings at once, so fixing it clears all of them.'];
        foreach (array_slice($causes, 0, 6) as $n => $c) {
            $out[] = '';
            $out[] = '### '.($n + 1).'. '.$c['title'];
            $out[] = '**'.$c['pages_affected'].' page'.($c['pages_affected'] === 1 ? '' : 's').' affected, confidence: '.$c['confidence_label'].'.** '.$c['summary'];
            $steps = array_slice(array_values(array_filter(array_map('strval', (array) $c['fix_steps']))), 0, 4);
            if ($steps !== []) {
                $out[] = '';
                foreach ($steps as $k => $step) $out[] = ($k + 1).'. '.$step;
            }
        }
        if (count($causes) > 6) {
            $out[] = '';
            $out[] = (count($causes) - 6).' more root causes are listed in the Website Analysis Tool workbench.';
        }
        return implode("\n", $out);
    }

    /** Count by priority category, then the top findings with their page counts and confidence. */
    private static function findingsBody(array $findings): string
    {
        if ($findings === []) return 'The Website Analysis Tool found no problems in this crawl.';
        $byCat = [];
        foreach ($findings as $f) $byCat[$f['wat_category'] ?? 'Other'] = ($byCat[$f['wat_category'] ?? 'Other'] ?? 0) + 1;
        $parts = [];
        foreach (['Critical', 'Quick win', 'Strategic', 'Nice to have', 'Other'] as $cat) if (! empty($byCat[$cat])) $parts[] = $cat.' '.$byCat[$cat];
        $out = [count($findings).' findings from the Website Analysis Tool ('.implode(', ', $parts).'). The most important:', ''];
        $order = ['Critical' => 0, 'Quick win' => 1, 'Strategic' => 2, 'Nice to have' => 3];
        usort($findings, fn ($a, $b) => [($order[$a['wat_category'] ?? ''] ?? 9), -($a['impact'] ?? 0)] <=> [($order[$b['wat_category'] ?? ''] ?? 9), -($b['impact'] ?? 0)]);
        foreach (array_slice($findings, 0, 10) as $f) {
            $n = (int) ($f['affected_page_count'] ?? 0);
            $out[] = '- **'.$f['title'].'** ('.($f['wat_category'] ?? 'unrated').', '.($n === 0 ? 'site-wide' : $n.' page'.($n === 1 ? '' : 's')).', confidence: '.($f['evidence_confidence_label'] ?? 'unknown').')';
        }
        return implode("\n", $out);
    }

    private static function summaryBody(string $domain, array $totals, array $stats): string
    {
        $health = $stats['health'] ?? 'unknown';
        return "Website audit of {$domain}. Health score {$health} / 100. "
            .($totals['crawled'] ?? 0)." pages crawled, ".($totals['indexable'] ?? 0)." indexable, "
            .($totals['errors'] ?? 0)." error pages, ".($totals['redirects'] ?? 0)." redirects.";
    }

    private static function performanceBody(array $psi): string
    {
        if ($psi === []) return 'No PageSpeed Insights data: PSI_API_KEY is not set in the Website Analysis Tool .env, or PSI was not run. Performance findings are crawler TTFB only (Likely confidence, not Confirmed).';
        $parts = [];
        foreach ($psi as $r) {
            $field = $r['field']['overall'] ?? null;
            $lab = $r['lab']['score'] ?? null;
            $parts[] = ($r['url'] ?? '').' — CrUX field: '.($field ?? 'no field data').($lab !== null ? ", Lighthouse lab score {$lab}" : '');
        }
        return implode(' ', $parts).' CrUX field data counts as Confirmed; lab-only data counts as Likely.';
    }

    private static function gscBody($gsc): string
    {
        if (! is_array($gsc) || $gsc === []) return 'No Search Console data: GSC_SERVICE_ACCOUNT is not set in the Website Analysis Tool .env, or no property is shared with the service account.';
        return 'Search Console property '.($gsc['property'] ?? 'unknown').' — '.($gsc['rows'] ?? 0).' page/query rows.';
    }
}
