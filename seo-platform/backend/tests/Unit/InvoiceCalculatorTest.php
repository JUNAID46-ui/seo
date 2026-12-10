<?php

namespace Tests\Unit;

use App\Support\InvoiceCalculator;
use PHPUnit\Framework\TestCase;

class InvoiceCalculatorTest extends TestCase
{
    public function test_totals_discount_tax_and_payments(): void
    {
        $result = (new InvoiceCalculator)->calculate([
            'currency' => 'USD',
            'tax_rate' => 8.5,
            'discount' => 500,
            'amount_paid' => 1000,
            'items' => [
                ['description' => 'Workshop', 'quantity' => 1, 'unit_price' => 3200],
                ['description' => 'UX', 'quantity' => 8, 'unit_price' => 800],
                ['description' => 'Design', 'quantity' => 9, 'unit_price' => 800],
                ['description' => 'Hosting', 'quantity' => 1, 'unit_price' => 249.99],
            ],
        ]);

        $this->assertSame(1704999, $result['raw']['subtotal']);
        $this->assertSame(50000, $result['raw']['discount']);
        $this->assertSame(140675, $result['raw']['tax']);
        $this->assertSame(1795674, $result['raw']['total']);
        $this->assertSame(1695674, $result['raw']['balance']);
        $this->assertSame('$16,956.74', $result['balance_due']);
    }

    public function test_blank_lines_are_skipped_and_discount_is_capped(): void
    {
        $result = (new InvoiceCalculator)->calculate([
            'currency' => 'EUR',
            'discount' => 999,
            'items' => [
                ['description' => '', 'quantity' => 1, 'unit_price' => 50],
                ['description' => 'Item', 'quantity' => 2.5, 'unit_price' => 10],
            ],
        ]);

        $this->assertCount(1, $result['lines']);
        $this->assertSame('2.5', $result['lines'][0]['quantity']);
        $this->assertSame(0, $result['raw']['total']);
        $this->assertNull($result['tax']);
        $this->assertSame('€0.00', $result['total']);
    }
}
