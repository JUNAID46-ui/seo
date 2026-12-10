<?php

namespace App\Http\Controllers;

use App\Http\Requests\GenerateDocumentRequest;
use App\Services\DocumentRenderer;
use App\Support\CoverArt;
use App\Support\DocumentOptions;
use App\Support\Palette;
use Illuminate\Http\Request;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Response;
use Symfony\Component\HttpFoundation\BinaryFileResponse;

class PdfGeneratorController extends Controller
{
    public function __construct(private readonly DocumentRenderer $renderer) {}

    /** Render the final PDF (inline preview or attachment download). */
    public function generate(GenerateDocumentRequest $request): Response
    {
        $data = $this->renderer->prepare($request->validated(), $request->file('logo'), 'pdf');
        $inline = $request->boolean('preview');
        $filename = $this->renderer->filename($data['title']);

        return response($this->renderer->pdf($data), 200, [
            'Content-Type' => 'application/pdf',
            'Content-Disposition' => ($inline ? 'inline' : 'attachment').'; filename="'.$filename.'.pdf"',
            'X-Content-Type-Options' => 'nosniff',
            'Cache-Control' => 'no-store, private',
            'Content-Security-Policy' => "default-src 'none'; frame-ancestors 'self'",
        ]);
    }

    /**
     * Render the same Blade template as HTML for the live editor preview.
     * The frontend shows it inside a sandboxed iframe (no scripts, opaque origin).
     */
    public function previewHtml(GenerateDocumentRequest $request): JsonResponse
    {
        $data = $this->renderer->prepare($request->validated(), $request->file('logo'), 'preview');

        return response()->json(['html' => $this->renderer->html($data)], 200, [
            'Cache-Control' => 'no-store, private',
        ]);
    }

    public function options(): JsonResponse
    {
        return response()->json(DocumentOptions::catalog(), 200, ['Cache-Control' => 'public, max-age=300']);
    }

    /**
     * Cover gallery thumbnails: the real art for every style in the user's colours,
     * plus the text layout so the client can sketch where the title sits.
     */
    public function covers(Request $request): JsonResponse
    {
        $data = $request->validate([
            'accent' => ['required', 'regex:/^#[0-9A-Fa-f]{6}$/'],
            'secondary' => ['nullable', 'regex:/^#[0-9A-Fa-f]{6}$/'],
            'orientation' => ['nullable', 'in:portrait,landscape'],
        ]);
        [$w, $h] = DocumentOptions::pageSize('A4', $data['orientation'] ?? 'portrait');
        $colors = Palette::build($data['accent'], $data['secondary'] ?? null, 'atelier');
        $art = new CoverArt;
        $styles = [];
        foreach (CoverArt::catalogue() as $item) {
            $cover = $art->build($item['id'], $w, $h, $colors, date('Y'));
            $styles[] = $item + ['svg' => $cover['svg_raw'], 'layout' => $cover['layout']];
        }

        return response()->json(['secondary' => $colors['secondary'], 'families' => CoverArt::FAMILIES, 'styles' => $styles],
            200, ['Cache-Control' => 'public, max-age=600']);
    }

    /** Serve bundled fonts to the browser preview (whitelisted file names only). */
    public function font(string $file): BinaryFileResponse
    {
        abort_unless(in_array($file, DocumentOptions::fontFiles(), true), 404);

        return response()->file(resource_path('fonts/'.$file), [
            'Content-Type' => 'font/ttf',
            'Cache-Control' => 'public, max-age=2592000, immutable',
            'Access-Control-Allow-Origin' => '*',
        ]);
    }
}
