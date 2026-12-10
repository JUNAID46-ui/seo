<?php

namespace App\Support;

/**
 * Report manifest: the versioned, structured contract between the AI chat
 * and the PDF renderer (see the LLM + Graph architecture docs).
 *
 * The chat never writes HTML for the renderer directly. It emits a
 * manifest; the deterministic composer (the existing editor + Dompdf
 * pipeline) renders it. Every business fact carries an evidence source —
 * 'user', 'google_places' / 'google_knowledge_graph', or 'example'
 * (starter preset figures, never real business facts). Facts without
 * evidence are listed as unverified and must not be presented as confirmed.
 *
 * Mirrors frontend/src/lib/manifest.js — keep the two in sync.
 */
final class ReportManifest
{
    public const VERSION = 1;

    public const SOURCES = ['user', 'google_places', 'google_knowledge_graph', 'example', 'wikipedia', 'official_website'];

    /** Build a manifest from a document array + the evidence the chat recorded. */
    /**
     * @param array $retrieval RAG retrieval info: ['mode' => 'ml'|'keyword'|'none', 'items' => [['id','source','license','score']...]]
     * @param array $extra extra manifest sections, e.g. ['anomalies' => [...]]
     */
    public static function build(array $doc, array $evidence = [], string $source = 'ai-chat', array $retrieval = [], array $extra = []): array
    {
        $ev = [];
        foreach (array_values($evidence) as $i => $e) {
            $ev[] = [
                'id' => 'ev-'.($i + 1),
                'field' => $e['field'] ?? '',
                'value' => $e['value'] ?? '',
                'source' => in_array($e['source'] ?? '', self::SOURCES, true) ? $e['source'] : 'user',
                'fetched_at' => $e['fetched_at'] ?? null,
            ];
        }
        $unverified = array_values(array_map(
            fn ($e) => $e['id'],
            array_filter($ev, fn ($e) => $e['source'] === 'example')
        ));

        $sections = [];
        foreach ($doc['sections'] ?? [] as $i => $s) {
            $refs = [];
            foreach ($ev as $e) {
                if ($e['field'] === 'section' && $e['value'] === ($s['heading'] ?? '')) $refs[] = $e['id'];
            }
            $sections[] = ['heading' => $s['heading'] ?? '', 'body' => $s['body'] ?? '', 'evidence_refs' => $refs, 'index' => $i];
        }

        $invoice = null;
        if (($doc['category'] ?? null) === 'invoice') {
            $items = [];
            foreach ($doc['invoice']['items'] ?? [] as $item) {
                if (! empty(trim((string) ($item['description'] ?? '')))) {
                    $items[] = ['description' => $item['description'], 'quantity' => $item['quantity'] ?? '1', 'unit_price' => $item['unit_price'] ?? '0'];
                }
            }
            $invoice = ['number' => $doc['invoice']['number'] ?? '', 'currency' => $doc['invoice']['currency'] ?? 'USD', 'items' => $items];
        }

        return [
            'manifest_version' => self::VERSION,
            'generated_at' => gmdate('c'),
            'source' => $source,
            'business' => [
                'company_name' => $doc['company_name'] ?? '', 'client_name' => $doc['client_name'] ?? '',
                'company_details' => $doc['company_details'] ?? '', 'client_details' => $doc['client_details'] ?? '',
                'author' => $doc['author'] ?? '',
            ],
            'document' => [
                'category' => $doc['category'] ?? null, 'title' => $doc['title'] ?? '', 'subtitle' => $doc['subtitle'] ?? '',
                'template_id' => $doc['template_id'] ?? null, 'accent' => $doc['accent'] ?? null, 'secondary' => $doc['secondary'] ?? '',
                'cover_style' => $doc['cover_style'] ?? 'template', 'typography' => $doc['typography'] ?? null,
                'orientation' => $doc['orientation'] ?? 'portrait', 'paper' => $doc['paper'] ?? 'A4',
            ],
            'sections' => $sections,
            'invoice' => $invoice,
            'evidence' => $ev,
            'unverified' => $unverified,
            // RAG: which designs were retrieved (with provenance) for this document.
            'retrieved_designs' => array_values(array_map(fn ($i) => [
                'id' => $i['id'] ?? '', 'source' => $i['source'] ?? null,
                'license' => $i['license'] ?? null, 'score' => $i['score'] ?? null,
            ], $retrieval['items'] ?? [])),
            'retrieval_mode' => $retrieval['mode'] ?? 'none',
            // Statistical anomaly findings (values + dates, no invented causes).
            'anomalies' => $extra['anomalies'] ?? [],
        ];
    }

    /** Validate a manifest; returns a list of error strings (empty = valid). */
    public static function validate(array $manifest): array
    {
        $errors = [];
        if (($manifest['manifest_version'] ?? null) !== self::VERSION) $errors[] = 'manifest_version must be '.self::VERSION.'.';
        if (empty($manifest['document']['category'])) $errors[] = 'document.category is required.';
        if (empty($manifest['document']['title'])) $errors[] = 'document.title is required.';
        if (! is_array($manifest['sections'] ?? null)) $errors[] = 'sections must be an array.';
        $evIds = [];
        foreach ($manifest['evidence'] ?? [] as $e) {
            $evIds[$e['id']] = true;
            if (! in_array($e['source'] ?? '', self::SOURCES, true)) $errors[] = 'Evidence '.$e['id'].' has unknown source "'.($e['source'] ?? '').'".';
        }
        foreach ($manifest['sections'] ?? [] as $s) {
            foreach ($s['evidence_refs'] ?? [] as $ref) {
                if (! isset($evIds[$ref])) $errors[] = 'Section "'.($s['heading'] ?? '').'" references unknown evidence '.$ref.'.';
            }
        }
        return $errors;
    }
}
