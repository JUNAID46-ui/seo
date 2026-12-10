<?php

namespace Tests\Unit;

use App\Http\Controllers\AcquisitionController;
use Illuminate\Http\Request;
use PHPUnit\Framework\TestCase;

/**
 * Acquisition API controller — written only, NOT run here: no
 * PHP/Composer in this VM (see task note), and PHP syntax is unlinted
 * here. Run:
 *   cd backend && vendor/bin/phpunit tests/Unit/AcquisitionApiTest.php
 *
 * These tests cover the controller's pure, app-boot-free helpers
 * (tenant extraction/validation, business-id derivation, the public
 * run view, tenant matching, the identity -> common-response shaping,
 * and the 11-endpoint registry). The live HTTP behaviour (run
 * execution, storage, confirm-identity resume) is covered by the
 * Node suite frontend/test-acquisition-api.mjs against the JS mirror
 * of the same shaping rules, and must be verified with a running
 * Laravel app + the frontend suites before any deployment.
 */
class AcquisitionApiTest extends TestCase
{
    private function requestWithTenant(?string $header, ?string $body = null): Request
    {
        $request = Request::create('/api/data-acquisition', 'POST', $body !== null ? ['tenant_id' => $body] : []);
        if ($header !== null) {
            $request->headers->set('X-Tenant-Id', $header);
        }
        return $request;
    }

    public function test_endpoints_lists_the_eleven_spec_section_21_endpoints(): void
    {
        $endpoints = AcquisitionController::endpoints();
        $this->assertCount(11, $endpoints);
        $paths = array_column($endpoints, 'path');
        foreach ([
            '/api/business-research',
            '/api/business-identity/resolve',
            '/api/data-acquisition',
            '/api/data-acquisition/{id}',
            '/api/businesses/{id}/sources',
            '/api/businesses/{id}/facts',
            '/api/businesses/{id}/evidence',
            '/api/businesses/{id}/data-completeness',
            '/api/providers',
            '/api/providers/usage',
            '/api/graph/{analysis_id}',
        ] as $expected) {
            $this->assertContains($expected, $paths, "Missing endpoint {$expected}.");
        }
        // No credentials may ever appear in an endpoint definition.
        $this->assertStringNotContainsStringIgnoringCase('key', json_encode($endpoints));
        $this->assertStringNotContainsStringIgnoringCase('password', json_encode($endpoints));
    }

    public function test_tenant_id_comes_from_the_header_first_then_the_body(): void
    {
        $this->assertSame('tenant-a', AcquisitionController::tenantIdFrom(
            $this->requestWithTenant('tenant-a', 'tenant-b')
        ));
        $this->assertSame('tenant-b', AcquisitionController::tenantIdFrom(
            $this->requestWithTenant(null, 'tenant-b')
        ));
        $this->assertNull(AcquisitionController::tenantIdFrom(
            $this->requestWithTenant(null, null)
        ));
        $this->assertSame('tenant-a', AcquisitionController::tenantIdFrom(
            $this->requestWithTenant('  tenant-a  ')
        ));
    }

    public function test_tenant_id_validation_rejects_empty_and_path_like_values(): void
    {
        $this->assertTrue(AcquisitionController::validTenantId('tenant-a'));
        $this->assertTrue(AcquisitionController::validTenantId('acme_1.2'));
        $this->assertFalse(AcquisitionController::validTenantId(null));
        $this->assertFalse(AcquisitionController::validTenantId(''));
        $this->assertFalse(AcquisitionController::validTenantId('../tenant-b'));
        $this->assertFalse(AcquisitionController::validTenantId('tenant b'));
        $this->assertFalse(AcquisitionController::validTenantId(str_repeat('x', 101)));
    }

    public function test_business_id_prefers_the_caller_id_then_slugs_the_name(): void
    {
        $this->assertSame('biz-acme', AcquisitionController::businessIdFor(['business_id' => 'biz-acme']));
        $this->assertSame('acme-studio', AcquisitionController::businessIdFor(['company_name' => 'Acme Studio']));
        $this->assertSame('acme-studio', AcquisitionController::businessIdFor(['business_name' => 'Acme Studio (Pvt) Ltd']));
        $this->assertSame('business', AcquisitionController::businessIdFor([]));
        // A caller-supplied id that is not a safe slug falls back to the name slug.
        $this->assertSame('acme-studio', AcquisitionController::businessIdFor([
            'business_id' => '../../etc', 'company_name' => 'Acme Studio',
        ]));
    }

    public function test_public_run_strips_the_engine_snapshot_input_and_run_dir(): void
    {
        $record = [
            'run_id' => 'acq-1', 'status' => 'PARTIAL', 'tenant_id' => 'tenant-a',
            'snapshot' => ['states' => []], 'input' => ['company_name' => 'Acme'],
            'run_dir' => '/var/www/storage/app/acquisition/runs/acq-1',
            'states' => ['N001' => 'COMPLETED'],
        ];
        $public = AcquisitionController::publicRun($record);
        $this->assertSame('acq-1', $public['run_id']);
        $this->assertSame('PARTIAL', $public['status']);
        $this->assertArrayNotHasKey('snapshot', $public);
        $this->assertArrayNotHasKey('input', $public);
        $this->assertArrayNotHasKey('run_dir', $public);
        $this->assertSame(['N001' => 'COMPLETED'], $public['states']);
    }

    public function test_run_matches_tenant_is_strict_and_fail_closed(): void
    {
        $this->assertTrue(AcquisitionController::runMatchesTenant(['tenant_id' => 'tenant-a'], 'tenant-a'));
        $this->assertFalse(AcquisitionController::runMatchesTenant(['tenant_id' => 'tenant-a'], 'tenant-b'));
        // A run with no tenant_id is visible to NOBODY (fail closed).
        $this->assertFalse(AcquisitionController::runMatchesTenant([], 'tenant-a'));
        $this->assertFalse(AcquisitionController::runMatchesTenant(['tenant_id' => null], 'tenant-a'));
    }

    public function test_shape_identity_response_maps_resolved_to_ok(): void
    {
        $shaped = AcquisitionController::shapeIdentityResponse([
            'status' => 'resolved',
            'identity' => [
                'business_name' => 'Acme Studio', 'official_domain' => 'acme.example',
                'identity_confidence' => 0.92, 'verification_status' => 'verified',
            ],
            'candidates' => [],
        ]);
        $this->assertSame('ok', $shaped['status']);
        $this->assertSame('identity', $shaped['source_id']);
        $this->assertSame(0.92, $shaped['data']['identity_confidence']);
        $this->assertSame('Acme Studio', $shaped['data']['business_name']);
        $this->assertSame([], $shaped['errors']);
        $this->assertArrayHasKey('fetched_at', $shaped);
    }

    public function test_shape_identity_response_maps_needs_confirmation_to_partial(): void
    {
        $shaped = AcquisitionController::shapeIdentityResponse([
            'status' => 'needs_confirmation',
            'identity' => [
                'business_name' => 'Acme Studio', 'identity_confidence' => 0.62,
                'verification_status' => 'needs_confirmation',
            ],
            'candidates' => [['name' => 'Acme Studio', 'domain' => 'acme.example', 'score' => 0.62]],
        ]);
        // Partial, NOT failed: the runner compares 0.62 against the 0.80
        // threshold and pauses for human confirmation.
        $this->assertSame('partial', $shaped['status']);
        $this->assertSame(0.62, $shaped['data']['identity_confidence']);
        $this->assertCount(1, $shaped['data']['candidates']);
    }

    public function test_shape_identity_response_maps_not_found_to_partial_with_zero_confidence(): void
    {
        $shaped = AcquisitionController::shapeIdentityResponse([
            'status' => 'not_found',
            'identity' => ['business_name' => 'Acme Studio', 'identity_confidence' => 0.0, 'verification_status' => 'not_found'],
            'candidates' => [],
        ]);
        $this->assertSame('partial', $shaped['status']);
        $this->assertSame(0.0, $shaped['data']['identity_confidence']);
        $this->assertNotSame([], $shaped['errors']);
    }
}
