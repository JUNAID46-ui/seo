<?php

namespace Tests\Unit;

use App\Support\AnomalyDetector;
use App\Support\AiTuningExporter;
use App\Support\Rag\RagStore;
use PHPUnit\Framework\TestCase;

/**
 * Anomaly detection + fine-tuning export tests.
 * Not run here (no PHP in this VM); run: cd backend && composer test.
 */
class AnomalyAndTuningTest extends TestCase
{
    public function test_zscore_flags_a_spike(): void
    {
        $points = [];
        foreach (range(1, 10) as $i) $points[] = ['date' => '2026-01-'.str_pad((string) $i, 2, '0', STR_PAD_LEFT), 'value' => 100];
        $points[] = ['date' => '2026-01-11', 'value' => 400];
        $findings = AnomalyDetector::detect($points, 'sales');
        $this->assertCount(1, $findings);
        $this->assertSame('2026-01-11', $findings[0]['date']);
        $this->assertSame('spike', $findings[0]['direction']);
        $this->assertGreaterThanOrEqual(2.5, abs($findings[0]['z']));
    }

    public function test_iqr_flags_a_dip_when_zscore_does_not(): void
    {
        // n=7: a single outlier's |z| can never reach 2.5 (max is sqrt(6)),
        // so only the IQR rule fires here.
        $points = [];
        foreach (range(1, 6) as $i) $points[] = ['date' => "2026-02-0$i", 'value' => 100 + $i];
        $points[] = ['date' => '2026-02-07', 'value' => 40];
        $findings = AnomalyDetector::detect($points, 'orders');
        $this->assertNotEmpty($findings);
        $this->assertSame('dip', $findings[0]['direction']);
        $this->assertSame('IQR', $findings[0]['method']);
    }

    public function test_no_findings_on_flat_series(): void
    {
        $points = array_map(fn ($i) => ['date' => "2026-03-0$i", 'value' => 100], range(1, 10));
        $this->assertSame([], AnomalyDetector::detect($points, 'sales'));
    }

    public function test_too_few_points_returns_none(): void
    {
        $points = array_map(fn ($i) => ['date' => "2026-03-0$i", 'value' => $i * 100], range(1, 5));
        $this->assertSame([], AnomalyDetector::detect($points, 'sales'));
    }

    public function test_nova_style_daily_rows_flag_christmas_spike(): void
    {
        // 14 daily sales rows in the Nova Traders shape: steady ~600k, one 1.05m day.
        $rows = [];
        $base = ['sales' => 600000, 'expenses' => 430000, 'orders' => 240];
        for ($d = 1; $d <= 14; $d++) {
            $rows[] = array_merge(['date' => '2026-12-'.str_pad((string) $d, 2, '0', STR_PAD_LEFT)], $base);
        }
        $rows[13]['sales'] = 1054504; // 25 Dec spike
        $rows[13]['orders'] = 420;
        $series = AnomalyDetector::extractSeriesFromText(json_encode(['daily_sales' => $rows]));
        $this->assertNotEmpty($series);
        $fields = array_column($series, 'field');
        $this->assertContains('sales', $fields);
        $findings = AnomalyDetector::detectSeries($series);
        $this->assertNotEmpty($findings);
        $sales = array_values(array_filter($findings, fn ($f) => $f['field'] === 'sales'));
        $this->assertSame('2026-12-14', $sales[0]['date']);
        $this->assertSame('spike', $sales[0]['direction']);
    }

    public function test_tabular_series_extraction(): void
    {
        $text = "Date,Sales,Orders\n2026-01-01,100,10\n2026-01-02,102,11\n2026-01-03,101,10\n2026-01-04,99,9\n2026-01-05,103,12\n2026-01-06,100,10\n2026-01-07,101,11\n2026-01-08,300,40";
        $series = AnomalyDetector::extractSeriesFromText($text);
        $this->assertContains('Sales', array_column($series, 'field'));
        $findings = AnomalyDetector::detectSeries($series);
        $this->assertSame('2026-01-08', $findings[0]['date']);
    }

    public function test_templated_explanation_never_invents_a_cause(): void
    {
        $line = AnomalyDetector::templatedExplanation([
            'date' => '2026-12-25', 'field' => 'sales', 'value' => 1054504,
            'median' => 656000, 'z' => 3.1, 'direction' => 'spike',
        ]);
        $this->assertStringContainsString('2026-12-25', $line);
        $this->assertStringNotContainsString('because', strtolower($line));
        $this->assertStringNotContainsString('due to', strtolower($line));
    }

    public function test_tuning_export_only_uses_approved_interactions(): void
    {
        $tmp = sys_get_temp_dir().'/tuning-test-'.uniqid().'.sqlite';
        $store = new RagStore($tmp);
        $store->recordFeedback('chat_apply', '', [
            'message' => 'Make an invoice for Acme',
            'patch' => ['category' => 'invoice', 'company_name' => 'Acme'],
            'retrieved' => [['id' => 'des-00001']],
        ]);
        $store->recordFeedback('design_applied', 'des-00001', []);
        $out = sys_get_temp_dir().'/tuning-test-'.uniqid().'.jsonl';
        $result = AiTuningExporter::export($store, 'gemini', $out);
        $this->assertSame(1, $result['count']); // the design_applied row is NOT exported
        $lines = file($out, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        $this->assertCount(1, $lines);
        $ex = json_decode($lines[0], true);
        $this->assertSame('user', $ex['messages'][0]['role']);
        $this->assertSame('model', $ex['messages'][1]['role']);
        $this->assertStringContainsString('des-00001', $ex['messages'][0]['content']);
        $patch = json_decode($ex['messages'][1]['content'], true);
        $this->assertSame('Acme', $patch['company_name']);

        $out2 = sys_get_temp_dir().'/tuning-test-'.uniqid().'.jsonl';
        AiTuningExporter::export($store, 'openai', $out2);
        $ex2 = json_decode(file($out2, FILE_IGNORE_NEW_LINES)[0], true);
        $this->assertSame('system', $ex2['messages'][0]['role']);
        $this->assertSame('assistant', $ex2['messages'][2]['role']);
        @unlink($tmp);
        @unlink($out);
        @unlink($out2);
    }
}
