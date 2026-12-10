<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Injectable HTTP for adapters — same fetcher contract as CompanyResearch:
 *   fn(string $method, string $url, array $headers, ?string $body): array
 *     => ['status' => int, 'json' => mixed, 'text' => string]
 * so adapters are unit-testable without network. The default implementation
 * is plain stream-context HTTP (pure PHP, no Laravel facades).
 */
trait HttpAdapter
{
    /** @var callable(string,string,array,?string):array|null */
    private $fetcher;

    /** @return array{status:int,json:mixed,text:string} */
    protected function http(string $method, string $url, array $headers = [], ?string $body = null): array
    {
        if ($this->fetcher) {
            $res = ($this->fetcher)($method, $url, $headers, $body);
            if (is_array($res) && isset($res['status'])) return $res;
            return ['status' => 0, 'json' => null, 'text' => ''];
        }
        $allHeaders = array_merge(['User-Agent: Paperform-Document-Studio/1.0', 'Accept: application/json, */*;q=0.1'], $headers);
        if ($body !== null) $allHeaders[] = 'Content-Type: application/json';
        $ctx = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $allHeaders),
            'content' => $body,
            'timeout' => 15,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($url, false, $ctx);
        if ($raw === false) return ['status' => 0, 'json' => null, 'text' => ''];
        $status = 0;
        foreach ($http_response_header ?? [] as $h) {
            if (preg_match('/HTTP\/\S+\s+(\d{3})/', $h, $m)) { $status = (int) $m[1]; break; }
        }
        return ['status' => $status, 'json' => json_decode($raw, true), 'text' => mb_substr($raw, 0, 500000)];
    }

    protected function httpJson(string $method, string $url, array $headers = [], ?string $body = null): mixed
    {
        $res = $this->http($method, $url, $headers, $body);
        if ($res['status'] >= 200 && $res['status'] < 300) return $res['json'];
        return null;
    }
}
