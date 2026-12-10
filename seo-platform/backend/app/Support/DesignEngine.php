<?php

namespace App\Support;

/**
 * Generative Design Engine (server side).
 *
 * Mirrors frontend/src/lib/designEngine.js — keep the two in sync: same
 * FNV-1a seed hash, same mulberry32 PRNG, same colour maths, same order
 * of random draws, so the same seed produces the same design spec in
 * the frontend and on the server. The chatbot composes a design from
 * principles (tone -> hierarchy -> colour harmony -> typography -> cover
 * composition -> components -> rationale) instead of picking a fixed
 * template. The 16 font pairings use real Google Fonts families (SIL
 * OFL). Rule-based and deterministic: no ML model, no network.
 *
 * The generated designs are originals from encoded principles, not
 * hand-designed templates and not ML training — see README "Chatbot ko
 * design karna sikhana (Design Engine)".
 */
final class DesignEngine
{
    public const VERSION = 'design-engine/1';
    public const COUNT_TARGET = 10000;

    public const TONES = ['formal', 'modern', 'bold', 'elegant', 'minimal', 'creative'];
    public const COVER_COMPOSITIONS = ['wave', 'diagonal', 'geometric', 'arcs', 'asymmetric', 'skyline', 'gradient'];

    /** Display+body font pairings — real Google Fonts families (SIL OFL
     * 1.1, https://fonts.google.com — commercial use allowed, even in a
     * product you sell). The first 8 use the 4 families shipped as TTF
     * files with the app (Inter, Libre Baskerville, Playfair Display,
     * Poppins — see DocumentOptions::FONT_FILES). The extra 8 use
     * Roboto, Montserrat, Lato, Open Sans, Vollkorn and Ubuntu — also
     * Google Fonts, also OFL — whose TTFs are NOT yet shipped: download
     * them with backend/resources/fonts/google-fonts/download.sh and add
     * FONT_FILES entries (see that folder's README). Until then the
     * renderer falls back to the mapped shipped typography
     * (PAIRING_TYPOGRAPHY) for those pairings, and the pairing name is
     * still recorded in the design spec. basic-report (Typst Universe,
     * MIT) uses Vollkorn + Ubuntu — that is why those two are listed. */
    public const FONT_PAIRINGS = [
        ['id' => 'inter-modern', 'display' => 'Inter', 'body' => 'Inter', 'label' => 'Inter / Inter'],
        ['id' => 'playfair-inter', 'display' => 'Playfair Display', 'body' => 'Inter', 'label' => 'Playfair Display / Inter'],
        ['id' => 'baskerville', 'display' => 'Libre Baskerville', 'body' => 'Libre Baskerville', 'label' => 'Libre Baskerville / Libre Baskerville'],
        ['id' => 'poppins-inter', 'display' => 'Poppins', 'body' => 'Inter', 'label' => 'Poppins / Inter'],
        ['id' => 'playfair-baskerville', 'display' => 'Playfair Display', 'body' => 'Libre Baskerville', 'label' => 'Playfair Display / Libre Baskerville'],
        ['id' => 'poppins-baskerville', 'display' => 'Poppins', 'body' => 'Libre Baskerville', 'label' => 'Poppins / Libre Baskerville'],
        ['id' => 'inter-baskerville', 'display' => 'Inter', 'body' => 'Libre Baskerville', 'label' => 'Inter / Libre Baskerville'],
        ['id' => 'baskerville-inter', 'display' => 'Libre Baskerville', 'body' => 'Inter', 'label' => 'Libre Baskerville / Inter'],
        ['id' => 'montserrat-roboto', 'display' => 'Montserrat', 'body' => 'Roboto', 'label' => 'Montserrat / Roboto'],
        ['id' => 'roboto-lato', 'display' => 'Roboto', 'body' => 'Lato', 'label' => 'Roboto / Lato'],
        ['id' => 'lato-open-sans', 'display' => 'Lato', 'body' => 'Open Sans', 'label' => 'Lato / Open Sans'],
        ['id' => 'open-sans-roboto', 'display' => 'Open Sans', 'body' => 'Roboto', 'label' => 'Open Sans / Roboto'],
        ['id' => 'vollkorn-ubuntu', 'display' => 'Vollkorn', 'body' => 'Ubuntu', 'label' => 'Vollkorn / Ubuntu'],
        ['id' => 'ubuntu-vollkorn', 'display' => 'Ubuntu', 'body' => 'Vollkorn', 'label' => 'Ubuntu / Vollkorn'],
        ['id' => 'montserrat-open-sans', 'display' => 'Montserrat', 'body' => 'Open Sans', 'label' => 'Montserrat / Open Sans'],
        ['id' => 'vollkorn-inter', 'display' => 'Vollkorn', 'body' => 'Inter', 'label' => 'Vollkorn / Inter'],
    ];

    /** The typography option name each pairing maps to (DocumentOptions::TYPOGRAPHY). */
    public const PAIRING_TYPOGRAPHY = [
        'inter-modern' => 'Modern Sans', 'playfair-inter' => 'Editorial Serif',
        'baskerville' => 'Classic Serif', 'poppins-inter' => 'Geometric',
        'playfair-baskerville' => 'Editorial Serif', 'poppins-baskerville' => 'Geometric',
        'inter-baskerville' => 'Modern Sans', 'baskerville-inter' => 'Classic Serif',
        'montserrat-roboto' => 'Geometric', 'roboto-lato' => 'Modern Sans',
        'lato-open-sans' => 'Modern Sans', 'open-sans-roboto' => 'Modern Sans',
        'vollkorn-ubuntu' => 'Classic Serif', 'ubuntu-vollkorn' => 'Classic Serif',
        'montserrat-open-sans' => 'Geometric', 'vollkorn-inter' => 'Editorial Serif',
    ];

    /** Default tone per document type when the message names none. */
    public const DEFAULT_TONE = [
        'website_audit' => 'formal', 'audit_report' => 'formal', 'report' => 'formal',
        'business_proposal' => 'modern', 'proposal' => 'modern', 'seo' => 'modern',
        'development' => 'modern', 'social_media_report' => 'creative', 'social_media' => 'creative',
        'company' => 'elegant', 'marketing' => 'bold', 'invoice' => 'minimal',
    ];

    /** Tone words the chatbot listens for (English + Roman Urdu). */
    public const TONE_WORDS = [
        'formal' => ['formal', 'official', 'serious', 'corporate', 'professional', 'rasmi', 'sanjiida', 'daftar'],
        'modern' => ['modern', 'contemporary', 'jadeed', 'naya', 'fresh'],
        'bold' => ['bold', 'strong', 'striking', 'vibrant', 'zabardast', 'taqatwar', 'numaya'],
        'elegant' => ['elegant', 'premium', 'luxury', 'classy', 'shandar', 'shaandaar', 'nafees', 'luxury'],
        'minimal' => ['minimal', 'simple', 'clean', 'plain', 'saaf', 'halka', 'seedha', 'sada'],
        'creative' => ['creative', 'playful', 'fun', 'artistic', 'rang', 'rang bhara', 'rangbhara', 'mazaydaar'],
    ];

    public static function detectTone(string $lower, string $category = 'proposal'): string
    {
        $text = ' '.strtolower($lower).' ';
        foreach (self::TONES as $tone) {
            foreach (self::TONE_WORDS[$tone] as $word) {
                if (str_contains($text, $word)) return $tone;
            }
        }
        return self::DEFAULT_TONE[$category] ?? 'modern';
    }

    /** "Design it yourself" — the user asks the chatbot to design, not pick a template. */
    public static function detectDesignRequest(string $lower): bool
    {
        return (bool) preg_match('/\b(design it|design it yourself|design this|design this pdf|khud design karo|khud se design|design kar ke do|design bana do|claude jaisa design|claude jesi design|apna design banao|tum design karo|khud design|design kar do)\b/i', $lower);
    }

    // --- Deterministic randomness (mirrors designEngine.js) ---------------

    /** FNV-1a 32-bit string hash. */
    public static function hashSeed(string $str): int
    {
        $h = 0x811C9DC5;
        for ($i = 0, $n = strlen($str); $i < $n; $i++) {
            $h ^= ord($str[$i]);
            $h = self::imul32($h, 0x01000193);
        }
        return $h & 0xFFFFFFFF;
    }

    /** Exact low-32-bit multiply (PHP ints are 64-bit; a direct product of two 32-bit values can overflow). */
    private static function imul32(int $a, int $b): int
    {
        $a &= 0xFFFFFFFF;
        $b &= 0xFFFFFFFF;
        $aLo = $a & 0xFFFF;
        $aHi = $a >> 16;
        $bLo = $b & 0xFFFF;
        $bHi = $b >> 16;
        $lo = $aLo * $bLo;
        $mid = $aLo * $bHi + $aHi * $bLo;
        return ($lo + (($mid & 0xFFFF) << 16)) & 0xFFFFFFFF;
    }

    /** One mulberry32 draw; $s is the state, updated in place. */
    private static function randFloat(int &$s): float
    {
        $s = ($s + 0x6D2B79F5) & 0xFFFFFFFF;
        $t = self::imul32($s ^ ($s >> 15), 1 | $s);
        $t = ($t + self::imul32($t ^ ($t >> 7), 61 | $t)) & 0xFFFFFFFF;
        $t ^= ($t >> 14);
        return ($t & 0xFFFFFFFF) / 4294967296;
    }

    private static function round2(float $n): float
    {
        return round($n * 100) / 100;
    }

    private static function roundHalf(float $n): float
    {
        return round($n * 2) / 2;
    }

    // --- Colour maths (mirrors designEngine.js) ---------------------------

    public static function hexToRgb(string $hex): array
    {
        $h = ltrim($hex, '#');
        return [hexdec(substr($h, 0, 2)), hexdec(substr($h, 2, 2)), hexdec(substr($h, 4, 2))];
    }

    public static function rgbToHex(float $r, float $g, float $b): string
    {
        $p = fn ($v) => str_pad(dechex((int) round(max(0, min(255, $v)))), 2, '0', STR_PAD_LEFT);
        return '#'.strtoupper($p($r).$p($g).$p($b));
    }

    public static function hslToHex(float $h, float $s, float $l): string
    {
        $hh = fmod(fmod($h, 360) + 360, 360);
        $c = (1 - abs(2 * $l - 1)) * $s;
        $x = $c * (1 - abs(fmod($hh / 60, 2) - 1));
        $m = $l - $c / 2;
        if ($hh < 60) [$r, $g, $b] = [$c, $x, 0];
        elseif ($hh < 120) [$r, $g, $b] = [$x, $c, 0];
        elseif ($hh < 180) [$r, $g, $b] = [0, $c, $x];
        elseif ($hh < 240) [$r, $g, $b] = [0, $x, $c];
        elseif ($hh < 300) [$r, $g, $b] = [$x, 0, $c];
        else [$r, $g, $b] = [$c, 0, $x];
        return self::rgbToHex(($r + $m) * 255, ($g + $m) * 255, ($b + $m) * 255);
    }

    public static function hexToHsl(string $hex): array
    {
        [$r, $g, $b] = array_map(fn ($v) => $v / 255, self::hexToRgb($hex));
        $max = max($r, $g, $b);
        $min = min($r, $g, $b);
        $l = ($max + $min) / 2;
        if ($max === $min) return [0.0, 0.0, $l];
        $d = $max - $min;
        $s = $l > 0.5 ? $d / (2 - $max - $min) : $d / ($max + $min);
        if ($max === $r) $h = (($g - $b) / $d + ($g < $b ? 6 : 0)) * 60;
        elseif ($max === $g) $h = (($b - $r) / $d + 2) * 60;
        else $h = (($r - $g) / $d + 4) * 60;
        return [$h, $s, $l];
    }

    public static function mixHex(string $a, string $b, float $weightOfB): string
    {
        [$r1, $g1, $b1] = self::hexToRgb($a);
        [$r2, $g2, $b2] = self::hexToRgb($b);
        return self::rgbToHex($r1 + ($r2 - $r1) * $weightOfB, $g1 + ($g2 - $g1) * $weightOfB, $b1 + ($b2 - $b1) * $weightOfB);
    }

    public static function luminance(string $hex): float
    {
        $cs = array_map(function ($v) {
            $c = $v / 255;
            return $c <= 0.03928 ? $c / 12.92 : pow(($c + 0.055) / 1.055, 2.4);
        }, self::hexToRgb($hex));
        return 0.2126 * $cs[0] + 0.7152 * $cs[1] + 0.0722 * $cs[2];
    }

    /** WCAG contrast ratio between two colours (1–21). Body text needs >= 4.5. */
    public static function contrastRatio(string $a, string $b): float
    {
        $ls = [self::luminance($a), self::luminance($b)];
        rsort($ls);
        return self::round2(($ls[0] + 0.05) / ($ls[1] + 0.05));
    }

    // --- Per-tone design direction -----------------------------------------

    private const TONE_DIRECTION = [
        'formal' => [
            'baseHue' => 215, 'sat' => 0.65, 'light' => 0.32, 'hueJitter' => 12,
            'display' => 30, 'title' => 24, 'heading' => 13, 'body' => 10.5, 'caption' => 8.5, 'bodyLeading' => 1.45,
            'marginMm' => 20, 'gutterMm' => 6, 'sectionGapMm' => 10, 'header' => 'rule', 'footer' => 'numbered',
            'coverWeights' => ['skyline' => 0.3, 'diagonal' => 0.3, 'geometric' => 0.2, 'gradient' => 0.2],
            'components' => ['kpi' => 'rule', 'tableHeader' => 'filled', 'callout' => 'band', 'timeline' => 'line'],
        ],
        'modern' => [
            'baseHue' => 222, 'sat' => 0.7, 'light' => 0.38, 'hueJitter' => 16,
            'display' => 32, 'title' => 26, 'heading' => 14, 'body' => 11, 'caption' => 9, 'bodyLeading' => 1.4,
            'marginMm' => 18, 'gutterMm' => 6, 'sectionGapMm' => 12, 'header' => 'band', 'footer' => 'numbered',
            'coverWeights' => ['diagonal' => 0.3, 'geometric' => 0.25, 'wave' => 0.2, 'asymmetric' => 0.25],
            'components' => ['kpi' => 'card', 'tableHeader' => 'filled', 'callout' => 'band', 'timeline' => 'line'],
        ],
        'bold' => [
            'baseHue' => 18, 'sat' => 0.85, 'light' => 0.5, 'hueJitter' => 14,
            'display' => 36, 'title' => 28, 'heading' => 15, 'body' => 11, 'caption' => 9, 'bodyLeading' => 1.35,
            'marginMm' => 16, 'gutterMm' => 8, 'sectionGapMm' => 12, 'header' => 'band', 'footer' => 'numbered',
            'coverWeights' => ['geometric' => 0.3, 'gradient' => 0.3, 'diagonal' => 0.2, 'arcs' => 0.2],
            'components' => ['kpi' => 'band', 'tableHeader' => 'filled', 'callout' => 'band', 'timeline' => 'steps'],
        ],
        'elegant' => [
            'baseHue' => 42, 'sat' => 0.6, 'light' => 0.38, 'hueJitter' => 10,
            'display' => 30, 'title' => 24, 'heading' => 13, 'body' => 10.5, 'caption' => 8.5, 'bodyLeading' => 1.5,
            'marginMm' => 22, 'gutterMm' => 6, 'sectionGapMm' => 12, 'header' => 'minimal', 'footer' => 'numbered',
            'coverWeights' => ['arcs' => 0.3, 'gradient' => 0.25, 'wave' => 0.25, 'asymmetric' => 0.2],
            'components' => ['kpi' => 'card', 'tableHeader' => 'rule', 'callout' => 'outline', 'timeline' => 'line'],
        ],
        'minimal' => [
            'baseHue' => 220, 'sat' => 0.25, 'light' => 0.35, 'hueJitter' => 8,
            'display' => 28, 'title' => 22, 'heading' => 12, 'body' => 10.5, 'caption' => 8.5, 'bodyLeading' => 1.5,
            'marginMm' => 24, 'gutterMm' => 6, 'sectionGapMm' => 14, 'header' => 'minimal', 'footer' => 'rule',
            'coverWeights' => ['asymmetric' => 0.35, 'diagonal' => 0.25, 'geometric' => 0.2, 'wave' => 0.2],
            'components' => ['kpi' => 'rule', 'tableHeader' => 'rule', 'callout' => 'outline', 'timeline' => 'line'],
        ],
        'creative' => [
            'baseHue' => 275, 'sat' => 0.7, 'light' => 0.45, 'hueJitter' => 20,
            'display' => 34, 'title' => 26, 'heading' => 14, 'body' => 11, 'caption' => 9, 'bodyLeading' => 1.4,
            'marginMm' => 18, 'gutterMm' => 8, 'sectionGapMm' => 12, 'header' => 'band', 'footer' => 'numbered',
            'coverWeights' => ['arcs' => 0.3, 'wave' => 0.3, 'geometric' => 0.2, 'gradient' => 0.2],
            'components' => ['kpi' => 'card', 'tableHeader' => 'filled', 'callout' => 'band', 'timeline' => 'steps'],
        ],
    ];

    /** Composition -> closest fixed cover id, used only as a renderer fallback. */
    public const COVER_FALLBACK = [
        'wave' => ['light' => 'waves-light-1', 'dark' => 'waves-dark-1'],
        'diagonal' => ['light' => 'diagonal-light-1', 'dark' => 'diagonal-dark-1'],
        'geometric' => ['light' => 'geoblocks-light-1', 'dark' => 'geoblocks-dark-1'],
        'arcs' => ['light' => 'orbit-light-1', 'dark' => 'orbit-dark-1'],
        'asymmetric' => ['light' => 'sidebar-light-1', 'dark' => 'sidebar-dark-1'],
        'skyline' => ['light' => 'skyline-light-1', 'dark' => 'skyline-dark-1'],
        'gradient' => ['light' => 'duotone-light-1', 'dark' => 'duotone-dark-1'],
    ];

    private static function pickWeighted(int &$s, array $weights): string
    {
        $total = array_sum($weights);
        $roll = self::randFloat($s) * $total;
        foreach ($weights as $key => $w) {
            $roll -= $w;
            if ($roll <= 0) return $key;
        }
        return array_key_first($weights);
    }

    private static function coverParams(int &$s, string $composition): array
    {
        // Regular closure with use (&$s) — see designDocument() ($jitter).
        $r = function (float $lo, float $hi) use (&$s) {
            return self::round2($lo + self::randFloat($s) * ($hi - $lo));
        };
        switch ($composition) {
            case 'wave':
                return ['waves' => 2 + (int) floor(self::randFloat($s) * 3), 'amplitude' => $r(0.06, 0.16), 'phase' => $r(0, 1), 'band_y' => $r(0.55, 0.8)];
            case 'diagonal':
                return ['angle' => (int) round(18 + self::randFloat($s) * 24), 'split' => $r(0.35, 0.65), 'band' => $r(0.04, 0.12)];
            case 'geometric': {
                $cols = 3 + (int) floor(self::randFloat($s) * 3);
                $rows = 2 + (int) floor(self::randFloat($s) * 3);
                $blocks = [];
                $n = 3 + (int) floor(self::randFloat($s) * 4);
                for ($i = 0; $i < $n; $i++) {
                    $blocks[] = ['x' => $r(0, 0.7), 'y' => $r(0, 0.7), 'w' => $r(0.12, 0.35), 'h' => $r(0.1, 0.3)];
                }
                return ['cols' => $cols, 'rows' => $rows, 'blocks' => $blocks];
            }
            case 'arcs': {
                $circles = [];
                $n = 2 + (int) floor(self::randFloat($s) * 3);
                for ($i = 0; $i < $n; $i++) {
                    $circles[] = ['cx' => $r(0.1, 0.9), 'cy' => $r(0.1, 0.9), 'r' => $r(0.12, 0.38)];
                }
                return ['circles' => $circles];
            }
            case 'asymmetric':
                return ['panel_x' => $r(0.55, 0.75), 'panel_w' => $r(0.25, 0.45), 'bar_y' => $r(0.2, 0.4), 'bar_h' => $r(0.03, 0.06)];
            case 'skyline': {
                $buildings = [];
                $n = 5 + (int) floor(self::randFloat($s) * 5);
                $x = 0.02;
                for ($i = 0; $i < $n; $i++) {
                    $w = $r(0.07, 0.13);
                    $buildings[] = ['x' => self::round2($x), 'w' => $w, 'h' => $r(0.25, 0.75)];
                    $x += $w + 0.015;
                }
                return ['buildings' => $buildings];
            }
            case 'gradient':
                return ['angle' => (int) round(self::randFloat($s) * 24) * 15, 'stops' => 3, 'band_y' => $r(0.5, 0.75)];
            default:
                return [];
        }
    }

    private const CATEGORY_LABELS = [
        'company' => 'Company Profile', 'proposal' => 'Business Proposal', 'seo' => 'Website Technical Audit',
        'social_media' => 'Social Media Report', 'marketing' => 'Marketing Strategy',
        'development' => 'Development Proposal', 'report' => 'Business Report', 'invoice' => 'Invoice',
        'website_audit' => 'Website Technical Audit', 'social_media_report' => 'Social Media Report',
        'business_proposal' => 'Business Proposal', 'audit_report' => 'Audit Report',
    ];

    /**
     * Compose a design spec for one document.
     * $opts: category, tone?, company?, title?, accent?, seed? (int or string).
     */
    public static function designDocument(array $opts = []): array
    {
        $category = $opts['category'] ?? 'proposal';
        $tone = in_array($opts['tone'] ?? null, self::TONES, true) ? $opts['tone'] : (self::DEFAULT_TONE[$category] ?? 'modern');
        $dir = self::TONE_DIRECTION[$tone];
        $seed = $opts['seed'] ?? null;
        $seedNum = is_int($seed) ? ($seed & 0xFFFFFFFF) : self::hashSeed(is_string($seed) ? $seed : ($category.'|'.($opts['title'] ?? '').'|'.($opts['company'] ?? '')));
        $s = $seedNum;
        $pick = function (array $arr) use (&$s) {
            return $arr[(int) floor(self::randFloat($s) * count($arr))];
        };

        // --- Palette: harmony generated from a base hue -------------------
        $baseHue = $dir['baseHue'] + (self::randFloat($s) * 2 - 1) * $dir['hueJitter'];
        $sat = max(0.15, min(0.9, $dir['sat'] + (self::randFloat($s) * 2 - 1) * 0.08));
        $light = max(0.25, min(0.55, $dir['light'] + (self::randFloat($s) * 2 - 1) * 0.04));
        $accent = $opts['accent'] ?? null;
        if (is_string($accent) && preg_match('/^#[0-9A-Fa-f]{6}$/', $accent)) {
            [$h, $ss, $ll] = self::hexToHsl($accent);
            $baseHue = $h;
            $sat = max(0.3, $ss);
            $light = max(0.28, min(0.5, $ll));
        }
        $harmony = $pick(['complementary', 'analogous', 'triadic', 'monochrome']);
        $hue2 = $harmony === 'complementary' ? $baseHue + 180
            : ($harmony === 'analogous' ? $baseHue + (self::randFloat($s) < 0.5 ? -28 : 28)
            : ($harmony === 'triadic' ? $baseHue + 120 : $baseHue));
        $primary = self::hslToHex($baseHue, $sat, $light);
        $secondary = $harmony === 'monochrome'
            ? self::hslToHex($baseHue, $sat, min(0.75, $light + 0.22))
            : self::hslToHex($hue2, $sat, min(0.6, $light + 0.08));
        $background = self::hslToHex($baseHue, $sat * 0.12, 0.97);
        $surface = self::hslToHex($baseHue, $sat * 0.18, 0.93);
        // Ink: start dark, darken until body text passes WCAG AA (4.5:1).
        $ink = '#1D2330';
        $bodyRatio = self::contrastRatio($ink, $background);
        $guard = 0;
        while ($bodyRatio < 4.5 && $guard < 6) {
            $ink = self::mixHex($ink, '#000000', 0.25);
            $bodyRatio = self::contrastRatio($ink, $background);
            $guard++;
        }
        $heading = $primary;
        $headingRatio = self::contrastRatio($heading, $background);
        $guard = 0;
        while ($headingRatio < 4.5 && $guard < 6) {
            $heading = self::mixHex($heading, '#000000', 0.25);
            $headingRatio = self::contrastRatio($heading, $background);
            $guard++;
        }
        $muted = self::mixHex($ink, $background, 0.45);
        $line = self::mixHex($primary, $background, 0.82);
        // Charts never follow the design: Johna's rule (2026-11-29) —
        // graphs always use the standard basic colours, whatever the
        // design is. The engine composes the palette for cover,
        // headings and tables, but chart colours are fixed.
        $chart = Palette::STANDARD_CHART_COLORS;
        $paletteName = ucfirst($tone).' '.ucfirst($harmony);

        // --- Typography: one of the 16 pairings, type scale by tone -------
        $pairing = $pick(self::FONT_PAIRINGS);
        // Regular closure with use (&$s): an arrow function would capture
        // $s by value and the jitter draws would not advance the shared
        // PRNG state, breaking JS/PHP parity.
        $jitter = function (float $base) use (&$s) {
            return self::roundHalf($base + (self::randFloat($s) * 2 - 1) * 1);
        };

        // --- Layout: 12-column grid, margins + spacing by tone -----------
        $layout = [
            'columns' => 12,
            'margin_mm' => $dir['marginMm'],
            'gutter_mm' => $dir['gutterMm'],
            'spacing' => [4, 8, 12, 16, 24, 32],
            'section_gap_mm' => $dir['sectionGapMm'],
            'header' => $dir['header'],
            'footer' => $dir['footer'],
            'header_height_mm' => $dir['header'] === 'band' ? 14 : 8,
        ];

        // --- Cover: parameterized composition, seeded ----------------------
        $composition = self::pickWeighted($s, $dir['coverWeights']);
        $darkCover = $tone === 'minimal' ? false : self::randFloat($s) < ($tone === 'bold' || $tone === 'creative' ? 0.45 : 0.35);
        $coverBackground = $darkCover ? self::hslToHex($baseHue, min(0.8, $sat + 0.1), 0.14) : $background;
        $titleColor = $darkCover ? '#FFFFFF' : $heading;
        $titleBlock = $pick(['top-left', 'center', 'bottom-left']);
        $cover = [
            'composition' => $composition,
            'tone' => $darkCover ? 'dark' : 'light',
            'background' => $coverBackground,
            'title_color' => $titleColor,
            'params' => self::coverParams($s, $composition),
            'title_block' => $titleBlock,
            'fallback_cover_style' => self::COVER_FALLBACK[$composition][$darkCover ? 'dark' : 'light'],
        ];

        $spec = [
            'engine' => self::VERSION,
            'id' => sprintf('des-%05d', $seedNum % 100000),
            'seed' => $seedNum,
            'category' => $category,
            'tone' => $tone,
            'layout' => $layout,
            'typography' => [
                'pairing' => $pairing['id'],
                'pairing_label' => $pairing['label'],
                'display_font' => $pairing['display'],
                'body_font' => $pairing['body'],
                'typography' => self::PAIRING_TYPOGRAPHY[$pairing['id']],
                'display_size' => $jitter((float) $dir['display']),
                'display_leading' => self::round2($dir['display'] * 1.12),
                'title_size' => $jitter((float) $dir['title']),
                'heading_size' => $jitter((float) $dir['heading']),
                'body_size' => self::roundHalf((float) $dir['body']),
                'caption_size' => $dir['caption'],
                'body_leading' => $dir['bodyLeading'],
            ],
            'palette' => [
                'name' => $paletteName,
                'base_hue' => (int) round(fmod(fmod($baseHue, 360) + 360, 360)),
                'harmony' => $harmony,
                'primary' => $primary,
                'secondary' => $secondary,
                'accent' => $primary,
                'background' => $background,
                'surface' => $surface,
                'ink' => $ink,
                'heading' => $heading,
                'muted' => $muted,
                'line' => $line,
                'chart' => $chart,
                'contrast' => [
                    'body' => ['ratio' => $bodyRatio, 'pass' => $bodyRatio >= 4.5],
                    'heading' => ['ratio' => $headingRatio, 'pass' => $headingRatio >= 4.5],
                ],
            ],
            'cover' => $cover,
            'components' => array_merge($dir['components'], ['chart_palette' => 'standard']),
            'rationale' => '',
        ];
        $spec['rationale'] = self::buildRationale($spec, $category);
        return $spec;
    }

    private static function buildRationale(array $spec, string $category): string
    {
        $label = self::CATEGORY_LABELS[$category] ?? $category;
        $t = $spec['tone'];
        $p = $spec['palette'];
        $ty = $spec['typography'];
        $toneWhy = [
            'formal' => 'formal aur readable — audit aur report ke liye sahi',
            'modern' => 'modern aur clean — business ke liye sahi',
            'bold' => 'bold aur numaya — attention chahiye is liye',
            'elegant' => 'elegant aur premium — company profile ke liye sahi',
            'minimal' => 'minimal aur saaf — content hi hero hai is liye',
            'creative' => 'creative aur rang bhara — social media ke liye sahi',
        ][$t];
        return "$label ke liye $t tone chuna — $toneWhy. {$p['name']} palette ({$p['harmony']} harmony, base hue {$p['base_hue']}°) "
            ."aur {$ty['pairing_label']} fonts: display {$ty['display_font']}, body {$ty['body_font']}. "
            ."Cover {$spec['cover']['composition']} composition hai, title {$spec['cover']['title_block']} par, "
            ."aur body text ka contrast {$p['contrast']['body']['ratio']}:1 hai (WCAG AA pass).";
    }

    /** Uniqueness key: cover composition + layout + typography + palette. */
    public static function designSpecKey(array $spec): string
    {
        return json_encode([
            $spec['cover']['composition'], $spec['cover']['params'],
            $spec['layout']['margin_mm'], $spec['layout']['header'], $spec['layout']['section_gap_mm'],
            $spec['typography']['pairing'], $spec['palette']['primary'], $spec['palette']['harmony'],
        ], JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    }

    /** Validate a design spec. Returns a list of error strings (empty = valid). */
    public static function validateDesignSpec(array $spec): array
    {
        $errors = [];
        if (($spec['engine'] ?? null) !== self::VERSION) $errors[] = 'engine version must be design-engine/1';
        if (! in_array($spec['tone'] ?? null, self::TONES, true)) $errors[] = 'unknown tone '.($spec['tone'] ?? '');
        if (! in_array($spec['cover']['composition'] ?? null, self::COVER_COMPOSITIONS, true)) $errors[] = 'unknown cover composition '.($spec['cover']['composition'] ?? '');
        if (empty($spec['cover']['params']) || ! is_array($spec['cover']['params'])) $errors[] = 'cover params missing';
        $pairings = array_column(self::FONT_PAIRINGS, 'id');
        if (! in_array($spec['typography']['pairing'] ?? null, $pairings, true)) $errors[] = 'unknown font pairing '.($spec['typography']['pairing'] ?? '');
        if (empty($spec['palette']['primary']) || ! preg_match('/^#[0-9A-F]{6}$/', (string) $spec['palette']['primary'])) $errors[] = 'palette.primary must be a hex colour';
        if (empty($spec['palette']['contrast']['body']['pass'])) $errors[] = 'body contrast must pass WCAG AA (4.5:1)';
        if (empty($spec['palette']['contrast']['heading']['pass'])) $errors[] = 'heading contrast must pass WCAG AA (4.5:1)';
        if (empty($spec['rationale']) || strlen($spec['rationale']) < 20) $errors[] = 'rationale is required';
        if (($spec['layout']['columns'] ?? null) !== 12) $errors[] = 'layout must be a 12-column grid';
        return $errors;
    }
}
