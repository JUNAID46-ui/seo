<?php

namespace Tests\Feature;

use App\Support\DocumentOptions;
use Illuminate\Http\UploadedFile;
use Tests\TestCase;

class PdfGeneratorTest extends TestCase
{
    private function payload(array $overrides = []): array
    {
        return array_replace([
            'category' => 'proposal', 'title' => 'Test Company Profile', 'company_name' => 'Example Co',
            'client_name' => 'Client Ltd', 'subtitle' => 'A short description', 'author' => 'QA',
            'document_date' => '2026-01-15', 'reference' => 'REF-1', 'template_id' => 'atelier',
            'accent' => '#4568F5', 'typography' => 'Modern Sans', 'orientation' => 'portrait',
            'paper' => 'A4', 'status' => 'draft', 'include_cover' => true, 'include_toc' => true,
            'page_numbers' => true, 'include_signoff' => true,
            'sections' => [
                ['heading' => 'Overview', 'body' => "Intro **text**.\n\n::: kpis\n10 | Projects | Delivered\n:::"],
                ['heading' => 'Pricing', 'body' => "| Item | Fee |\n|---|---|\n| Design | $1,000 |"],
            ],
        ], $overrides);
    }

    public function test_health_endpoint_returns_ok(): void
    {
        $this->getJson('/api/health')
            ->assertOk()
            ->assertJsonPath('status', 'ok')
            ->assertJsonPath('service', 'paperform-pdf-api');
    }

    public function test_options_endpoint_exposes_catalog(): void
    {
        $this->getJson('/api/options')
            ->assertOk()
            ->assertJsonPath('templates.northstar', 'Northstar')
            ->assertJsonPath('limits.sections', 30);
    }

    public function test_covers_endpoint_returns_gallery_art(): void
    {
        $response = $this->getJson('/api/covers?accent=%2316866A&orientation=landscape')->assertOk();

        $this->assertCount(158, $response->json('styles'));
        $this->assertSame('dark', $response->json('styles.3.tone'));
        $this->assertStringStartsWith('<svg', $response->json('styles.0.svg'));
        $this->assertMatchesRegularExpression('/^#[0-9A-F]{6}$/', $response->json('secondary'));
        $this->getJson('/api/covers?accent=blue')->assertUnprocessable();
    }

    public function test_pdf_endpoint_rejects_missing_required_fields(): void
    {
        $this->postJson('/api/generate-pdf', [])
            ->assertUnprocessable()
            ->assertJsonValidationErrors(['category', 'title', 'template_id', 'sections']);
    }

    public function test_pdf_endpoint_rejects_unknown_template(): void
    {
        $this->postJson('/api/generate-pdf', $this->payload(['template_id' => 'not-a-template']))
            ->assertUnprocessable()
            ->assertJsonValidationErrors(['template_id']);
    }

    public function test_invoice_requires_line_items(): void
    {
        $this->postJson('/api/generate-pdf', $this->payload(['category' => 'invoice', 'sections' => [], 'invoice' => ['currency' => 'USD']]))
            ->assertUnprocessable()
            ->assertJsonValidationErrors(['invoice.items']);
    }

    public function test_valid_document_returns_a_pdf_download(): void
    {
        $response = $this->post('/api/generate-pdf', $this->payload(), ['Accept' => 'application/pdf']);

        $response->assertOk()->assertHeader('Content-Type', 'application/pdf');
        $response->assertHeader('Content-Disposition', 'attachment; filename="test-company-profile.pdf"');
        $this->assertStringStartsWith('%PDF-', $response->getContent());
    }

    public function test_every_template_paper_and_orientation_renders(): void
    {
        foreach (array_keys(DocumentOptions::TEMPLATES) as $i => $template) {
            $paper = array_keys(DocumentOptions::PAPER)[$i % 3];
            $orientation = $i % 2 ? 'landscape' : 'portrait';
            $typography = array_keys(DocumentOptions::TYPOGRAPHY)[$i % 4];

            $response = $this->post('/api/generate-pdf', $this->payload(compact('paper', 'orientation', 'typography') + ['template_id' => $template, 'preview' => true]));

            $response->assertOk();
            $response->assertHeader('Content-Disposition', 'inline; filename="test-company-profile.pdf"');
            $this->assertStringStartsWith('%PDF-', $response->getContent(), $template);
        }
    }

    public function test_every_cover_style_and_chart_palette_renders_a_pdf(): void
    {
        $this->withoutMiddleware(\Illuminate\Routing\Middleware\ThrottleRequests::class);
        // One cover per family in alternating tones, plus a legacy id, keeps the test fast.
        $styles = array_merge(array_map(fn ($f, $i) => $f.'-'.($i % 2 ? 'dark' : 'light').'-1', array_keys(\App\Support\CoverArt::FAMILIES),
            array_keys(array_keys(\App\Support\CoverArt::FAMILIES))), ['orbit', 'template']);
        $palettes = \App\Support\Palette::chartPaletteNames();
        $charts = implode("\n\n", array_map(fn ($t) => "::: $t\nA | 30 | 10\nB | 70 | 20\n:::", array_keys(\App\Support\ChartBuilder::TYPES)));

        foreach ($styles as $i => $style) {
            $response = $this->post('/api/generate-pdf', $this->payload([
                'cover_style' => $style, 'chart_palette' => $palettes[$i % count($palettes)], 'secondary' => '#F5A524',
                'orientation' => $i % 2 ? 'landscape' : 'portrait', 'paper' => ['A4', 'Letter', 'Legal'][$i % 3],
                'sections' => [['heading' => 'Charts', 'body' => $charts]],
            ]));
            $response->assertOk();
            $this->assertStringStartsWith('%PDF-', $response->getContent(), $style);
        }
    }

    public function test_rejects_unknown_cover_style_and_bad_secondary(): void
    {
        $this->postJson('/api/generate-pdf', $this->payload(['cover_style' => 'nope', 'secondary' => 'red', 'chart_palette' => 'neon']))
            ->assertUnprocessable()
            ->assertJsonValidationErrors(['cover_style', 'secondary', 'chart_palette']);
    }

    public function test_invoice_pdf_renders_with_logo(): void
    {
        $response = $this->post('/api/generate-pdf', $this->payload([
            'category' => 'invoice', 'template_id' => 'northstar', 'include_cover' => false, 'status' => 'paid',
            'sections' => [],
            'logo' => UploadedFile::fake()->image('logo.png', 300, 120),
            'invoice' => [
                'number' => 'INV-1', 'currency' => 'GBP', 'tax_rate' => 20,
                'items' => [['description' => 'Consulting', 'quantity' => 3, 'unit_price' => 150]],
            ],
        ]));

        $response->assertOk();
        $this->assertStringStartsWith('%PDF-', $response->getContent());
    }

    public function test_preview_html_uses_same_template_and_escapes_input(): void
    {
        $response = $this->postJson('/api/preview-html', $this->payload([
            'title' => '<img src=x onerror=alert(1)>',
            'sections' => [['heading' => '<b>Head</b>', 'body' => '<script>bad()</script> **ok**']],
        ]));

        $response->assertOk();
        $html = $response->json('html');
        $this->assertStringContainsString('class="sheet"', $html);
        $this->assertStringNotContainsString('<script>bad()', $html);
        $this->assertStringNotContainsString('<img src=x', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
        $this->assertStringContainsString('<strong>ok</strong>', $html);
        $this->assertStringContainsString('/api/fonts/Inter_400Regular.ttf', $html);
    }

    public function test_fonts_are_served_from_whitelist_only(): void
    {
        $this->get('/api/fonts/Inter_400Regular.ttf')->assertOk()->assertHeader('Access-Control-Allow-Origin', '*');
        $this->get('/api/fonts/missing.ttf')->assertNotFound();
    }
}
