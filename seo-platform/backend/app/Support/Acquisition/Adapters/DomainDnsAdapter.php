<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Domain + DNS Intelligence — spec Section 7. REAL, free, no key.
 * source_id: domain_dns.
 *
 * Methods (in preference order):
 *   - DNS A/AAAA/CNAME/MX/TXT/NS via PHP dns_get_record (injectable for tests).
 *   - TLS certificate info (validity dates, issuer) via stream socket with
 *     peer-certificate capture (injectable for tests).
 *   - RDAP registration info via https://rdap.org (PREFER RDAP over legacy
 *     WHOIS — no WHOIS scraping is implemented anywhere here).
 *   - HTTP response headers + redirect chain via an injected HTTP inspector
 *     (default implementation follows redirects manually, max 5 hops).
 *
 * Collects: domain, registrar when available, registration/expiry dates
 * when available, nameservers, DNS records, TLS validity, response status,
 * canonical host, redirect destination.
 *
 * STATE THIS PLAINLY: DNS/hosting is NOT proof of company ownership. A
 * domain resolving, a registrar name, or a valid certificate says nothing
 * by itself about who owns the business — identity comes from the
 * IdentityResolver's cross-source matching, never from DNS alone.
 */
final class DomainDnsAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'domain_dns';

    public const OWNERSHIP_NOTE = 'DNS/hosting is NOT proof of company ownership.';

    /** @var callable(string,int):array|false|null */
    private $dns;

    /** @var callable(string):array|null */
    private $tls;

    /** @var callable(string):array|null */
    private $httpInspector;

    /**
     * @param callable|null $dns           fn(string $host, int $type): array|false (default dns_get_record)
     * @param callable|null $tls           fn(string $host): ['valid_from'=>?string,'valid_to'=>?string,'issuer'=>?string,'valid'=>bool]|null
     * @param callable|null $httpInspector fn(string $url): ['status'=>int,'final_url'=>string,'redirect_chain'=>[string],'headers'=>array]|null
     */
    public function __construct(?callable $fetcher = null, ?callable $dns = null, ?callable $tls = null, ?callable $httpInspector = null)
    {
        $this->fetcher = $fetcher;
        $this->dns = $dns ?? static fn (string $host, int $type) => dns_get_record($host, $type);
        $this->tls = $tls ?? [self::class, 'defaultTls'];
        $this->httpInspector = $httpInspector ?? [self::class, 'defaultHttpInspector'];
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return [];
    }

    /** fetch(['domain' => string ('example.com' or a full URL)]). */
    public function fetch(array $input): array
    {
        $raw = trim((string) ($input['domain'] ?? $input['url'] ?? ''));
        if ($raw === '') {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['DomainDnsAdapter needs a "domain" (or "url").'], 0);
        }
        $domain = strtolower((string) (parse_url($raw, PHP_URL_HOST) ?: $raw));
        $domain = (string) preg_replace('/^www\./', '', $domain);
        if (! preg_match('/^[a-z0-9\-]+(\.[a-z0-9\-]+)+$/', $domain)) {
            return self::response(self::SOURCE_ID, 'failed', [], [], ["'{$domain}' is not a valid domain name."], 0);
        }
        $calls = 0;
        $errors = [];

        // DNS records.
        $dns = [];
        foreach (['A' => DNS_A, 'AAAA' => DNS_AAAA, 'CNAME' => DNS_CNAME, 'MX' => DNS_MX, 'TXT' => DNS_TXT, 'NS' => DNS_NS] as $label => $type) {
            $records = ($this->dns)($domain, $type);
            $calls++;
            $dns[$label] = is_array($records) ? $records : [];
        }
        $nameservers = array_values(array_unique(array_filter(array_map(fn ($r) => $r['target'] ?? null, $dns['NS']))));

        // TLS certificate.
        $tls = ($this->tls)($domain);
        $calls++;
        if ($tls === null) $errors[] = 'TLS certificate could not be read (no HTTPS endpoint or connection failed).';

        // RDAP (preferred over legacy WHOIS).
        $rdap = $this->httpJson('GET', 'https://rdap.org/domain/'.urlencode($domain), ['Accept: application/rdap+json']);
        $calls++;
        $registrar = null;
        $registered = null;
        $expires = null;
        if (is_array($rdap)) {
            foreach ($rdap['entities'] ?? [] as $entity) {
                foreach ($entity['roles'] ?? [] as $role) {
                    if ($role === 'registrar') {
                        foreach ($entity['vcardArray'][1] ?? [] as $prop) {
                            if (($prop[0] ?? '') === 'fn') $registrar = (string) ($prop[3] ?? '');
                        }
                    }
                }
            }
            foreach ($rdap['events'] ?? [] as $event) {
                if (($event['eventAction'] ?? '') === 'registration') $registered = $event['eventDate'] ?? null;
                if (($event['eventAction'] ?? '') === 'expiration') $expires = $event['eventDate'] ?? null;
            }
            if ($registrar === null) $registrar = $rdap['registrar'] ?? null;
        } else {
            $errors[] = 'RDAP lookup failed (rdap.org did not return registration data for this domain).';
        }

        // HTTP headers + redirect chain.
        $http = ($this->httpInspector)('https://'.$domain.'/');
        $calls++;
        if ($http === null) {
            $errors[] = 'HTTP inspection failed (site did not respond).';
            $http = ['status' => 0, 'final_url' => 'https://'.$domain.'/', 'redirect_chain' => [], 'headers' => []];
        }
        $finalHost = parse_url((string) ($http['final_url'] ?? ''), PHP_URL_HOST) ?: $domain;
        $redirects = $http['redirect_chain'] ?? [];

        $data = [
            'domain' => $domain,
            'registrar' => $registrar,
            'registration_date' => $registered,
            'expiry_date' => $expires,
            'nameservers' => $nameservers,
            'dns' => $dns,
            'tls' => $tls,
            'http' => [
                'status' => $http['status'] ?? 0,
                'final_url' => $http['final_url'] ?? null,
                'redirect_chain' => $redirects,
                'headers' => $http['headers'] ?? [],
            ],
            'canonical_host' => $finalHost,
            'redirect_destination' => $redirects !== [] ? end($redirects) : null,
            'ownership_note' => self::OWNERSHIP_NOTE,
        ];
        $evidence = [self::evidence('domain_resolves', $domain, ! empty($dns['A']) || ! empty($dns['AAAA']) ? 0.90 : 0.40)];
        if ($registrar !== null) $evidence[] = self::evidence('registrar', $registrar, 0.80);
        if (($tls['valid'] ?? false) === true) $evidence[] = self::evidence('tls_valid', $domain, 0.85);
        $status = $errors === [] ? 'ok' : 'partial';
        return self::response(self::SOURCE_ID, $status, $data, $evidence, $errors, $calls);
    }

    /** Default TLS reader: peer certificate from a TLS handshake. */
    public static function defaultTls(string $host): ?array
    {
        $ctx = stream_context_create(['ssl' => ['capture_peer_cert' => true, 'verify_peer' => false, 'SNI_enabled' => true]]);
        $conn = @stream_socket_client('tls://'.$host.':443', $errno, $errstr, 10, STREAM_CLIENT_CONNECT, $ctx);
        if ($conn === false) return null;
        $params = stream_context_get_params($ctx);
        $cert = $params['options']['ssl']['peer_certificate'] ?? null;
        fclose($conn);
        if ($cert === null) return null;
        $info = openssl_x509_parse($cert);
        if ($info === false) return null;
        $to = (int) ($info['validTo_time_t'] ?? 0);
        return [
            'valid_from' => isset($info['validFrom_time_t']) ? gmdate('c', (int) $info['validFrom_time_t']) : null,
            'valid_to' => $to > 0 ? gmdate('c', $to) : null,
            'issuer' => isset($info['issuer']['CN']) ? (string) $info['issuer']['CN'] : (isset($info['issuer']['O']) ? (string) $info['issuer']['O'] : null),
            'valid' => $to > time(),
            'days_remaining' => $to > 0 ? (int) floor(($to - time()) / 86400) : null,
        ];
    }

    /** Default HTTP inspector: manual redirect loop (max 5), returns status/final URL/chain/headers. */
    public static function defaultHttpInspector(string $url): ?array
    {
        $chain = [];
        $current = $url;
        for ($hop = 0; $hop < 5; $hop++) {
            $headers = @get_headers($current, true);
            if ($headers === false) return null;
            $statusLine = is_array($headers[0] ?? null) ? (string) end($headers[0]) : (string) ($headers[0] ?? '');
            preg_match('/\s(\d{3})\s/', $statusLine, $m);
            $status = (int) ($m[1] ?? 0);
            if ($status >= 300 && $status < 400) {
                $loc = $headers['Location'] ?? $headers['location'] ?? null;
                $next = is_array($loc) ? (string) end($loc) : (string) $loc;
                if ($next === '') return ['status' => $status, 'final_url' => $current, 'redirect_chain' => $chain, 'headers' => $headers];
                if (! preg_match('/^https?:\/\//i', $next)) {
                    $parts = parse_url($current);
                    $next = ($parts['scheme'] ?? 'https').'://'.($parts['host'] ?? '').'/'.ltrim($next, '/');
                }
                $chain[] = $next;
                $current = $next;
                continue;
            }
            return ['status' => $status, 'final_url' => $current, 'redirect_chain' => $chain, 'headers' => $headers];
        }
        return ['status' => 0, 'final_url' => $current, 'redirect_chain' => $chain, 'headers' => [], 'note' => 'Redirect chain exceeded 5 hops.'];
    }
}
