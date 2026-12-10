<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * Universal Import — POST /api/import-data.
 *
 * NOT run here (no PHP/Composer in this VM; the apt install to add them
 * was declined by the user before, so it was not retried). Run with:
 *   cd backend && composer install && composer test
 * Tests use faked HTTP for the Google Sheets path — never a live key.
 */
class ImportDataTest extends TestCase
{
    public function test_json_fields_become_a_document_with_manifest(): void
    {
        $response = $this->postJson('/api/import-data', [
            'source' => 'json',
            'data' => json_encode([
                'title' => 'Sales Report',
                'company_name' => 'Acme Studio',
                'client_name' => 'Sara Malik',
                'sections' => [
                    ['heading' => 'About Us', 'body' => 'We sell things.'],
                    ['heading' => 'Services', 'body' => 'Design and hosting.'],
                ],
            ]),
        ])->assertOk();

        $response->assertJsonPath('kind', 'patch');
        $response->assertJsonPath('document.title', 'Sales Report');
        $response->assertJsonPath('document.company_name', 'Acme Studio');
        $response->assertJsonPath('document.client_name', 'Sara Malik');
        $this->assertSame('About Us', $response->json('document.sections.0.heading'));
        $this->assertSame(1, $response->json('manifest.manifest_version'));
        $this->assertSame('import-data', $response->json('manifest.source'));
    }

    public function test_csv_rows_become_a_table_section(): void
    {
        $response = $this->postJson('/api/import-data', [
            'source' => 'csv',
            'data' => "Month,Sales\nJanuary,1200\nFebruary,1540\nMarch,1810",
        ])->assertOk();

        $response->assertJsonPath('kind', 'rows');
        $response->assertJsonPath('rows_detected', 3);
        $response->assertJsonPath('columns.0', 'Month');
        $this->assertStringContainsString('| Month | Sales |', $response->json('document.sections.0.body'));
        $this->assertStringContainsString('January', $response->json('document.sections.0.body'));
    }

    public function test_json_array_of_objects_becomes_rows(): void
    {
        $response = $this->postJson('/api/import-data', [
            'source' => 'json',
            'data' => json_encode([
                ['Month' => 'January', 'Sales' => 1200],
                ['Month' => 'February', 'Sales' => 1540],
            ]),
        ])->assertOk();

        $response->assertJsonPath('kind', 'rows');
        $response->assertJsonPath('rows_detected', 2);
        $response->assertJsonPath('columns.0', 'Month');
    }

    public function test_free_text_uses_the_ai_chat_parser(): void
    {
        $response = $this->postJson('/api/import-data', [
            'source' => 'text',
            'data' => 'Company profile for Acme Studio, sections: About Us, Services',
        ])->assertOk();

        $response->assertJsonPath('kind', 'patch');
        $response->assertJsonPath('document.company_name', 'Acme Studio');
        $this->assertSame('About Us', $response->json('document.sections.0.heading'));
    }

    public function test_rows_array_and_fields_are_accepted(): void
    {
        $this->postJson('/api/import-data', [
            'rows' => [['Month', 'Sales'], ['January', 1200]],
        ])->assertOk()->assertJsonPath('kind', 'rows')->assertJsonPath('rows_detected', 1);

        $this->postJson('/api/import-data', [
            'fields' => ['title' => 'Webhook Report', 'company_name' => 'Acme'],
        ])->assertOk()->assertJsonPath('document.title', 'Webhook Report');
    }

    public function test_published_google_sheet_is_fetched_as_csv(): void
    {
        Http::fake([
            'docs.google.com/*' => Http::response("Month,Sales\nJanuary,1200\nFebruary,1540", 200),
        ]);

        $this->postJson('/api/import-data', [
            'source' => 'sheets',
            'url' => 'https://docs.google.com/spreadsheets/d/abc123XYZ/edit#gid=0',
        ])->assertOk()->assertJsonPath('kind', 'rows')->assertJsonPath('rows_detected', 2);
    }

    public function test_unpublished_sheet_returns_a_clear_error(): void
    {
        Http::fake([
            'docs.google.com/*' => Http::response('Not found', 404),
        ]);

        $this->postJson('/api/import-data', [
            'source' => 'sheets',
            'url' => 'https://docs.google.com/spreadsheets/d/abc123XYZ/edit#gid=0',
        ])->assertStatus(422)->assertJsonPath('message', 'This sheet is not published. In Google Sheets: File → Share → Publish to web, then try again. — Ye sheet publish nahi hai: File → Share → Publish to web karein.');
    }

    public function test_bad_json_and_empty_data_return_422(): void
    {
        $this->postJson('/api/import-data', ['source' => 'json', 'data' => '{not json'])
            ->assertStatus(422);

        $this->postJson('/api/import-data', [])
            ->assertStatus(422);

        $this->postJson('/api/import-data', ['source' => 'sheets', 'url' => 'https://example.com/not-a-sheet'])
            ->assertStatus(422);
    }
}
