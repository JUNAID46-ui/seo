<?php

namespace Tests\Unit;

use App\Support\CompanyResearch;
use PHPUnit\Framework\TestCase;

/**
 * Company/brand research tests (faked HTTP — no keys, no network).
 * Not run here (no PHP in this VM); run: cd backend && composer test.
 */
class CompanyResearchTest extends TestCase
{
    /** Build a fetcher stub keyed by URL substring. */
    private function fetcher(array $stubs): callable
    {
        return function (string $method, string $url, array $headers = [], ?string $body = null) use ($stubs): array {
            foreach ($stubs as $needle => $response) {
                if (str_contains($url, $needle)) return $response;
            }
            return ['status' => 404, 'json' => null, 'text' => ''];
        };
    }

    private function ok(mixed $json, string $text = ''): array
    {
        return ['status' => 200, 'json' => $json, 'text' => $text];
    }

    private function wikiStubs(string $extract, bool $disambiguation = false): array
    {
        $pages = ['query' => ['pages' => [1 => [
            'extract' => $extract,
            'fullurl' => 'https://en.wikipedia.org/wiki/Acme_Corporation',
            'thumbnail' => ['source' => 'https://example.com/logo.png'],
        ]]]];
        return [
            'opensearch' => $this->ok(['Acme', ['Acme Corporation'], [], []]),
            'action=query' => $this->ok($pages),
        ];
    }

    public function test_wikipedia_hit_merges_fields(): void
    {
        $extract = 'Acme Corporation is an American manufacturing company headquartered in Chicago, Illinois. It was founded in 1976 as a toolmaker.';
        $r = (new CompanyResearch(null, null, $this->fetcher($this->wikiStubs($extract))))->research('Acme Corporation');
        $this->assertSame('found', $r['status']);
        $this->assertSame('1976', $r['profile']['founded']);
        $this->assertSame('Chicago', $r['profile']['headquarters']);
        $this->assertSame('American manufacturing', $r['profile']['industry']);
        $this->assertContains('wikipedia', $r['sources_used']);
        $sources = array_column($r['facts'], 'source', 'field');
        $this->assertSame('wikipedia', $sources['founded']);
    }

    public function test_knowledge_graph_and_places_merge(): void
    {
        $kg = ['itemListElement' => [[
            'result' => [
                'name' => 'Acme Corp', '@type' => ['Organization', 'Corporation'],
                'description' => 'Manufacturing company',
                'detailedDescription' => ['articleBody' => 'Acme Corp makes tools.'],
                'url' => 'https://acme.example',
                'image' => ['url' => 'https://acme.example/logo.png'],
            ],
        ]]];
        $places = ['places' => [[
            'id' => 'ChIJ123', 'displayName' => ['text' => 'Acme Corp'],
            'formattedAddress' => '1 Main St, Chicago, IL',
            'internationalPhoneNumber' => '+1 312-555-0100',
            'websiteUri' => 'https://acme.example',
            'rating' => 4.5, 'userRatingCount' => 120,
            'regularOpeningHours' => ['weekdayDescriptions' => ['Monday: 9 AM – 5 PM']],
            'types' => ['store'], 'googleMapsUri' => 'https://maps.example/acme',
        ]]];
        $stubs = array_merge($this->wikiStubs('Acme Corp is a company.'), [
            'kgsearch' => $this->ok($kg),
            'places:searchText' => $this->ok($places),
        ]);
        $r = (new CompanyResearch('google-key', 'kg-key', $this->fetcher($stubs)))->research('Acme Corp', 'Chicago');
        $this->assertSame('found', $r['status']);
        $this->assertSame('1 Main St, Chicago, IL', $r['profile']['address']);
        $this->assertSame('+1 312-555-0100', $r['profile']['phone']);
        $this->assertSame(4.5, $r['profile']['rating']);
        $this->assertSame('https://acme.example', $r['profile']['website']);
        $this->assertContains('google_places', $r['sources_used']);
        $this->assertContains('knowledge_graph', $r['sources_used']);
    }

    public function test_conflicting_website_is_flagged_not_silently_picked(): void
    {
        $kg = ['itemListElement' => [[
            'result' => ['name' => 'Acme', 'url' => 'https://acme-old.example', 'description' => 'Co'],
        ]]];
        $places = ['places' => [[
            'id' => 'x', 'displayName' => ['text' => 'Acme'],
            'formattedAddress' => '1 Main St', 'websiteUri' => 'https://acme-new.example',
        ]]];
        $stubs = array_merge($this->wikiStubs('Acme is a company.'), [
            'kgsearch' => $this->ok($kg),
            'places:searchText' => $this->ok($places),
        ]);
        $r = (new CompanyResearch('google-key', 'kg-key', $this->fetcher($stubs)))->research('Acme');
        $this->assertSame('found', $r['status']);
        $this->assertNotEmpty($r['conflicts']);
        $fields = array_column($r['conflicts'], 'field');
        $this->assertContains('website', $fields);
        // The merged profile still picks the priority source (Places).
        $this->assertSame('https://acme-new.example', $r['profile']['website']);
    }

    public function test_ambiguous_name_asks_for_clarification(): void
    {
        $stubs = [
            'opensearch' => $this->ok(['Acme', ['Acme Corporation', 'Acme Inc'], [], []]),
            'action=query' => $this->ok(['query' => ['pages' => [1 => [
                'extract' => 'Acme may refer to: Acme Corporation, Acme Inc.',
            ]]]]),
        ];
        $r = (new CompanyResearch(null, null, $this->fetcher($stubs)))->research('Acme');
        $this->assertSame('ambiguous', $r['status']);
        $this->assertNull($r['profile']);
        $this->assertNotEmpty($r['alternatives']);
    }

    public function test_nothing_found_says_so_plainly(): void
    {
        $stubs = [
            'opensearch' => $this->ok(['Zzzqqq', [], [], []]),
            'action=query' => $this->ok(['query' => ['pages' => [1 => ['missing' => true]]]]),
        ];
        $r = (new CompanyResearch(null, null, $this->fetcher($stubs)))->research('Zzzqqq');
        $this->assertSame('not_found', $r['status']);
        $this->assertNull($r['profile']);
        $this->assertStringContainsString('nahi mila', $r['message']);
    }

    public function test_official_website_extracts_description_and_social_links(): void
    {
        $html = '<html><head><meta name="description" content="Acme makes quality tools for professionals."></head>'
            .'<body><main><p>We build tools since 1976. Our products include hammers and drills.</p></main>'
            .'<a href="https://www.linkedin.com/company/acme">LinkedIn</a></body></html>';
        $stubs = array_merge($this->wikiStubs('Acme is a company.'), [
            'kgsearch' => $this->ok(['itemListElement' => [[
                'result' => ['name' => 'Acme', 'url' => 'https://acme.example', 'description' => 'Co'],
            ]]]),
            'acme.example' => $this->ok(null, $html),
        ]);
        $r = (new CompanyResearch('k', 'k', $this->fetcher($stubs)))->research('Acme');
        $this->assertSame('found', $r['status']);
        $this->assertContains('official_website', $r['sources_used']);
        $this->assertContains('https://www.linkedin.com/company/acme', $r['profile']['social_links']);
    }

    public function test_extractors_return_null_when_unsure(): void
    {
        $this->assertNull(CompanyResearch::extractFounded('A company with no dates.'));
        $this->assertNull(CompanyResearch::extractHeadquarters('A company somewhere.'));
        $this->assertNull(CompanyResearch::extractIndustry('A company.'));
        $this->assertSame('1976', CompanyResearch::extractFounded('Founded in 1976, it grew fast.'));
    }
}
