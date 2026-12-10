<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * Company/brand research — tested with faked HTTP, never a live key.
 * Wikipedia needs no key, so the endpoint tries it first; Google sources
 * need GOOGLE_API_KEY / KG_API_KEY. Facts always carry their source.
 */
class BusinessLookupTest extends TestCase
{
    public function test_without_a_key_it_still_tries_wikipedia_then_reports_not_found(): void
    {
        putenv('GOOGLE_API_KEY');
        putenv('KG_API_KEY');
        Http::fake(['*' => Http::response(null, 404)]);

        $this->postJson('/api/business-lookup', ['name' => 'No Such Business XYZ', 'city' => 'Lahore'])
            ->assertOk()
            ->assertJsonPath('status', 'not_found')
            ->assertJsonPath('business', null);
    }

    public function test_wikipedia_hit_needs_no_key(): void
    {
        putenv('GOOGLE_API_KEY');
        putenv('KG_API_KEY');
        Http::fake([
            'en.wikipedia.org/*opensearch*' => Http::response(['Acme', ['Acme Corporation'], [], []], 200),
            'en.wikipedia.org/*action=query*' => Http::response(['query' => ['pages' => [1 => [
                'extract' => 'Acme Corporation is an American manufacturing company headquartered in Chicago, Illinois. It was founded in 1976.',
                'fullurl' => 'https://en.wikipedia.org/wiki/Acme_Corporation',
            ]]]], 200),
        ]);

        $response = $this->postJson('/api/business-lookup', ['name' => 'Acme Corporation'])
            ->assertOk()
            ->assertJsonPath('status', 'found');
        $this->assertSame('1976', $response->json('profile.founded'));
        $this->assertSame('Chicago', $response->json('profile.headquarters'));
        $this->assertContains('wikipedia', $response->json('sources_used'));
    }

    public function test_with_a_key_it_parses_places_text_search(): void
    {
        putenv('GOOGLE_API_KEY=test-key');
        Http::fake([
            'places.googleapis.com/*' => Http::response([
                'places' => [[
                    'id' => 'ChIJ123',
                    'displayName' => ['text' => 'Acme Corp'],
                    'formattedAddress' => '1 Main St, Lahore',
                    'internationalPhoneNumber' => '+92 300 1234567',
                    'websiteUri' => 'https://acme.test',
                    'rating' => 4.5,
                    'userRatingCount' => 120,
                    'regularOpeningHours' => ['weekdayDescriptions' => ['Monday: 9 AM – 5 PM']],
                    'types' => ['establishment'],
                    'googleMapsUri' => 'https://maps.google.com/?cid=1',
                ]],
            ], 200),
            '*' => Http::response(null, 404),
        ]);

        $response = $this->postJson('/api/business-lookup', ['name' => 'Acme Corp', 'city' => 'Lahore'])
            ->assertOk()
            ->assertJsonPath('status', 'found')
            ->assertJsonPath('source', 'google_places');

        $business = $response->json('business');
        $this->assertSame('Acme Corp', $business['name']);
        $this->assertSame('1 Main St, Lahore', $business['address']);
        $this->assertSame('+92 300 1234567', $business['phone']);
        $this->assertSame('https://acme.test', $business['website']);
        $this->assertSame(4.5, $business['rating']);
        $this->assertSame(['Monday: 9 AM – 5 PM'], $business['opening_hours']);
    }

    public function test_places_returns_not_found_when_empty(): void
    {
        putenv('GOOGLE_API_KEY=test-key');
        Http::fake(['places.googleapis.com/*' => Http::response(['places' => []], 200), '*' => Http::response(null, 404)]);

        $this->postJson('/api/business-lookup', ['name' => 'No Such Business XYZ'])
            ->assertOk()
            ->assertJsonPath('status', 'not_found');
    }

    public function test_name_is_required(): void
    {
        $this->postJson('/api/business-lookup', [])->assertUnprocessable();
    }
}
