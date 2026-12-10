<?php

namespace App\Http\Controllers;

use App\Support\TemplateVariants;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class TemplateController extends Controller
{
    /** Paginated, searchable template variants (imported first, then generated). */
    public function index(Request $request): JsonResponse
    {
        $data = $request->validate([
            'q' => ['nullable', 'string', 'max:100'],
            'page' => ['nullable', 'integer', 'min:1'],
            'per_page' => ['nullable', 'integer', 'min:1', 'max:100'],
        ]);

        return response()->json(
            TemplateVariants::search($data['q'] ?? null, (int) ($data['page'] ?? 1), (int) ($data['per_page'] ?? 20)),
            200, ['Cache-Control' => 'public, max-age=300']
        );
    }

    public function show(string $id): JsonResponse
    {
        $variant = TemplateVariants::find($id);
        abort_unless($variant !== null, 404, 'Template variant not found.');

        return response()->json($variant, 200, ['Cache-Control' => 'public, max-age=300']);
    }
}
