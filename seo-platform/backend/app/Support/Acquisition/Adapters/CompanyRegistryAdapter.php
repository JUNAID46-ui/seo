<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Company Registry — spec Section 6. REAL, free, no key for the SEC leg;
 * OpenCorporates leg is key-gated (OPENCORPORATES_API_TOKEN).
 *
 * Sources (in order):
 *   1. SEC EDGAR (US public companies, free, no key): company_tickers.json
 *      → submissions (data.sec.gov). Proper User-Agent header is required.
 *   2. OpenCorporates (global company register, per its API terms/licensing:
 *      free tier requires an API token and is rate-limited; data carries
 *      attribution requirements — see https://api.opencorporates.com).
 *      Without a token this leg is skipped with a note, never faked.
 *   3. Official government/state/national registries: NO free public
 *      lookup API is wired for any specific jurisdiction yet. This adapter
 *      does NOT guess registry URLs or scrape registry sites — a
 *      jurisdiction with no wired lookup is reported as 'not_wired'.
 *
 * Collects only what is available/relevant: legal name, registration
 * number, jurisdiction, registration status, incorporation date,
 * registered address, public filing references. Source + retrieval
 * timestamps are preserved on every record.
 *
 * NEVER confuse registered address with operating location: the registry
 * record keeps them as SEPARATE fields (registered_address vs
 * operating_address, the latter always null from this adapter — it comes
 * from Places / the official website, never from a registry).
 *
 * Not every company is in every registry — a miss returns status 'ok'
 * with found=false + a 'not found in this registry' note, never invented
 * data.
 */
final class CompanyRegistryAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'company_registry';

    private const SEC_USER_AGENT = 'Paperform-Document-Studio/1.0 (research)'; // SEC asks for a declared User-Agent with contact info — deployments should append a real contact address here.

    private ?string $openCorporatesToken;

    public function __construct(?string $openCorporatesToken = null, ?callable $fetcher = null)
    {
        $this->openCorporatesToken = $openCorporatesToken ?? (getenv('OPENCORPORATES_API_TOKEN') ?: null);
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['OPENCORPORATES_API_TOKEN'];
    }

    /**
     * fetch(['company_name' => string (required), 'jurisdiction' => ?string
     *        e.g. 'us_de', 'gb', 'pk']).
     */
    public function fetch(array $input): array
    {
        $name = trim((string) ($input['company_name'] ?? ''));
        if ($name === '') {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['CompanyRegistryAdapter needs a "company_name".'], 0);
        }
        $calls = 0;
        $records = [];
        $evidence = [];
        $errors = [];

        // Leg 1 — SEC EDGAR (free, no key).
        $sec = $this->secLookup($name, $calls);
        if ($sec !== null) {
            $records[] = $sec;
            $evidence[] = self::evidence('legal_name', (string) ($sec['legal_name'] ?? ''), 0.98);
            $evidence[] = self::evidence('cik', (string) ($sec['registration_number'] ?? ''), 0.98);
        } else {
            $errors[] = 'Not found in SEC EDGAR (not a US public company, or name did not match).';
        }

        // Leg 2 — OpenCorporates (token-gated).
        if ($this->openCorporatesToken !== null) {
            $oc = $this->openCorporatesLookup($name, $input['jurisdiction'] ?? null, $calls);
            if ($oc !== null) {
                $records[] = $oc;
                $evidence[] = self::evidence('legal_name', (string) ($oc['legal_name'] ?? ''), 0.85);
            } else {
                $errors[] = 'Not found in OpenCorporates for this name/jurisdiction.';
            }
        } else {
            $errors[] = 'OpenCorporates leg skipped: OPENCORPORATES_API_TOKEN is not set (free tier token required per OpenCorporates API terms).';
        }

        // Leg 3 — government/state/national registries: none wired yet.
        $errors[] = 'No official government/state registry lookup is wired for a specific jurisdiction yet — registry URLs are not guessed and registry sites are not scraped.';

        $data = [
            'company_name' => $name,
            'jurisdiction_requested' => $input['jurisdiction'] ?? null,
            'registries' => $records,
            'found_in_any_registry' => $records !== [],
            'operating_address' => null, // NEVER from a registry — see class docblock.
        ];
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, $errors, $calls);
    }

    /** SEC: company_tickers.json → CIK → submissions. Returns a registry record or null. */
    private function secLookup(string $name, int &$calls): ?array
    {
        $tickers = $this->httpJson('GET', 'https://www.sec.gov/files/company_tickers.json', ['User-Agent: '.self::SEC_USER_AGENT]);
        $calls++;
        if (! is_array($tickers)) return null;
        $norm = self::normalize($name);
        $match = null;
        foreach ($tickers as $t) {
            $title = (string) ($t['title'] ?? '');
            if ($title === '') continue;
            $nt = self::normalize($title);
            if ($nt === $norm || str_contains($nt, $norm) || str_contains($norm, $nt)) { $match = $t; break; }
        }
        if ($match === null) return null;
        $cik = str_pad((string) ($match['cik_str'] ?? ''), 10, '0', STR_PAD_LEFT);
        $subs = $this->httpJson('GET', "https://data.sec.gov/submissions/CIK{$cik}.json", ['User-Agent: '.self::SEC_USER_AGENT]);
        $calls++;
        if (! is_array($subs)) return null;
        $filings = [];
        $recent = $subs['filings']['recent'] ?? [];
        $forms = $recent['form'] ?? [];
        foreach (array_slice($forms, 0, 5) as $i => $form) {
            $filings[] = [
                'form' => $form,
                'filing_date' => $recent['filingDate'][$i] ?? null,
                'accession_number' => $recent['accessionNumber'][$i] ?? null,
            ];
        }
        return [
            'source' => 'sec_edgar',
            'legal_name' => $subs['name'] ?? $match['title'],
            'registration_number' => $cik,
            'registration_number_type' => 'CIK',
            'jurisdiction' => 'US',
            'registration_status' => 'public company (SEC registrant)',
            'incorporation_date' => null, // SEC submissions do not carry it; never invented.
            'registered_address' => self::secAddress($subs),
            'operating_address' => null,
            'filings' => $filings,
            'filing_references' => ['https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK='.$cik.'&type=&dateb=&owner=include&count=10'],
            'retrieved_at' => self::nowIso(),
        ];
    }

    private static function secAddress(array $subs): ?string
    {
        $addr = $subs['addresses']['mailing'] ?? $subs['addresses']['business'] ?? null;
        if (! is_array($addr)) return null;
        $parts = array_filter([$addr['street1'] ?? null, $addr['city'] ?? null, $addr['stateOrCountry'] ?? null, $addr['zipCode'] ?? null]);
        return $parts !== [] ? implode(', ', $parts) : null;
    }

    /** OpenCorporates companies search. Returns a registry record or null. */
    private function openCorporatesLookup(string $name, ?string $jurisdiction, int &$calls): ?array
    {
        $q = ['q' => $name, 'api_token' => $this->openCorporatesToken, 'per_page' => 5];
        if ($jurisdiction !== null) $q['jurisdiction_code'] = $jurisdiction;
        $res = $this->httpJson('GET', 'https://api.opencorporates.com/v0.4/companies/search?'.http_build_query($q));
        $calls++;
        $companies = is_array($res) ? ($res['results']['companies'] ?? []) : [];
        if ($companies === []) return null;
        $c = $companies[0]['company'] ?? [];
        if ($c === []) return null;
        return [
            'source' => 'opencorporates',
            'legal_name' => $c['name'] ?? null,
            'registration_number' => $c['company_number'] ?? null,
            'registration_number_type' => 'company_number',
            'jurisdiction' => $c['jurisdiction_code'] ?? $jurisdiction,
            'registration_status' => $c['current_status'] ?? null,
            'incorporation_date' => $c['incorporation_date'] ?? null,
            'registered_address' => $c['registered_address_in_full'] ?? null,
            'operating_address' => null,
            'filings' => [],
            'filing_references' => array_filter([(string) ($c['opencorporates_url'] ?? '')]),
            'retrieved_at' => self::nowIso(),
        ];
    }

    private static function normalize(string $name): string
    {
        $n = mb_strtolower($name);
        $n = preg_replace('/\b(ltd|limited|inc|corp|corporation|llc|llp|pvt|private|company|co|group|holdings|plc)\b/', '', $n) ?? $n;
        return trim((string) preg_replace('/[^a-z0-9]+/', ' ', $n));
    }
}
