<?php

namespace Tests\Unit;

use App\Support\ReportManifest;
use App\Support\TemplateVariants;
use PHPUnit\Framework\TestCase;

class TemplateVariantsTest extends TestCase
{
    public function test_generated_count_matches_the_formula(): void
    {
        // 158 covers × 10 palettes × 4 typography options = 6,320.
        $this->assertSame(6320, TemplateVariants::generatedCount());
        $this->assertSame(6320, count(TemplateVariants::all()));
        $this->assertSame(
            '158 covers × 10 signature palettes × 4 typography options = 6,320 variants',
            TemplateVariants::FORMULA
        );
    }

    public function test_first_variant_is_a_real_supported_combination(): void
    {
        $first = TemplateVariants::all()[0];
        $this->assertSame('tpl-0001', $first['id']);
        $this->assertSame('generated', $first['source']);
        $this->assertMatchesRegularExpression('/^#[0-9A-F]{6}$/', $first['accent']);
        $this->assertMatchesRegularExpression('/^#[0-9A-F]{6}$/', $first['secondary']);
        $this->assertContains($first['template_id'], ['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas']);
        $this->assertContains($first['typography'], ['Modern Sans', 'Classic Serif', 'Editorial Serif', 'Geometric']);
    }

    public function test_search_and_pagination(): void
    {
        $page = TemplateVariants::search('Corporate Blue', 1, 5);
        $this->assertGreaterThan(0, $page['total']);
        $this->assertCount(5, $page['variants']);
        $this->assertSame(6320, $page['generated_count']);
        foreach ($page['variants'] as $variant) {
            $this->assertStringContainsStringIgnoringCase('Corporate Blue', $variant['name']);
        }
        $this->assertNull(TemplateVariants::find('tpl-99999'));
        $this->assertNotNull(TemplateVariants::find('tpl-0001'));
    }

    public function test_dataset_record_validation(): void
    {
        $valid = [
            'name' => 'Acme Proposal', 'category' => 'proposal', 'template_id' => 'northstar',
            'cover_style' => 'swoosh-dark-2', 'accent' => '#1F3A5F', 'typography' => 'Editorial Serif',
            'sections' => [['heading' => 'Summary', 'body' => 'Hello']],
        ];
        $this->assertSame([], TemplateVariants::validateDatasetRecord($valid));

        $bad = ['name' => 'Bad', 'template_id' => 'nope', 'cover_style' => 'nope', 'accent' => 'blue', 'typography' => 'Nope'];
        $errors = TemplateVariants::validateDatasetRecord($bad);
        $this->assertGreaterThanOrEqual(4, count($errors));
    }

    public function test_modern_dataset_file_matches_the_formula(): void
    {
        // Generated modern design dataset — 158 covers × 10 named palettes
        // × 4 typographies = 6,320 records (see
        // backend/resources/data/generate-modern-dataset.py).
        $file = dirname(__DIR__, 2).'/resources/data/templates-modern-5800.jsonl';
        $this->assertFileExists($file);
        $lines = file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        $this->assertCount(6320, $lines);
        $records = array_map(fn ($l) => json_decode($l, true), $lines);
        $this->assertCount(158, array_unique(array_column($records, 'cover_style')));
        $this->assertCount(10, array_unique(array_column($records, 'palette')));
        $this->assertCount(4, array_unique(array_column($records, 'typography')));
        $this->assertSame('Swoosh curves light 1 · Corporate Blue · Modern Sans', $records[0]['name']);
        $this->assertSame('mod-0001', $records[0]['id']);
        $this->assertSame('mod-6320', $records[6319]['id']);
        $this->assertSame('Corner bracket dark 1 · Creative Gradient · Geometric', $records[6319]['name']);
        foreach ($records as $record) {
            $this->assertSame([], TemplateVariants::validateDatasetRecord($record));
            $this->assertSame('modern', $record['design_tokens']['palette_set']);
        }
        // The file must agree with what templates:generate produces.
        $this->assertSame(6320, TemplateVariants::generatedCount());
    }
}
