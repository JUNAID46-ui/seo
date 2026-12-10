<?php

use App\Support\CoverArt;
use App\Support\DocumentOptions;
use App\Support\Palette;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\File;

/*
 * Export the cover library as a dataset: one SVG per cover and palette, plus a JSONL
 * index with a plain-language description of each design (ready for search or embeddings).
 *
 *   php artisan covers:export                       all covers x all ten reference palettes
 *   php artisan covers:export --palette=fresh_teal  one palette
 *   php artisan covers:export --landscape --out=/tmp/covers
 */
Artisan::command('app:about', function () {
    $this->info('Paperform Document Studio API');
});

Artisan::command('covers:export {--out= : Output folder (default storage/app/cover-dataset)} {--palette=* : Reference palette ids} {--landscape}', function () {
    $out = $this->option('out') ?: storage_path('app/cover-dataset');
    File::ensureDirectoryExists($out.'/svg');
    $palettes = $this->option('palette') ?: array_keys(Palette::REFERENCE);
    $orientation = $this->option('landscape') ? 'landscape' : 'portrait';
    [$w, $h] = DocumentOptions::pageSize('A4', $orientation);
    $art = new CoverArt;
    $index = fopen($out.'/covers.jsonl', 'w');
    $count = 0;

    foreach ($palettes as $pid) {
        if (! isset(Palette::REFERENCE[$pid])) {
            $this->error("Unknown palette: $pid");

            return 1;
        }
        [$pname, $swatch] = Palette::REFERENCE[$pid];
        $colors = Palette::build($swatch[2], $swatch[3], 'atelier', $pid);
        foreach (CoverArt::catalogue() as $item) {
            $cover = $art->build($item['id'], $w, $h, $colors, date('Y'));
            $file = "svg/{$item['id']}--{$pid}.svg";
            File::put("$out/$file", $cover['svg_raw']);
            $layout = $cover['layout'];
            fwrite($index, json_encode([
                'id' => "{$item['id']}--{$pid}",
                'cover_style' => $item['id'],
                'family' => $item['family'],
                'family_name' => CoverArt::FAMILIES[$item['family']],
                'tone' => $item['tone'],
                'variant' => $item['variant'],
                'palette_id' => $pid,
                'palette_name' => $pname,
                'colors' => $swatch,
                'orientation' => $orientation,
                'svg_file' => $file,
                'api_params' => ['cover_style' => $item['id'], 'accent' => $swatch[2], 'secondary' => $swatch[3], 'chart_palette' => $pid],
                'description' => sprintf('%s PDF cover, %s background, layout variant %d, %s palette (%s). Title %s-aligned at %d%% of page height on %s text.',
                    CoverArt::FAMILIES[$item['family']], $item['tone'], $item['variant'], $pname, implode(', ', $swatch),
                    $layout['align'], round($layout['title_top'] * 100), $layout['title_tone']),
            ], JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)."\n");
            $count++;
        }
    }
    fclose($index);
    $this->info("Exported $count covers to $out (covers.jsonl + svg/).");

    return 0;
})->purpose('Export every cover design as SVG files and a JSONL dataset index');

/*
 * Template variants (5,800+): generate the combinatorial variants as a
 * JSONL dataset, or import Johna's real template dataset (JSONL, one
 * record per line — see backend/resources/data/templates.example.jsonl).
 *
 *   php artisan templates:generate [--out=storage/app/templates/generated.jsonl]
 *   php artisan templates:import dataset.jsonl [--dry-run]
 */
Artisan::command('templates:generate {--out= : Output JSONL file (default storage/app/templates/generated.jsonl)}', function () {
    $out = $this->option('out') ?: storage_path('app/templates/generated.jsonl');
    File::ensureDirectoryExists(dirname($out));
    $fh = fopen($out, 'w');
    $count = 0;
    foreach (\App\Support\TemplateVariants::all() as $variant) {
        fwrite($fh, json_encode($variant, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)."\n");
        $count++;
    }
    fclose($fh);
    $this->info("Generated $count template variants to $out.");
    $this->info(\App\Support\TemplateVariants::FORMULA.'.');
    $this->info('Note: these are generated combinations of the 158 shipped covers — not 5,800 individually designed templates. The same 6,320 combinations ship as an importable dataset: backend/resources/data/templates-modern-5800.jsonl (see README "Modern Designs & Audit Reports").');

    return 0;
})->purpose('Generate the 6,320 combinatorial template variants as JSONL');

Artisan::command('templates:import {file : JSONL dataset file} {--dry-run : Validate only, do not save}', function () {
    $file = $this->argument('file');
    if (! is_file($file)) {
        $this->error("File not found: $file");

        return 1;
    }
    $valid = [];
    $errors = 0;
    $lineNo = 0;
    foreach (file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
        $lineNo++;
        $record = json_decode($line, true);
        if (! is_array($record)) {
            $this->error("Line $lineNo: not valid JSON.");
            $errors++;
            continue;
        }
        $recordErrors = \App\Support\TemplateVariants::validateDatasetRecord($record);
        if ($recordErrors) {
            $this->error("Line $lineNo ({$record['name']}: ".implode(' ', $recordErrors));
            $errors++;
            continue;
        }
        $valid[] = \App\Support\TemplateVariants::normalizeDatasetRecord($record, count($valid));
    }
    $this->info('Valid records: '.count($valid).'. Invalid lines: '.$errors.'.');
    if ($this->option('dry-run')) return 0;
    $out = storage_path('app/templates/imported.jsonl');
    File::ensureDirectoryExists(dirname($out));
    $fh = fopen($out, 'w');
    foreach ($valid as $record) fwrite($fh, json_encode($record, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)."\n");
    fclose($fh);
    $this->info('Imported '.count($valid)." template records to $out — they now appear first in GET /api/templates.");

    return 0;
})->purpose('Import a real template dataset (JSONL) for the template system');

/*
 * RAG (Retrieval-Augmented Generation) for the AI chatbot.
 *
 *   php artisan rag:index                 build the index from the design
 *                                         datasets + catalog (embeds with
 *                                         Gemini when AI_API_KEY is set,
 *                                         otherwise text-only/keyword mode)
 *   php artisan rag:index --force         rebuild even if an index exists
 *   php artisan rag:status                records, coverage, embedding
 *                                         model, last-indexed, feedback counts
 *   php artisan rag:feedback              approval counts (what the user
 *                                         applied — the feedback loop)
 *   php artisan ai:export-tuning-data     export APPROVED chat interactions
 *                                         as JSONL for fine-tuning (Gemini
 *                                         or OpenAI format). No model is
 *                                         trained here — see README
 *                                         "Fine-tuning (when you're ready)".
 */
Artisan::command('rag:index {--force : Rebuild even if an index already exists}', function () {
    $store = new \App\Support\Rag\RagStore(storage_path('app/rag/vectors.sqlite'));
    if ($store->count() > 0 && ! $this->option('force')) {
        $this->info('An index already exists ('.$store->count().' records). Use --force to rebuild.');
        return 0;
    }
    $this->info('Building RAG index from the design datasets + catalog…');
    $summary = \App\Support\Rag\RagIndexer::index(
        $store, new \App\Support\Rag\RagEmbedder(), base_path('resources/data')
    );
    $this->info("Indexed {$summary['records']} records ({$summary['embedded']} with ML embeddings, mode: {$summary['mode']}).");
    if ($summary['mode'] === 'keyword') {
        $this->info('No Gemini key set — retrieval will use keyword search (labelled, not ML). Set AI_API_KEY and re-run to embed.');
    }
    return 0;
})->purpose('Build the RAG index for the AI chatbot');

Artisan::command('rag:status', function () {
    $store = new \App\Support\Rag\RagStore(storage_path('app/rag/vectors.sqlite'));
    $status = \App\Support\Rag\RagIndexer::status($store, base_path('resources/data'));
    $this->info('RAG index: '.($status['indexed'] ? 'present' : 'EMPTY — run php artisan rag:index'));
    $this->info("Records: {$status['records']} / {$status['expected_records']} (coverage {$status['coverage']})");
    $this->info("Embedded: {$status['embedded']} · mode: {$status['mode']} · model: ".($status['embedding_model'] ?? 'none'));
    $this->info('Last indexed: '.($status['indexed_at'] ?? 'never'));
    $this->info('Feedback: '.json_encode($status['feedback']));
    return 0;
})->purpose('Show RAG index status');

Artisan::command('rag:feedback', function () {
    $store = new \App\Support\Rag\RagStore(storage_path('app/rag/vectors.sqlite'));
    $counts = $store->feedbackCounts();
    if ($counts === []) {
        $this->info('No approvals recorded yet. Apply a chatbot result (or approve a design) and it will show up here.');
        return 0;
    }
    foreach ($counts as $kind => $n) $this->info("$kind: $n");
    $designs = $store->approvedDesignIds();
    if ($designs !== []) $this->info('Approved designs ('.count($designs).'): '.implode(', ', array_slice($designs, 0, 20)));
    return 0;
})->purpose('Show feedback-loop approval counts');

Artisan::command('ai:export-tuning-data {--format=gemini : gemini or openai} {--out= : Output JSONL file} {--force : Export even with fewer than 10 approved examples}', function () {
    $store = new \App\Support\Rag\RagStore(storage_path('app/rag/vectors.sqlite'));
    $out = $this->option('out') ?: storage_path('app/ai/tuning-data.jsonl');
    $result = \App\Support\AiTuningExporter::export($store, $this->option('format'), $out);
    if ($result['count'] < \App\Support\AiTuningExporter::MIN_EXAMPLES && ! $this->option('force')) {
        $this->error("Only {$result['count']} approved examples — need at least ".\App\Support\AiTuningExporter::MIN_EXAMPLES.' to tune. Keep using the chatbot and approving results first (or use --force).');
        return 1;
    }
    $this->info("Exported {$result['count']} approved examples ({$result['format']} format) to {$result['path']}.");
    $this->info('Next: see backend/resources/docs/fine-tuning.md — tune on Gemini/OpenAI, then set AI_API_MODEL to the tuned model and restart the API.');
    return 0;
})->purpose('Export approved chat interactions as fine-tuning JSONL');

/*
 * MLOps — ML operations, NOT model training. No model is trained here.
 *
 *   php artisan mlops:eval          offline eval harness (golden sets:
 *                                   chatbot patch accuracy, RAG P@5/recall,
 *                                   anomaly P/R). LLM parts are skipped and
 *                                   labelled when no key is set. Fails
 *                                   (exit 1) when a score drops below the
 *                                   baseline in storage/mlops/eval-baseline.json.
 *   php artisan mlops:drift         read the run log, check retrieval
 *                                   scores / latency / anomaly rate / eval
 *                                   scores against the bands in models.json,
 *                                   write storage/mlops/drift-status.json.
 *                                   Alerts are reports only — no auto-
 *                                   retraining, no auto-promotion.
 *   php artisan mlops:verify-data   re-hash every dataset in models.json
 *                                   and report match / mismatch.
 *   php artisan mlops:status        registry + datasets + eval + drift +
 *                                   run counts, printed to the console.
 * The Node mirrors (frontend/test-mlops-eval.mjs, mlops-drift.mjs,
 * mlops-verify-data.mjs) run the same checks without PHP — they are the
 * ones CI runs in this VM. See backend/MLOPS.md.
 */
Artisan::command('mlops:eval {--out= : Output JSON file (default storage/mlops/eval-latest.json)}', function () {
    $result = \App\Support\Mlops\MlopsEvaluator::run();
    $out = $this->option('out') ?: storage_path('mlops/eval-latest.json');
    \Illuminate\Support\Facades\File::ensureDirectoryExists(dirname($out));
    file_put_contents($out, json_encode($result, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)."\n");
    foreach ($result['scores'] as $key => $score) {
        $base = $result['baselines'][$key] ?? null;
        $this->info("$key: $score".($base !== null ? " (baseline $base)" : ''));
    }
    $this->info('Mode: '.$result['mode']);
    if (! $result['pass']) {
        foreach ($result['failures'] as $f) $this->error($f);
        return 1;
    }
    $this->info("Eval PASSED — scores written to $out.");
    return 0;
})->purpose('Run the offline MLOps eval harness (golden sets, baseline-gated)');

Artisan::command('mlops:drift', function () {
    $report = \App\Support\Mlops\DriftMonitor::run();
    $this->info('Drift status: '.$report['status'].' (total runs: '.$report['metrics']['total_runs'].')');
    foreach ($report['metrics'] as $key => $value) {
        if (is_array($value)) continue;
        $this->info("  $key: ".($value === null ? 'n/a' : $value));
    }
    foreach ($report['alerts'] as $a) $this->error('ALERT: '.$a);
    if ($report['alerts'] === []) $this->info('No drift alerts. (Alerts are reports only — no auto-retraining, no auto-promotion.)');
    return $report['status'] === 'alert' ? 2 : 0;
})->purpose('Check run-log drift against the registry bands; write drift-status.json');

Artisan::command('mlops:verify-data', function () {
    $results = \App\Support\Mlops\DataVersioning::verify();
    foreach ($results as $r) {
        $this->info("{$r['id']}: {$r['status']} ({$r['actual_records']}/{$r['expected_records']} records)");
    }
    if (! \App\Support\Mlops\DataVersioning::allMatch($results)) {
        $this->error('Dataset mismatch — a dataset file changed without a registry update. Do not ship until models.json is updated and the eval harness passes.');
        return 1;
    }
    $this->info('All datasets match the registry (SHA-256 + record count).');
    return 0;
})->purpose('Re-hash datasets and verify them against the registry manifest');

Artisan::command('mlops:status', function () {
    $this->info('Registry version: '.\App\Support\Mlops\ModelRegistry::version());
    foreach (\App\Support\Mlops\ModelRegistry::all()['models'] ?? [] as $m) {
        $this->info("  ".($m['id'] ?? '?').': '.($m['name'] ?? '?').' ('.($m['status'] ?? '?').')');
    }
    $results = \App\Support\Mlops\DataVersioning::verify();
    $this->info('Datasets: '.(\App\Support\Mlops\DataVersioning::allMatch($results) ? 'all match' : 'MISMATCH — run mlops:verify-data'));
    $evalPath = storage_path('mlops/eval-latest.json');
    if (is_file($evalPath)) {
        $eval = json_decode((string) file_get_contents($evalPath), true);
        $this->info('Latest eval: '.json_encode($eval['scores'] ?? []).' — '.(($eval['pass'] ?? false) ? 'PASS' : 'FAIL'));
    } else {
        $this->info('Latest eval: none yet — run mlops:eval.');
    }
    $driftPath = storage_path('mlops/drift-status.json');
    if (is_file($driftPath)) {
        $drift = json_decode((string) file_get_contents($driftPath), true);
        $this->info('Drift: '.($drift['status'] ?? 'unknown').' ('.count($drift['alerts'] ?? []).' alerts)');
    } else {
        $this->info('Drift: not run yet — run mlops:drift.');
    }
    $this->info('Fine-tuning: pipeline-ready only — no model is trained here.');
    return 0;
})->purpose('Print the MLOps status (registry, datasets, eval, drift)');
