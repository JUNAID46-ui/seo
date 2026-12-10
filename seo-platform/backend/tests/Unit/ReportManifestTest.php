<?php

namespace Tests\Unit;

use App\Support\ReportManifest;
use PHPUnit\Framework\TestCase;

class ReportManifestTest extends TestCase
{
    private function doc(): array
    {
        return [
            'category' => 'company', 'title' => 'Company Profile', 'subtitle' => 'Who we are.',
            'company_name' => 'Acme', 'client_name' => 'Sara', 'company_details' => '1 Main St',
            'client_details' => '', 'author' => 'AchiveX Team',
            'template_id' => 'atelier', 'accent' => '#4568F5', 'secondary' => '#F5A524',
            'cover_style' => 'skyline-light-1', 'typography' => 'Editorial Serif',
            'orientation' => 'portrait', 'paper' => 'A4',
            'sections' => [
                ['heading' => 'About Us', 'body' => 'We are Acme.'],
                ['heading' => 'Contact', 'body' => 'Email: hello@acme.test'],
            ],
        ];
    }

    public function test_builds_versioned_manifest_with_evidence(): void
    {
        $manifest = ReportManifest::build($this->doc(), [
            ['field' => 'company_name', 'value' => 'Acme', 'source' => 'google_places', 'fetched_at' => '2026-11-29T00:00:00Z'],
            ['field' => 'section', 'value' => 'About Us', 'source' => 'user'],
            ['field' => 'starter_sections', 'value' => 'About Us', 'source' => 'example'],
        ]);

        $this->assertSame(1, $manifest['manifest_version']);
        $this->assertSame('Acme', $manifest['business']['company_name']);
        $this->assertCount(3, $manifest['evidence']);
        $this->assertSame(['ev-3'], $manifest['unverified']);
        $this->assertSame([], ReportManifest::validate($manifest));
    }

    public function test_validation_rejects_bad_evidence_refs_and_sources(): void
    {
        $manifest = ReportManifest::build($this->doc(), [
            ['field' => 'company_name', 'value' => 'Acme', 'source' => 'made_up'],
        ]);
        $manifest['sections'][0]['evidence_refs'] = ['ev-99'];

        $errors = ReportManifest::validate($manifest);
        $this->assertNotEmpty($errors);
        $this->assertStringContainsString('ev-99', implode(' ', $errors));
    }
}
