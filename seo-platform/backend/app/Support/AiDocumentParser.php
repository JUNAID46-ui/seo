<?php

namespace App\Support;

/**
 * Deterministic, rule-based AI-chat parser (server side).
 *
 * Mirrors frontend/src/lib/aiChat.js — keep the two in sync. No network,
 * no model, no API key needed. Turns plain-language requests into a small
 * patch the editor can apply to the current document.
 *
 * Evidence rule (from the platform architecture docs): every business fact
 * in a generated PDF must come from user-typed data or a Google lookup,
 * with its source recorded. Starter/preset figures are examples, never
 * real business facts — see ReportManifest for the contract.
 */
final class AiDocumentParser
{
    public const CATEGORIES = ['company', 'proposal', 'seo', 'social_media', 'marketing', 'development', 'report', 'invoice'];
    public const TEMPLATES = ['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas'];

    public const CATEGORY_LABELS = [
        'company' => 'Company Profile', 'proposal' => 'Business Proposal', 'seo' => 'SEO Audit & Report',
        'social_media' => 'Social Media Plan', 'marketing' => 'Marketing Strategy',
        'development' => 'Development Proposal', 'report' => 'Business Report', 'invoice' => 'Invoice',
    ];

    public const PRESET_TITLES = [
        'company' => 'Company Profile', 'proposal' => 'Business Proposal', 'seo' => 'SEO Audit & Report',
        'social_media' => 'Social Media Plan', 'marketing' => 'Marketing Strategy',
        'development' => 'Development Proposal', 'report' => 'Quarterly Business Report', 'invoice' => 'Invoice',
    ];

    /** Starter section headings per type (frontend applyPreset owns the bodies). */
    public const PRESET_SECTIONS = [
        'company' => ['About Us', 'Mission & Values', 'Services', 'How We Work', 'Client Results', 'Leadership & Reach', 'Contact'],
        'proposal' => ['Executive Summary', 'Understanding Your Needs', 'Proposed Solution', 'Timeline', 'Investment', 'Next Steps'],
        'seo' => ['Summary', 'Technical Findings', 'Content & Keywords', 'Backlink Profile', 'Action Plan'],
        'social_media' => ['Objectives', 'Audience', 'Content Pillars', 'Channel Plan', 'Monthly Calendar', 'Measurement'],
        'marketing' => ['Executive Summary', 'Market & Positioning', 'Target Audience', 'Channel Mix & Budget', 'Roadmap', 'KPIs & Reporting'],
        'development' => ['Project Overview', 'Requirements', 'Architecture', 'Delivery Plan', 'Cost Estimate', 'Support & Maintenance'],
        // Annual / Business Report writing method (see REPORT_METHODS):
        // Executive Summary → Performance → Financials → Challenges → Outlook.
        'report' => ['Executive Summary', 'Performance', 'Financials', 'Challenges', 'Outlook'],
        'invoice' => ['Terms & Conditions'],
    ];

    public const DEFAULT_TEMPLATE = [
        'company' => 'atelier', 'proposal' => 'northstar', 'seo' => 'monograph', 'social_media' => 'canvas',
        'marketing' => 'signal', 'development' => 'gridline', 'report' => 'monograph', 'invoice' => 'monograph',
        'website_audit' => 'gridline', 'social_media_report' => 'canvas', 'business_proposal' => 'northstar', 'audit_report' => 'monograph',
    ];

    public const DEFAULT_ACCENT = [
        'company' => '#4568F5', 'proposal' => '#4568F5', 'seo' => '#1F3A5F', 'social_media' => '#C2185B',
        'marketing' => '#EA580C', 'development' => '#4338CA', 'report' => '#475569', 'invoice' => '#16866A',
        'website_audit' => '#1F3A5F', 'social_media_report' => '#C2185B', 'business_proposal' => '#4568F5', 'audit_report' => '#475569',
    ];

    /**
     * Modern report types the chatbot is taught to build. Rule-based
     * teaching, not ML training — mirrors frontend/src/lib/aiChat.js
     * REPORT_TYPES. Category mapping: the backend only accepts the 8
     * categories above, so each type maps to the closest one.
     * Starter section bodies live in frontend/src/data/presets.js under
     * the same keys; here only the headings are needed (bodies come from
     * buildSectionBody()).
     */
    public const REPORT_TYPES = [
        'website_audit' => ['category' => 'seo', 'label' => 'Website Technical Audit',
            'sections' => ['Executive Summary', 'Scope & Method', 'Performance', 'SEO', 'Security', 'Accessibility', 'Mobile & UX', 'Content & Structure', 'Findings', 'Priority Action Plan', 'Conclusion']],
        'social_media_report' => ['category' => 'social_media', 'label' => 'Social Media Report',
            'sections' => ['Executive Summary', 'Platforms Overview', 'Audience & Growth', 'Content Performance', 'Engagement Analysis', 'Competitor Snapshot', 'Findings & Recommendations']],
        'business_proposal' => ['category' => 'proposal', 'label' => 'Business Proposal',
            'sections' => ['Executive Summary', 'About Us', 'Problem / Opportunity', 'Proposed Solution', 'Scope of Work', 'Timeline', 'Investment / Pricing', 'Why Us', 'Terms', 'Next Steps']],
        'audit_report' => ['category' => 'report', 'label' => 'Audit Report',
            'sections' => ['Executive Summary', 'Scope', 'Methodology', 'Findings', 'Risk Rating', 'Recommendations', 'Action Plan']],
    ];

    public const REPORT_COVERS = [
        'website_audit' => 'network-dark-1', 'social_media_report' => 'glow-dark-1',
        'business_proposal' => 'swoosh-light-1', 'audit_report' => 'slabs-dark-1',
    ];

    /** Detect a modern report type + (for website audits) the audit scope. */
    public static function detectReportType(string $lower): ?array
    {
        if (preg_match('/\bwebsite\b[^.\n]{0,40}\baudit\b|\btechnical audit\b|\bsite audit\b|\bwebsite audit\b/', $lower)) {
            $internal = (bool) preg_match('/\binternal\b|andar se|andar ki|andar ka\b/', $lower);
            $external = (bool) preg_match('/\bexternal\b|bahar se|bahar ki|bahar ka\b/', $lower);
            return ['type' => 'website_audit', 'scope' => $internal && $external ? 'both' : ($internal ? 'internal' : ($external ? 'external' : 'both'))];
        }
        if (preg_match('/\bsocial media\b[^.\n]{0,40}\b(report|audit)\b/', $lower)) return ['type' => 'social_media_report', 'scope' => null];
        if (preg_match('/\bbusiness proposal\b/', $lower)) return ['type' => 'business_proposal', 'scope' => null];
        if (preg_match('/\baudit\b/', $lower)) return ['type' => 'audit_report', 'scope' => null];
        return null;
    }

    /**
     * Report-writing methods ("report likhne ke tareeqy") from Johna's
     * brief. Each type's starter sections follow its method's steps in
     * order — mirrors frontend/src/lib/aiChat.js REPORT_METHODS.
     */
    public const REPORT_METHODS = [
        'report' => ['label' => 'Annual / Business Report', 'steps' => ['Executive Summary', 'Performance', 'Financials', 'Challenges', 'Outlook']],
        'proposal' => ['label' => 'Proposal', 'steps' => ['Problem', 'Solution', 'Scope', 'Timeline', 'Investment', 'Next Steps']],
        'business_proposal' => ['label' => 'Proposal', 'steps' => ['Problem', 'Solution', 'Scope', 'Timeline', 'Investment', 'Next Steps']],
        'audit_report' => ['label' => 'Audit', 'steps' => ['Scope', 'Method', 'Findings', 'Recommendations', 'Action Plan']],
        'website_audit' => ['label' => 'Website Technical Audit', 'steps' => ['Scope & Method', 'Performance', 'SEO', 'Security', 'Accessibility', 'Findings', 'Action Plan']],
        'social_media_report' => ['label' => 'Social Media Report', 'steps' => ['Platforms Overview', 'Audience & Growth', 'Content Performance', 'Engagement Analysis', 'Recommendations']],
    ];

    public static function methodSteps(string $key): string
    {
        return implode(' → ', self::REPORT_METHODS[$key]['steps'] ?? []);
    }

    /**
     * The 30 chart types from Johna's design references
     * (Professional_PDF_Design_Library.jpg /
     * Professional_PDF_Design_Showcase.jpg, "30+ Graph & Chart Types"),
     * mapped to the chart ids the renderer already supports
     * (ChartBuilder::TYPES — 31 types; "progress" is an extra the images
     * do not list). "Table Chart" is the Table heatmap (heatmap) plus the
     * native markdown tables the app renders in every section.
     * Each entry: [chart id, image label, phrases the chatbot listens for].
     */
    public const CHART_TYPES = [
        ['bar', 'Bar Chart', ['bar chart', 'bar graph', 'horizontal bar']],
        ['column', 'Column Chart', ['column chart', 'column graph']],
        ['line', 'Line Chart', ['line chart', 'line graph']],
        ['area', 'Area Chart', ['area chart']],
        ['pie', 'Pie Chart', ['pie chart']],
        ['donut', 'Doughnut Chart', ['doughnut chart', 'donut chart']],
        ['scatter', 'Scatter Plot', ['scatter plot', 'scatter chart']],
        ['bubble', 'Bubble Chart', ['bubble chart']],
        ['radar', 'Radar Chart', ['radar chart']],
        ['polar', 'Polar Chart', ['polar chart']],
        ['stackedbar', 'Stacked Bar', ['stacked bar']],
        ['stacked', 'Stacked Column', ['stacked column']],
        ['percent', '100% Stacked', ['100% stacked', '100 percent stacked']],
        ['combo', 'Combo Chart', ['combo chart']],
        ['gantt', 'Gantt Chart', ['gantt chart']],
        ['funnel', 'Funnel Chart', ['funnel chart']],
        ['pyramid', 'Pyramid Chart', ['pyramid chart']],
        ['ring', 'Donut Progress', ['donut progress', 'doughnut progress']],
        ['gauge', 'Gauge Chart', ['gauge chart', 'gauge']],
        ['thermometer', 'Thermometer', ['thermometer']],
        ['map', 'Map Chart', ['map chart', 'world map']],
        ['hierarchy', 'Hierarchy Chart', ['hierarchy chart', 'org chart']],
        ['treemap', 'Tree Map', ['tree map', 'treemap']],
        ['waterfall', 'Waterfall Chart', ['waterfall chart']],
        ['candlestick', 'Candlestick Chart', ['candlestick chart']],
        ['boxplot', 'Box Plot', ['box plot', 'boxplot']],
        ['heatmap', 'Table Chart', ['table chart', 'heatmap']],
        ['bullet', 'Bullet Chart', ['bullet chart']],
        ['sankey', 'Sankey Chart', ['sankey chart']],
        ['sunburst', 'Sunburst Chart', ['sunburst chart']],
    ];

    public static function chartLabel(string $id): string
    {
        foreach (self::CHART_TYPES as [$cid, $label]) {
            if ($cid === $id) return $label;
        }
        return $id;
    }

    /** Chart types named in the message, in the images' order. Longest phrase first so "stacked bar chart" matches stackedbar, not bar. */
    public static function detectChartTypes(string $lower): array
    {
        $phrases = [];
        foreach (self::CHART_TYPES as [$id, $label, $list]) {
            foreach ($list as $p) $phrases[] = ['id' => $id, 'phrase' => $p];
        }
        usort($phrases, fn ($a, $b) => (int) str_starts_with($b['phrase'], '100') - (int) str_starts_with($a['phrase'], '100') ?: strlen($b['phrase']) <=> strlen($a['phrase']));
        $text = ' '.$lower.' ';
        $found = [];
        $spans = [];
        foreach ($phrases as $p) {
            $re = '/\b'.preg_quote($p['phrase'], '/').'\b/i';
            if (preg_match($re, $text, $m, PREG_OFFSET_CAPTURE)) {
                $at = $m[0][1];
                $end = $at + strlen($m[0][0]);
                // A match right next to an accepted one ("column chart" in
                // "100% stacked column chart") belongs to the same chart
                // description, so it is skipped.
                $adjacent = false;
                foreach ($spans as [$s, $e]) {
                    if ($at <= $e + 3 && $end >= $s - 3) { $adjacent = true; break; }
                }
                if (! $adjacent) { $found[$p['id']] = true; $spans[] = [$at, $end]; }
                $text = substr($text, 0, $at).str_repeat(' ', strlen($m[0][0])).substr($text, $end);
            }
        }
        $out = [];
        foreach (self::CHART_TYPES as [$id]) {
            if (isset($found[$id])) $out[] = $id;
        }
        return $out;
    }

    public const COLOURS = [
        'blue' => '#4568F5', 'navy' => '#1F3A5F', 'royal' => '#1D4ED8', 'sky' => '#0284C7',
        'teal' => '#0F766E', 'green' => '#16866A', 'emerald' => '#16866A', 'forest' => '#2F5D3A',
        'orange' => '#EA580C', 'coral' => '#E76F51', 'red' => '#DC2626', 'crimson' => '#B74755',
        'purple' => '#7C3AED', 'violet' => '#7955C7', 'pink' => '#C2185B', 'rose' => '#C2185B',
        'gold' => '#D97706', 'amber' => '#C47A2C', 'yellow' => '#D97706', 'black' => '#1F2937',
        'grey' => '#6B7280', 'gray' => '#6B7280', 'slate' => '#475569',
    ];

    private const FIELD_LABELS = ['company', 'client', 'title', 'subtitle', 'author', 'template', 'accent', 'colour', 'color', 'currency', 'tax', 'discount', 'items', 'item', 'section', 'sections', 'bill to', 'prepared for', 'prepared by', 'due', 'invoice number'];

    private static function clampStr(mixed $v, int $max): string
    {
        return mb_substr(trim((string) ($v ?? '')), 0, $max);
    }

    private static function cleanName(mixed $v): string
    {
        return rtrim(self::clampStr($v, 150), ".,;");
    }

    private static function money(mixed $v): string
    {
        return str_replace(',', '', (string) $v);
    }

    private static function fmtMoney(float $n): string
    {
        return number_format($n, 2, '.', ',');
    }

    public static function detectCategory(string $lower): ?string
    {
        if (preg_match('/\b(invoice|bill|estimate|quotation|challan)\b/', $lower)) return 'invoice';
        if (preg_match('/\b(seo|search engine)\b/', $lower)) return 'seo';
        if (preg_match('/\b(social media|instagram|facebook|linkedin)\b/', $lower)) return 'social_media';
        if (preg_match('/\b(development proposal|development|software)\b/', $lower)) return 'development';
        if (preg_match('/\bmarketing\b/', $lower)) return 'marketing';
        if (preg_match('/\bproposal\b/', $lower)) return 'proposal';
        if (preg_match('/\b(company profile|about (us|our company))\b/', $lower)) return 'company';
        if (preg_match('/\b(report|audit)\b/', $lower)) return 'report';
        return null;
    }

    private static function fieldValue(string $text, string $labelRe): ?string
    {
        if (! preg_match('/(?:^|[\n,;])\s*(?:'.$labelRe.')\s*(?:is|:|-|=)?\s*([^\n,;]+)/i', $text, $m)) return null;
        $v = trim($m[1]);
        $labels = implode('|', self::FIELD_LABELS);
        if (preg_match('/\b(?:'.$labels.')\b/i', $v, $s, PREG_OFFSET_CAPTURE) && $s[0][1] > 3) {
            $v = trim(substr($v, 0, $s[0][1]));
        }
        return $v !== '' ? $v : null;
    }

    private static function parseItemSegment(string $seg): ?array
    {
        $s = trim(preg_replace('/^[-•\s]+/', '', $seg));
        $s = trim(preg_replace('/^\d+[.)]\s*/', '', $s));
        if (strlen($s) < 2) return null;
        // 2 x Design $500
        if (preg_match('/^(\d+(?:\.\d+)?)\s*x\s*(.+?)\s*(?:[-–]\s*)?(?:\$|Rs\.?|PKR|USD)?\s*([\d,]+(?:\.\d{1,2})?)\s*$/i', $s, $m)) {
            return ['description' => self::cleanName($m[2]), 'quantity' => $m[1], 'unit_price' => self::money($m[3])];
        }
        // Design 2 x $500
        if (preg_match('/^(.+?)\s+(\d+(?:\.\d+)?)\s*x\s*(?:\$|Rs\.?|PKR|USD)?\s*([\d,]+(?:\.\d{1,2})?)\s*$/i', $s, $m)) {
            return ['description' => self::cleanName($m[1]), 'quantity' => $m[2], 'unit_price' => self::money($m[3])];
        }
        // Design $500 x 2
        if (preg_match('/^(.+?)\s+(?:\$|Rs\.?|PKR|USD)?\s*([\d,]+(?:\.\d{1,2})?)\s*x\s*(\d+(?:\.\d+)?)\s*$/i', $s, $m)) {
            return ['description' => self::cleanName($m[1]), 'quantity' => $m[3], 'unit_price' => self::money($m[2])];
        }
        // Design - 2 - 500
        if (preg_match('/^(.+?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*[-–]\s*\$?\s*([\d,]+(?:\.\d{1,2})?)\s*$/', $s, $m)) {
            return ['description' => self::cleanName($m[1]), 'quantity' => $m[2], 'unit_price' => self::money($m[3])];
        }
        // Design - $500 / Design: 500
        if (preg_match('/^(.+?)\s*[-–:]\s*(?:\$|Rs\.?|PKR|USD)?\s*([\d,]+(?:\.\d{1,2})?)\s*$/', $s, $m)) {
            return ['description' => self::cleanName($m[1]), 'quantity' => '1', 'unit_price' => self::money($m[2])];
        }
        // Design $500
        if (preg_match('/^(.+?)\s+(?:\$|Rs\.?)\s*([\d,]+(?:\.\d{1,2})?)\s*$/', $s, $m)) {
            return ['description' => self::cleanName($m[1]), 'quantity' => '1', 'unit_price' => self::money($m[2])];
        }
        return null;
    }

    private static function splitItemText(string $text): array
    {
        $parts = [];
        foreach (preg_split('/[\n;]+/', $text) as $chunk) {
            $c = trim($chunk);
            if ($c === '') continue;
            $comma = array_values(array_filter(array_map('trim', explode(',', $c)), fn ($p) => $p !== ''));
            $allItems = count($comma) > 1;
            foreach ($comma as $p) {
                if (self::parseItemSegment($p) === null) { $allItems = false; break; }
            }
            if ($allItems) {
                array_push($parts, ...$comma);
            } else {
                $parts[] = $c;
            }
        }
        return $parts;
    }

    private static function parseInvoiceItems(string $text, array $lines): array
    {
        $found = [];
        $seen = [];
        $add = function (?array $item) use (&$found, &$seen) {
            if (! $item || ! $item['description']) return;
            $key = strtolower($item['description']).'|'.$item['quantity'].'|'.$item['unit_price'];
            if (isset($seen[$key])) return;
            $seen[$key] = true;
            $found[] = $item;
        };
        if (preg_match('/items?\s*:\s*([\s\S]*)/i', $text, $m)) {
            foreach (self::splitItemText($m[1]) as $seg) $add(self::parseItemSegment($seg));
        }
        foreach ($lines as $line) {
            if (preg_match('/items?\s*:/i', $line)) continue;
            if (preg_match('/\d+\s*x/i', $line)) $add(self::parseItemSegment($line));
        }
        return array_slice($found, 0, 100);
    }

    private static function extractAmounts(string $text): array
    {
        $out = [];
        $seen = [];
        $add = function (string $label, float $value) use (&$out, &$seen) {
            $clean = trim(preg_replace('/\s+x$/i', '', $label));
            if (strlen($clean) < 3 || preg_match('/^(x|to|for|and|the|a|an)$/i', $clean) || $value < 100) return;
            $key = strtolower($clean).'|'.$value;
            if (isset($seen[$key])) return;
            $seen[$key] = true;
            $out[] = ['label' => $clean, 'value' => $value];
        };
        if (preg_match_all('/([A-Za-z][A-Za-z &]{1,30}?)\s*[:\-]?\s*\$([\d,]+(?:\.\d{1,2})?)/', $text, $matches, PREG_SET_ORDER)) {
            foreach ($matches as $m) $add($m[1], (float) str_replace(',', '', $m[2]));
        }
        if (preg_match_all('/\b(budget|total|fee|price|amount|investment|cost)\s*(?:is|:|-|=)?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)/i', $text, $matches, PREG_SET_ORDER)) {
            foreach ($matches as $m) $add($m[1], (float) str_replace(',', '', $m[2]));
        }
        return array_slice($out, 0, 8);
    }

    private static function extractTimelineSteps(string $text): array
    {
        $steps = [];
        foreach (preg_split('/\r?\n/', $text) as $line) {
            if (preg_match('/\b(week|month|phase|day)\s*(\d+)\s*[:\-]?\s*(.+)/i', $line, $m)) {
                $steps[] = ['when' => ucfirst(strtolower($m[1])).' '.$m[2], 'title' => self::clampStr($m[3], 80)];
            }
        }
        return array_slice($steps, 0, 6);
    }

    public static function buildSectionBody(string $heading, array $ctx): string
    {
        $h = strtolower($heading);
        $amounts = $ctx['amounts'] ?? [];
        $steps = $ctx['steps'] ?? [];
        $sentences = $ctx['sentences'] ?? [];
        if (preg_match('/summary|executive|overview|about/', $h) && ! preg_match('/platform/', $h)) {
            if (($ctx['category'] ?? null) === 'company') {
                $where = ! empty($ctx['city']) ? ' based in '.$ctx['city'] : '';
                $body = ! empty($ctx['company'])
                    ? $ctx['company']." is a company$where. This profile introduces the company, its services, how it works, and how to get in touch."
                    : 'This section introduces the company — who we are, what we do, and the results we deliver for our clients.';
                if ($sentences) $body .= "\n\n- ".implode("\n- ", array_slice($sentences, 0, 3));
                return $body;
            }
            $who = array_filter([! empty($ctx['company']) ? "Prepared by {$ctx['company']}" : null, ! empty($ctx['client']) ? "for {$ctx['client']}" : null]);
            $body = $who ? implode(' ', $who).'. This document sets out the plan, the work involved and the next steps.' : 'This section summarises the document — what it covers, why it matters and what happens next.';
            if (count($amounts) >= 2) {
                $kpis = array_map(fn ($a) => self::fmtMoney($a['value']).' | '.$a['label'].' | From your message', array_slice($amounts, 0, 3));
                $body .= "\n\n::: kpis\n".implode("\n", $kpis)."\n:::";
            } elseif ($sentences) {
                $body .= "\n\n- ".implode("\n- ", array_slice($sentences, 0, 3));
            }
            return $body;
        }
        if (preg_match('/timeline|roadmap|schedule|plan/', $h)) {
            if ($steps) {
                $rows = [];
                foreach ($steps as $i => $s) $rows[] = 'Step '.($i + 1).' | '.$s['when'].' | '.$s['title'];
                return "::: timeline\n".implode("\n", $rows)."\n:::";
            }
            return "::: timeline\nStep 1 | Discovery | Agree the scope, goals and success metrics\nStep 2 | Delivery | Do the work in weekly sprints with visible progress\nStep 3 | Review | Check results against the plan and agree next steps\n:::";
        }
        if (preg_match('/investment|pricing|cost|budget|fee|payment/', $h)) {
            if ($amounts) {
                $total = array_sum(array_column($amounts, 'value'));
                $rows = array_map(fn ($a) => '| '.$a['label'].' | $'.self::fmtMoney($a['value']).' |', $amounts);
                return "| Item | Amount |\n|---|---|\n".implode("\n", $rows)."\n| **Total** | **\$".self::fmtMoney($total)."** |";
            }
            return 'Add the priced items here — one row per item, with quantity and unit price.';
        }
        if (preg_match('/findings/', $h)) {
            return "| Issue | Severity | Impact | Recommendation |\n|---|---|---|---|\n| Slow Largest Contentful Paint on key pages | High | Visitors leave before the page loads | Optimise images and defer non-critical scripts |\n| Missing or duplicate title tags | High | Lower click-through from search | Rewrite titles, one unique title per page |\n| Broken internal links (404) | Medium | Dead ends for visitors and search engines | Fix or redirect every broken link |\n| Images without alt text | Medium | Screen-reader users miss the content | Add descriptive alt text to every image |\n| No HTTPS on some pages | High | Browser warnings and lost trust | Force HTTPS everywhere |\n| Missing structured data | Low | No rich results in search | Add schema markup to key templates |\n\nAll rows above are **example findings** — replace them with the results of a real audit before sending.";
        }
        if (preg_match('/performance/', $h)) {
            return "::: gauge Core scores (example data)\nPerformance | 64\nAccessibility | 88\nBest practices | 92\nSEO | 79\n:::\n\n- **Performance 64/100** — the weakest score; page speed is the first fix\n- **Accessibility 88/100** — good, with alt-text and contrast gaps to close\n- **Best practices 92/100** — strong; HTTPS and console errors need a check\n- **SEO 79/100** — titles and structured data are holding the score down";
        }
        if (preg_match('/security/', $h)) {
            return "- **HTTPS:** force it on every page — no mixed content\n- **Headers:** set a content-security policy, X-Frame-Options and HSTS\n- **Forms:** validate on the server, add spam protection and rate limits\n- **Software:** update the CMS, plugins and dependencies; remove unused ones\n- **Backups:** daily automatic backups, tested restores every quarter";
        }
        if (preg_match('/platforms|audience|engagement/', $h)) {
            return "| Platform | Followers | Engagement | Growth (90 days) |\n|---|---|---|---|\n| Instagram | 12,400 | 4.8% | +18% |\n| Facebook | 8,900 | 2.1% | +6% |\n| LinkedIn | 5,600 | 3.4% | +22% |\n| TikTok | 21,300 | 7.2% | +41% |\n| X | 3,200 | 1.4% | +3% |\n\nAll figures above are **example data** — replace them with the real numbers from each platform before sending.";
        }
        if (preg_match('/competitor/', $h)) {
            return "| Competitor | Followers | Posting | What they do well |\n|---|---|---|---|\n| Competitor A | 48,000 | Daily | Short video, every day |\n| Competitor B | 31,000 | 4x/week | Customer stories and reviews |\n| Competitor C | 19,000 | 3x/week | Educational carousels |\n\nWe post less often than the leaders and rarely in video — that is the gap to close first.";
        }
        if (preg_match('/scope|method/', $h)) {
            $scope = $ctx['auditScope'] ?? null;
            $scopeText = $scope === 'internal'
                ? 'Internal audit — the site was reviewed from inside the organisation: code, CMS, analytics and hosting access were available.'
                : ($scope === 'external'
                    ? 'External audit — the site was reviewed from outside, exactly as a visitor and a search engine see it: no internal access was used.'
                    : 'Internal and external audit — the site was reviewed both from inside (code, CMS, analytics, hosting) and from outside, exactly as a visitor and a search engine see it.');
            return $scopeText."\n\n- **Tools:** page-speed and accessibility checks, search-engine crawl, security-header scan, manual review on desktop and mobile\n- **Coverage:** home page, service pages, blog, forms and checkout where present\n- **Period:** the audit reflects the site as found on the audit date; fixes are listed in priority order";
        }
        if (preg_match('/risk|challenge/', $h)) {
            return "| Risk | Likelihood | Impact | Rating |\n|---|---|---|---|\n| Slow pages lose visitors | High | High | Critical |\n| Broken links damage trust | Medium | Medium | High |\n| Missing HTTPS on some pages | Low | High | High |\n| Outdated plugins | Medium | High | High |\n| Thin content on service pages | High | Medium | Medium |\n\nFix Critical and High risks first — they are listed in the Priority Action Plan.";
        }
        // Annual / Business Report writing method: Financials (waterfall +
        // P&L) and Outlook (recommendations + what happens next).
        if (preg_match('/financial/', $h)) {
            return "::: waterfall Profit bridge (\$k, example)\nRevenue | 1,240\nCost of sales | -560\nSalaries | -290\nOverheads | -84\nNet profit | =\n:::\n\n| Line | Amount | Share |\n|---|---|---|\n| Revenue | \$1,240,000 | 100% |\n| Cost of sales | \$560,000 | 45% |\n| Salaries | \$290,000 | 23% |\n| Overheads | \$84,000 | 7% |\n| **Net profit** | **\$306,000** | **25%** |\n\nAll figures above are **example data** — replace them with the real numbers before sending.";
        }
        if (preg_match('/outlook/', $h)) {
            return "The outlook is positive if the three actions below are taken in the next quarter.\n\n1. Renegotiate the two largest supplier contracts before renewal\n2. Launch a mid-market referral programme to diversify revenue\n3. Introduce quarterly pricing reviews for enterprise accounts\n\nNext review: end of next quarter, against the same measures used in this report.";
        }
        // A section the user asked to visualise: use the chart type they
        // named ($ctx['chartTypes'] from detectChartTypes), default column.
        if (preg_match('/chart|visual/', $h)) {
            $type = ($ctx['chartTypes'][0] ?? null) ?: 'column';
            $label = self::chartLabel($type);
            return "::: $type $label (example)\nMonth | Sales\nJanuary | 120\nFebruary | 154\nMarch | 181\n:::\n\nAll figures above are **example data** — replace them with the real numbers before sending.";
        }
        if (preg_match('/contact/', $h)) {
            return "- **Email:** add your email address\n- **Phone:** add your phone number\n- **Website:** add your website";
        }
        if ($sentences) return '- '.implode("\n- ", array_slice($sentences, 0, 3));
        return 'Add the details for this section here.';
    }

    private static function parseSections(string $text, array $lines, bool $itemsPresent): array
    {
        $sections = [];
        $seen = [];
        $add = function (string $heading, string $body = '') use (&$sections, &$seen) {
            $h = trim(self::clampStr($heading, 180), "\"'");
            if ($h === '' || isset($seen[strtolower($h)])) return;
            $seen[strtolower($h)] = true;
            $sections[] = ['heading' => $h, 'body' => self::clampStr($body, 20000)];
        };
        $last = null;
        foreach ($lines as $rawLine) {
            $line = trim($rawLine);
            if ($line === '') continue;
            $lower = strtolower($line);
            // "sections: Summary, Timeline, ..." — inline list, anywhere in the line.
            if (preg_match('/sections?\s*:\s*(.+)$/i', $line, $m)) {
                foreach (array_filter(array_map('trim', preg_split('/[,;]/', $m[1]))) as $part) {
                    $clean = preg_replace('/^\d+[.)]\s*/', '', $part);
                    if (preg_match('/^(.+?)\s*[-–:]\s+(.+)$/', $clean, $d) && ! preg_match('/^\d+$/', $d[2])) $add($d[1], $d[2]);
                    else $add($clean);
                }
                $last = $sections ? count($sections) - 1 : null;
                continue;
            }
            if (preg_match('/^(?:add\s+(?:a\s+)?section|section)\s*[:\-]?\s*(.+)$/i', $line, $m)) {
                if (preg_match('/^(.+?)\s*[-–:]\s+(.+)$/', $m[1], $d)) $add($d[1], $d[2]);
                else $add($m[1]);
                $last = $sections ? count($sections) - 1 : null;
                continue;
            }
            if (preg_match('/^(\d+)[.)]\s+(.+)$/', $line, $m) && ! $itemsPresent) {
                if (preg_match('/^(.+?)\s*[-–:]\s+(.+)$/', $m[2], $d)) $add($d[1], $d[2]);
                else $add($m[2]);
                $last = $sections ? count($sections) - 1 : null;
                continue;
            }
            if (stripos($text, 'section') !== false && preg_match('/^([A-Z][\w &]{2,40})\s*:\s+(.+)$/', $line, $m)
                && ! in_array(strtolower($m[1]), self::FIELD_LABELS, true)) {
                $add($m[1], $m[2]);
                $last = $sections ? count($sections) - 1 : null;
                continue;
            }
            if ($last !== null && ($sections[$last]['body'] ?? '') === ''
                && ! preg_match('/^(company|client|bill to|title|subtitle|author|template|accent|colour|color|currency|tax|discount|items?)\b/i', $lower)) {
                $sections[$last]['body'] = self::clampStr($line, 20000);
            }
        }
        return array_slice($sections, 0, 30);
    }

    /**
     * @return array{reply:string, patch:array, summary:array, needs_more:bool, checklist:array, full_build:bool, evidence:array}
     */
    public static function parse(string $message, array $doc = []): array
    {
        $text = trim($message);
        $lines = array_values(array_filter(array_map('trim', preg_split('/\r?\n/', $text)), fn ($l) => $l !== ''));
        $lower = strtolower($text);
        $empty = ['reply' => '', 'patch' => [], 'summary' => [], 'needs_more' => true, 'checklist' => [], 'full_build' => false, 'evidence' => []];
        if ($text === '') {
            $empty['reply'] = 'Type what PDF you want — for example: “Make an invoice for Acme, bill to Sara, items: Design 2 x $500”.';
            return $empty;
        }

        $reset = (bool) preg_match('/\b(new|replace|naya|nayi|fresh|start over|dobara|phir se)\b/i', $lower);
        $reportTypeInfo = self::detectReportType($lower);
        $reportType = $reportTypeInfo['type'] ?? null;
        $auditScope = $reportTypeInfo['scope'] ?? null;
        $chartTypes = self::detectChartTypes($lower);
        $category = $reportType ? self::REPORT_TYPES[$reportType]['category'] : self::detectCategory($lower);
        $effectiveCategory = $category ?: ($doc['category'] ?? 'proposal');
        $categoryChanged = $category && isset($doc['category']) && $category !== $doc['category'];
        $reportTypeChanged = $reportType && ($doc['report_type'] ?? null) !== $reportType;
        $fullBuild = (bool) (preg_match('/\b(poora|pura|full|complete)\b[^.\n]{0,30}\b(pdf|document|doc|file)\b/i', $lower)
            || preg_match('/\bmake (a )?full pdf\b/i', $lower) || preg_match('/\b(poora|pura) pdf banao\b/i', $lower));
        $replace = $reset || $categoryChanged || $fullBuild || $reportTypeChanged;

        $patch = [];
        if ($category) $patch['category'] = $category;
        if ($reportType) $patch['report_type'] = $reportType;
        if ($auditScope) $patch['audit_scope'] = $auditScope;
        if ($chartTypes) $patch['chart_types'] = $chartTypes;
        if ($replace) $patch['replace_sections'] = true;
        if ($fullBuild) { $patch['full_build'] = true; $patch['use_starter'] = true; }

        $cityField = self::fieldValue($text, 'city');
        if (! $cityField && preg_match('/,\s*in\s+([A-Z][\w ]{1,40})/', $text, $m)) $cityField = $m[1];
        if ($cityField) $patch['city'] = self::cleanName($cityField);

        $titleField = self::fieldValue($text, 'title');
        if (! $titleField && preg_match('/titled\s+["\']?([^"\'\n,]+)/i', $text, $m)) $titleField = $m[1];
        if ($titleField) $patch['title'] = self::clampStr($titleField, 150);

        $companyField = self::fieldValue($text, '(?:company|my company|company name)');
        if (! $companyField && preg_match('/\bfrom\s+([A-Z][^,\n]{1,60})/', $text, $m)) $companyField = $m[1];
        // "Company profile for Acme" starts with "company" — fieldValue
        // would capture "profile for Acme" as the name. The profile
        // pattern below handles that phrasing instead.
        $companyIsProfilePhrase = $companyField && preg_match('/^profile\b/i', trim($companyField));
        $clientField = self::fieldValue($text, '(?:client|bill to|prepared for|client name)');
        $companyName = $companyField && ! $companyIsProfilePhrase ? self::cleanName($companyField) : null;
        $clientName = $clientField ? self::cleanName($clientField) : null;
        if (preg_match('/\bfor\s+([A-Z][^,\n]{1,60})/', $text, $m)) {
            $name = self::cleanName($m[1]);
            // Audits/reports are "for" the company being audited — that is
            // the company, not a client.
            if ($reportType && ! $companyName) $companyName = $name;
            elseif (! $companyName && $clientField) $companyName = $name;
            elseif (! $clientName) $clientName = $name;
        }
        // "Acme Studio ke liye" (Roman Urdu "for Acme Studio").
        if ($reportType && ! $companyName) {
            $before = preg_split('/ke liye/i', $text)[0];
            if (preg_match('/([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*)\s*,?\s*$/', $before, $m)
                && ! preg_match('/^(website|social media|business|audit|report|proposal|technical)\b/i', $m[1])) {
                $companyName = self::cleanName($m[1]);
            }
        }
        // "for Acme Studio, Lahore" — the word after the company is the city.
        if (! $cityField && preg_match('/\bfor\s+[A-Z][^,\n]+,\s*([A-Z][A-Za-z ]{2,30})/', $text, $m)
            && ! preg_match('/internal|external|audit|report|proposal|section|template|accent/i', $m[1])) {
            $patch['city'] = self::cleanName($m[1]);
        }
        // "company profile for Acme Studio" — the company being profiled.
        if (preg_match('/company profile (?:for|of)\s+([A-Z][^,\n]{1,60})/i', $text, $m) && ! $companyName) {
            $companyName = self::cleanName($m[1]);
        }
        if ($companyName) $patch['company_name'] = $companyName;
        if ($clientName) $patch['client_name'] = $clientName;

        $authorField = self::fieldValue($text, '(?:author|prepared by)');
        if ($authorField) $patch['author'] = self::cleanName($authorField);
        $subtitleField = self::fieldValue($text, 'subtitle');
        if ($subtitleField) $patch['subtitle'] = self::clampStr($subtitleField, 500);

        $namedTemplate = (bool) preg_match('/\b(atelier|northstar|monograph|signal|gridline|canvas)\b/', $lower, $m);
        if ($namedTemplate) $patch['template_id'] = $m[1];

        $accentFromUser = false;
        if (preg_match('/#[0-9a-fA-F]{6}\b/', $text, $m)) {
            $patch['accent'] = strtoupper($m[0]);
            $accentFromUser = true;
        } else {
            $names = implode('|', array_keys(self::COLOURS));
            if (preg_match('/(?:accent|colour|color|theme)\s*(?:is|to|:|-|=)?\s*('.$names.')\b/i', $lower, $m)
                || preg_match('/\buse\s+('.$names.')\b/i', $lower, $m)
                || preg_match('/\b('.$names.')\s+(?:colour|color|theme|accent)\b/i', $lower, $m)) {
                $patch['accent'] = self::COLOURS[strtolower($m[1])];
                $accentFromUser = true;
            }
        }
        // Report types have their own modern design defaults.
        $designKey = $reportType ?: $effectiveCategory;
        if (($fullBuild || $categoryChanged || $reportTypeChanged) && ! isset($patch['template_id'])) $patch['template_id'] = self::DEFAULT_TEMPLATE[$designKey] ?? self::DEFAULT_TEMPLATE[$effectiveCategory];
        if (($fullBuild || $categoryChanged || $reportTypeChanged) && ! isset($patch['accent'])) $patch['accent'] = self::DEFAULT_ACCENT[$designKey] ?? self::DEFAULT_ACCENT[$effectiveCategory];
        if ($reportType && ! isset($patch['cover_style'])) $patch['cover_style'] = self::REPORT_COVERS[$reportType];

        $items = self::parseInvoiceItems($text, $lines);
        $invoicePatch = [];
        if ($items) {
            $invoicePatch['items'] = $items;
            if ($replace || $categoryChanged) $invoicePatch['replace_items'] = true;
        }
        if (preg_match('/currency\s*[:\-]?\s*(USD|EUR|GBP|PKR|INR|AED|SAR|CAD|AUD)/i', $text, $m)) $invoicePatch['currency'] = strtoupper($m[1]);
        elseif (preg_match('/\bPKR\b|Rs\.?\s/i', $text)) $invoicePatch['currency'] = 'PKR';
        if (preg_match('/tax\s*(?:rate)?\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*%/i', $text, $m)) $invoicePatch['tax_rate'] = $m[1];
        if (preg_match('/discount\s*[:\-]?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)/i', $text, $m)) $invoicePatch['discount'] = self::money($m[1]);
        if (preg_match('/(?:amount\s+)?paid\s*[:\-]?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)/i', $text, $m)) $invoicePatch['amount_paid'] = self::money($m[1]);
        if (preg_match('/invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([\w-]+)/i', $text, $m)) $invoicePatch['number'] = self::clampStr($m[1], 40);
        if (preg_match('/due\s*(?:date)?\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})/i', $text, $m)) $invoicePatch['due_date'] = $m[1];
        if ($invoicePatch) $patch['invoice'] = $invoicePatch;

        $amounts = self::extractAmounts($text);
        $steps = self::extractTimelineSteps($text);
        $sentences = array_values(array_filter(array_map('trim', preg_split('/[.\n]/', $text)), fn ($s) => strlen($s) > 12 && strlen($s) <= 160 && ! preg_match('/^(company|client|bill to|title|subtitle|author|template|accent|colour|color|currency|tax|discount|items?|section)/i', $s) && ! preg_match('/sections?\s*:|poora|pura|banao|make (a )?full|template|accent/i', $s)));
        $sentences = array_slice($sentences, 0, 5);
        $ctx = ['company' => $companyName, 'client' => $clientName, 'amounts' => $amounts, 'steps' => $steps, 'sentences' => $sentences, 'category' => $effectiveCategory, 'city' => $cityField ?: ($patch['city'] ?? null), 'auditScope' => $auditScope, 'chartTypes' => $chartTypes];
        $explicitSections = $effectiveCategory === 'invoice' ? [] : self::parseSections($text, $lines, count($items) > 0);
        $sections = array_map(fn ($s) => $s['body'] !== '' ? $s : [...$s, 'body' => self::buildSectionBody($s['heading'], $ctx)], $explicitSections);
        if ($sections) {
            $patch['sections'] = $sections;
            $patch['use_starter'] = false;
        } elseif ($reportType) {
            // Modern report type, no sections listed: that type's starter
            // sections (headings from REPORT_TYPES, bodies from
            // buildSectionBody — the frontend preset owns the full bodies).
            $sections = array_map(fn ($h) => ['heading' => $h, 'body' => self::buildSectionBody($h, $ctx)], self::REPORT_TYPES[$reportType]['sections']);
            $patch['sections'] = $sections;
            $patch['use_starter'] = true;
            if (! isset($patch['title']) && ! $titleField) {
                $patch['title'] = self::clampStr($companyName ? self::REPORT_TYPES[$reportType]['label'].' — '.$companyName : self::REPORT_TYPES[$reportType]['label'], 150);
            }
        } elseif ($fullBuild || $categoryChanged) {
            $patch['use_starter'] = true;
            $details = [];
            if ($companyName) $details[] = "- **Company:** $companyName";
            if ($clientName) $details[] = '- **'.($effectiveCategory === 'invoice' ? 'Bill to' : 'Client').":** $clientName";
            if ($authorField) $details[] = "- **Prepared by:** {$patch['author']}";
            if ($amounts) $details[] = '- **Amounts:** '.implode(', ', array_map(fn ($a) => $a['label'].' $'.self::fmtMoney($a['value']), $amounts));
            if ($items) $details[] = '- **Items:** '.implode(', ', array_map(fn ($i) => $i['description'].' '.$i['quantity'].' × $'.$i['unit_price'], $items));
            if ($details) $patch['extra_sections'] = [['heading' => 'Key Details', 'body' => implode("\n", $details)]];
        }

        if (! isset($patch['title']) && $reportType) {
            $patch['title'] = self::clampStr($companyName ? self::REPORT_TYPES[$reportType]['label'].' — '.$companyName : self::REPORT_TYPES[$reportType]['label'], 150);
        }
        if (! isset($patch['title']) && $clientName && $category && $category !== 'invoice' && $category !== 'company') {
            $patch['title'] = self::clampStr(self::CATEGORY_LABELS[$category].' for '.$clientName, 150);
        }

        // Design engine (mirrors frontend aiChat.js): on a full build, or
        // when the user asks the chatbot to design it itself ("khud design
        // karo", "Claude jaisa design"), compose a design from principles
        // instead of picking a fixed template. A named template wins.
        $wantsDesign = DesignEngine::detectDesignRequest($lower);
        if (($fullBuild || $wantsDesign) && ! $namedTemplate) {
            $tone = DesignEngine::detectTone($lower, $reportType ?: $effectiveCategory);
            $design = DesignEngine::designDocument([
                'category' => $reportType ?: $effectiveCategory, 'tone' => $tone,
                'company' => $companyName, 'title' => $patch['title'] ?? '',
                'accent' => $accentFromUser ? ($patch['accent'] ?? null) : null,
                'seed' => ($reportType ?: $effectiveCategory).'|'.($patch['title'] ?? '').'|'.($companyName ?? ''),
            ]);
            $patch['design'] = $design;
            $patch['design_tokens'] = $design;
            // The composed palette drives the document — unless the user chose a colour.
            if (! $accentFromUser) $patch['accent'] = $design['palette']['primary'];
            if (! isset($patch['cover_style'])) $patch['cover_style'] = $design['cover']['fallback_cover_style'];
        }

        // Pasted raw data with no document type: do not dead-end. A table,
        // CSV block or JSON array becomes a generic data report instead of
        // the "couldn't pick out any details" reply (mirrors aiChat.js).
        if ($patch === []) {
            $fallback = self::parseStructuredData($text);
            if ($fallback !== null) {
                $patch = $fallback;
                $category = 'report';
                $effectiveCategory = 'report';
                $sections = $fallback['sections'] ?? [];
                $fullBuild = true;
            }
        }

        // Evidence: every fact records where it came from. Starter figures
        // are 'example', never real business facts.
        $evidence = [];
        if ($companyName) $evidence[] = ['field' => 'company_name', 'value' => $companyName, 'source' => 'user'];
        if ($clientName) $evidence[] = ['field' => 'client_name', 'value' => $clientName, 'source' => 'user'];
        foreach ($items as $i) $evidence[] = ['field' => 'invoice_item', 'value' => $i['description'].' '.$i['quantity'].' × '.$i['unit_price'], 'source' => 'user'];
        foreach ($sections as $s) $evidence[] = ['field' => 'section', 'value' => $s['heading'], 'source' => 'user'];
        if ($patch['use_starter'] ?? false) $evidence[] = ['field' => 'starter_sections', 'value' => implode(', ', $reportType ? self::REPORT_TYPES[$reportType]['sections'] : (self::PRESET_SECTIONS[$effectiveCategory] ?? [])), 'source' => 'example'];
        $patch['evidence'] = $evidence;

        $summary = [];
        if ($category) $summary[] = 'Type: '.self::CATEGORY_LABELS[$category];
        if ($reportType) $summary[] = 'Report type: '.self::REPORT_TYPES[$reportType]['label'];
        if ($auditScope) $summary[] = 'Audit scope: '.($auditScope === 'both' ? 'Internal + External' : $auditScope);
        // Writing method for the type (see REPORT_METHODS).
        $methodKey = $reportType ?: (($fullBuild || $categoryChanged) && in_array($effectiveCategory, ['report', 'proposal'], true) ? $effectiveCategory : null);
        if ($methodKey && isset(self::REPORT_METHODS[$methodKey])) $summary[] = 'Method: '.self::methodSteps($methodKey);
        if ($chartTypes) $summary[] = 'Charts: '.implode(', ', array_map(fn ($id) => self::chartLabel($id), $chartTypes));
        if (isset($patch['design'])) {
            $summary[] = 'Design: '.$patch['design']['tone'].' tone · '.$patch['design']['cover']['composition'].' cover · '.$patch['design']['typography']['pairing_label'];
            $summary[] = 'Design rationale: '.$patch['design']['rationale'];
        }
        if (isset($patch['title'])) $summary[] = 'Title: '.$patch['title'];
        if ($companyName) $summary[] = 'Company: '.$companyName;
        if ($clientName) $summary[] = ($effectiveCategory === 'invoice' ? 'Bill to' : 'Client').': '.$clientName;
        if ($authorField) $summary[] = 'Prepared by: '.$patch['author'];
        if (isset($patch['template_id'])) $summary[] = 'Template: '.$patch['template_id'];
        if (isset($patch['accent'])) $summary[] = 'Accent: '.$patch['accent'];
        if (isset($invoicePatch['currency'])) $summary[] = 'Currency: '.$invoicePatch['currency'];
        if ($items) {
            $total = array_sum(array_map(fn ($i) => (float) $i['quantity'] * (float) $i['unit_price'], $items));
            $summary[] = 'Items: '.count($items).' — '.implode('; ', array_map(fn ($i) => $i['description'].' '.$i['quantity'].' × '.$i['unit_price'], $items)).' (total '.number_format($total, 2).')';
        }
        if ($sections) $summary[] = 'Sections: '.implode(', ', array_column($sections, 'heading'));
        if ($replace && $sections) $summary[] = 'Replaces the current sections.';
        if ($replace && $items) $summary[] = 'Replaces the current invoice items.';

        $starterCount = count($reportType ? self::REPORT_TYPES[$reportType]['sections'] : (self::PRESET_SECTIONS[$effectiveCategory] ?? []));
        $sectionCount = $sections ? count($sections) : (($patch['use_starter'] ?? false) ? $starterCount + (isset($patch['extra_sections']) ? 1 : 0) : count($doc['sections'] ?? []));
        $checklist = [];
        if ($category || $fullBuild) $checklist[] = '✓ Document type: '.self::CATEGORY_LABELS[$effectiveCategory];
        $checklist[] = '✓ Sections built: '.$sectionCount.($sections ? ' — '.implode(', ', array_column($sections, 'heading')) : ' (starter content)');
        $checklist[] = '✓ Formatting: headings, lists, tables, KPIs and charts where the data fits';
        if (isset($patch['design'])) {
            $checklist[] = '✓ Design composed by the chatbot: '.$patch['design']['tone'].' tone, '.$patch['design']['cover']['composition'].' cover, '.$patch['design']['typography']['pairing_label'].' — '.$patch['design']['palette']['name'].' palette';
        } elseif (isset($patch['template_id']) || isset($patch['accent'])) {
            $checklist[] = '✓ Design picked: template '.($patch['template_id'] ?? $doc['template_id'] ?? '—').', accent '.($patch['accent'] ?? $doc['accent'] ?? '—');
        }
        if ($companyName || $clientName) $checklist[] = '✓ Business details filled: '.implode(' / ', array_filter([$companyName, $clientName]));
        if ($items) $checklist[] = '✓ Invoice items filled: '.count($items);
        if ($patch['use_starter'] ?? false) $checklist[] = '⚠ Starter example figures included — verify and replace them before sending.';
        $checklist[] = '✓ Ready to Export PDF — 1 click, no manual section work left';

        $detected = array_diff_key($patch, ['evidence' => true]);
        $needsMore = empty($detected)
            || ($effectiveCategory === 'invoice' && ! $items && ! $companyName && ! $clientName && ! isset($patch['title']));
        // $patch always carries an 'evidence' key, so test what was actually detected.
        if (empty($detected)) {
            $reply = 'I couldn’t pick out any document details from that. Try something like: “Make an invoice for Acme, bill to Sara, items: Design 2 x $500, Hosting 1 x $200” — or tell me the document type and a title.';
        } elseif ($needsMore && $effectiveCategory === 'invoice') {
            $reply = 'Got the invoice details so far — add the line items and I’ll fill the rest. For example: “items: Design 2 x $500, Hosting 1 x $200”.';
        } else {
            $reply = 'Got it — here’s what I understood. Press Apply to update the editor, then Export PDF when you’re happy.';
        }

        return [
            'reply' => $reply, 'patch' => self::sanitizePatch($patch), 'summary' => $summary,
            'needs_more' => $needsMore, 'checklist' => $checklist, 'full_build' => $fullBuild, 'evidence' => $evidence,
        ];
    }

    /**
     * Pasted raw data (JSON rows, CSV/table text) with no document type
     * becomes a generic data report patch instead of a dead end. Mirrors
     * parseStructuredData() in frontend/src/lib/aiChat.js — keep in sync.
     * Returns null when the text is not structured data.
     */
    public static function parseStructuredData(string $text): ?array
    {
        $text = trim($text);
        if ($text === '') return null;
        $decoded = json_decode($text, true);
        if (is_array($decoded)) {
            $rows = null;
            if (isset($decoded[0]) && is_array($decoded[0])) $rows = $decoded;
            foreach (['rows', 'data', 'items', 'daily_sales', 'monthly'] as $k) {
                if (isset($decoded[$k]) && is_array($decoded[$k]) && isset($decoded[$k][0]) && is_array($decoded[$k][0])) { $rows = $decoded[$k]; break; }
            }
            if (is_array($rows) && count($rows) >= 2) {
                return self::structuredPatch($rows, self::inferDataTitle(array_keys($rows[0])));
            }
            if (isset($decoded['title']) || isset($decoded['company_name']) || isset($decoded['sections'])) {
                $patch = [];
                foreach (['title' => 150, 'company_name' => 150, 'client_name' => 150, 'author' => 150] as $k => $max) {
                    if (isset($decoded[$k]) && is_string($decoded[$k])) $patch[$k] = self::clampStr($decoded[$k], $max);
                }
                if (isset($decoded['category']) && in_array($decoded['category'], self::CATEGORIES, true)) $patch['category'] = $decoded['category'];
                if (! empty($decoded['sections']) && is_array($decoded['sections'])) {
                    $patch['sections'] = array_slice(array_values(array_filter(array_map(fn ($s) => is_array($s) && ! empty($s['heading'])
                        ? ['heading' => self::clampStr((string) $s['heading'], 180), 'body' => self::clampStr((string) ($s['body'] ?? ''), 20000)] : null, $decoded['sections']))), 0, 30);
                }
                if ($patch !== []) {
                    $patch['full_build'] = true;
                    $patch['replace_sections'] = true;
                    return $patch;
                }
            }
        }
        // Tabular text: a header row + at least 2 data rows, one delimiter.
        $lines = array_values(array_filter(array_map('trim', preg_split('/\r?\n/', $text)), fn ($l) => $l !== ''));
        if (count($lines) >= 3) {
            foreach ([',', "\t", '|', ';'] as $d) {
                $counts = array_map(fn ($l) => count($d === ',' ? str_getcsv($l) : array_map('trim', explode($d, $l))), $lines);
                $freq = array_count_values($counts);
                arsort($freq);
                $cols = (int) array_key_first($freq);
                if ($cols < 2 || $freq[$cols] < count($lines) - 1) continue;
                $split = fn ($l) => $d === ',' ? str_getcsv($l) : array_map('trim', explode($d, $l));
                $header = $split($lines[0]);
                $rows = [];
                foreach (array_slice($lines, 1) as $l) {
                    $cells = $split($l);
                    if (count($cells) !== $cols) continue;
                    $row = [];
                    foreach ($header as $i => $h) $row[trim((string) $h) !== '' ? trim((string) $h) : 'column '.($i + 1)] = $cells[$i];
                    $rows[] = $row;
                }
                if (count($rows) >= 2) return self::structuredPatch($rows, self::inferDataTitle($header));
            }
        }
        return null;
    }

    private static function inferDataTitle(array $columns): string
    {
        $joined = ' '.mb_strtolower(implode(' ', array_map('strval', $columns)));
        foreach (['sales' => 'Sales Report', 'revenue' => 'Revenue Report', 'order' => 'Orders Report', 'customer' => 'Customer Report', 'product' => 'Product Report', 'employee' => 'Employee Report', 'feedback' => 'Feedback Report', 'visitor' => 'Website Traffic Report', 'expense' => 'Expense Report'] as $kw => $title) {
            if (str_contains($joined, $kw)) return $title;
        }
        return 'Data Report';
    }

    /** Rows (array of assoc arrays) → a generic report patch with overview + table. */
    private static function structuredPatch(array $rows, string $title): array
    {
        $columns = array_keys($rows[0]);
        $totals = [];
        foreach ($columns as $col) {
            $nums = [];
            foreach ($rows as $r) {
                if (isset($r[$col]) && is_numeric(str_replace([',', ' '], '', (string) $r[$col]))) $nums[] = (float) str_replace([',', ' '], '', (string) $r[$col]);
            }
            if (count($nums) === count($rows) && $nums !== []) $totals[] = '- **Total '.$col.':** '.number_format(array_sum($nums), 0);
        }
        $overview = '- **Rows:** '.count($rows)."\n- **Columns:** ".implode(', ', $columns);
        if ($totals !== []) $overview .= "\n".implode("\n", $totals);
        $table = '| '.implode(' | ', $columns)." |\n| ".implode(' | ', array_fill(0, count($columns), '---'))." |";
        foreach (array_slice($rows, 0, 30) as $r) {
            $table .= "\n| ".implode(' | ', array_map(fn ($c) => str_replace('|', '/', (string) ($r[$c] ?? '')), $columns)).' |';
        }
        if (count($rows) > 30) $table .= "\n\n(Showing the first 30 of ".count($rows)." rows.)";
        return [
            'category' => 'report', 'title' => $title, 'full_build' => true,
            'use_starter' => false, 'replace_sections' => true,
            'sections' => [
                ['heading' => 'Data Overview', 'body' => $overview],
                ['heading' => 'Data Table', 'body' => $table],
            ],
        ];
    }

    /** Keep only known patch keys, within backend limits. Used for LLM output too. */
    public static function sanitizePatch(array $patch): array
    {
        $out = [];
        if (isset($patch['category']) && in_array($patch['category'], self::CATEGORIES, true)) $out['category'] = $patch['category'];
        if (isset($patch['report_type']) && isset(self::REPORT_TYPES[$patch['report_type']])) $out['report_type'] = $patch['report_type'];
        if (isset($patch['audit_scope']) && in_array($patch['audit_scope'], ['internal', 'external', 'both'], true)) $out['audit_scope'] = $patch['audit_scope'];
        if (! empty($patch['chart_types']) && is_array($patch['chart_types'])) {
            $valid = array_keys(ChartBuilder::TYPES);
            $out['chart_types'] = array_values(array_filter(array_unique($patch['chart_types']), fn ($id) => in_array($id, $valid, true)));
        }
        foreach (['title' => 150, 'subtitle' => 500, 'company_name' => 150, 'company_details' => 600, 'client_name' => 150, 'client_details' => 600, 'author' => 150, 'reference' => 60, 'footer_note' => 120, 'document_date' => 10, 'city' => 100] as $k => $max) {
            if (isset($patch[$k]) && is_string($patch[$k])) $out[$k] = self::clampStr($patch[$k], $max);
        }
        if (isset($patch['template_id']) && in_array($patch['template_id'], self::TEMPLATES, true)) $out['template_id'] = $patch['template_id'];
        if (isset($patch['accent']) && preg_match('/^#[0-9A-Fa-f]{6}$/', (string) $patch['accent'])) $out['accent'] = strtoupper((string) $patch['accent']);
        if (isset($patch['secondary']) && preg_match('/^#[0-9A-Fa-f]{6}$/', (string) $patch['secondary'])) $out['secondary'] = strtoupper((string) $patch['secondary']);
        if (isset($patch['cover_style']) && is_string($patch['cover_style'])) $out['cover_style'] = self::clampStr($patch['cover_style'], 60);
        // Composed design spec (DesignEngine) — accepted only when it is a
        // valid spec from this engine, so arbitrary LLM output cannot
        // smuggle in design tokens.
        if (! empty($patch['design']) && is_array($patch['design'])
            && ($patch['design']['engine'] ?? null) === DesignEngine::VERSION
            && DesignEngine::validateDesignSpec($patch['design']) === []) {
            $out['design'] = $patch['design'];
            $out['design_tokens'] = $patch['design'];
        }
        foreach (['full_build', 'use_starter', 'replace_sections'] as $k) {
            if (! empty($patch[$k])) $out[$k] = true;
        }
        foreach (['sections', 'extra_sections', 'append_sections'] as $k) {
            if (! empty($patch[$k]) && is_array($patch[$k])) {
                $out[$k] = array_slice(array_values(array_filter(array_map(fn ($s) => is_array($s) && ! empty($s['heading'])
                    ? ['heading' => self::clampStr($s['heading'], 180), 'body' => self::clampStr($s['body'] ?? '', 20000)] : null, $patch[$k]))), 0, 30);
            }
        }
        if (! empty($patch['invoice']) && is_array($patch['invoice'])) {
            $inv = [];
            foreach (['number' => 40, 'currency' => 10, 'tax_label' => 30, 'payment_details' => 1000, 'notes' => 2000] as $k => $max) {
                if (isset($patch['invoice'][$k])) $inv[$k] = self::clampStr($patch['invoice'][$k], $max);
            }
            foreach (['tax_rate', 'discount', 'amount_paid'] as $k) {
                if (isset($patch['invoice'][$k]) && is_numeric($patch['invoice'][$k])) $inv[$k] = (string) $patch['invoice'][$k];
            }
            if (isset($patch['invoice']['due_date']) && preg_match('/^\d{4}-\d{2}-\d{2}$/', (string) $patch['invoice']['due_date'])) $inv['due_date'] = $patch['invoice']['due_date'];
            if (! empty($patch['invoice']['replace_items'])) $inv['replace_items'] = true;
            if (! empty($patch['invoice']['items']) && is_array($patch['invoice']['items'])) {
                $inv['items'] = array_slice(array_values(array_filter(array_map(fn ($i) => is_array($i) && ! empty($i['description'])
                    ? ['description' => self::clampStr($i['description'], 200), 'details' => self::clampStr($i['details'] ?? '', 400),
                       'quantity' => (string) (is_numeric($i['quantity'] ?? null) ? $i['quantity'] : '1'),
                       'unit_price' => (string) (is_numeric($i['unit_price'] ?? null) ? $i['unit_price'] : '0')] : null, $patch['invoice']['items']))), 0, 100);
            }
            $out['invoice'] = $inv;
        }
        if (! empty($patch['evidence']) && is_array($patch['evidence'])) {
            $out['evidence'] = array_values(array_filter(array_map(fn ($e) => is_array($e) && isset($e['field'], $e['value'], $e['source'])
                ? ['field' => self::clampStr($e['field'], 60), 'value' => self::clampStr($e['value'], 500), 'source' => in_array($e['source'], ['user', 'google_places', 'google_knowledge_graph', 'example'], true) ? $e['source'] : 'user'] : null, $patch['evidence'])));
        }
        return $out;
    }

    /**
     * Merge a patch into a document array. Starter loading for a new type
     * is owned by the frontend (applyPreset); here a category change sets
     * the type + preset title and keeps existing sections unless the patch
     * supplies replacements.
     */
    public static function applyPatch(array $doc, array $patch): array
    {
        $patch = self::sanitizePatch($patch);
        $next = $doc;
        $categoryChanged = isset($patch['category']) && ($doc['category'] ?? null) !== $patch['category'];
        if ($categoryChanged) {
            $next['category'] = $patch['category'];
            $next['title'] = self::PRESET_TITLES[$patch['category']];
        }
        foreach (['title', 'subtitle', 'company_name', 'company_details', 'client_name', 'client_details', 'author', 'reference', 'footer_note', 'document_date', 'template_id', 'accent', 'secondary', 'cover_style', 'chart_types', 'design', 'design_tokens'] as $k) {
            if (isset($patch[$k])) $next[$k] = $patch[$k];
        }
        // A composed design also sets the document typography and, when no
        // cover was chosen, the fallback cover style for renderers that
        // need a fixed cover id (the real cover lives in design.cover).
        if (! empty($patch['design']['typography']['typography'])) $next['typography'] = $patch['design']['typography']['typography'];
        if (! empty($patch['design']['cover']['fallback_cover_style']) && empty($patch['cover_style'])) $next['cover_style'] = $patch['design']['cover']['fallback_cover_style'];
        if (! empty($patch['extra_sections'])) {
            $next['sections'] = [...$patch['extra_sections'], ...($next['sections'] ?? [])];
            $next['sections'] = array_slice($next['sections'], 0, 30);
        }
        if (! empty($patch['sections'])) {
            $next['sections'] = ! empty($patch['replace_sections']) || $categoryChanged
                ? $patch['sections'] : [...($next['sections'] ?? []), ...$patch['sections']];
            $next['sections'] = array_slice($next['sections'], 0, 30);
        }
        if (! empty($patch['append_sections'])) {
            $next['sections'] = array_slice([...($next['sections'] ?? []), ...$patch['append_sections']], 0, 30);
        }
        if (! empty($patch['invoice']) && is_array($patch['invoice'])) {
            $inv = $next['invoice'] ?? [];
            foreach ($patch['invoice'] as $k => $v) {
                if ($k !== 'items' && $k !== 'replace_items') $inv[$k] = $v;
            }
            if (! empty($patch['invoice']['items'])) {
                $existing = array_values(array_filter($inv['items'] ?? [], fn ($i) => ! empty($i['description'])));
                $inv['items'] = ! empty($patch['invoice']['replace_items']) || $categoryChanged
                    ? $patch['invoice']['items'] : [...$existing, ...$patch['invoice']['items']];
                $inv['items'] = array_slice($inv['items'], 0, 100);
            }
            $next['invoice'] = $inv;
        }
        return $next;
    }
}
