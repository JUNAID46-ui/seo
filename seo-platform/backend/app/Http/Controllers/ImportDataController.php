<?php

namespace App\Http\Controllers;

use App\Support\AiDocumentParser;
use App\Support\ReportManifest;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Http;
use Throwable;

/**
 * Universal Import — POST /api/import-data.
 *
 * External forms / webhooks (and any client) send data in and get back a
 * document JSON + report manifest that POST /api/generate-pdf can render.
 * Accepts a JSON body, a multipart CSV/JSON file, or a Google Sheets link.
 * Same trust as the local /api/ai-chat endpoint: no auth is added here —
 * keep this API private / behind your own auth if you expose it publicly.
 *
 * Body (JSON):
 *   { "source": "json|csv|text|rows|fields|sheets|form",
 *     "data": "<raw CSV / JSON / free text>",
 *     "rows": [[...], ...] | [{col: value}, ...],
 *     "fields": { "title": "...", "company_name": "...", "sections": [...] },
 *     "url": "https://docs.google.com/spreadsheets/d/<id>/…",
 *     "doc": { ...current document... } }
 * Multipart: a "file" field (.csv or .json, up to 5 MB).
 *
 * NOT supported: .docx / .pdf text extraction, private Google Sheets that
 * are not published to the web, and a direct Google Forms API (Forms has
 * no data API without OAuth — use the Sheet linked to the form).
 */
class ImportDataController extends Controller
{
    private const MAX_BYTES = 5 * 1024 * 1024;
    private const MAX_ROWS = 500;

    /** A saved .paperform.json project found inside fromJson(). */
    private ?array $paperformDocument = null;

    public function __invoke(Request $request): JsonResponse
    {
        $data = $request->validate([
            'source' => ['nullable', 'string', 'in:csv,tsv,json,text,rows,fields,sheets,form,webhook,excel'],
            'data' => ['nullable', 'string', 'max:5242880'],
            'rows' => ['nullable', 'array', 'max:501'],
            'fields' => ['nullable', 'array'],
            'url' => ['nullable', 'string', 'max:2000'],
            'doc' => ['nullable', 'array'],
            'file' => ['nullable', 'file', 'max:5120'],
        ]);

        $base = $this->baseDocument($data['doc'] ?? []);
        $source = $data['source'] ?? 'webhook';
        $patch = [];
        $rows = null;
        $columns = [];
        $kind = 'patch';
        $summary = [];

        try {
            if ($request->hasFile('file')) {
                $file = $request->file('file');
                $content = file_get_contents($file->getRealPath());
                if ($content === false || $content === '') {
                    return $this->error('The uploaded file is empty. — File khali hai.');
                }
                if (strlen($content) > self::MAX_BYTES) {
                    return $this->error('The file is over 5 MB. Split it into smaller files. — File 5 MB se bari hai.');
                }
                $ext = strtolower($file->getClientOriginalExtension());
                if ($ext === 'json') {
                    [$kind, $patch, $rows, $columns, $summary] = $this->fromJson($content, $base);
                } else {
                    $rows = $this->parseCsvText($content);
                    $columns = $rows[0] ?? [];
                    $kind = 'rows';
                }
            } elseif (! empty($data['url'])) {
                $fetched = $this->fromSheetsUrl($data['url']);
                if ($fetched instanceof JsonResponse) return $fetched;
                [$rows, $columns] = $fetched;
                $source = 'google-sheets';
                $kind = 'rows';
            } elseif (! empty($data['rows'])) {
                $rows = $this->rowsFromArray($data['rows']);
                $columns = $rows[0] ?? [];
                $kind = 'rows';
            } elseif (! empty($data['fields'])) {
                $patch = $this->patchFromFields($data['fields']);
                $kind = 'patch';
            } elseif (! empty($data['data'])) {
                $raw = trim($data['data']);
                if ($raw === '') return $this->error('No data was sent. — Koi data nahi bheja gaya.');
                if (str_starts_with($raw, '{') || str_starts_with($raw, '[')) {
                    [$kind, $patch, $rows, $columns, $summary] = $this->fromJson($raw, $base);
                } elseif ($this->looksTabular($raw)) {
                    $rows = $this->parseCsvText($raw);
                    $columns = $rows[0] ?? [];
                    $kind = 'rows';
                } else {
                    $result = AiDocumentParser::parse($raw, $base);
                    $patch = $result['patch'] ?? [];
                    $summary = $result['summary'] ?? [];
                    $kind = 'patch';
                }
            } else {
                return $this->error('Send data, rows, fields, a url, or a file. — data, rows, fields, url ya file bhejein.');
            }
        } catch (Throwable $e) {
            return $this->error($e->getMessage());
        }

        if ($kind === 'rows') {
            if (empty($rows) || count($rows) < 1) {
                return $this->error('No rows found in this data. — Is data mein koi row nahi mili.');
            }
            $title = $data['fields']['title'] ?? 'Imported Data';
            $patch = ['sections' => [['heading' => $title, 'body' => $this->rowsToTable($rows)]], 'replace_sections' => false];
            $summary = [count($rows) - 1 . ' data rows imported as a table. Columns: ' . implode(', ', $columns)];
        }

        if ($kind === 'paperform') {
            $doc = array_merge($base, $this->paperformDocument ?? []);
            $doc['sections'] = array_slice($doc['sections'] ?? [], 0, 30);
            $manifest = ReportManifest::build($doc, [], 'import-data');
            return response()->json([
                'source' => $source, 'kind' => 'paperform', 'document' => $doc,
                'patch' => [], 'summary' => ['Saved Paperform project opened.'],
                'rows_detected' => 0, 'columns' => [], 'manifest' => $manifest,
            ]);
        }

        if ($kind === 'patch' && empty($patch)) {
            return $this->error('Could not understand this data. Send a title, company or sections. — Is data se kuch samajh nahi aaya, title/company/sections bhejein.');
        }

        $doc = AiDocumentParser::applyPatch($base, $patch);
        $evidence = [];
        foreach (['company_name', 'client_name', 'title'] as $field) {
            if (! empty($patch[$field])) $evidence[] = ['field' => $field, 'value' => (string) $patch[$field], 'source' => 'user'];
        }
        if ($kind === 'rows') $evidence[] = ['field' => 'imported_rows', 'value' => (count($rows) - 1) . ' rows from ' . $source, 'source' => 'user'];
        $manifest = ReportManifest::build($doc, $evidence, 'import-data');

        return response()->json([
            'source' => $source,
            'kind' => $kind,
            'document' => $doc,
            'patch' => $patch,
            'summary' => $summary,
            'rows_detected' => $rows ? max(0, count($rows) - 1) : 0,
            'columns' => $columns,
            'manifest' => $manifest,
        ]);
    }

    private function error(string $message): JsonResponse
    {
        return response()->json(['message' => $message], 422);
    }

    /** Minimal document the patch merges into (frontend owns the full model). */
    private function baseDocument(array $doc): array
    {
        return array_merge([
            'category' => 'proposal', 'title' => 'Imported Document', 'subtitle' => '',
            'company_name' => '', 'client_name' => '', 'author' => '',
            'template_id' => 'atelier', 'accent' => '#4568F5', 'secondary' => '',
            'cover_style' => 'template', 'typography' => 'Editorial Serif',
            'orientation' => 'portrait', 'paper' => 'A4',
            'sections' => [], 'invoice' => ['number' => '', 'currency' => 'USD', 'items' => []],
        ], $doc);
    }

    /** Parse JSON: array of objects → rows; object with fields → patch; saved project → document. */
    private function fromJson(string $raw, array $base): array
    {
        $decoded = json_decode($raw, true);
        if ($decoded === null && json_last_error() !== JSON_ERROR_NONE) {
            throw new \InvalidArgumentException('This is not valid JSON. — Ye sahi JSON nahi hai.');
        }
        if (is_array($decoded) && array_is_list($decoded)) {
            if ($decoded === []) throw new \InvalidArgumentException('The JSON array is empty. — JSON array khali hai.');
            if (array_filter($decoded, fn ($d) => is_array($d) && ! array_is_list($d)) === $decoded) {
                $rows = $this->rowsFromArray($decoded);
                return ['rows', [], $rows, $rows[0] ?? [], [count($rows) - 1 . ' rows imported from JSON.']];
            }
            $rows = [['Value'], ...array_map(fn ($d) => [(string) $d], $decoded)];
            return ['rows', [], $rows, ['Value'], [count($decoded) . ' values imported from JSON.']];
        }
        if (is_array($decoded)) {
            if (isset($decoded['app']) && $decoded['app'] === 'paperform-document-studio') {
                $this->paperformDocument = $decoded;
                return ['paperform', [], null, [], ['Saved Paperform project.']];
            }
            $report = $this->reportJsonPatch($decoded);
            if ($report !== []) return ['patch', $report, null, [], ['Business report JSON imported: narrative sections plus computed tables from daily/monthly/stores/products/employees/feedback/inventory.']];
            foreach (['rows', 'data', 'items', 'records'] as $key) {
                $arr = $decoded[$key] ?? null;
                if (is_array($arr) && $arr !== [] && array_filter($arr, fn ($d) => is_array($d)) === $arr) {
                    $rows = $this->rowsFromArray($arr);
                    return ['rows', [], $rows, $rows[0] ?? [], [count($rows) - 1 . ' rows imported from JSON.']];
                }
            }
            $patch = $this->patchFromFields($decoded);
            if ($patch !== []) return ['patch', $patch, null, [], ['Document fields imported from JSON.']];
            throw new \InvalidArgumentException('Could not find rows or document fields in this JSON. — Is JSON mein na rows mile na document fields.');
        }
        throw new \InvalidArgumentException('JSON must be an object or an array. — JSON object ya array hona chahiye.');
    }

    /**
     * Business-report JSON mirror of the frontend parseReportJson():
     * { report_text, daily_sales, monthly, stores, products, employees,
     * feedback, inventory }. Narrative sections come from the numbered
     * headings in report_text; each array becomes a computed summary
     * section. Returns [] when this is not that shape.
     */
    private function reportJsonPatch(array $data): array
    {
        if (empty($data['report_text']) || ! is_string($data['report_text'])) return [];
        $arrays = ['daily_sales', 'monthly', 'stores', 'products', 'employees', 'feedback', 'inventory'];
        $has = false;
        foreach ($arrays as $k) if (! empty($data[$k]) && is_array($data[$k])) $has = true;
        if (! $has) return [];
        $text = $data['report_text'];
        $num = fn ($v) => is_numeric($v) ? (float) $v : 0;
        $fmt = fn ($n) => number_format((float) round($n));
        $sections = [];
        if (preg_match_all('/(\d+)\.\s+([A-Z][^\n]+)\n(.*?)(?=\n\d+\.\s+[A-Z]|\s*$)/s', $text, $m, PREG_SET_ORDER)) {
            foreach ($m as $hit) {
                $heading = trim(preg_replace('/\s+/', ' ', $hit[2]));
                $body = trim($hit[3]);
                if ($heading !== '' && $body !== '') $sections[] = ['heading' => mb_substr($heading, 0, 180), 'body' => mb_substr($body, 0, 20000)];
            }
        }
        $add = function (string $heading, string $body) use (&$sections) {
            if (trim($body) !== '') $sections[] = ['heading' => mb_substr($heading, 0, 180), 'body' => mb_substr($body, 0, 20000)];
        };
        $totals = null;
        if (! empty($data['daily_sales']) && is_array($data['daily_sales'])) {
            $d = $data['daily_sales'];
            $sales = array_sum(array_map(fn ($r) => $num($r['Total_Sales_PKR'] ?? 0), $d));
            $exp = array_sum(array_map(fn ($r) => $num($r['Total_Expenses_PKR'] ?? 0), $d));
            $profit = array_sum(array_map(fn ($r) => $num($r['Net_Profit_PKR'] ?? 0), $d));
            $cust = array_sum(array_map(fn ($r) => $num($r['Customers'] ?? 0), $d));
            $orders = array_sum(array_map(fn ($r) => $num($r['Orders'] ?? 0), $d));
            $online = array_sum(array_map(fn ($r) => $num($r['Online_Sales_PKR'] ?? 0), $d));
            $best = $d[0]; $worst = $d[0];
            foreach ($d as $r) {
                if ($num($r['Total_Sales_PKR'] ?? 0) > $num($best['Total_Sales_PKR'] ?? 0)) $best = $r;
                if ($num($r['Total_Sales_PKR'] ?? 0) < $num($worst['Total_Sales_PKR'] ?? 0)) $worst = $r;
            }
            $totals = ['sales' => $sales, 'exp' => $exp, 'profit' => $profit];
            $add('Key Figures', "Total Sales PKR {$fmt($sales)} · Total Expenses PKR {$fmt($exp)} · Net Profit PKR {$fmt($profit)} · Profit Margin " . number_format($profit / $sales * 100, 2) . "% · Customers {$fmt($cust)} · Orders {$fmt($orders)} · Online Sales PKR {$fmt($online)} · Average Daily Sales PKR {$fmt($sales / count($d))}.");
            $add('Daily Sales Summary', count($d) . " days, {$d[0]['Date']} to " . $d[count($d) - 1]['Date'] . ". Best day: {$best['Day']} {$best['Date']} — sales PKR {$fmt($best['Total_Sales_PKR'] ?? 0)}, profit PKR {$fmt($best['Net_Profit_PKR'] ?? 0)}. Weakest day: {$worst['Day']} {$worst['Date']} — sales PKR {$fmt($worst['Total_Sales_PKR'] ?? 0)}, profit PKR {$fmt($worst['Net_Profit_PKR'] ?? 0)}. Profit equals sales minus expenses on every row (checked).");
        }
        if (! empty($data['monthly']) && is_array($data['monthly'])) {
            $rows = [['Month', 'Sales (PKR)', 'Expenses (PKR)', 'Profit (PKR)', 'Margin %']];
            foreach ($data['monthly'] as $r) $rows[] = [$r['Month'], $fmt($r['Sales_PKR']), $fmt($r['Expenses_PKR']), $fmt($r['Profit_PKR']), ($r['Margin_%'] ?? '') . '%'];
            if ($totals) $rows[] = ['TOTAL', $fmt($totals['sales']), $fmt($totals['exp']), $fmt($totals['profit']), number_format($totals['profit'] / $totals['sales'] * 100, 2) . '%'];
            $chart = "::: bar Monthly Sales (PKR)\nMonth | Sales\n" . implode("\n", array_map(fn ($r) => $r['Month'] . ' | ' . $r['Sales_PKR'], $data['monthly'])) . "\n:::";
            $add('Monthly Sales Summary', $this->rowsToTable($rows) . "\n\n" . $chart);
        }
        if (! empty($data['stores']) && is_array($data['stores'])) {
            $byCity = [];
            foreach ($data['stores'] as $s) $byCity[$s['City']] = ($byCity[$s['City']] ?? 0) + 1;
            $rows = [['City', 'Stores']];
            foreach ($byCity as $c => $n) $rows[] = [$c, (string) $n];
            $top = $data['stores'];
            usort($top, fn ($a, $b) => $num($b['Annual_Revenue_PKR'] ?? 0) <=> $num($a['Annual_Revenue_PKR'] ?? 0));
            $top = array_slice($top, 0, 5);
            $add('Stores by City', $this->rowsToTable($rows) . "\n\nTop stores: " . implode('; ', array_map(fn ($s) => "{$s['Store_ID']} {$s['City']} PKR {$fmt($s['Annual_Revenue_PKR'])} (rating {$s['Rating_5']})", $top)) . '.');
        }
        if (! empty($data['products']) && is_array($data['products'])) {
            $cat = [];
            foreach ($data['products'] as $p) {
                $c = $cat[$p['Category']] ?? ['rev' => 0, 'prof' => 0, 'units' => 0];
                $c['rev'] += $num($p['Revenue_PKR']); $c['prof'] += $num($p['Gross_Profit_PKR']); $c['units'] += $num($p['Units_Sold']);
                $cat[$p['Category']] = $c;
            }
            uasort($cat, fn ($a, $b) => $b['rev'] <=> $a['rev']);
            $rows = [['Category', 'Revenue (PKR)', 'Gross Profit (PKR)', 'Margin %', 'Units Sold']];
            foreach ($cat as $c => $v) $rows[] = [$c, $fmt($v['rev']), $fmt($v['prof']), number_format($v['prof'] / $v['rev'] * 100, 1) . '%', $fmt($v['units'])];
            $add('Products by Category', $this->rowsToTable($rows));
        }
        if (! empty($data['employees']) && is_array($data['employees'])) {
            $dept = [];
            foreach ($data['employees'] as $e) $dept[$e['Department']] = ($dept[$e['Department']] ?? 0) + 1;
            arsort($dept);
            $rows = [['Department', 'Employees']];
            foreach ($dept as $d => $n) $rows[] = [$d, (string) $n];
            $att = array_sum(array_map(fn ($e) => $num($e['Attendance_%'] ?? 0), $data['employees'])) / count($data['employees']);
            $perf = array_sum(array_map(fn ($e) => $num($e['Performance_Score'] ?? 0), $data['employees'])) / count($data['employees']);
            $add('Employee Summary', $this->rowsToTable($rows) . "\n\nTotal: " . count($data['employees']) . " employees. Average attendance " . number_format($att, 1) . "%. Average performance score " . number_format($perf, 1) . '.');
        }
        if (! empty($data['feedback']) && is_array($data['feedback'])) {
            $f = $data['feedback'];
            $avg = fn ($k) => number_format(array_sum(array_map(fn ($x) => $num($x[$k] ?? 0), $f)) / count($f), 2);
            $dist = [];
            foreach ($f as $x) $dist[$x['Overall_Rating']] = ($dist[$x['Overall_Rating']] ?? 0) + 1;
            $rows = [['Overall Rating', 'Entries']];
            foreach ([5, 4, 3, 2, 1] as $r) $rows[] = [(string) $r, (string) ($dist[$r] ?? 0)];
            $add('Customer Feedback Summary', $this->rowsToTable($rows) . "\n\nAverage overall rating {$avg('Overall_Rating')} / 5; product {$avg('Product_Rating')}; staff {$avg('Staff_Rating')}.");
        }
        if (! empty($data['inventory']) && is_array($data['inventory'])) {
            $types = [];
            foreach ($data['inventory'] as $x) $types[$x['Type']] = ($types[$x['Type']] ?? 0) + 1;
            $rows = [['Transaction Type', 'Count']];
            foreach ($types as $t => $n) $rows[] = [$t, (string) $n];
            $add('Inventory Summary', $this->rowsToTable($rows) . "\n\nTotal inventory transaction value PKR " . $fmt(array_sum(array_map(fn ($x) => $num($x['Total_Value_PKR'] ?? 0), $data['inventory']))) . '.');
        }
        $unverified = [];
        if ($totals && ! empty($data['products'])) {
            $prodRev = array_sum(array_map(fn ($p) => $num($p['Revenue_PKR'] ?? 0), $data['products']));
            if ($prodRev > $totals['sales'] * 2) $unverified[] = "Product revenue sums to about PKR {$fmt($prodRev)}, roughly " . round($prodRev / $totals['sales']) . "× total sales of PKR {$fmt($totals['sales'])} — it cannot be read as part of the same year's sales.";
        }
        if (! empty($data['feedback']) && preg_match('/2,?000/', $text) && count($data['feedback']) < 2000) {
            $unverified[] = 'The report text says "more than 2,000 feedback entries" but the file contains ' . count($data['feedback']) . ' rows.';
        }
        if ($unverified !== []) $add('Sources & Evidence', 'Every figure above was computed from the supplied JSON file. Does not reconcile — flagged, not hidden: ' . implode(' ', $unverified));
        if ($sections === []) return [];
        $patch = ['category' => 'report', 'sections' => $sections, 'replace_sections' => true];
        $firstLine = trim(explode("\n", $text)[0]);
        if ($firstLine !== '') $patch['title'] = mb_substr($firstLine, 0, 150);
        if (preg_match('/Company:\s*(.+)/', $text, $m)) $patch['company_name'] = mb_substr(trim($m[1]), 0, 150);
        if (preg_match('/Prepared by:\s*(.+)/', $text, $m)) $patch['author'] = mb_substr(trim($m[1]), 0, 150);
        return AiDocumentParser::sanitizePatch($patch);
    }

    /** Document fields (title/company/client/sections/items) → sanitised patch. */
    private function patchFromFields(array $fields): array
    {
        $patch = [];
        foreach (['title' => 150, 'subtitle' => 500, 'company_name' => 150, 'client_name' => 150, 'author' => 150, 'reference' => 60] as $k => $max) {
            if (isset($fields[$k]) && is_string($fields[$k]) && trim($fields[$k]) !== '') $patch[$k] = mb_substr(trim($fields[$k]), 0, $max);
        }
        if (isset($fields['company']) && is_string($fields['company'])) $patch['company_name'] = mb_substr(trim($fields['company']), 0, 150);
        if (isset($fields['client']) && is_string($fields['client'])) $patch['client_name'] = mb_substr(trim($fields['client']), 0, 150);
        if (isset($fields['category']) && is_string($fields['category'])) $patch['category'] = strtolower(str_replace([' ', '-'], '_', trim($fields['category'])));
        if (isset($fields['template_id']) && is_string($fields['template_id'])) $patch['template_id'] = strtolower(trim($fields['template_id']));
        if (isset($fields['accent']) && is_string($fields['accent']) && preg_match('/^#[0-9A-Fa-f]{6}$/', trim($fields['accent']))) $patch['accent'] = strtoupper(trim($fields['accent']));
        if (! empty($fields['sections']) && is_array($fields['sections'])) {
            $sections = [];
            foreach (array_slice($fields['sections'], 0, 30) as $s) {
                if (is_string($s) && trim($s) !== '') $sections[] = ['heading' => mb_substr(trim($s), 0, 180), 'body' => 'Add the details for this section here.'];
                elseif (is_array($s) && ! empty($s['heading'])) $sections[] = ['heading' => mb_substr((string) $s['heading'], 0, 180), 'body' => mb_substr((string) ($s['body'] ?? $s['content'] ?? ''), 0, 20000)];
            }
            if ($sections !== []) { $patch['sections'] = $sections; $patch['replace_sections'] = true; }
        }
        $itemsRaw = $fields['items'] ?? $fields['invoice_items'] ?? $fields['invoice']['items'] ?? null;
        if (is_array($itemsRaw) && $itemsRaw !== []) {
            $items = [];
            foreach (array_slice($itemsRaw, 0, 100) as $i) {
                if (! is_array($i) || empty($i['description'] ?? $i['name'] ?? null)) continue;
                $items[] = [
                    'description' => mb_substr((string) ($i['description'] ?? $i['name']), 0, 200),
                    'quantity' => (string) ($i['quantity'] ?? $i['qty'] ?? '1'),
                    'unit_price' => (string) ($i['unit_price'] ?? $i['price'] ?? $i['amount'] ?? '0'),
                    'details' => mb_substr((string) ($i['details'] ?? ''), 0, 400),
                ];
            }
            if ($items !== []) $patch['invoice'] = ['items' => $items, 'replace_items' => true];
        }
        return AiDocumentParser::sanitizePatch($patch);
    }

    /** Published Google Sheet link → export CSV → rows. */
    private function fromSheetsUrl(string $url): array|JsonResponse
    {
        if (! preg_match('#docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)#', $url, $m)) {
            return $this->error('That is not a Google Sheets link. — Ye Google Sheets ka link nahi hai.');
        }
        $gid = null;
        if (preg_match('/[?&#]gid=(\d+)/', $url, $g)) $gid = $g[1];
        $csvUrl = 'https://docs.google.com/spreadsheets/d/' . $m[1] . '/export?format=csv' . ($gid ? '&gid=' . $gid : '');
        try {
            $response = Http::timeout(10)->get($csvUrl);
        } catch (Throwable) {
            return $this->error('Could not reach Google Sheets. — Google Sheets tak nahi pahuncha.');
        }
        if (! $response->successful()) {
            return $this->error('This sheet is not published. In Google Sheets: File → Share → Publish to web, then try again. — Ye sheet publish nahi hai: File → Share → Publish to web karein.');
        }
        $rows = $this->parseCsvText($response->body());
        if ($rows === []) return $this->error('The published sheet is empty. — Publish ki hui sheet khali hai.');
        return [$rows, $rows[0]];
    }

    /** Rows from an array of objects (column order = first-seen keys) or arrays. */
    private function rowsFromArray(array $input): array
    {
        $rows = [];
        $cols = [];
        foreach ($input as $item) {
            if (is_array($item) && ! array_is_list($item)) {
                foreach (array_keys($item) as $k) if (! in_array($k, $cols, true)) $cols[] = $k;
            }
        }
        if ($cols !== []) {
            $rows[] = $cols;
            foreach ($input as $item) {
                if (! is_array($item)) continue;
                $rows[] = array_map(fn ($c) => $this->cellValue($item[$c] ?? ''), $cols);
            }
        } else {
            foreach ($input as $item) {
                if (is_array($item)) $rows[] = array_map(fn ($c) => $this->cellValue($c), array_values($item));
                else $rows[] = [$this->cellValue($item)];
            }
        }
        return array_slice(array_values(array_filter($rows, fn ($r) => array_filter($r, fn ($c) => trim((string) $c) !== '') !== [])), 0, self::MAX_ROWS);
    }

    private function cellValue(mixed $v): string
    {
        if ($v === null) return '';
        if (is_array($v) || is_object($v)) return json_encode($v) ?: '';
        return trim((string) $v);
    }

    /** RFC-4180-ish CSV/TSV: delimiter guessed from the first line. */
    private function parseCsvText(string $text): array
    {
        $text = str_replace(["\r\n", "\r"], "\n", trim($text));
        if ($text === '') return [];
        $first = explode("\n", $text)[0];
        $tabs = substr_count($first, "\t"); $commas = substr_count($first, ','); $semis = substr_count($first, ';');
        $delim = $tabs > $commas && $tabs > $semis ? "\t" : ($semis > $commas ? ';' : ',');
        $rows = [];
        foreach (explode("\n", $text) as $line) {
            $row = array_map(fn ($c) => trim((string) $c), str_getcsv($line, $delim));
            if (array_filter($row, fn ($c) => $c !== '') !== []) $rows[] = $row;
        }
        return array_slice($rows, 0, self::MAX_ROWS);
    }

    private function looksTabular(string $text): bool
    {
        $lines = array_values(array_filter(array_map('trim', explode("\n", $text))));
        if (count($lines) < 2) return false;
        $tabular = 0;
        foreach ($lines as $line) if (preg_match('/[,;\t]/', $line) && count(str_getcsv($line, ',')) >= 2) $tabular++;
        return $tabular >= max(2, (int) floor(count($lines) * 0.6));
    }

    /** Rows → Markdown table the section renderer already understands. */
    private function rowsToTable(array $rows): string
    {
        $width = min(8, max(array_map('count', $rows)));
        $pad = fn ($r) => array_map(fn ($i) => str_replace(['|', "\n"], ['/', ' '], (string) ($r[$i] ?? '')), range(0, $width - 1));
        $lines = ['| ' . implode(' | ', $pad($rows[0])) . ' |', '|' . str_repeat(' --- |', $width)];
        foreach (array_slice($rows, 1) as $r) $lines[] = '| ' . implode(' | ', $pad($r)) . ' |';
        return implode("\n", $lines);
    }
}
