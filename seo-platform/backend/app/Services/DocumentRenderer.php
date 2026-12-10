<?php

namespace App\Services;

use App\Support\ChartBuilder;
use App\Support\ContentParser;
use App\Support\CoverArt;
use App\Support\DocumentOptions;
use App\Support\InvoiceCalculator;
use App\Support\Palette;
use Dompdf\Canvas;
use Dompdf\Dompdf;
use Dompdf\FontMetrics;
use Dompdf\Options;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\File;
use Illuminate\Support\Str;

class DocumentRenderer
{
    private const MM = 2.834645669; // points per millimetre

    public function __construct(
        private readonly ContentParser $parser,
        private readonly InvoiceCalculator $invoices,
        private readonly CoverArt $coverArt,
        private readonly ChartBuilder $charts,
    ) {}

    /** Build the normalised data the Blade view needs. */
    public function prepare(array $input, ?UploadedFile $logo, string $mode = 'pdf'): array
    {
        $template = $input['template_id'];
        $orientation = $input['orientation'];
        $paper = $input['paper'];
        [$pageW, $pageH] = DocumentOptions::pageSize($paper, $orientation);
        $isInvoice = $input['category'] === 'invoice';

        $colors = Palette::build($input['accent'], $input['secondary'] ?? null, $template, $input['chart_palette'] ?? 'brand');
        $margins = ['top' => 26, 'bottom' => 24, 'side' => $orientation === 'landscape' ? 22 : 19];
        $contentWidth = $pageW - 2 * $margins['side'];
        $coverStyle = $input['cover_style'] ?? 'template';
        $documentDate = $this->formatDate($input['document_date'] ?? null) ?? now()->format('F j, Y');
        $cover = $coverStyle !== 'template'
            ? $this->coverArt->build($coverStyle, $pageW, $pageH, $colors, date('Y', strtotime($documentDate)))
            : null;
        $chartContext = ['width' => $contentWidth, 'colors' => $colors, 'template' => $template, 'landscape' => $orientation === 'landscape'];

        $sections = array_map(fn (array $s, int $i) => [
            'number' => str_pad((string) ($i + 1), 2, '0', STR_PAD_LEFT),
            'heading' => trim($s['heading']),
            'anchor' => 'section-'.($i + 1),
            'blocks' => $this->charts->enrich($this->parser->parse($s['body'] ?? ''), $chartContext),
        ], array_values($input['sections'] ?? []), array_keys(array_values($input['sections'] ?? [])));

        $fonts = DocumentOptions::TYPOGRAPHY[$input['typography']];

        return [
            'mode' => $mode,
            'template' => $template,
            'category' => $input['category'],
            'category_label' => DocumentOptions::CATEGORIES[$input['category']],
            'title' => trim($input['title']),
            'subtitle' => trim($input['subtitle'] ?? ''),
            'company_name' => trim($input['company_name'] ?? ''),
            'company_details' => trim($input['company_details'] ?? ''),
            'client_name' => trim($input['client_name'] ?? ''),
            'client_details' => trim($input['client_details'] ?? ''),
            'author' => trim($input['author'] ?? ''),
            'reference' => trim($input['reference'] ?? ''),
            'document_date' => $documentDate,
            'cover_style' => $coverStyle,
            'cover' => $cover,
            'status' => $input['status'] ?? 'none',
            'include_cover' => (bool) $input['include_cover'],
            'include_toc' => (bool) $input['include_toc'] && count($sections) > 1,
            'include_signoff' => (bool) ($input['include_signoff'] ?? false),
            'sections' => $sections,
            'invoice' => $isInvoice ? $this->invoiceData($input['invoice'] ?? []) : null,
            'logo_data' => $logo ? $this->logoDataUri($logo) : null,
            'colors' => $colors,
            'fonts' => $fonts,
            'font_faces' => $this->fontFaces($fonts, $mode),
            'page' => [
                'width' => $pageW,
                'height' => $pageH,
                'orientation' => $orientation,
                'paper' => $paper,
                'margin_top' => $margins['top'],
                'margin_bottom' => $margins['bottom'],
                'margin_side' => $margins['side'],
                'content_width' => $contentWidth,
            ],
            // Used by the page script, not by Blade.
            'footer_note' => trim($input['footer_note'] ?? ''),
            'page_numbers' => (bool) $input['page_numbers'],
        ];
    }

    public function html(array $data): string
    {
        return view('pdf.document', $data)->render();
    }

    public function pdf(array $data): string
    {
        $fontCache = storage_path('fonts');
        File::ensureDirectoryExists($fontCache);

        $options = new Options([
            'isHtml5ParserEnabled' => true,
            'isRemoteEnabled' => false,
            'isPhpEnabled' => false,
            'isJavascriptEnabled' => false,
            'isFontSubsettingEnabled' => true,
            'chroot' => [resource_path('fonts')],
            'fontDir' => $fontCache,
            'fontCache' => $fontCache,
            'tempDir' => sys_get_temp_dir(),
            'defaultFont' => 'DejaVu Sans',
            'defaultMediaType' => 'print',
            'dpi' => 144,
        ]);

        $dompdf = new Dompdf($options);
        $dompdf->setPaper($data['page']['paper'], $data['page']['orientation']);
        $dompdf->loadHtml($this->html($data), 'UTF-8');
        $dompdf->addInfo('Title', $data['title']);
        $dompdf->addInfo('Author', $data['author'] ?: $data['company_name']);
        $dompdf->addInfo('Subject', $data['category_label']);
        $dompdf->addInfo('Creator', 'Paperform Document Studio');
        $dompdf->render();

        $this->decoratePages($dompdf->getCanvas(), $data);

        return $dompdf->output(['compress' => 1]);
    }

    public function filename(string $title): string
    {
        return Str::limit(Str::slug($title) ?: 'business-document', 80, '');
    }

    /** Running header, footer, page numbers and status watermark, drawn after layout. */
    private function decoratePages(Canvas $canvas, array $data): void
    {
        $cover = $data['include_cover'];
        $page = $data['page'];
        $colors = $data['colors'];
        $bodyFamily = strtolower($data['fonts']['body']);
        $left = $page['margin_side'] * self::MM;
        $headerText = $data['company_name'] ?: $data['category_label'];
        $titleText = Str::limit($data['title'], 70);
        $footerText = $data['footer_note'] ?: trim(($data['company_name'] ? $data['company_name'].'  ·  ' : '').$data['category_label']);
        $status = $data['status'] !== 'none' ? strtoupper($data['status']) : null;
        $numbers = $data['page_numbers'];
        $muted = Palette::rgb($colors['muted']);
        $accent = Palette::rgb($colors['accent']);
        $rule = Palette::rgb($colors['line']);
        $stampColor = Palette::rgb(match ($data['status']) {
            'approved', 'paid' => '#16866A',
            'confidential' => '#B74755',
            default => '#9AA3B2',
        });

        $canvas->page_script(function (int $n, int $total, Canvas $canvas, FontMetrics $metrics) use (
            $cover, $left, $headerText, $titleText, $footerText, $status, $numbers, $muted, $accent, $rule, $stampColor, $bodyFamily
        ) {
            if ($cover && $n === 1) {
                return;
            }
            $font = $metrics->getFont($bodyFamily, 'normal') ?? $metrics->getFont('dejavu sans', 'normal');
            $bold = $metrics->getFont($bodyFamily, 'bold') ?? $font;
            $w = $canvas->get_width();
            $h = $canvas->get_height();
            $right = $w - $left;
            $size = 7;

            // Header
            $headTop = 13 * self::MM;
            $canvas->filled_rectangle($left, $headTop - 6, 5, 5, $accent);
            $canvas->text($left + 10, $headTop - 7.5, mb_strtoupper($headerText), $bold, 6.5, $muted, 1.2);
            $tw = $metrics->getTextWidth($titleText, $font, $size);
            $canvas->text($right - $tw, $headTop - 7.5, $titleText, $font, $size, $muted);

            // Footer
            $footY = $h - 13 * self::MM;
            $canvas->line($left, $footY - 6, $right, $footY - 6, $rule, 0.5);
            $canvas->text($left, $footY, $footerText, $font, $size, $muted);
            if ($numbers) {
                $offset = $cover ? 1 : 0;
                $label = sprintf('%02d / %02d', $n - $offset, $total - $offset);
                $lw = $metrics->getTextWidth($label, $bold, $size);
                $canvas->text($right - $lw, $footY, $label, $bold, $size, $accent);
            }

            // Watermark
            if ($status) {
                $wmSize = 84;
                $ww = $metrics->getTextWidth($status, $bold, $wmSize);
                $angle = -32;
                $rad = deg2rad(-$angle);
                $x = $w / 2 - cos($rad) * $ww / 2;
                $y = $h / 2 + sin($rad) * $ww / 2 - $wmSize / 2;
                $canvas->set_opacity(0.07);
                $canvas->text($x, $y, $status, $bold, $wmSize, $stampColor, 4, 0, $angle);
                $canvas->set_opacity(1);
            }
        });
    }

    private function invoiceData(array $invoice): array
    {
        $calc = $this->invoices->calculate($invoice);

        return $calc + [
            'number' => trim($invoice['number'] ?? ''),
            'due_date' => $this->formatDate($invoice['due_date'] ?? null),
            'payment_details' => trim($invoice['payment_details'] ?? ''),
            'notes' => trim($invoice['notes'] ?? ''),
        ];
    }

    private function fontFaces(array $fonts, string $mode): array
    {
        $faces = [];
        foreach (array_unique(array_values($fonts)) as $family) {
            foreach (DocumentOptions::FONT_FILES[$family] as $face) {
                $faces[] = [
                    'family' => $family,
                    'weight' => $face['weight'],
                    'style' => $face['style'],
                    'src' => $mode === 'pdf'
                        ? resource_path('fonts/'.$face['file'])
                        : url('/api/fonts/'.$face['file']),
                ];
            }
        }

        return $faces;
    }

    private function logoDataUri(UploadedFile $file): ?string
    {
        $mime = $file->getMimeType();
        if (! in_array($mime, ['image/png', 'image/jpeg'], true)) {
            return null;
        }

        return 'data:'.$mime.';base64,'.base64_encode((string) file_get_contents($file->getRealPath()));
    }

    private function formatDate(?string $value): ?string
    {
        if (! $value || ($ts = strtotime($value)) === false) {
            return null;
        }

        return date('F j, Y', $ts);
    }

}
