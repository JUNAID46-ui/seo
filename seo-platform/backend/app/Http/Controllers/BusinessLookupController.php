<?php

namespace App\Http\Controllers;

use App\Support\CompanyResearch;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Http;
use Throwable;

/**
 * Company / brand research from the internet (server-side only).
 *
 * Sources, in priority order:
 *   1. Wikipedia API (free, no key) — description, founded, headquarters,
 *      industry, image.
 *   2. Google Knowledge Graph Search API (free tier, Google key) — entity
 *      description, URL, image, types.
 *   3. Google Places API (New) (Google key) — address, phone, rating,
 *      reviews count, website, opening hours.
 *   4. The company's OWN official website (public homepage + /about) —
 *      official description, products/services wording, social links.
 *
 * It never scrapes Google search result pages (official Google APIs
 * only) and never invents facts: every field comes from one of the
 * sources above or is left empty, each fact records its source, and
 * conflicting values are flagged in 'conflicts'. The chat shows the
 * profile and asks for confirmation before using it in a document.
 *
 * Keys live in backend/.env (GOOGLE_API_KEY / KG_API_KEY) and are never
 * sent to the frontend or logged.
 */
class BusinessLookupController extends Controller
{
    public function __invoke(Request $request): JsonResponse
    {
        $data = $request->validate([
            'name' => ['required', 'string', 'max:200'],
            'city' => ['nullable', 'string', 'max:100'],
            'place_id' => ['nullable', 'string', 'max:200'],
            'kg_id' => ['nullable', 'string', 'max:200'],
        ]);

        try {
            // The fetcher goes through Laravel's HTTP client so Http::fake()
            // intercepts it in tests; CompanyResearch's own default is
            // plain stream-context HTTP (pure, unit-testable).
            $fetcher = function (string $method, string $url, array $headers = [], ?string $body = null): array {
                $assoc = [];
                foreach ($headers as $h) {
                    if (preg_match('/^([^:]+):\s*(.*)$/', $h, $m)) $assoc[$m[1]] = $m[2];
                }
                $pending = Http::timeout(10)->withHeaders($assoc);
                // One source failing (timeout, 403, DNS) must not sink the whole lookup:
                // report it as status 0 and let CompanyResearch try the next source.
                try {
                    $response = strtoupper($method) === 'POST'
                        ? $pending->withBody($body ?? '', 'application/json')->post($url)
                        : $pending->get($url);
                } catch (Throwable) {
                    return ['status' => 0, 'json' => null, 'text' => ''];
                }
                return ['status' => $response->status(), 'json' => $response->json(), 'text' => $response->body()];
            };
            $research = (new CompanyResearch(env('GOOGLE_API_KEY') ?: null, env('KG_API_KEY') ?: null, $fetcher))->research(
                $data['name'], $data['city'] ?? null, $data['place_id'] ?? null
            );
        } catch (Throwable) {
            return response()->json([
                'status' => 'error', 'business' => null, 'profile' => null,
                'facts' => [], 'conflicts' => [], 'alternatives' => [], 'source' => null,
                'sources_used' => [],
                'message' => 'Company research failed (network/timeout). Continue with the details you typed.',
            ]);
        }

        // Backwards-compatible 'business' shape (Places-style) + the full profile.
        $business = null;
        if ($research['profile'] !== null) {
            $p = $research['profile'];
            $business = [
                'place_id' => null,
                'name' => $p['name'] ?? $data['name'],
                'address' => $p['address'] ?? null,
                'phone' => $p['phone'] ?? null,
                'website' => $p['website'] ?? null,
                'rating' => $p['rating'] ?? null,
                'user_rating_count' => $p['user_rating_count'] ?? null,
                'opening_hours' => $p['opening_hours'] ?? [],
                'types' => $p['types'] ?? [],
                'google_maps_url' => $p['google_maps_url'] ?? null,
                'description' => $p['description'] ?? null,
            ];
        }

        return response()->json([
            'status' => $research['status'],
            'business' => $business,
            'profile' => $research['profile'],
            'facts' => $research['facts'],
            'conflicts' => $research['conflicts'],
            'alternatives' => $research['alternatives'],
            'source' => $research['sources_used'][0] ?? null,
            'sources_used' => $research['sources_used'],
            'message' => $research['message'],
        ]);
    }
}
