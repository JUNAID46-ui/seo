<?php

namespace App\Support;

/**
 * Turns the lightweight section markup used by the editor into typed blocks.
 *
 * Every string that ends up in a block's *_html field is escaped first and only
 * then given the small set of inline tags we allow (<strong>, <em>, <br>), so the
 * Blade view can print those fields raw without opening an injection path.
 *
 * Supported syntax (one construct per line unless noted):
 *   ## Subheading
 *   - bullet / * bullet          1. numbered item
 *   > quote line                 > -- Attribution
 *   | Col | Col |  (first row is the header, |---| rows are ignored)
 *   ::: kpis | chart Title | timeline | callout Title | success Title | warning Title
 *   ...rows separated by "|"...
 *   :::
 *   [page-break]
 *   **bold**  *italic*  _italic_
 */
final class ContentParser
{
    private const MAX_FENCE_ROWS = 40;

    private const CALLOUT_TONES = ['callout' => 'info', 'note' => 'info', 'tip' => 'info', 'success' => 'success', 'warning' => 'warning'];

    public function parse(?string $text): array
    {
        $text = str_replace(["\r\n", "\r"], "\n", (string) $text);
        $lines = explode("\n", $text);
        $blocks = [];
        $paragraph = [];
        $count = count($lines);

        $flush = function () use (&$paragraph, &$blocks) {
            if ($paragraph) {
                $blocks[] = ['type' => 'paragraph', 'html' => implode('<br>', array_map([$this, 'inline'], $paragraph))];
                $paragraph = [];
            }
        };

        for ($i = 0; $i < $count; $i++) {
            $raw = $lines[$i];
            $line = trim($raw);

            if ($line === '') {
                $flush();
                continue;
            }

            if (strcasecmp($line, '[page-break]') === 0) {
                $flush();
                $blocks[] = ['type' => 'pagebreak'];
                continue;
            }

            if (preg_match('/^:::\s*([a-z]+)\s*(.*)$/i', $line, $m)) {
                $flush();
                $kind = strtolower($m[1]);
                $title = trim($m[2]);
                $body = [];
                for ($i++; $i < $count && trim($lines[$i]) !== ':::'; $i++) {
                    $body[] = $lines[$i];
                }
                $block = $this->fence($kind, $title, $body);
                if ($block) {
                    $blocks[] = $block;
                }
                continue;
            }

            if (preg_match('/^#{2,4}\s+(.+)$/', $line, $m)) {
                $flush();
                $blocks[] = ['type' => 'subheading', 'html' => $this->inline($m[1])];
                continue;
            }

            if (preg_match('/^([-*•])\s+/', $line) || preg_match('/^\d+[.)]\s+/', $line)) {
                $flush();
                $ordered = (bool) preg_match('/^\d+[.)]\s+/', $line);
                $pattern = $ordered ? '/^\d+[.)]\s+(.*)$/' : '/^[-*•]\s+(.*)$/';
                $items = [];
                while ($i < $count && preg_match($pattern, trim($lines[$i]), $m)) {
                    $items[] = $this->inline($m[1]);
                    $i++;
                }
                $i--;
                $blocks[] = ['type' => 'list', 'ordered' => $ordered, 'items' => $items];
                continue;
            }

            if (str_starts_with($line, '>')) {
                $flush();
                $quote = [];
                $cite = null;
                while ($i < $count && str_starts_with(trim($lines[$i]), '>')) {
                    $content = trim(substr(trim($lines[$i]), 1));
                    if (preg_match('/^(--|—|–)\s*(.+)$/u', $content, $m)) {
                        $cite = $this->inline($m[2]);
                    } elseif ($content !== '') {
                        $quote[] = $this->inline($content);
                    }
                    $i++;
                }
                $i--;
                $blocks[] = ['type' => 'quote', 'html' => implode('<br>', $quote), 'cite' => $cite];
                continue;
            }

            if (str_starts_with($line, '|')) {
                $flush();
                $rows = [];
                while ($i < $count && str_starts_with(trim($lines[$i]), '|')) {
                    $rowLine = trim($lines[$i]);
                    if (! preg_match('/^\|[\s:|-]+\|?$/', $rowLine)) {
                        $rows[] = $this->cells($rowLine);
                    }
                    $i++;
                }
                $i--;
                if ($rows) {
                    $blocks[] = $this->table($rows);
                }
                continue;
            }

            $paragraph[] = $line;
        }

        $flush();

        return $blocks;
    }

    /** Escape text, then allow **bold**, *italic* and _italic_. */
    public function inline(string $text): string
    {
        $safe = htmlspecialchars($text, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
        $safe = preg_replace('/\*\*(.+?)\*\*/u', '<strong>$1</strong>', $safe);
        $safe = preg_replace('/(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])/u', '<em>$1</em>', $safe);
        $safe = preg_replace('/(?<![\w])_(?!\s)(.+?)(?<!\s)_(?![\w])/u', '<em>$1</em>', $safe);

        return $safe;
    }

    private function cells(string $line): array
    {
        $line = trim($line);
        $line = preg_replace('/^\||\|$/', '', $line);

        return array_map('trim', explode('|', $line));
    }

    private function table(array $rows): array
    {
        $width = max(array_map('count', $rows));
        $rows = array_map(fn ($r) => array_pad(array_slice($r, 0, 8), min($width, 8), ''), $rows);
        $head = array_shift($rows);

        $numeric = [];
        foreach (array_keys($head) as $col) {
            $values = array_filter(array_column($rows, $col), fn ($v) => $v !== '' && $v !== '-');
            $numeric[$col] = $values && count(array_filter($values, [$this, 'looksNumeric'])) === count($values);
        }

        return [
            'type' => 'table',
            'head' => array_map([$this, 'inline'], $head),
            'rows' => array_map(fn ($r) => array_map([$this, 'inline'], $r), $rows),
            'numeric' => $numeric,
        ];
    }

    /**
     * Chart data. Each row is "label | value | value ...". When the first row's value
     * cells are not numbers they are series names (e.g. "Month | 2025 | 2026").
     */
    private function chart(string $type, string $title, array $rows): ?array
    {
        $cells = array_map(fn ($row) => array_slice($this->cells('|'.$row.'|'), 0, 7), $rows);
        $series = [];
        if ($cells && count($cells[0]) > 1) {
            $values = array_slice($cells[0], 1);
            // Text-based charts (org chart, Sankey, Gantt with dates, sunburst paths) have words in
            // their data rows too, so there a header is a first row with no digits at all.
            $isHeader = in_array($type, ChartBuilder::TEXT_TYPES, true)
                ? ! preg_match('/\d/', implode('', $values))
                : $this->isSeriesHeader($values);
            if ($isHeader) {
                $series = array_map([$this, 'inline'], $values);
                array_shift($cells);
            }
        }
        $data = [];
        $prefix = $suffix = null;
        foreach ($cells as $c) {
            if (count($c) < 2) {
                continue;
            }
            $values = [];
            $signed = [];
            $display = [];
            foreach (array_slice($c, 1) as $raw) {
                $number = $this->number($raw);
                $values[] = max(0.0, $number);
                $signed[] = $number;
                $display[] = $this->inline($raw);
                if ($prefix === null && preg_match('/^\s*([^\d\s.,\-]+)\s?\d/u', $raw, $m)) {
                    $prefix = $m[1];
                }
                if ($suffix === null && preg_match('/\d\s?(%|[a-zA-Z]{1,3})\s*$/u', $raw, $m) && ! in_array(strtolower($m[1]), ['k', 'm', 'b'], true)) {
                    $suffix = $m[1];
                }
            }
            $data[] = ['label' => $this->inline($c[0]), 'values' => $values, 'signed' => $signed, 'display' => $display,
                'raw' => $c]; // plain text, only used for parsing (dates, names); never printed
        }
        if (! $data) {
            return null;
        }

        return [
            'type' => 'chart',
            'chart' => $type,
            'title' => $title !== '' ? $this->inline($title) : null,
            'series' => $series,
            'rows' => $data,
            'prefix' => $prefix ? htmlspecialchars($prefix, ENT_QUOTES, 'UTF-8') : '',
            'suffix' => $suffix ? htmlspecialchars($suffix, ENT_QUOTES, 'UTF-8') : '',
        ];
    }

    /**
     * A first chart row names the series when none of its cells reads as a data value.
     * "12 accounts" and "$4k" are data; a row made only of years ("2025 | 2026") is a header.
     */
    private function isSeriesHeader(array $values): bool
    {
        $years = array_filter($values, fn ($v) => preg_match('/^\s*(19|20)\d{2}\s*$/', $v));
        if ($years && count($years) === count($values)) {
            return true;
        }

        return ! array_filter($values, fn ($v) => $this->looksNumeric($v) || preg_match('/^\s*[$€£₹]?\s?-?[\d.,]+\s*[A-Za-z%]/u', $v));
    }

    /** "$1.2M" -> 1200000, "640k" -> 640000, "-520" -> -520, "45%" -> 45. */
    private function number(string $raw): float
    {
        $raw = str_replace('−', '-', trim($raw));
        $n = (float) str_replace(',', '', preg_replace('/[^\d.,\-]/', '', $raw));
        if (preg_match('/\d\s*([kKmMbB])\b/', $raw, $m)) {
            $n *= ['k' => 1e3, 'm' => 1e6, 'b' => 1e9][strtolower($m[1])];
        }

        return $n;
    }

    private function looksNumeric(string $value): bool
    {
        $value = trim(str_replace(['**', '__'], '', $value));

        return (bool) preg_match('/^[\s+\-−]?(?:[$€£₹]|Rs\.?|AED|SAR|USD)?\s?[\d][\d,.\s]*\s?(?:%|k|K|m|M|x|pts?)?$/u', $value);
    }

    private function fence(string $kind, string $title, array $body): ?array
    {
        $rows = array_slice(array_values(array_filter(array_map('trim', $body), fn ($l) => $l !== '')), 0, self::MAX_FENCE_ROWS);

        if ($kind === 'kpis' || $kind === 'stats') {
            $items = array_map(function ($row) {
                $c = $this->cells('|'.$row.'|');

                return ['value' => $this->inline($c[0] ?? ''), 'label' => $this->inline($c[1] ?? ''), 'note' => $this->inline($c[2] ?? '')];
            }, $rows);

            return $items ? ['type' => 'kpis', 'items' => array_slice($items, 0, 8)] : null;
        }

        if ($kind === 'chart' && preg_match('/^('.implode('|', array_keys(ChartBuilder::ALIASES)).')\b\s*(.*)$/i', $title, $m)) {
            $kind = strtolower($m[1]);
            $title = trim($m[2]);
        }
        if ($kind === 'chart' || isset(ChartBuilder::ALIASES[$kind])) {
            return $this->chart(ChartBuilder::ALIASES[$kind] ?? 'bar', $title, $rows);
        }

        if ($kind === 'timeline' || $kind === 'steps') {
            $items = array_map(function ($row) {
                $c = $this->cells('|'.$row.'|');

                return ['when' => $this->inline($c[0] ?? ''), 'title' => $this->inline($c[1] ?? ''), 'detail' => $this->inline($c[2] ?? '')];
            }, $rows);

            return $items ? ['type' => 'timeline', 'items' => $items] : null;
        }

        if (isset(self::CALLOUT_TONES[$kind])) {
            $inner = array_values(array_filter(
                $this->parse(implode("\n", $body)),
                fn ($b) => in_array($b['type'], ['paragraph', 'list'], true)
            ));

            return [
                'type' => 'callout',
                'tone' => self::CALLOUT_TONES[$kind],
                'title' => $title !== '' ? $this->inline($title) : null,
                'blocks' => $inner,
            ];
        }

        // Unknown fence: keep the content as normal paragraphs so nothing is lost.
        $fallback = $this->parse(implode("\n", $body));

        return $fallback ? ['type' => 'group', 'blocks' => $fallback] : null;
    }
}
