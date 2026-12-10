<?php

namespace Tests\Unit;

use App\Support\AiDocumentParser;
use App\Support\DesignEngine;
use App\Support\TemplateVariants;
use PHPUnit\Framework\TestCase;

/**
 * Design Engine tests — the chatbot designs instead of picking a
 * fixed template (see frontend/src/lib/designEngine.js, the JS mirror).
 *
 * NOT RUN in this VM (no PHP/Composer here; first run on Johna's
 * machine/Docker: composer install && composer test). PHP syntax is
 * unlinted here.
 */
class DesignEngineTest extends TestCase
{
    public function test_detects_tone_in_english_and_roman_urdu(): void
    {
        $this->assertSame('formal', DesignEngine::detectTone('make it formal and official', 'proposal'));
        $this->assertSame('formal', DesignEngine::detectTone('rasmi design chahiye', 'proposal'));
        $this->assertSame('modern', DesignEngine::detectTone('modern and fresh look', 'proposal'));
        $this->assertSame('modern', DesignEngine::detectTone('jadeed design banao', 'proposal'));
        $this->assertSame('bold', DesignEngine::detectTone('bold and striking', 'proposal'));
        $this->assertSame('bold', DesignEngine::detectTone('zabardast design', 'proposal'));
        $this->assertSame('elegant', DesignEngine::detectTone('elegant premium luxury', 'proposal'));
        $this->assertSame('elegant', DesignEngine::detectTone('shandar design', 'proposal'));
        $this->assertSame('minimal', DesignEngine::detectTone('simple minimal clean', 'proposal'));
        $this->assertSame('minimal', DesignEngine::detectTone('saaf sada design', 'proposal'));
        $this->assertSame('creative', DesignEngine::detectTone('creative and colourful', 'proposal'));
        $this->assertSame('creative', DesignEngine::detectTone('rang bhara design', 'proposal'));
        // Default by document type when the message names no tone.
        $this->assertSame('formal', DesignEngine::detectTone('no tone words here', 'website_audit'));
        $this->assertSame('creative', DesignEngine::detectTone('no tone words here', 'social_media_report'));
        $this->assertSame('elegant', DesignEngine::detectTone('no tone words here', 'company'));
    }

    public function test_detects_design_request(): void
    {
        $this->assertTrue(DesignEngine::detectDesignRequest('khud design karo'));
        $this->assertTrue(DesignEngine::detectDesignRequest('design it yourself'));
        $this->assertTrue(DesignEngine::detectDesignRequest('Claude jaisa design banao'));
        $this->assertTrue(DesignEngine::detectDesignRequest('design kar ke do'));
        $this->assertFalse(DesignEngine::detectDesignRequest('use the northstar template'));
        $this->assertFalse(DesignEngine::detectDesignRequest('make a proposal'));
    }

    public function test_same_seed_gives_the_same_spec(): void
    {
        $opts = ['category' => 'website_audit', 'tone' => 'formal', 'company' => 'Acme Studio', 'title' => 'Website Technical Audit — Acme Studio'];
        $a = DesignEngine::designDocument($opts);
        $b = DesignEngine::designDocument($opts);
        $this->assertSame($a, $b);
        $this->assertSame([], DesignEngine::validateDesignSpec($a));
        $this->assertSame(12, $a['layout']['columns']);
        $this->assertStringContainsString('formal', $a['rationale']);
        $c = DesignEngine::designDocument([...$opts, 'seed' => 'other-seed']);
        $this->assertNotSame(DesignEngine::designSpecKey($a), DesignEngine::designSpecKey($c));
    }

    public function test_sixteen_font_pairings_from_real_google_fonts_families(): void
    {
        $this->assertCount(16, DesignEngine::FONT_PAIRINGS);
        $this->assertCount(16, array_unique(array_column(DesignEngine::FONT_PAIRINGS, 'id')));
        $families = [];
        foreach (DesignEngine::FONT_PAIRINGS as $p) {
            $families[] = $p['display'];
            $families[] = $p['body'];
        }
        foreach (['Roboto', 'Inter', 'Montserrat', 'Poppins', 'Lato', 'Open Sans', 'Vollkorn', 'Ubuntu'] as $family) {
            $this->assertContains($family, $families, "missing Google Fonts family $family");
        }
        // basic-report (Typst Universe, MIT) uses Vollkorn + Ubuntu.
        $this->assertContains('vollkorn-ubuntu', array_column(DesignEngine::FONT_PAIRINGS, 'id'));
    }

    public function test_palette_contrast_passes_wcag_aa_for_many_seeds(): void
    {
        for ($i = 0; $i < 200; $i++) {
            $spec = DesignEngine::designDocument([
                'category' => 'report', 'tone' => DesignEngine::TONES[$i % count(DesignEngine::TONES)], 'seed' => "contrast-$i",
            ]);
            $this->assertTrue($spec['palette']['contrast']['body']['pass'], "body contrast failed seed $i");
            $this->assertTrue($spec['palette']['contrast']['heading']['pass'], "heading contrast failed seed $i");
            $this->assertGreaterThanOrEqual(4.5, $spec['palette']['contrast']['body']['ratio']);
        }
    }

    public function test_cover_variety_across_seeds(): void
    {
        $comps = [];
        $tones = [];
        $pairings = [];
        for ($i = 0; $i < 300; $i++) {
            $spec = DesignEngine::designDocument([
                'category' => 'proposal', 'tone' => DesignEngine::TONES[$i % count(DesignEngine::TONES)], 'seed' => "variety-$i",
            ]);
            $comps[$spec['cover']['composition']] = true;
            $tones[$spec['tone']] = true;
            $pairings[$spec['typography']['pairing']] = true;
        }
        $found = array_keys($comps);
        sort($found);
        $expected = DesignEngine::COVER_COMPOSITIONS;
        sort($expected);
        $this->assertSame($expected, $found);
        $this->assertCount(6, $tones);
        $this->assertGreaterThanOrEqual(12, count($pairings));
    }

    public function test_validate_rejects_a_broken_spec(): void
    {
        $good = DesignEngine::designDocument(['category' => 'proposal', 'seed' => 'ok']);
        $this->assertSame([], DesignEngine::validateDesignSpec($good));
        $bad = $good;
        $bad['palette']['contrast']['body'] = ['ratio' => 2.1, 'pass' => false];
        $bad['palette']['contrast']['heading'] = ['ratio' => 3.0, 'pass' => false];
        $errors = DesignEngine::validateDesignSpec($bad);
        $this->assertNotEmpty(array_filter($errors, fn ($e) => str_contains($e, 'contrast')));
        $badTone = $good;
        $badTone['tone'] = 'nope';
        $this->assertNotEmpty(array_filter(DesignEngine::validateDesignSpec($badTone), fn ($e) => str_contains($e, 'tone')));
    }

    public function test_generated_10000_file_has_10000_unique_designs(): void
    {
        $file = dirname(__DIR__, 2).'/resources/data/designs-generated-10000.jsonl';
        $this->assertFileExists($file);
        $lines = file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        $this->assertCount(10000, $lines);
        $keys = [];
        $ids = [];
        $names = [];
        $comps = [];
        $tones = [];
        foreach ($lines as $line) {
            $record = json_decode($line, true);
            $this->assertSame([], DesignEngine::validateDesignSpec($record['design_tokens']));
            $this->assertSame([], TemplateVariants::validateDatasetRecord($record));
            $this->assertSame('generated', $record['provenance']['source']);
            $this->assertSame('design-engine/1', $record['provenance']['generator']);
            $keys[DesignEngine::designSpecKey($record['design_tokens'])] = true;
            $ids[$record['id']] = true;
            $names[$record['name']] = true;
            $comps[$record['design_tokens']['cover']['composition']] = true;
            $tones[$record['design_tokens']['tone']] = true;
            $this->assertTrue($record['design_tokens']['palette']['contrast']['body']['pass']);
        }
        $this->assertCount(10000, $keys, 'design tuples must all be unique');
        $this->assertCount(10000, $ids);
        $this->assertCount(10000, $names);
        $this->assertCount(7, $comps);
        $this->assertCount(6, $tones);
    }

    public function test_source_collected_file_has_15_real_designs_with_provenance(): void
    {
        $file = dirname(__DIR__, 2).'/resources/data/designs-source-collected.jsonl';
        $this->assertFileExists($file);
        $lines = file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        $this->assertCount(15, $lines);
        $layouts = [];
        $sources = [];
        foreach ($lines as $line) {
            $record = json_decode($line, true);
            $this->assertSame([], TemplateVariants::validateDatasetRecord($record));
            $this->assertNotEmpty($record['provenance']['source']);
            $this->assertNotEmpty($record['provenance']['license']);
            $this->assertNotContains($record['provenance']['source'], ['canva', 'figma'], 'proprietary source excluded');
            $sources[$record['provenance']['source'].' ('.$record['provenance']['license'].')'] = true;
            if ($record['provenance']['source'] === 'coververse') {
                $layouts[$record['design_tokens']['source_template']['layout']] = true;
            }
        }
        // CoverVerse contributes its 10 layouts, not 500 (10 × 50 palettes).
        $this->assertCount(10, $layouts);
        $this->assertArrayHasKey('coververse (MIT)', $sources);
        $this->assertArrayHasKey('eisvogel (BSD 3-Clause)', $sources);
        $this->assertArrayHasKey('typst-universe (MIT)', $sources);
        // Combined honest total: 15 source + 10,000 engine = 10,015.
        $engineLines = file(dirname(__DIR__, 2).'/resources/data/designs-generated-10000.jsonl', FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        $this->assertSame(10015, count($lines) + count($engineLines));
    }

    public function test_chatbot_composes_a_design_on_khud_design_karo(): void
    {
        $result = AiDocumentParser::parse(
            'Poora PDF banao — website audit for Acme Studio, khud design karo, modern tone',
            []
        );
        $this->assertArrayHasKey('design', $result['patch']);
        $this->assertSame('modern', $result['patch']['design']['tone']);
        $this->assertSame($result['patch']['design'], $result['patch']['design_tokens']);
        $this->assertStringContainsString('modern', $result['patch']['design']['rationale']);
        $this->assertSame($result['patch']['design']['palette']['primary'], $result['patch']['accent']);
        $this->assertStringContainsString('Design: modern tone', implode(' ', $result['summary']));
    }

    public function test_chatbot_design_request_without_full_build_still_designs(): void
    {
        $result = AiDocumentParser::parse(
            'Design it yourself — social media report for Acme Studio, creative',
            []
        );
        $this->assertArrayHasKey('design', $result['patch']);
        $this->assertSame('creative', $result['patch']['design']['tone']);
    }

    public function test_named_template_wins_over_the_design_engine(): void
    {
        $result = AiDocumentParser::parse(
            'Poora PDF banao — proposal for Acme, template northstar',
            []
        );
        $this->assertSame('northstar', $result['patch']['template_id']);
        $this->assertArrayNotHasKey('design', $result['patch']);
    }
}
