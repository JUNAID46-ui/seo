<?php

namespace App\Support;

/**
 * Single source of truth for every option the API accepts.
 * The frontend reads the same catalog from GET /api/options.
 */
final class DocumentOptions
{
    public const CATEGORIES = [
        'company' => 'Company Profile',
        'proposal' => 'Business Proposal',
        'seo' => 'SEO Audit & Report',
        'social_media' => 'Social Media Plan',
        'marketing' => 'Marketing Strategy',
        'development' => 'Development Proposal',
        'report' => 'Business Report',
        'invoice' => 'Invoice / Estimate',
    ];

    public const TEMPLATES = [
        'atelier' => 'Atelier',
        'northstar' => 'Northstar',
        'monograph' => 'Monograph',
        'signal' => 'Signal',
        'gridline' => 'Gridline',
        'canvas' => 'Canvas',
    ];

    /** Heading font, body font. Families are declared in the Blade template via @font-face. */
    public const TYPOGRAPHY = [
        'Modern Sans' => ['heading' => 'Inter', 'body' => 'Inter'],
        'Classic Serif' => ['heading' => 'Libre Baskerville', 'body' => 'Libre Baskerville'],
        'Editorial Serif' => ['heading' => 'Playfair Display', 'body' => 'Inter'],
        'Geometric' => ['heading' => 'Poppins', 'body' => 'Inter'],
    ];

    /** Font files shipped in resources/fonts, keyed by family and CSS weight/style. */
    public const FONT_FILES = [
        'Inter' => [
            ['weight' => 400, 'style' => 'normal', 'file' => 'Inter_400Regular.ttf'],
            ['weight' => 400, 'style' => 'italic', 'file' => 'Inter_400Regular_Italic.ttf'],
            ['weight' => 600, 'style' => 'normal', 'file' => 'Inter_600SemiBold.ttf'],
            ['weight' => 700, 'style' => 'normal', 'file' => 'Inter_700Bold.ttf'],
        ],
        'Libre Baskerville' => [
            ['weight' => 400, 'style' => 'normal', 'file' => 'LibreBaskerville_400Regular.ttf'],
            ['weight' => 400, 'style' => 'italic', 'file' => 'LibreBaskerville_400Regular_Italic.ttf'],
            ['weight' => 700, 'style' => 'normal', 'file' => 'LibreBaskerville_700Bold.ttf'],
        ],
        'Playfair Display' => [
            ['weight' => 400, 'style' => 'normal', 'file' => 'PlayfairDisplay_400Regular.ttf'],
            ['weight' => 700, 'style' => 'normal', 'file' => 'PlayfairDisplay_700Bold.ttf'],
        ],
        'Poppins' => [
            ['weight' => 400, 'style' => 'normal', 'file' => 'Poppins_400Regular.ttf'],
            ['weight' => 600, 'style' => 'normal', 'file' => 'Poppins_600SemiBold.ttf'],
            ['weight' => 700, 'style' => 'normal', 'file' => 'Poppins_700Bold.ttf'],
        ],
    ];

    /** Paper sizes in millimetres (portrait). */
    public const PAPER = [
        'A4' => [210.0, 297.0],
        'Letter' => [215.9, 279.4],
        'Legal' => [215.9, 355.6],
    ];

    public const ORIENTATIONS = ['portrait', 'landscape'];

    public const STATUSES = ['none', 'draft', 'confidential', 'approved', 'paid'];

    public const CURRENCIES = [
        'USD' => '$', 'EUR' => '€', 'GBP' => '£', 'CAD' => 'CA$', 'AUD' => 'A$',
        'AED' => 'AED ', 'SAR' => 'SAR ', 'PKR' => 'Rs ', 'INR' => '₹',
    ];

    public static function fontFiles(): array
    {
        return array_merge(...array_values(array_map(
            fn (array $faces) => array_column($faces, 'file'),
            self::FONT_FILES
        )));
    }

    /** @return array{0: float, 1: float} width/height in mm for the given paper + orientation */
    public static function pageSize(string $paper, string $orientation): array
    {
        [$w, $h] = self::PAPER[$paper] ?? self::PAPER['A4'];

        return $orientation === 'landscape' ? [$h, $w] : [$w, $h];
    }

    public static function catalog(): array
    {
        return [
            'categories' => self::CATEGORIES,
            'templates' => self::TEMPLATES,
            'typography' => array_keys(self::TYPOGRAPHY),
            'paper' => array_keys(self::PAPER),
            'orientations' => self::ORIENTATIONS,
            'statuses' => self::STATUSES,
            'currencies' => array_keys(self::CURRENCIES),
            'cover_families' => CoverArt::FAMILIES,
            'cover_styles' => array_column(CoverArt::catalogue(), 'id'),
            // Chart palette names are listed for API compatibility only:
            // since 2026-11-29 every name resolves to the standard basic
            // chart colours (Palette::STANDARD_CHART_COLORS) — picking one
            // no longer changes chart colours.
            'chart_palettes' => Palette::chartPaletteNames(),
            'reference_palettes' => Palette::REFERENCE,
            'chart_types' => ChartBuilder::TYPES,
            // Template variants: 158 covers × 10 palettes × 4 typography = 6,320
            // generated combinations (see App\Support\TemplateVariants).
            // These are generated from the shipped designs, not 5,800
            // individually designed templates — see README "Templates: 5,800+".
            'template_variants_count' => TemplateVariants::generatedCount(),
            'template_variants_formula' => TemplateVariants::FORMULA,
            'template_variants_source' => 'generated',
            'limits' => [
                'sections' => 30,
                'section_body' => 20000,
                'invoice_items' => 100,
                'logo_kb' => 3072,
            ],
        ];
    }
}
