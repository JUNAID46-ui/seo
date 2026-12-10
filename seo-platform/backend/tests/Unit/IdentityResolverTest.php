<?php

namespace Tests\Unit;

use App\Support\Acquisition\Adapters\CompanyRegistryAdapter;
use App\Support\Acquisition\IdentityResolver;
use App\Support\CompanyResearch;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the 8-step Business Identity Discovery pipeline.
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer, so
 * `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter IdentityResolverTest
 *
 * All HTTP is injected via fetcher callables; no keys, no network.
 */
class IdentityResolverTest extends TestCase
{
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

    private function wikiStubs(string $extract): array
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

    private function secStubs(): array
    {
        return [
            'company_tickers.json' => $this->ok(['0' => ['cik_str' => 123456, 'ticker' => 'ACME', 'title' => 'Acme Corporation']]),
            'submissions/CIK' => $this->ok([
                'name' => 'Acme Corporation',
                'addresses' => ['mailing' => ['street1' => '1 Acme Way', 'city' => 'Chicago', 'stateOrCountry' => 'IL', 'zipCode' => '60601']],
                'filings' => ['recent' => ['form' => ['10-K'], 'filingDate' => ['2026-02-01'], 'accessionNumber' => ['0000000001-26-000001']]],
            ]),
        ];
    }

    private function siteFetcher(string $title, int $status = 200): callable
    {
        return $this->fetcher(['acme.com' => [
            'status' => $status, 'json' => null,
            'text' => '<html><head><title>'.$title.'</title></head><body>Acme Corporation makes tools.</body></html>',
        ]]);
    }

    private function resolver(callable $siteFetcher): IdentityResolver
    {
        $extract = 'Acme Corporation is an American manufacturing company headquartered in Chicago, Illinois. It was founded in 1976 as a toolmaker.';
        $research = new CompanyResearch(null, null, $this->fetcher($this->wikiStubs($extract)));
        $registry = new CompanyRegistryAdapter(null, $this->fetcher($this->secStubs()));
        return new IdentityResolver($research, $registry, null, $siteFetcher);
    }

    public function test_scoring_weights_are_deterministic(): void
    {
        $this->assertSame(1.0, IdentityResolver::scoreIdentity([
            'exact_name' => true, 'domain_contains_name' => true, 'location' => true,
            'phone' => true, 'address' => true, 'website_title' => true, 'multi_source' => true,
        ]));
        $this->assertSame(0.30, IdentityResolver::scoreIdentity(['exact_name' => true]));
        $this->assertSame(0.80, IdentityResolver::scoreIdentity([
            'exact_name' => true, 'domain_contains_name' => true, 'location' => true,
            'website_title' => true, 'multi_source' => true,
        ]));
        $this->assertSame(0.65, IdentityResolver::scoreIdentity([
            'exact_name' => true, 'domain_contains_name' => true,
            'website_title' => true, 'multi_source' => true,
        ]));
    }

    public function test_full_match_resolves_at_the_threshold(): void
    {
        $r = $this->resolver($this->siteFetcher('Acme Corporation — Home'))
            ->resolve(['company_name' => 'Acme Corporation', 'location' => 'Chicago, Illinois, USA']);
        $this->assertSame('resolved', $r['status']);
        $this->assertSame(0.80, $r['identity']['identity_confidence']);
        $this->assertSame('acme.com', $r['identity']['official_domain']);
        $this->assertSame('Acme Corporation', $r['identity']['legal_name_when_verified']);
        $this->assertSame('verified', $r['identity']['verification_status']);
        $this->assertContains('company_registry', $r['identity']['source_ids']);
        // Contact info is never invented: no wired source supplies a public email.
        $this->assertNull($r['identity']['official_email_when_public']);
    }

    public function test_conflicting_location_lowers_score_below_threshold(): void
    {
        $r = $this->resolver($this->siteFetcher('Acme Corporation — Home'))
            ->resolve(['company_name' => 'Acme Corporation', 'location' => 'Austin, Texas, USA']);
        $this->assertSame('needs_confirmation', $r['status']);
        $this->assertSame(0.65, $r['identity']['identity_confidence']);
        $this->assertNull($r['identity']['official_domain']);
        $this->assertSame('needs_confirmation', $r['identity']['verification_status']);
        $this->assertNotEmpty($r['candidates']);
    }

    public function test_unreachable_website_still_needs_confirmation(): void
    {
        $r = $this->resolver($this->siteFetcher('', 404))
            ->resolve(['company_name' => 'Acme Corporation', 'location' => 'Chicago, Illinois, USA']);
        $this->assertSame('needs_confirmation', $r['status']);
        $this->assertSame(0.70, $r['identity']['identity_confidence']); // 0.30 + 0.20 + 0.15 + 0.05, no website_title
        $this->assertFalse($r['candidates'][0]['reachable']);
    }

    public function test_unknown_company_returns_not_found_with_empty_identity(): void
    {
        $research = new CompanyResearch(null, null, $this->fetcher([
            'opensearch' => $this->ok(['Nope', [], [], []]),
            'action=query' => $this->ok(['query' => ['pages' => [-1 => ['missing' => true]]]]),
        ]));
        $registry = new CompanyRegistryAdapter(null, $this->fetcher([
            'company_tickers.json' => $this->ok(['0' => ['cik_str' => 1, 'ticker' => 'X', 'title' => 'Totally Different Inc']]),
        ]));
        $r = (new IdentityResolver($research, $registry, null, $this->fetcher([])))
            ->resolve(['company_name' => 'Nonexistent Bakery LLC']);
        $this->assertSame('not_found', $r['status']);
        $this->assertSame(0.0, $r['identity']['identity_confidence']);
        $this->assertSame('not_found', $r['identity']['verification_status']);
        $this->assertNull($r['identity']['phone']);
        $this->assertNull($r['identity']['address']);
    }

    public function test_configurable_threshold(): void
    {
        $resolver = $this->resolver($this->siteFetcher('Acme Corporation — Home'));
        $this->assertSame(0.80, $resolver->threshold());
        $strict = new IdentityResolver(null, null, null, null, 0.90);
        $this->assertSame(0.90, $strict->threshold());
    }
}
