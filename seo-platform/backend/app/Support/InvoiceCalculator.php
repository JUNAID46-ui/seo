<?php

namespace App\Support;

/**
 * Server-side invoice maths. All money is handled in integer minor units
 * (cents) so totals never drift from floating point rounding.
 */
final class InvoiceCalculator
{
    public function calculate(array $invoice): array
    {
        $currency = $invoice['currency'] ?? 'USD';
        $symbol = DocumentOptions::CURRENCIES[$currency] ?? '';
        $lines = [];
        $subtotal = 0;

        foreach ($invoice['items'] ?? [] as $item) {
            $description = trim((string) ($item['description'] ?? ''));
            if ($description === '') {
                continue;
            }
            $quantity = round((float) ($item['quantity'] ?? 1), 2);
            $unit = $this->toMinor($item['unit_price'] ?? 0);
            $amount = (int) round($quantity * $unit);
            $subtotal += $amount;
            $lines[] = [
                'description' => $description,
                'details' => trim((string) ($item['details'] ?? '')),
                'quantity' => $this->formatQuantity($quantity),
                'unit_price' => $this->format($unit, $symbol),
                'amount' => $this->format($amount, $symbol),
            ];
        }

        $discount = min($this->toMinor($invoice['discount'] ?? 0), $subtotal);
        $taxRate = max(0.0, min(100.0, (float) ($invoice['tax_rate'] ?? 0)));
        $taxable = $subtotal - $discount;
        $tax = (int) round($taxable * $taxRate / 100);
        $total = $taxable + $tax;
        $paid = min($this->toMinor($invoice['amount_paid'] ?? 0), $total);

        return [
            'currency' => $currency,
            'lines' => $lines,
            'subtotal' => $this->format($subtotal, $symbol),
            'discount' => $discount > 0 ? $this->format($discount, $symbol) : null,
            'tax_rate' => $this->formatQuantity($taxRate),
            'tax_label' => trim((string) ($invoice['tax_label'] ?? '')) ?: 'Tax',
            'tax' => $taxRate > 0 ? $this->format($tax, $symbol) : null,
            'total' => $this->format($total, $symbol),
            'paid' => $paid > 0 ? $this->format($paid, $symbol) : null,
            'balance_due' => $this->format($total - $paid, $symbol),
            'raw' => ['subtotal' => $subtotal, 'discount' => $discount, 'tax' => $tax, 'total' => $total, 'paid' => $paid, 'balance' => $total - $paid],
        ];
    }

    private function toMinor(mixed $value): int
    {
        return (int) round(max(0, (float) $value) * 100);
    }

    private function format(int $minor, string $symbol): string
    {
        return $symbol.number_format($minor / 100, 2);
    }

    private function formatQuantity(float $value): string
    {
        return rtrim(rtrim(number_format($value, 2, '.', ','), '0'), '.');
    }
}
