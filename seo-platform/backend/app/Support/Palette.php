<?php

namespace App\Support;

/**
 * Colour maths and the document colour system.
 * One accent (plus an optional secondary) generates every colour a document uses.
 */
final class Palette
{
    /**
     * THE standard chart colours — the basic colours charts generally
     * use, in order: blue, green, yellow, orange, red, purple, teal,
     * pink. Johna's rule (2026-11-29): "Design jaisa bhi ho, graph to
     * basic colors ka hona chahiye" — whatever the document design is,
     * charts ALWAYS use these colours, never the design palette, the
     * accent, or a user-named chart palette. Every chart type draws
     * its series from this list in order, cycling if there are more
     * series than colours. The design palette still drives the cover,
     * headings, tables and accents — only charts are fixed.
     */
    public const STANDARD_CHART_COLORS = [
        '#2563EB', // blue
        '#16A34A', // green
        '#EAB308', // yellow
        '#EA580C', // orange
        '#DC2626', // red
        '#7C3AED', // purple
        '#0D9488', // teal
        '#DB2777', // pink
    ];

    /** Fixed multi-colour palettes for charts. "brand" and "mono" are generated from the accent. */
    public const CHART_PALETTES = [
        'brand' => null,
        'mono' => null,
        'vivid' => ['#4568F5', '#F5A524', '#16A34A', '#E5484D', '#8E4EC6', '#0EA5E9', '#F97316', '#14B8A6'],
        'pastel' => ['#7F95F7', '#F7C26B', '#6FCB97', '#F08C93', '#B497E6', '#6CC7F2', '#F9AE7E', '#6DD3C7'],
        'ocean' => ['#0B3954', '#087E8B', '#3EB1C8', '#1D6FA3', '#5FA8D3', '#0F5C73', '#8FD3E8', '#2A9D8F'],
        'sunset' => ['#7A1F3D', '#C2185B', '#F06543', '#F5A623', '#E76F51', '#9D4EDD', '#FF8FA3', '#FFD166'],
        'earth' => ['#5B4636', '#8C6A4F', '#B08D57', '#6B8F71', '#A3B18A', '#D4A373', '#3D5A40', '#C9ADA7'],
        'corporate' => ['#1F3A5F', '#4F6D8F', '#8AA1B8', '#C47A2C', '#5E8C6A', '#9A3B3B', '#B9C4CE', '#2E2E38'],
    ];

    /**
     * The ten reference palettes, darkest to lightest, exactly as supplied.
     * These are the 10 palettes named in Johna's design references
     * (2026-11-29): Corporate Blue, Elegant Navy, Purple Dream, Business
     * Green, Bold Orange, Classic Red, Minimal Gray, Luxury Gold, Fresh
     * Teal, Creative Gradient. The Showcase image calls the purple one
     * "Modern Purple" — same palette (purple_dream). Hex values are the
     * app's mapping of those names; the images show swatches only, no hex.
     */
    public const REFERENCE = [
        'corporate_blue' => ['Corporate Blue', ['#0B2545', '#134074', '#1D65B8', '#4EA8DE']],
        'elegant_navy' => ['Elegant Navy', ['#081426', '#102542', '#1C3F6E', '#3B6998']],
        'purple_dream' => ['Purple Dream', ['#2E1065', '#5B21B6', '#7C3AED', '#A78BFA']],
        'business_green' => ['Business Green', ['#14532D', '#15803D', '#22C55E', '#86EFAC']],
        'bold_orange' => ['Bold Orange', ['#7C2D12', '#C2410C', '#EA580C', '#FB923C']],
        'classic_red' => ['Classic Red', ['#7F1D1D', '#B91C1C', '#DC2626', '#F87171']],
        'minimal_gray' => ['Minimal Gray', ['#111827', '#374151', '#6B7280', '#D1D5DB']],
        'luxury_gold' => ['Luxury Gold', ['#451A03', '#92400E', '#D97706', '#FBBF24']],
        'fresh_teal' => ['Fresh Teal', ['#134E4A', '#0F766E', '#14B8A6', '#5EEAD4']],
        'creative_gradient' => ['Creative Gradient', ['#9D174D', '#7E22CE', '#2563EB', '#38BDF8']],
    ];

    /**
     * Chart palette names accepted by the API (validation + the options
     * endpoint). They are kept for backwards compatibility only: since
     * 2026-11-29 every name resolves to STANDARD_CHART_COLORS (see
     * chartColors()), so picking one no longer changes chart colours.
     */
    public static function chartPaletteNames(): array
    {
        // 'standard' is what the Studio sends by default (document.js) and what intelligence runs use;
        // it was missing here, so every new document's live preview failed validation with a 422.
        return array_values(array_unique(array_merge(['standard'], array_keys(self::CHART_PALETTES), array_keys(self::REFERENCE))));
    }

    /**
     * Build the document colour set from the accent. $chartPalette is
     * accepted for backwards compatibility and ignored — chart colours
     * always come from STANDARD_CHART_COLORS (see chartColors()).
     */
    public static function build(string $accent, ?string $secondary, string $template, string $chartPalette = 'brand'): array
    {
        $accent = strtoupper($accent);
        $secondary = $secondary ? strtoupper($secondary) : self::harmonize($accent);
        $luminance = self::luminance($accent);
        $accentText = $luminance > 0.45 ? self::mix($accent, '#000000', 0.45) : $accent;

        $colors = [
            'accent' => $accent,
            'accent_text' => $accentText,
            'secondary' => $secondary,
            'on_secondary' => self::luminance($secondary) > 0.45 ? '#111827' : '#FFFFFF',
            'accent_dark' => self::mix($accent, '#0B0F1A', 0.72),
            'accent_deep' => self::mix($accent, '#0B0F1A', 0.45),
            'accent_mid' => self::mix($accent, '#FFFFFF', 0.45),
            'accent_soft' => self::mix($accent, '#FFFFFF', 0.82),
            'accent_tint' => self::mix($accent, '#FFFFFF', 0.93),
            'on_accent' => $luminance > 0.45 ? '#111827' : '#FFFFFF',
            'ink' => $template === 'monograph' ? '#111111' : '#1D2330',
            'body' => '#3F4653',
            'muted' => '#7A8291',
            'line' => '#E3E6EB',
            'paper' => match ($template) {
                'atelier' => '#FBF8F3',
                'canvas' => self::mix($accent, '#FFF9F4', 0.92),
                'gridline' => '#F4F6F8',
                default => '#FFFFFF',
            },
        ];
        $colors['chart'] = self::chartColors($chartPalette, $colors);

        return $colors;
    }

    /**
     * Chart colours. Johna's rule (2026-11-29): charts ALWAYS use
     * STANDARD_CHART_COLORS — the standard basic colours — whatever
     * the document design, the accent, or the named palette is. The
     * $name argument is accepted for backwards compatibility (the API
     * still validates it) and ignored: 'brand', 'mono', every reference
     * palette and every unknown name all resolve to the same list.
     * There is no per-chart colour override anywhere in the app.
     */
    public static function chartColors(string $name, array $c): array
    {
        return self::STANDARD_CHART_COLORS;
    }

    /** A pleasing default secondary: hue rotated by 150 degrees with balanced lightness. */
    public static function harmonize(string $hex): string
    {
        [$h, $s, $l] = self::toHsl($hex);
        $s = max(0.45, min(0.8, $s));
        $l = max(0.45, min(0.58, $l));

        return self::fromHsl(fmod($h + 150, 360), $s, $l);
    }

    public static function mix(string $a, string $b, float $weightOfB): string
    {
        [$r1, $g1, $b1] = self::channels($a);
        [$r2, $g2, $b2] = self::channels($b);
        $m = fn ($x, $y) => (int) round($x + ($y - $x) * $weightOfB);

        return sprintf('#%02X%02X%02X', $m($r1, $r2), $m($g1, $g2), $m($b1, $b2));
    }

    public static function channels(string $hex): array
    {
        $hex = ltrim($hex, '#');

        return [hexdec(substr($hex, 0, 2)), hexdec(substr($hex, 2, 2)), hexdec(substr($hex, 4, 2))];
    }

    public static function luminance(string $hex): float
    {
        $c = array_map(function ($v) {
            $v /= 255;

            return $v <= 0.03928 ? $v / 12.92 : (($v + 0.055) / 1.055) ** 2.4;
        }, self::channels($hex));

        return 0.2126 * $c[0] + 0.7152 * $c[1] + 0.0722 * $c[2];
    }

    public static function rgb(string $hex): array
    {
        return array_map(fn ($v) => $v / 255, self::channels($hex));
    }

    private static function toHsl(string $hex): array
    {
        [$r, $g, $b] = array_map(fn ($v) => $v / 255, self::channels($hex));
        $max = max($r, $g, $b);
        $min = min($r, $g, $b);
        $l = ($max + $min) / 2;
        if ($max === $min) {
            return [0.0, 0.0, $l];
        }
        $d = $max - $min;
        $s = $l > 0.5 ? $d / (2 - $max - $min) : $d / ($max + $min);
        $h = match ($max) {
            $r => (($g - $b) / $d + ($g < $b ? 6 : 0)),
            $g => (($b - $r) / $d + 2),
            default => (($r - $g) / $d + 4),
        };

        return [$h * 60, $s, $l];
    }

    private static function fromHsl(float $h, float $s, float $l): string
    {
        $c = (1 - abs(2 * $l - 1)) * $s;
        $x = $c * (1 - abs(fmod($h / 60, 2) - 1));
        $m = $l - $c / 2;
        [$r, $g, $b] = match (true) {
            $h < 60 => [$c, $x, 0],
            $h < 120 => [$x, $c, 0],
            $h < 180 => [0, $c, $x],
            $h < 240 => [0, $x, $c],
            $h < 300 => [$x, 0, $c],
            default => [$c, 0, $x],
        };

        return sprintf('#%02X%02X%02X', round(($r + $m) * 255), round(($g + $m) * 255), round(($b + $m) * 255));
    }
}
