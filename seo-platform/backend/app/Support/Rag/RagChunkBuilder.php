<?php

namespace App\Support\Rag;

use App\Support\AiDocumentParser;
use App\Support\ChartBuilder;
use App\Support\Palette;

/**
 * Builds the RAG corpus from the app's real knowledge.
 *
 * Sources (all shipped in the repo, no external fetch):
 *   - backend/resources/data/designs-generated-10000.jsonl (10,000 designs)
 *   - backend/resources/data/designs-source-collected.jsonl (15 source designs)
 *   - the palette catalog (Palette::REFERENCE, 10 palettes)
 *   - the template families (6) and the report-writing methods
 *     (AiDocumentParser::REPORT_METHODS) and chart types.
 *
 * Each record becomes one text chunk + metadata (design id, provenance
 * source + license, palette, tone). The text is what gets embedded and
 * what keyword search matches against.
 *
 * Hook for later: pass extra JSONL files (one record per line, each with
 * a 'text' field and optional 'id'/'metadata') and they are indexed as
 * kind 'document' — that is how user-uploaded documents will be added
 * without changing the indexer.
 */
final class RagChunkBuilder
{
    public static function generatedPath(string $dataDir): string
    {
        return rtrim($dataDir, '/').'/designs-generated-10000.jsonl';
    }

    public static function sourcePath(string $dataDir): string
    {
        return rtrim($dataDir, '/').'/designs-source-collected.jsonl';
    }

    /**
     * @return array<int, array{id: string, kind: string, text: string, metadata: array}>
     */
    public static function build(string $dataDir, array $extraFiles = []): array
    {
        $chunks = [];
        foreach ([self::generatedPath($dataDir), self::sourcePath($dataDir)] as $file) {
            if (! is_file($file)) continue;
            foreach (file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
                $rec = json_decode($line, true);
                if (! is_array($rec) || empty($rec['id'])) continue;
                $chunks[] = self::designChunk($rec);
            }
        }
        foreach (self::catalogChunks() as $c) $chunks[] = $c;
        foreach ($extraFiles as $file) {
            if (! is_file($file)) continue;
            foreach (file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
                $rec = json_decode($line, true);
                if (! is_array($rec) || empty($rec['text'])) continue;
                $chunks[] = [
                    'id' => 'doc-'.($rec['id'] ?? md5($rec['text'])),
                    'kind' => 'document',
                    'text' => (string) $rec['text'],
                    'metadata' => array_merge(['source' => 'user-upload'], is_array($rec['metadata'] ?? null) ? $rec['metadata'] : []),
                ];
            }
        }
        return $chunks;
    }

    /** One design record → one chunk. Public so tests can call it directly. */
    public static function designChunk(array $rec): array
    {
        $dt = is_array($rec['design_tokens'] ?? null) ? $rec['design_tokens'] : [];
        $tone = $dt['tone'] ?? '';
        $palette = $dt['palette']['name'] ?? ($rec['palette'] ?? '');
        $pairing = $dt['typography']['pairing_label'] ?? ($rec['typography'] ?? '');
        $composition = $dt['cover']['composition'] ?? '';
        $prov = is_array($rec['provenance'] ?? null) ? $rec['provenance'] : [];
        $rationale = isset($dt['rationale']) ? mb_substr((string) $dt['rationale'], 0, 400) : '';
        $text = sprintf(
            'Design %s (%s): %s tone, %s cover, %s palette (primary %s, secondary %s), typography %s, template %s, category %s. %s',
            $rec['id'], $rec['name'] ?? $rec['id'], $tone, $composition, $palette,
            $dt['palette']['primary'] ?? ($rec['accent'] ?? ''), $dt['palette']['secondary'] ?? ($rec['secondary'] ?? ''),
            $pairing, $rec['template_id'] ?? '', $rec['category'] ?? '', $rationale
        );
        return [
            'id' => (string) $rec['id'],
            'kind' => 'design',
            'text' => $text,
            'metadata' => [
                'design_id' => (string) $rec['id'],
                'source' => $prov['source'] ?? 'generated',
                'license' => $prov['license'] ?? null,
                'url' => $prov['url'] ?? null,
                'palette' => $palette,
                'tone' => $tone,
                'template_id' => $rec['template_id'] ?? null,
                'category' => $rec['category'] ?? null,
                'cover_style' => $rec['cover_style'] ?? null,
                'accent' => $rec['accent'] ?? null,
            ],
        ];
    }

    /** Catalog chunks: palettes, templates, report methods, chart types. */
    public static function catalogChunks(): array
    {
        $chunks = [];
        foreach (Palette::REFERENCE as $id => [$name, $swatches]) {
            $chunks[] = [
                'id' => 'palette-'.$id, 'kind' => 'palette',
                'text' => sprintf('Palette %s: colours %s. One of the ten reference palettes for PDF covers, headings and tables. Charts always use the standard basic colours, never the palette.', $name, implode(', ', $swatches)),
                'metadata' => ['source' => 'catalog', 'palette' => $name, 'license' => null],
            ];
        }
        $templates = [
            'atelier' => 'elegant editorial template family',
            'northstar' => 'modern business template family',
            'monograph' => 'classic formal template family',
            'signal' => 'bold contemporary template family',
            'gridline' => 'structured grid template family',
            'canvas' => 'creative template family',
        ];
        foreach ($templates as $id => $label) {
            $chunks[] = [
                'id' => 'template-'.$id, 'kind' => 'template',
                'text' => "Template $id: $label. One of the six Paperform template families.",
                'metadata' => ['source' => 'catalog', 'template_id' => $id, 'license' => null],
            ];
        }
        foreach (AiDocumentParser::REPORT_METHODS as $key => $method) {
            $chunks[] = [
                'id' => 'method-'.$key, 'kind' => 'method',
                'text' => sprintf('Report method %s: %s. Structure: %s.', $method['label'], $key, implode(' → ', $method['steps'])),
                'metadata' => ['source' => 'catalog', 'license' => null],
            ];
        }
        $chartTypes = array_keys(ChartBuilder::TYPES);
        $chunks[] = [
            'id' => 'catalog-chart-types', 'kind' => 'catalog',
            'text' => 'Chart types the renderer supports: '.implode(', ', $chartTypes).'. All charts use the standard basic colours (blue, green, yellow, orange, red, purple, teal, pink), never the design palette.',
            'metadata' => ['source' => 'catalog', 'license' => null],
        ];
        $chunks[] = [
            'id' => 'catalog-design-engine', 'kind' => 'catalog',
            'text' => 'Design engine: the chatbot composes a unique design per document from principles — tone, type scale, 12-column grid, colour harmony with WCAG AA contrast, typography pairing, parameterized cover composition, components, rationale.',
            'metadata' => ['source' => 'catalog', 'license' => null],
        ];
        return $chunks;
    }
}
