<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Common Crawl Index API — spec Section 14 (historical web data, OPTIONAL).
 * REAL, free, no key. Index Server + CDX URL index; WARC/WAT/WET file
 * references are returned as capture metadata (offset/length/filename)
 * when the index carries them — the adapter does not download WARC files
 * itself.
 *
 *   - fetch(['domain' => …, 'needed' => false]) → status 'skipped' with a
 *     reason. Historical data is used ONLY when it materially improves the
 *     analysis; 'skipped' is an extension of the four-status contract —
 *     see AdapterInterface / README.md.
 *   - Every record stores the collection id + capture timestamp and is
 *     marked historical (historical: true, is_current: false). A snapshot
 *     is NEVER proof of current status.
 */
final class CommonCrawlAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'common_crawl';

    public function __construct(?callable $fetcher = null)
    {
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return [];
    }

    /** fetch(['domain' => string, 'needed' => bool, 'limit' => int]). */
    public function fetch(array $input): array
    {
        $domain = trim((string) ($input['domain'] ?? ''));
        if ($domain === '') {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['CommonCrawlAdapter needs a "domain".'], 0);
        }
        if (! ($input['needed'] ?? false)) {
            return self::response(self::SOURCE_ID, 'skipped', [
                'domain' => $domain,
                'needed' => false,
                'reason' => 'Historical web data was not needed for this analysis — it is used only when it materially improves the analysis.',
            ], [], ['Historical data skipped (not needed).'], 0);
        }
        $domain = strtolower((string) (parse_url($domain, PHP_URL_HOST) ?: $domain));
        $calls = 0;
        $collinfo = $this->httpJson('GET', 'https://index.commoncrawl.org/collinfo.json');
        $calls++;
        $collectionId = null;
        if (is_array($collinfo) && isset($collinfo[0]['id'])) $collectionId = (string) $collinfo[0]['id'];
        if ($collectionId === null) {
            return self::response(self::SOURCE_ID, 'failed', [
                'domain' => $domain, 'needed' => true,
            ], [], ['Common Crawl collinfo.json did not return a collection id.'], $calls);
        }
        $limit = max(1, min(200, (int) ($input['limit'] ?? 50)));
        $res = $this->http('GET', 'https://index.commoncrawl.org/'.$collectionId.'-index?'.http_build_query([
            'url' => $domain.'/*', 'output' => 'json', 'limit' => $limit,
        ]));
        $calls++;
        if ($res['status'] < 200 || $res['status'] >= 300) {
            return self::response(self::SOURCE_ID, 'failed', [
                'domain' => $domain, 'needed' => true, 'collection_id' => $collectionId,
            ], [], ["Common Crawl index query failed (HTTP {$res['status']})."], $calls);
        }
        $captures = [];
        foreach (explode("\n", trim($res['text'])) as $line) {
            $line = trim($line);
            if ($line === '') continue;
            $row = json_decode($line, true);
            if (! is_array($row)) continue;
            $captures[] = [
                'url' => $row['url'] ?? null,
                'timestamp' => $row['timestamp'] ?? null,
                'status' => $row['status'] ?? null,
                'mime' => $row['mime'] ?? null,
                'digest' => $row['digest'] ?? null,
                'filename' => $row['filename'] ?? null, // WARC file reference
                'offset' => $row['offset'] ?? null,
                'length' => $row['length'] ?? null,
                'collection_id' => $collectionId,
                'historical' => true,
                'is_current' => false,
                'note' => 'Historical snapshot — not proof of current status.',
            ];
        }
        $data = [
            'domain' => $domain,
            'needed' => true,
            'collection_id' => $collectionId,
            'captures' => $captures,
            'count' => count($captures),
        ];
        $evidence = $captures !== []
            ? [self::evidence('historical_captures', (string) count($captures), 0.70)]
            : [];
        $errors = $captures === [] ? ['No historical captures found for this domain in '.$collectionId.'.'] : [];
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, $errors, $calls);
    }
}
