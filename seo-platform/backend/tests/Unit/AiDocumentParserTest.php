<?php

namespace Tests\Unit;

use App\Support\AiDocumentParser;
use PHPUnit\Framework\TestCase;

class AiDocumentParserTest extends TestCase
{
    public function test_detects_invoice_category_and_items(): void
    {
        $result = AiDocumentParser::parse(
            'Make an invoice for Acme, bill to Sara, items: Design 2 x $500, Hosting 1 x $200',
            ['category' => 'proposal']
        );

        $this->assertSame('invoice', $result['patch']['category']);
        $this->assertSame('Acme', $result['patch']['company_name']);
        $this->assertSame('Sara', $result['patch']['client_name']);
        $this->assertCount(2, $result['patch']['invoice']['items']);
        $this->assertSame('Design', $result['patch']['invoice']['items'][0]['description']);
        $this->assertSame('2', $result['patch']['invoice']['items'][0]['quantity']);
        $this->assertSame('500', $result['patch']['invoice']['items'][0]['unit_price']);
        $this->assertSame('Hosting', $result['patch']['invoice']['items'][1]['description']);
        $this->assertSame('200', $result['patch']['invoice']['items'][1]['unit_price']);
        $this->assertFalse($result['needs_more']);
        $this->assertStringContainsString('Items: 2', implode(' ', $result['summary']));
    }

    public function test_invoice_items_with_dash_and_qty_first_formats(): void
    {
        $result = AiDocumentParser::parse(
            'invoice for Acme, items: Logo - 1 - 850, 2 x Brand guidelines $600',
            ['category' => 'invoice']
        );

        $this->assertCount(2, $result['patch']['invoice']['items']);
        $this->assertSame('Logo', $result['patch']['invoice']['items'][0]['description']);
        $this->assertSame('850', $result['patch']['invoice']['items'][0]['unit_price']);
        $this->assertSame('Brand guidelines', $result['patch']['invoice']['items'][1]['description']);
        $this->assertSame('2', $result['patch']['invoice']['items'][1]['quantity']);
        $this->assertSame('600', $result['patch']['invoice']['items'][1]['unit_price']);
    }

    public function test_detects_proposal_category_and_sections_in_roman_urdu(): void
    {
        $result = AiDocumentParser::parse(
            'Proposal banao, company XYZ, client ABC, sections: Summary, Timeline, Investment',
            ['category' => 'company']
        );

        $this->assertSame('proposal', $result['patch']['category']);
        $this->assertSame('XYZ', $result['patch']['company_name']);
        $this->assertSame('ABC', $result['patch']['client_name']);
        $this->assertSame(['Summary', 'Timeline', 'Investment'], array_column($result['patch']['sections'], 'heading'));
        // Bare headings get a formatted body from the typed data.
        $this->assertStringContainsString('XYZ', $result['patch']['sections'][0]['body']);
        $this->assertTrue($result['patch']['replace_sections']);
        $this->assertNotEmpty($result['checklist']);
    }

    public function test_detects_template_and_accent(): void
    {
        $result = AiDocumentParser::parse(
            'SEO report for MyShop, template northstar, accent teal, sections: Summary, Action Plan',
            ['category' => 'proposal']
        );

        $this->assertSame('seo', $result['patch']['category']);
        $this->assertSame('northstar', $result['patch']['template_id']);
        $this->assertSame('#0F766E', $result['patch']['accent']);
        $this->assertSame('MyShop', $result['patch']['client_name']);
    }

    public function test_full_build_picks_design_and_starter_sections(): void
    {
        $result = AiDocumentParser::parse(
            'Poora PDF banao — proposal for Acme, client Sara, budget $24,500, timeline Week 1 discovery, Week 3 design',
            ['category' => 'proposal', 'sections' => [['heading' => 'Old', 'body' => 'old']]]
        );

        $this->assertTrue($result['full_build']);
        $this->assertTrue($result['patch']['use_starter']);
        $this->assertSame('northstar', $result['patch']['template_id']);
        // A full build composes a design; its palette sets the accent unless the user named a colour.
        $this->assertSame($result['patch']['design']['palette']['primary'] ?? '#4568F5', $result['patch']['accent']);
        $this->assertNotEmpty($result['patch']['extra_sections']);
        $this->assertSame('Key Details', $result['patch']['extra_sections'][0]['heading']);
        $this->assertStringContainsString('Sections built:', implode(' ', $result['checklist']));
        $this->assertStringContainsString('Ready to Export PDF', implode(' ', $result['checklist']));
    }

    public function test_does_not_wipe_sections_without_replace(): void
    {
        $doc = ['category' => 'proposal', 'sections' => [['heading' => 'Keep Me', 'body' => 'keep']]];
        $result = AiDocumentParser::parse('Change the accent to blue', $doc);

        $this->assertSame('#4568F5', $result['patch']['accent']);
        $this->assertArrayNotHasKey('sections', $result['patch']);
        $this->assertArrayNotHasKey('replace_sections', $result['patch']);
        $after = AiDocumentParser::applyPatch($doc, $result['patch']);
        $this->assertSame('Keep Me', $after['sections'][0]['heading']);
    }

    public function test_section_parsing_numbered_lines(): void
    {
        $result = AiDocumentParser::parse(
            "Proposal for Acme\nSection: Summary - We will rebuild the website.\nSection: Timeline - Launch in 8 weeks.",
            ['category' => 'proposal']
        );

        $this->assertSame(['Summary', 'Timeline'], array_column($result['patch']['sections'], 'heading'));
        $this->assertStringContainsString('rebuild the website', $result['patch']['sections'][0]['body']);
    }

    public function test_vague_message_needs_more(): void
    {
        $result = AiDocumentParser::parse('hello', ['category' => 'proposal']);

        $this->assertTrue($result['needs_more']);
        $this->assertSame([], $result['patch']['sections'] ?? []);
        $this->assertStringContainsString('couldn’t pick out', $result['reply']);
    }

    public function test_limits_are_enforced(): void
    {
        $long = str_repeat('A', 300);
        $result = AiDocumentParser::parse("title: $long", ['category' => 'proposal']);

        $this->assertSame(150, mb_strlen($result['patch']['title']));
    }

    public function test_company_profile_for_phrase_names_the_company(): void
    {
        $result = AiDocumentParser::parse(
            'Company profile for Acme Studio, Lahore, sections: About Us, Services, Contact',
            ['category' => 'proposal']
        );

        $this->assertSame('Acme Studio', $result['patch']['company_name']);
        $this->assertSame(['About Us', 'Services', 'Contact'], array_column($result['patch']['sections'], 'heading'));
    }

    public function test_evidence_marks_user_facts_and_example_starter(): void
    {
        $result = AiDocumentParser::parse(
            'Poora PDF banao — company profile for Acme',
            ['category' => 'report']
        );

        $sources = array_column($result['evidence'], 'source');
        $this->assertContains('user', $sources);
        $this->assertContains('example', $sources);
    }

    // Modern report types — website audit (internal/external/both),
    // social media report, business proposal, general audit (EN + Roman Urdu).
    public function test_website_audit_internal_english(): void
    {
        $result = AiDocumentParser::parse(
            'Website technical audit for Acme Studio, Lahore, internal audit',
            ['category' => 'proposal']
        );

        $this->assertSame('seo', $result['patch']['category']);
        $this->assertSame('website_audit', $result['patch']['report_type']);
        $this->assertSame('internal', $result['patch']['audit_scope']);
        $this->assertSame('Website Technical Audit — Acme Studio', $result['patch']['title']);
        $this->assertSame(
            ['Executive Summary', 'Scope & Method', 'Performance', 'SEO', 'Security', 'Accessibility', 'Mobile & UX', 'Content & Structure', 'Findings', 'Priority Action Plan', 'Conclusion'],
            array_column($result['patch']['sections'], 'heading')
        );
        $this->assertContains('Audit scope: internal', $result['summary']);
        $this->assertContains('Method: Scope & Method → Performance → SEO → Security → Accessibility → Findings → Action Plan', $result['summary']);
    }

    public function test_website_audit_external_and_both_scopes(): void
    {
        $external = AiDocumentParser::parse('External website audit for Acme Studio', ['category' => 'proposal']);
        $this->assertSame('external', $external['patch']['audit_scope']);
        $this->assertSame('website_audit', $external['patch']['report_type']);

        // Roman Urdu: "andar se aur bahar se" = internal AND external.
        $both = AiDocumentParser::parse(
            'Website ka technical audit banao, Acme Studio ke liye, andar se aur bahar se',
            ['category' => 'proposal']
        );
        $this->assertSame('both', $both['patch']['audit_scope']);
        $this->assertSame('Acme Studio', $both['patch']['company_name']);
        $this->assertCount(11, $both['patch']['sections']);
    }

    public function test_social_media_report_english_and_roman_urdu(): void
    {
        $result = AiDocumentParser::parse('Social media report for Acme Studio, Lahore', ['category' => 'proposal']);

        $this->assertSame('social_media', $result['patch']['category']);
        $this->assertSame('social_media_report', $result['patch']['report_type']);
        $this->assertSame('Social Media Report — Acme Studio', $result['patch']['title']);
        $this->assertSame(
            ['Executive Summary', 'Platforms Overview', 'Audience & Growth', 'Content Performance', 'Engagement Analysis', 'Competitor Snapshot', 'Findings & Recommendations'],
            array_column($result['patch']['sections'], 'heading')
        );
        $platforms = array_values(array_filter($result['patch']['sections'], fn ($s) => $s['heading'] === 'Platforms Overview'))[0];
        $this->assertStringContainsString('| Instagram | 12,400 | 4.8% | +18% |', $platforms['body']);
        $this->assertStringContainsString('| TikTok | 21,300 | 7.2% | +41% |', $platforms['body']);

        $urdu = AiDocumentParser::parse('Social media report banao Acme Studio ke liye', ['category' => 'proposal']);
        $this->assertSame('social_media_report', $urdu['patch']['report_type']);
        $this->assertSame('Acme Studio', $urdu['patch']['company_name']);
    }

    public function test_business_proposal_and_general_audit(): void
    {
        $proposal = AiDocumentParser::parse(
            'Business proposal banao, company XYZ, client ABC, investment $24,500',
            ['category' => 'company']
        );
        $this->assertSame('proposal', $proposal['patch']['category']);
        $this->assertSame('business_proposal', $proposal['patch']['report_type']);
        $this->assertSame('XYZ', $proposal['patch']['company_name']);
        $this->assertSame('ABC', $proposal['patch']['client_name']);
        $this->assertSame(
            ['Executive Summary', 'About Us', 'Problem / Opportunity', 'Proposed Solution', 'Scope of Work', 'Timeline', 'Investment / Pricing', 'Why Us', 'Terms', 'Next Steps'],
            array_column($proposal['patch']['sections'], 'heading')
        );
        $this->assertContains('Method: Problem → Solution → Scope → Timeline → Investment → Next Steps', $proposal['summary']);

        $audit = AiDocumentParser::parse('Audit report for Acme Studio — scope, findings and action plan', ['category' => 'proposal']);
        $this->assertSame('report', $audit['patch']['category']);
        $this->assertSame('audit_report', $audit['patch']['report_type']);
        $this->assertSame(
            ['Executive Summary', 'Scope', 'Methodology', 'Findings', 'Risk Rating', 'Recommendations', 'Action Plan'],
            array_column($audit['patch']['sections'], 'heading')
        );

        $urdu = AiDocumentParser::parse('Audit report banao Acme Studio ke liye', ['category' => 'proposal']);
        $this->assertSame('audit_report', $urdu['patch']['report_type']);
        $this->assertSame('Acme Studio', $urdu['patch']['company_name']);
    }

    public function test_report_writing_method_for_annual_business_report(): void
    {
        // Annual / Business Report method: Executive Summary → Performance
        // → Financials → Challenges → Outlook.
        $this->assertSame(
            ['Executive Summary', 'Performance', 'Financials', 'Challenges', 'Outlook'],
            AiDocumentParser::PRESET_SECTIONS['report']
        );
        $this->assertSame(
            'Executive Summary → Performance → Financials → Challenges → Outlook',
            AiDocumentParser::methodSteps('report')
        );
        $result = AiDocumentParser::parse('Poora PDF banao — business report for Acme', []);
        $this->assertContains('Method: Executive Summary → Performance → Financials → Challenges → Outlook', $result['summary']);
        $this->assertStringContainsString('::: waterfall', AiDocumentParser::buildSectionBody('Financials', []));
        $this->assertStringContainsString('Renegotiate', AiDocumentParser::buildSectionBody('Outlook', []));
    }

    public function test_chart_types_are_picked_from_plain_language(): void
    {
        $this->assertSame(['bar', 'pie'], AiDocumentParser::detectChartTypes('add a bar chart and a pie chart'));
        $this->assertSame(['gauge', 'sunburst'], AiDocumentParser::detectChartTypes('sunburst chart aur gauge chart banao'));
        $this->assertSame(['stackedbar'], AiDocumentParser::detectChartTypes('add a stacked bar chart'));
        $this->assertSame(['ring'], AiDocumentParser::detectChartTypes('add a donut progress chart'));
        $this->assertSame(['heatmap'], AiDocumentParser::detectChartTypes('add a table chart'));
        $this->assertSame(['stacked'], AiDocumentParser::detectChartTypes('add a stacked column chart'));
        $this->assertSame(['percent'], AiDocumentParser::detectChartTypes('100% stacked column chart'));
        $this->assertCount(30, AiDocumentParser::CHART_TYPES);

        $result = AiDocumentParser::parse('Add a bar chart and a pie chart to the business report for Acme', ['category' => 'proposal']);
        $this->assertSame(['bar', 'pie'], $result['patch']['chart_types']);
        $this->assertContains('Charts: Bar Chart, Pie Chart', $result['summary']);
        // A section the user asked to visualise uses the named chart type.
        $this->assertStringContainsString('::: pie Pie Chart (example)', AiDocumentParser::buildSectionBody('Chart', ['chartTypes' => ['pie']]));
    }
}
