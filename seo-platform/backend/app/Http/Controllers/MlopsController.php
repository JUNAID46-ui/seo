<?php

namespace App\Http\Controllers;

use App\Support\Mlops\DataVersioning;
use App\Support\Mlops\DriftMonitor;
use App\Support\Mlops\MlopsLogger;
use App\Support\Mlops\ModelRegistry;
use Illuminate\Http\JsonResponse;

/**
 * MLOps status — GET /api/mlops/status.
 *
 * Read-only summary: registry version + model list (names, versions,
 * status — never keys), dataset verification, latest eval scores vs
 * baseline, drift status, run-log counts. Nothing here trains, deploys
 * or promotes anything.
 */
class MlopsController extends Controller
{
    public function status(): JsonResponse
    {
        $runs = MlopsLogger::readAll();
        $byKind = [];
        foreach ($runs as $r) $byKind[(string) ($r['kind'] ?? 'unknown')] = ($byKind[(string) ($r['kind'] ?? 'unknown')] ?? 0) + 1;

        $evalPath = storage_path('mlops/eval-latest.json');
        $eval = null;
        if (is_file($evalPath)) {
            $decoded = json_decode((string) file_get_contents($evalPath), true);
            if (is_array($decoded)) $eval = $decoded;
        }
        $driftPath = storage_path('mlops/drift-status.json');
        $drift = null;
        if (is_file($driftPath)) {
            $decoded = json_decode((string) file_get_contents($driftPath), true);
            if (is_array($decoded)) $drift = $decoded;
        }

        return response()->json([
            'registry_version' => ModelRegistry::version(),
            'models' => array_map(fn ($m) => [
                'id' => $m['id'] ?? null,
                'name' => $m['name'] ?? null,
                'version' => $m['version'] ?? null,
                'status' => $m['status'] ?? null,
                'purpose' => $m['purpose'] ?? null,
            ], ModelRegistry::all()['models'] ?? []),
            'datasets' => DataVersioning::verify(),
            'datasets_ok' => DataVersioning::allMatch(DataVersioning::verify()),
            'eval' => $eval ? ['scores' => $eval['scores'] ?? null, 'pass' => $eval['pass'] ?? null, 'generated_at' => $eval['generated_at'] ?? null, 'mode' => $eval['mode'] ?? null] : null,
            'eval_baselines' => ModelRegistry::evalBaselines(),
            'drift' => $drift ? ['status' => $drift['status'] ?? null, 'generated_at' => $drift['generated_at'] ?? null, 'alerts' => $drift['alerts'] ?? []] : null,
            'runs' => ['total' => count($runs), 'by_kind' => $byKind],
            'fine_tuning' => 'pipeline-ready only — no model is trained here; promotion needs a human approval (see backend/MLOPS.md).',
        ]);
    }
}
