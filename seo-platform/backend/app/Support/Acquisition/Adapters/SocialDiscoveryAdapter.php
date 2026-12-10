<?php

namespace App\Support\Acquisition\Adapters;

use App\Support\CompanyResearch;

/**
 * Social Profile Discovery — spec Section 12. REAL, no key.
 *
 * Sources (only these — no scraping, no auth bypass, no browser automation
 * to evade limits):
 *   1. Official-website outbound links: fetch the public homepage and
 *      extract links to the six platforms.
 *   2. Authorized platform APIs: profiles supplied by the caller in
 *      $input['authorized_profiles'] (already fetched through an official,
 *      authorized API) are carried through with their source marked.
 *      This adapter never calls a social API itself without credentials.
 *   3. Public search provider results: Wikipedia external links via
 *      CompanyResearch (injected, optional).
 *   4. User-provided social URLs ($input['social_urls']).
 *
 * Platforms: Facebook, Instagram, LinkedIn, YouTube, TikTok, X.
 * Only permitted public info is collected: profile URL, public name,
 * public description, public category, public website link, follower count
 * ONLY if officially accessible. No private-profile scraping.
 */
final class SocialDiscoveryAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'social_discovery';

    public const PLATFORMS = [
        'facebook.com' => 'facebook',
        'instagram.com' => 'instagram',
        'linkedin.com' => 'linkedin',
        'youtube.com' => 'youtube',
        'tiktok.com' => 'tiktok',
        'twitter.com' => 'x',
        'x.com' => 'x',
    ];

    private ?CompanyResearch $research;

    public function __construct(?callable $fetcher = null, ?CompanyResearch $research = null)
    {
        $this->fetcher = $fetcher;
        $this->research = $research;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return [];
    }

    /**
     * fetch(['url' => ?string (official homepage), 'company_name' => ?string,
     *        'social_urls' => [string] (user-provided),
     *        'authorized_profiles' => [[platform, url, public_name, ...]]
     *        (already fetched via an authorized official API)]).
     */
    public function fetch(array $input): array
    {
        $profiles = [];
        $seen = [];
        $calls = 0;
        $add = function (array $profile) use (&$profiles, &$seen) {
            $key = strtolower((string) ($profile['platform'] ?? '')).'|'.strtolower((string) ($profile['url'] ?? ''));
            if ($key === '|' || isset($seen[$key])) return;
            $seen[$key] = true;
            $profiles[] = $profile;
        };

        // 1. Official website outbound links.
        $url = trim((string) ($input['url'] ?? ''));
        if ($url !== '') {
            $res = $this->http('GET', $url);
            $calls++;
            if ($res['status'] >= 200 && $res['status'] < 300 && $res['text'] !== '') {
                foreach (self::extractSocialLinks($res['text']) as $link) {
                    $add([
                        'platform' => $link['platform'], 'url' => $link['url'],
                        'source' => 'official_website', 'public_name' => null,
                        'public_description' => null, 'category' => null,
                        'website' => null, 'follower_count' => null,
                    ]);
                }
            }
        }

        // 2. Authorized platform API results (supplied by the caller).
        foreach ($input['authorized_profiles'] ?? [] as $p) {
            if (! is_array($p) || empty($p['url'])) continue;
            $platform = (string) ($p['platform'] ?? self::platformForUrl((string) $p['url']) ?? 'unknown');
            $add([
                'platform' => $platform, 'url' => (string) $p['url'],
                'source' => 'authorized_api', 'public_name' => $p['public_name'] ?? null,
                'public_description' => $p['public_description'] ?? null,
                'category' => $p['category'] ?? null,
                'website' => $p['website'] ?? null,
                // Follower count ONLY if officially accessible (i.e. present in the authorized payload).
                'follower_count' => $p['follower_count'] ?? null,
            ]);
        }

        // 3. Public search provider results (Wikipedia external links via CompanyResearch).
        $name = trim((string) ($input['company_name'] ?? ''));
        if ($name !== '' && $this->research !== null) {
            $result = $this->research->research($name);
            $calls++; // one research() call (Wikipedia + any keyed providers inside it)
            foreach ($result['profile']['social_links'] ?? [] as $link) {
                $platform = self::platformForUrl((string) $link);
                if ($platform === null) continue;
                $add([
                    'platform' => $platform, 'url' => (string) $link,
                    'source' => 'search_provider', 'public_name' => null,
                    'public_description' => null, 'category' => null,
                    'website' => null, 'follower_count' => null,
                ]);
            }
        }

        // 4. User-provided social URLs.
        foreach ($input['social_urls'] ?? [] as $link) {
            $platform = self::platformForUrl((string) $link);
            if ($platform === null) continue;
            $add([
                'platform' => $platform, 'url' => (string) $link,
                'source' => 'user_provided', 'public_name' => null,
                'public_description' => null, 'category' => null,
                'website' => null, 'follower_count' => null,
            ]);
        }

        $data = ['profiles' => $profiles, 'count' => count($profiles),
            'platforms' => array_values(array_unique(array_column($profiles, 'platform')))];
        $evidence = [];
        foreach ($profiles as $p) {
            $evidence[] = self::evidence('social_profile:'.$p['platform'], $p['url'], 0.80);
        }
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence,
            $profiles === [] ? ['No social profiles found on the official website or in the supplied sources.'] : [], $calls);
    }

    /** Extract platform links from homepage HTML (all six platforms, incl. TikTok). */
    public static function extractSocialLinks(string $html): array
    {
        $out = [];
        if (preg_match_all('/href=["\'](https?:\/\/(?:www\.)?(facebook\.com|linkedin\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|tiktok\.com)\/[^\s"\']+)["\']/i', $html, $m, PREG_SET_ORDER)) {
            foreach ($m as $match) {
                $host = strtolower((string) ($match[2] ?? ''));
                $platform = self::PLATFORMS[$host] ?? null;
                if ($platform === null) continue;
                $url = $match[1];
                if (! in_array($url, array_column($out, 'url'), true)) {
                    $out[] = ['platform' => $platform, 'url' => $url];
                }
            }
        }
        return array_slice($out, 0, 12);
    }

    public static function platformForUrl(string $url): ?string
    {
        $host = strtolower((string) (parse_url($url, PHP_URL_HOST) ?: ''));
        $host = (string) preg_replace('/^www\./', '', $host);
        return self::PLATFORMS[$host] ?? null;
    }
}
