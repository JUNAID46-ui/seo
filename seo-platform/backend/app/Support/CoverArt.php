<?php

namespace App\Support;

/**
 * Professional cover designs, generated as vector art for the exact page size.
 *
 * A style id is "<family>-<tone>-<variant>", e.g. "swoosh-dark-2":
 *   23 motif families x light/dark x 3 variants (138) + 10 archetypes x light/dark (20) = 158 covers.
 *
 * Dompdf renders SVG text in Times and has no gradients or clip paths, so:
 *  - every word on the cover is HTML placed over the art (document fonts);
 *  - gradients are built from stepped colour bands and translucent layers;
 *  - the image box itself clips anything that runs past the page edge.
 *
 * Design source (Johna's references, 2026-11-29):
 * Professional_PDF_Design_Library.jpg, Professional_PDF_Design_Showcase.jpg,
 * 100_Modern_PDF_Cover_Templates_Grid.png. The 10 cover styles in those
 * images map onto the 33 families below — NO new families were added for
 * them, so the 158-cover count is unchanged:
 *   wave curves         -> swoosh, waves, ribbon, arc, overlay, curved
 *   diagonal splits     -> splitdiag, split, diagonal, chevron, slabs
 *   geometric blocks    -> geoblocks, blocks, mosaic
 *   city skyline        -> skyline, cityscape
 *   dark navy + gold    -> dark tone + Luxury Gold palette
 *   light + blue accent -> light tone + Corporate Blue palette
 *   dots / halftone     -> halftone, dotgrid
 *   hexagons            -> hex, hexaccent, network
 *   circles / rings     -> orbit, glow
 *   gradient sweeps     -> prism, duotone, overlay, arc
 * Report types on those covers (Annual, Business, Project, Proposal,
 * Financial, Marketing, Company, Study) map to the 8 categories in
 * DocumentOptions::CATEGORIES — see README "Modern Designs & Audit Reports".
 * No Canva or other platform's templates were copied: Johna suggested
 * taking designs from Canva, but those templates are Canva's property
 * (terms of use, login + scraping blocks), so the 5,800+ target is met
 * only by the generated combinations of the tool's own 158 covers —
 * 158 × 10 palettes × 4 typographies = 6,320.
 */
final class CoverArt
{
    public const FAMILIES = [
        'swoosh' => 'Swoosh curves', 'skyline' => 'City skyline', 'slabs' => 'Angled slabs', 'chevron' => 'Chevrons',
        'fold' => 'Folded panels', 'waves' => 'Waves', 'lines' => 'Flow lines', 'hex' => 'Hexagons',
        'network' => 'Network', 'glow' => 'Glow orbs', 'orbit' => 'Orbit rings', 'halftone' => 'Halftone dots',
        'bars' => 'Rising bars', 'blocks' => 'Colour blocks', 'mosaic' => 'Mosaic', 'prism' => 'Corner prisms',
        'diagonal' => 'Diagonal bands', 'ribbon' => 'Ribbons', 'arc' => 'Bold arcs', 'duotone' => 'Duotone',
        'split' => 'Split panel', 'frame' => 'Classic frame', 'numeral' => 'Big year',
        // Archetypes ported from the reference cover generator (800 x 1131 design grid).
        'overlay' => 'Wave overlay', 'splitdiag' => 'Diagonal split', 'cityscape' => 'Cityscape bars',
        'dotgrid' => 'Dot grid modern', 'geoblocks' => 'Geometric blocks', 'minframe' => 'Minimal frame',
        'hexaccent' => 'Hexagon accent', 'curved' => 'Curved ribbon', 'sidebar' => 'Sidebar stripe',
        'bracket' => 'Corner bracket',
    ];

    /** Families with a single layout (the ported archetypes). Others have three variants. */
    public const SINGLE_VARIANT = ['overlay', 'splitdiag', 'cityscape', 'dotgrid', 'geoblocks', 'minframe', 'hexaccent', 'curved', 'sidebar', 'bracket'];

    public const TONES = ['light', 'dark'];

    public const VARIANTS = [1, 2, 3];

    /** Ids from earlier versions keep working. */
    public const LEGACY = [
        'split' => 'split-light-1', 'diagonal' => 'diagonal-light-1', 'waves' => 'waves-light-1', 'mosaic' => 'mosaic-light-1',
        'orbit' => 'orbit-dark-1', 'halftone' => 'halftone-light-1', 'frame' => 'frame-light-1', 'blocks' => 'blocks-light-1',
        'stripes' => 'bars-light-2', 'arc' => 'arc-dark-1', 'corner' => 'prism-light-1', 'duotone' => 'duotone-light-1',
        'ribbon' => 'ribbon-light-1', 'numeral' => 'numeral-light-1',
    ];

    private float $w;

    private float $h;

    private bool $land;

    private bool $dark;

    private array $c;

    /** Tone-aware working palette: c1 strongest ... c5 faintest, hi = secondary highlight. */
    private array $p;

    private array $parts = [];

    private int $seed = 1;

    /** Every valid style id, including "template" and legacy aliases. */
    public static function ids(): array
    {
        return array_merge(['template'], array_column(self::catalogue(), 'id'), array_keys(self::LEGACY));
    }

    /** Gallery catalogue: id, family, tone, variant, label. */
    public static function catalogue(): array
    {
        $out = [];
        foreach (self::FAMILIES as $family => $name) {
            foreach (self::TONES as $tone) {
                foreach (in_array($family, self::SINGLE_VARIANT, true) ? [1] : self::VARIANTS as $v) {
                    $out[] = ['id' => "$family-$tone-$v", 'family' => $family, 'tone' => $tone, 'variant' => $v,
                        'name' => $name.' '.($tone === 'dark' ? 'dark' : 'light').' '.$v];
                }
            }
        }

        return $out;
    }

    public static function resolve(string $style): string
    {
        return self::LEGACY[$style] ?? $style;
    }

    public function build(string $style, float $w, float $h, array $colors, string $year): array
    {
        $style = self::resolve($style);
        [$family, $tone, $variant] = explode('-', $style) + [null, 'light', '1'];
        if (! isset(self::FAMILIES[$family])) {
            [$family, $tone, $variant] = ['swoosh', 'light', '1'];
        }
        $this->w = $w;
        $this->h = $h;
        $this->land = $w > $h;
        $this->dark = $tone === 'dark';
        $this->c = $colors;
        $this->parts = [];
        $this->seed = crc32($family.$variant) & 0x7FFFFFFF;
        $this->p = $this->workingPalette();

        $this->rect(0, 0, $w, $h, $this->p['bg']);
        $layout = $this->{$family}((int) $variant);

        $text = $this->dark ? 'light' : 'dark';
        $layout += [
            'top_left' => $text, 'top_right' => $text, 'title_tone' => $text, 'meta_tone' => $text,
            'title_top' => 0.24, 'text_left' => null, 'text_width' => $this->land ? 0.5 : 0.66,
            'align' => 'left', 'title_size' => $this->land ? 34 : 36, 'meta_left' => null, 'meta_width' => null,
            'meta_cols' => 4, 'meta_bottom' => null, 'meta_card' => false, 'numeral' => null, 'rule' => true,
            'top_left_x' => null,
        ];
        if ($family === 'numeral') {
            $layout['numeral'] = $year;
        }

        $svg = sprintf('<svg xmlns="http://www.w3.org/2000/svg" width="%1$s" height="%2$s" viewBox="0 0 %1$s %2$s">%3$s</svg>',
            $this->n($w), $this->n($h), implode('', $this->parts));

        return ['svg' => 'data:image/svg+xml;base64,'.base64_encode($svg), 'svg_raw' => $svg, 'layout' => $layout,
            'family' => $family, 'tone' => $tone];
    }

    private function workingPalette(): array
    {
        $a = $this->c['accent'];
        if ($this->dark) {
            $bg = Palette::mix($a, '#04060C', 0.84);

            return ['bg' => $bg, 'c1' => $a, 'c2' => Palette::mix($a, '#FFFFFF', 0.25), 'c3' => Palette::mix($a, $bg, 0.45),
                'c4' => Palette::mix($a, $bg, 0.7), 'c5' => Palette::mix($a, $bg, 0.85), 'hi' => $this->c['secondary'],
                'line' => Palette::mix($a, '#FFFFFF', 0.35)];
        }

        return ['bg' => '#FFFFFF', 'c1' => $this->c['accent_dark'], 'c2' => $a, 'c3' => $this->c['accent_mid'],
            'c4' => $this->c['accent_soft'], 'c5' => $this->c['accent_tint'], 'hi' => $this->c['secondary'], 'line' => $a];
    }

    // =====================================================================
    //  Families. Each returns layout overrides. Text sits top-left unless
    //  stated, so the art lives right, bottom, or behind with low contrast.
    // =====================================================================

    private function swoosh(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        foreach ([$p['c5'], $p['c4'], $p['c3'], $p['c2'], $p['c1']] as $i => $color) {
            $k = $i / 4;
            if ($v === 1) { // sweep rising up the right edge from the bottom
                $d = sprintf('M %s %s C %s %s, %s %s, %s %s L %s %s Z', $this->n($w), $this->n($h * (0.18 + 0.12 * $k)),
                    $this->n($w * (0.5 + 0.12 * $k)), $this->n($h * (0.42 + 0.12 * $k)), $this->n($w * (0.72 - 0.05 * $k)), $this->n($h * 0.86),
                    $this->n($w * (0.18 + 0.24 * $k)), $this->n($h), $this->n($w), $this->n($h));
            } elseif ($v === 2) { // long sweep along the bottom
                $y = $h * (0.6 + 0.07 * $k);
                $d = sprintf('M 0 %s C %s %s, %s %s, %s %s L %s %s L 0 %s Z', $this->n($y + $h * 0.06),
                    $this->n($w * 0.35), $this->n($y - $h * 0.1), $this->n($w * 0.65), $this->n($y + $h * 0.14), $this->n($w), $this->n($y - $h * 0.08),
                    $this->n($w), $this->n($h), $this->n($h));
            } else { // sweep falling from the top-right corner
                $d = sprintf('M %s 0 C %s %s, %s %s, %s %s L %s 0 Z', $this->n($w * (0.42 + 0.12 * $k)),
                    $this->n($w * (0.62 + 0.08 * $k)), $this->n($h * 0.28), $this->n($w * (0.7 + 0.06 * $k)), $this->n($h * (0.6 - 0.08 * $k)),
                    $this->n($w), $this->n($h * (0.85 - 0.18 * $k)), $this->n($w));
            }
            $this->path($d, $color);
        }
        // Fine highlight strokes give the premium sheen of modern covers.
        for ($i = 0; $i < 3; $i++) {
            $o = $i * 0.025;
            $d = match ($v) {
                1 => sprintf('M %s %s C %s %s, %s %s, %s %s', $this->n($w * 1.02), $this->n($h * (0.3 + $o)), $this->n($w * 0.55), $this->n($h * (0.5 + $o)),
                    $this->n($w * 0.62), $this->n($h * (0.9 + $o)), $this->n($w * 0.2), $this->n($h * 1.02)),
                2 => sprintf('M 0 %s C %s %s, %s %s, %s %s', $this->n($h * (0.62 + $o)), $this->n($w * 0.35), $this->n($h * (0.5 + $o)), $this->n($w * 0.65),
                    $this->n($h * (0.76 + $o)), $this->n($w), $this->n($h * (0.52 + $o))),
                default => sprintf('M %s 0 C %s %s, %s %s, %s %s', $this->n($w * (0.38 - $o)), $this->n($w * (0.58 - $o)), $this->n($h * 0.3),
                    $this->n($w * (0.66 - $o)), $this->n($h * 0.62), $this->n($w), $this->n($h * (0.9 + $o))),
            };
            $this->stroke($d, $i === 0 ? $p['hi'] : $p['line'], $i === 0 ? 0.9 : 0.35, $i === 0 ? 0.95 : 0.45);
        }

        return match ($v) {
            1 => ['title_top' => 0.2, 'meta_width' => 0.4, 'meta_cols' => 2],
            2 => ['title_top' => 0.18, 'meta_tone' => 'light'],
            default => ['title_top' => 0.42, 'text_width' => $this->land ? 0.44 : 0.52, 'meta_width' => 0.5, 'meta_cols' => 2, 'top_right' => 'light'],
        };
    }

    private function skyline(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $skyTop = $v === 2 ? $h * 0.25 : $h * 0.45;
        $this->bands(0, $skyTop, $w, $h - $skyTop, $p['bg'], $p[$this->dark ? 'c4' : 'c5'], 14, 'vertical');

        $x = $v === 2 ? $w * 0.44 : -2.0;
        $max = $v === 2 ? $h * 0.62 : ($v === 3 ? $h * 0.34 : $h * 0.46);
        $peak = $v === 2 ? $w * 0.78 : $w * 0.66;
        $windows = 0;
        while ($x < $w + 2) {
            $bw = $this->rand($w * 0.045, $w * 0.1);
            $center = 1 - abs(($x + $bw / 2) - $peak) / $w * 1.7;
            $bh = max($h * 0.1, $max * max(0.25, $center) * $this->rand(0.65, 1.05));
            $fill = $this->rand(0, 1) > 0.45 ? $p['c1'] : $p['c3'];
            $top = $h - $bh;
            $this->rect($x, $top, $bw, $bh + 1, $fill);
            $this->rect($x, $top, $bw * 0.16, $bh + 1, $p['c2'], 0.55);
            if ($this->rand(0, 1) > 0.6) {
                $this->rect($x + $bw / 2 - 0.3, $top - $h * 0.035, 0.6, $h * 0.035, $fill);
            }
            $cols = max(2, (int) floor($bw / 3.2));
            $rows = (int) floor(($bh - 4) / 4.2);
            for ($r = 0; $r < $rows && $windows < 420; $r++) {
                for ($cc = 0; $cc < $cols && $windows < 420; $cc++) {
                    if ($this->rand(0, 1) > 0.62) {
                        $this->rect($x + 1.2 + $cc * ($bw - 2.4) / $cols, $top + 3 + $r * 4.2, ($bw - 2.4) / $cols - 0.9, 1.6,
                            $this->dark ? $p['hi'] : '#FFFFFF', $this->dark ? 0.45 : 0.5);
                        $windows++;
                    }
                }
            }
            $x += $bw + $this->rand(0.3, 1.6);
        }
        if ($v === 3) {
            $this->rect(0, $h * 0.88, $w, $h * 0.12, $p['c1']);
            $this->rect(0, $h * 0.88, $w, 0.6, $p['hi']);
        }

        return match ($v) {
            2 => ['title_top' => 0.22, 'text_width' => $this->land ? 0.36 : 0.4, 'title_size' => 30,
                'meta_width' => 0.38, 'meta_cols' => 1, 'meta_bottom' => 24],
            3 => ['title_top' => 0.2, 'meta_tone' => 'light'],
            // The buildings reach the bottom edge with lit windows, so light text on them was unreadable.
            default => ['title_top' => 0.17, 'meta_card' => true, 'meta_tone' => 'dark', 'meta_width' => 0.7],
        };
    }

    private function slabs(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        foreach ([$p['c4'], $p['c3'], $p['c2'], $p['c1']] as $i => $color) {
            $o = $i * $w * 0.09;
            if ($v === 1) {
                $this->poly([[$w * 0.62 + $o, 0], [$w + 2, 0], [$w + 2, $h], [$w * 0.3 + $o, $h]], $color);
            } elseif ($v === 2) {
                $this->poly([[$w * 0.25 + $o, $h], [$w * 0.75 + $o, $h * 0.48], [$w * 1.3, $h * 0.48], [$w, $h]], $color);
            } else {
                $dx = $i * 0.08;
                $this->poly([[$w * (0.55 + $dx), 0], [$w * (0.75 + $dx), 0], [$w * (0.45 + $dx), $h * 0.45], [$w * (0.25 + $dx), $h * 0.45]], $color, 0.9);
                $this->poly([[$w * (-0.1 + $dx), $h], [$w * (0.08 + $dx), $h], [$w * (0.3 + $dx), $h * 0.72], [$w * (0.12 + $dx), $h * 0.72]], $color, 0.9);
            }
        }
        $this->poly(match ($v) {
            1 => [[$w * 0.56, 0], [$w * 0.575, 0], [$w * 0.245, $h], [$w * 0.23, $h]],
            2 => [[$w * 0.2, $h], [$w * 0.7, $h * 0.47], [$w * 0.71, $h * 0.47], [$w * 0.21, $h]],
            default => [[$w * 0.52, 0], [$w * 0.53, 0], [$w * 0.23, $h * 0.45], [$w * 0.22, $h * 0.45]],
        }, $p['hi']);

        return match ($v) {
            1 => ['title_top' => 0.24, 'text_width' => $this->land ? 0.3 : 0.38, 'title_size' => 28, 'meta_width' => 0.22, 'meta_cols' => 1, 'top_right' => 'light'],
            2 => ['title_top' => 0.18, 'meta_width' => 0.3, 'meta_cols' => 1, 'meta_bottom' => 40],
            default => ['title_top' => 0.5, 'text_width' => 0.6, 'meta_left' => 0.46, 'meta_width' => 0.46, 'meta_cols' => 2, 'top_right' => 'light'],
        };
    }

    private function chevron(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $t = $w * 0.08;
        foreach ([$p['c4'], $p['c3'], $p['c2'], $p['c1']] as $i => $color) {
            if ($v === 2) {
                $y = $h * (0.6 + $i * 0.07);
                $this->poly([[0, $y], [$w / 2, $y + $h * 0.14], [$w, $y], [$w, $y + $t], [$w / 2, $y + $h * 0.14 + $t], [0, $y + $t]], $color);
                continue;
            }
            $x = $w * (0.52 + $i * 0.11);
            $mid = $h * 0.5;
            $pts = [[$x, 0], [$x + $t, 0], [$x + $t + $w * 0.3, $mid], [$x + $t, $h], [$x, $h], [$x + $w * 0.3, $mid]];
            $v === 3 ? $this->outline($pts, $i === 3 ? $p['hi'] : $color, 0.9) : $this->poly($pts, $color);
        }
        if ($v === 2) {
            $this->rect(0, $h * 0.88, $w, $h * 0.12, $p['c1']);
        }

        return $v === 2
            ? ['title_top' => 0.18, 'meta_tone' => 'light', 'meta_bottom' => 10]
            : ['title_top' => 0.3, 'text_width' => $this->land ? 0.42 : 0.44, 'title_size' => 30, 'meta_width' => 0.42, 'meta_cols' => 2,
                'top_right' => $v === 1 ? 'light' : ($this->dark ? 'light' : 'dark')];
    }

    private function fold(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if ($v === 1) {
            $this->poly([[$w * 0.55, 0], [$w, 0], [$w, $h]], $p['c3']);
            $this->poly([[$w * 0.72, 0], [$w, 0], [$w, $h * 0.62]], $p['c2']);
            $this->poly([[$w * 0.55, 0], [$w * 0.72, 0], [$w, $h * 0.62], [$w, $h]], $p['c1']);
            $this->poly([[$w, $h * 0.62], [$w * 0.86, $h], [$w, $h]], $p['hi'], 0.9);
        } elseif ($v === 2) {
            $this->poly([[$w * 0.35, $h], [$w, $h * 0.45], [$w, $h]], $p['c3']);
            $this->poly([[$w * 0.55, $h], [$w, $h * 0.62], [$w, $h]], $p['c1']);
            $this->poly([[$w * 0.55, $h], [$w * 0.78, $h * 0.81], [$w, $h]], $p['c2']);
            $this->poly([[$w, $h * 0.45], [$w * 0.88, $h * 0.55], [$w, $h * 0.62]], $p['hi']);
        } else {
            $this->poly([[$w * 0.4, 0], [$w * 0.62, 0], [$w, $h * 0.38], [$w, $h * 0.6]], $p['c2']);
            $this->poly([[$w * 0.62, 0], [$w, 0], [$w, $h * 0.38]], $p['c1']);
            $this->poly([[$w * 0.4, 0], [$w, $h * 0.6], [$w, $h * 0.64], [$w * 0.36, 0]], $p['c4']);
            $this->poly([[$w * 0.86, $h * 0.46], [$w, $h * 0.6], [$w, $h * 0.46]], $p['hi'], 0.85);
        }

        return match ($v) {
            1 => ['title_top' => 0.3, 'text_width' => $this->land ? 0.42 : 0.46, 'title_size' => 30, 'meta_width' => 0.48, 'meta_cols' => 2, 'top_right' => 'light'],
            2 => ['title_top' => 0.2, 'meta_width' => 0.32, 'meta_cols' => 1, 'meta_bottom' => 30],
            default => ['title_top' => 0.52, 'meta_width' => 0.84, 'top_right' => 'light'],
        };
    }

    private function waves(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $top = $v === 2;
        foreach ([$p['c5'], $p['c4'], $p['c3'], $p['c2'], $p['c1']] as $i => $color) {
            $y = $top ? $h * (0.36 - 0.06 * $i) : $h * (0.58 + 0.08 * $i);
            $amp = $h * (0.05 - 0.005 * $i);
            $curve = sprintf('M 0 %s C %s %s, %s %s, %s %s', $this->n($y), $this->n($w * 0.3), $this->n($y - $amp * 1.6),
                $this->n($w * 0.65), $this->n($y + $amp * 1.6), $this->n($w), $this->n($y - $amp * 0.4));
            if ($v === 3) {
                $this->stroke($curve, $i === 2 ? $p['hi'] : $color, 1.6);
            } else {
                $edge = $this->n($top ? 0 : $h);
                $this->path($curve.sprintf(' L %s %s L 0 %s Z', $this->n($w), $edge, $edge), $color);
            }
        }

        return match ($v) {
            2 => ['title_top' => 0.48, 'top_left' => 'light', 'top_right' => 'light'],
            3 => ['title_top' => 0.18],
            default => ['title_top' => 0.18, 'meta_tone' => 'light'],
        };
    }

    private function lines(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $count = 34;
        for ($i = 0; $i < $count; $i++) {
            $k = $i / ($count - 1);
            $accentLine = $i % 9 === 4;
            $d = match ($v) {
                1 => sprintf('M 0 %s C %s %s, %s %s, %s %s', $this->n($h * (0.58 + 0.2 * $k)), $this->n($w * 0.32), $this->n($h * (0.42 + 0.35 * $k)),
                    $this->n($w * 0.62), $this->n($h * (0.95 - 0.25 * $k)), $this->n($w), $this->n($h * (0.5 + 0.3 * $k))),
                2 => sprintf('M %s %s C %s %s, %s %s, %s %s', $this->n($w * 0.3), $this->n($h), $this->n($w * (0.5 + 0.2 * $k)), $this->n($h * 0.6),
                    $this->n($w * (0.9 - 0.3 * $k)), $this->n($h * 0.45), $this->n($w), $this->n($h * (0.05 + 0.35 * $k))),
                default => (function () use ($w, $h, $k) {
                    $r = $w * (0.25 + 0.75 * $k);

                    return sprintf('M %s %s A %s %s 0 0 1 %s %s', $this->n($w - $r), $this->n($h), $this->n($r), $this->n($r), $this->n($w), $this->n($h - $r));
                })(),
            };
            $this->stroke($d, $accentLine ? $p['hi'] : $p['line'], $accentLine ? 0.7 : 0.3, 0.18 + 0.5 * (1 - abs($k - 0.5) * 2));
        }

        return match ($v) {
            1 => ['title_top' => 0.18],
            2 => ['title_top' => 0.2, 'text_width' => 0.52, 'meta_width' => 0.36, 'meta_cols' => 2],
            default => ['title_top' => 0.22, 'meta_width' => 0.4, 'meta_cols' => 2],
        };
    }

    private function hex(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $r = $v === 3 ? $w * 0.16 : $w * 0.065;
        $dx = $r * sqrt(3);
        $dy = $r * 1.5;
        $fade = match ($v) {
            1 => fn ($x, $y) => ($x / $w) * 1.3 - ($y / $h) * 0.9,
            2 => fn ($x, $y) => (1 - $x / $w) * 1.1 + ($y / $h) * 1.1 - 1.1,
            default => fn ($x, $y) => ($x / $w) + ($y / $h) - 0.95,
        };
        for ($row = -1; $row * $dy < $h + $r; $row++) {
            for ($col = -1; $col * $dx < $w + $r; $col++) {
                $x = $col * $dx + ($row % 2 ? $dx / 2 : 0);
                $y = $row * $dy;
                $f = $fade($x, $y);
                if ($f < 0.15) {
                    continue;
                }
                $pts = [];
                for ($k = 0; $k < 6; $k++) {
                    $a = deg2rad(60 * $k - 30);
                    $pts[] = [$x + $r * 0.94 * cos($a), $y + $r * 0.94 * sin($a)];
                }
                $roll = $this->rand(0, 1);
                if ($roll < 0.14 * $f) {
                    $this->poly($pts, $roll < 0.035 ? $p['hi'] : $p['c2'], min(1, 0.35 + $f * 0.5));
                } else {
                    $this->outline($pts, $p['line'], 0.35, min(0.9, 0.2 + $f * 0.5));
                }
            }
        }

        return match ($v) {
            2 => ['title_top' => 0.2, 'text_left' => 0.42, 'text_width' => 0.5, 'meta_left' => 0.5, 'meta_width' => 0.42, 'meta_cols' => 2],
            3 => ['title_top' => 0.2, 'text_width' => 0.5, 'meta_width' => 0.4, 'meta_cols' => 2],
            default => ['title_top' => 0.5],
        };
    }

    private function network(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        [$x0, $x1, $y0, $y1] = match ($v) {
            1 => [$w * 0.45, $w, 0.0, $h * 0.5],
            2 => [0.0, $w, $h * 0.55, $h],
            default => [$w * 0.42, $w, $h * 0.35, $h],
        };
        $nodes = [];
        for ($i = 0; $i < 46; $i++) {
            $nodes[] = [$this->rand($x0, $x1), $this->rand($y0, $y1)];
        }
        $limit = $w * 0.16;
        foreach ($nodes as $i => [$ax, $ay]) {
            foreach (array_slice($nodes, $i + 1) as [$bx, $by]) {
                $dist = hypot($ax - $bx, $ay - $by);
                if ($dist < $limit) {
                    $this->stroke(sprintf('M %s %s L %s %s', $this->n($ax), $this->n($ay), $this->n($bx), $this->n($by)), $p['line'], 0.25, 0.55 * (1 - $dist / $limit) + 0.1);
                }
            }
        }
        foreach ($nodes as $i => [$x, $y]) {
            $big = $i % 7 === 0;
            $this->circle($x, $y, $big ? 1.6 : 0.8, $i % 11 === 0 ? $p['hi'] : $p['c2']);
            if ($big) {
                $this->ring($x, $y, 3.2, $p['c2'], 0.3, 0.6);
            }
        }

        return match ($v) {
            1 => ['title_top' => 0.55],
            2 => ['title_top' => 0.2, 'meta_card' => true, 'meta_tone' => 'dark'],
            default => ['title_top' => 0.18, 'meta_width' => 0.34, 'meta_cols' => 1, 'meta_bottom' => 20],
        };
    }

    private function glow(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $spots = match ($v) {
            1 => [[0.85, 0.2, 0.5, 'c2'], [0.6, 0.78, 0.35, 'hi'], [0.1, 0.95, 0.3, 'c3']],
            2 => [[0.5, 1.0, 0.7, 'c2'], [0.95, 0.65, 0.3, 'hi'], [0.05, 0.6, 0.25, 'c3']],
            default => [[1.0, 1.0, 0.6, 'c2'], [0.78, 0.12, 0.28, 'hi'], [0.2, 0.62, 0.2, 'c3']],
        };
        foreach ($spots as [$fx, $fy, $fr, $key]) {
            for ($i = 10; $i >= 1; $i--) {
                $this->circle($w * $fx, $h * $fy, $w * $fr * $i / 10, $p[$key], $this->dark ? 0.07 : 0.05);
            }
        }
        for ($i = 0; $i < 18; $i++) {
            $this->circle($this->rand(0, $w), $this->rand($h * 0.35, $h), $this->rand(0.6, 4), $i % 4 ? $p['line'] : $p['hi'], $this->rand(0.08, 0.3));
        }

        return ['title_top' => $v === 2 ? 0.2 : 0.3];
    }

    private function orbit(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        [$cx, $cy] = match ($v) {
            1 => [$w * 0.86, $h * ($this->land ? 0.4 : 0.3)],
            2 => [$w * 0.5, $h * 1.02],
            default => [$w * 1.0, 0.0],
        };
        for ($i = 0; $i < 10; $i++) {
            $this->ring($cx, $cy, $w * (0.08 + $i * 0.08), $p['line'], 0.55, max(0.12, 0.85 - $i * 0.08));
        }
        $this->circle($cx, $cy, $w * 0.07, $p['c2']);
        $a = deg2rad(205);
        $this->circle($cx + cos($a) * $w * 0.32, $cy - sin($a) * $w * 0.32, $w * 0.02, $p['hi']);

        return match ($v) {
            1 => ['title_top' => $this->land ? 0.44 : 0.52, 'text_width' => $this->land ? 0.55 : 0.78],
            2 => ['title_top' => 0.18],
            default => ['title_top' => 0.42],
        };
    }

    private function halftone(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $step = 6.2;
        for ($y = $step / 2; $y < $h; $y += $step) {
            for ($x = $step / 2; $x < $w; $x += $step) {
                $f = match ($v) {
                    1 => (($x / $w) * 0.9 + ($y / $h) * 1.1 - 0.95) / 1.05,
                    2 => ($x / $w) * 1.2 - ($y / $h) * 0.6 - 0.2,
                    default => (($y / $h) - 0.55) * 2.2,
                };
                if ($f > 0.05) {
                    $this->circle($x, $y, min(1, $f) ** 1.2 * $step * 0.46, $p['c2']);
                }
            }
        }
        $this->rect(0, 0, $w, 3, $p['hi']);

        return match ($v) {
            2 => ['title_top' => 0.55],
            default => ['title_top' => 0.2, 'text_width' => $this->land ? 0.55 : 0.72, 'meta_card' => true, 'meta_tone' => 'dark'],
        };
    }

    private function bars(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if ($v === 2) { // spectrum stripes on the left
            $band = $w * ($this->land ? 0.26 : 0.3);
            $shades = [$p['c5'], $p['c4'], $p['c3'], $p['hi'], $p['c2'], $p['c1'], $this->dark ? $p['c2'] : $this->c['accent_deep']];
            foreach ($shades as $i => $color) {
                $this->rect($i * $band / 7, 0, $band / 7 + 0.05, $h, $color);
            }
            $left = ($band + 12) / $w;

            return ['top_left_x' => $left, 'title_top' => 0.32, 'text_left' => $left, 'text_width' => 1 - $left - 0.08,
                'title_size' => 30, 'meta_left' => $left, 'meta_width' => 1 - $left - 0.08, 'meta_cols' => 2];
        }
        if ($v === 3) { // fine pinstripes on the right
            for ($i = 0; $i < 26; $i++) {
                $this->rect($w * 0.62 + $i * $w * 0.016, 0, $i % 6 === 0 ? 1.4 : 0.4, $h, $i % 6 === 0 ? $p['hi'] : $p['line'], 0.25 + 0.03 * $i);
            }
            $this->rect($w * 0.62 - 6, $h * 0.2, 2.4, $h * 0.25, $p['c2']);

            return ['title_top' => 0.28, 'text_width' => 0.5, 'meta_width' => 0.5, 'meta_cols' => 2];
        }
        $bw = $w * 0.065;
        for ($i = 0; $i < 7; $i++) { // rising bar chart, bottom-right
            $bh = $h * (0.1 + 0.075 * $i);
            $this->bands($w * 0.46 + $i * ($bw + 2.2), $h - $bh, $bw, $bh, $p['c3'], $i === 6 ? $p['hi'] : $p['c1'], 6, 'vertical');
        }
        $this->stroke(sprintf('M %s %s L %s %s', $this->n($w * 0.42), $this->n($h * 0.9), $this->n($w * 0.98), $this->n($h * 0.4)), $p['hi'], 0.8);

        return ['title_top' => 0.2, 'meta_width' => 0.36, 'meta_cols' => 1, 'meta_bottom' => 20];
    }

    private function blocks(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if ($v === 1) {
            $g = 2.5;
            $top = $h * ($this->land ? 0.5 : 0.46);
            $this->rect(0, 0, $w * 0.58, $top * 0.66, $p['c2']);
            $this->rect($w * 0.58 + $g, 0, $w * 0.42 - $g, $top * 0.4, $p['c1']);
            $this->rect($w * 0.58 + $g, $top * 0.4 + $g, $w * 0.18, $top * 0.26 - $g, $p['hi']);
            $this->rect($w * 0.76 + 2 * $g, $top * 0.4 + $g, $w * 0.24 - 2 * $g, $top * 0.6 - $g, $p['c4']);
            $this->circle($w * 0.88, $top * 0.7, min($w * 0.08, $top * 0.18), $p['c2']);
            $this->rect(0, $top * 0.66 + $g, $w * 0.3, $top * 0.34 - $g, $p['c1']);
            $this->rect($w * 0.3 + $g, $top * 0.66 + $g, $w * 0.46 - $g, $top * 0.34 - $g, $p['c5']);

            return ['top_left' => 'light', 'top_right' => 'light', 'title_top' => $this->land ? 0.56 : 0.53];
        }
        $s = $w * 0.05;
        for ($r = 0; $r < 9; $r++) {
            for ($c = 0; $c < 9; $c++) {
                $f = 1 - ($r + $c) / 10;
                if ($this->rand(0, 1) > $f) {
                    continue;
                }
                $x = $v === 2 ? $w - ($c + 1) * $s : $c * $s;
                $y = $v === 2 ? $h * 0.1 + $r * $s : $h - ($r + 1) * $s;
                $pick = $this->rand(0, 1);
                $this->rect($x + 0.6, $y + 0.6, $s - 1.2, $s - 1.2, $pick > 0.9 ? $p['hi'] : ($pick > 0.5 ? $p['c2'] : $p['c4']), 0.5 + $f * 0.5);
            }
        }

        return $v === 2 ? ['title_top' => 0.56] : ['title_top' => 0.2, 'meta_left' => 0.5, 'meta_width' => 0.42, 'meta_cols' => 2];
    }

    private function mosaic(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $cols = 6;
        $size = $w * ($this->land ? 0.085 : 0.12);
        $rows = (int) ceil(($h * ($this->land ? 0.5 : 0.36)) / $size);
        $set = [$p['c2'], $p['c1'], $p['c3'], $p['hi'], $p['c4'], $p['c5']];
        for ($r = 0; $r < $rows; $r++) {
            for ($col = 0; $col < $cols; $col++) {
                $density = ($col / ($cols - 1)) * 0.75 + (1 - $r / max(1, $rows - 1)) * 0.65;
                $x = $v === 2 ? ($cols - 1 - $col) * $size : $w - $cols * $size + $col * $size;
                $y = $v === 1 ? $h * 0.115 + $r * $size : $h - ($r + 1) * $size;
                foreach ([0, 1] as $half) {
                    if ($this->rand(0, 1) > $density - 0.15) {
                        continue;
                    }
                    $color = $set[(int) $this->rand(0, count($set) - 0.01)];
                    $flip = ($r + $col) % 2 === 0;
                    $pts = $half === 0
                        ? ($flip ? [[$x, $y], [$x + $size, $y], [$x, $y + $size]] : [[$x, $y], [$x + $size, $y], [$x + $size, $y + $size]])
                        : ($flip ? [[$x + $size, $y], [$x + $size, $y + $size], [$x, $y + $size]] : [[$x, $y], [$x + $size, $y + $size], [$x, $y + $size]]);
                    $this->poly($pts, $color);
                }
            }
        }

        return match ($v) {
            1 => ['title_top' => $this->land ? 0.6 : 0.54, 'text_width' => $this->land ? 0.48 : 0.8],
            2 => ['title_top' => 0.2, 'text_width' => 0.8, 'meta_left' => 0.52, 'meta_width' => 0.4, 'meta_cols' => 2, 'meta_bottom' => 14],
            default => ['title_top' => 0.2, 'meta_width' => 0.3, 'meta_cols' => 1, 'meta_bottom' => 14],
        };
    }

    private function prism(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $corner = function (bool $bottom) use ($w, $h, $p) {
            $y = fn ($f) => $bottom ? $h * $f : $h * (1 - $f);
            $e = $bottom ? $h : 0;
            $this->poly([[$w, $y(0.4)], [$w, $e], [$w * 0.46, $e]], $p['c1']);
            $this->poly([[$w, $y(0.6)], [$w, $e], [$w * 0.64, $e]], $p['c2']);
            $this->poly([[$w, $y(0.8)], [$w, $e], [$w * 0.84, $e]], $p['hi']);
            $this->poly([[$w * 0.46, $e], [$w * 0.53, $y(0.93)], [$w * 0.64, $e]], $p['c3'], 0.9);
        };
        if ($v !== 2) {
            $this->rect(0, 0, $w, 3.2, $p['c2']);
            $corner(true);
        }
        if ($v !== 1) {
            $corner(false);
        }

        return match ($v) {
            1 => ['title_top' => 0.2, 'meta_width' => $this->land ? 0.3 : 0.36, 'meta_cols' => 2],
            2 => ['title_top' => 0.5, 'top_right' => 'light'],
            default => ['title_top' => 0.42, 'text_width' => 0.56, 'meta_width' => 0.36, 'meta_cols' => 2, 'top_right' => 'light'],
        };
    }

    private function diagonal(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if ($v === 2) {
            $this->poly([[0, 0], [$w, 0], [$w, $h * 0.22], [0, $h * 0.4]], $p['c1']);
            $this->poly([[0, $h * 0.4], [$w, $h * 0.22], [$w, $h * 0.27], [0, $h * 0.45]], $p['c2']);
            $this->poly([[0, $h * 0.47], [$w, $h * 0.29], [$w, $h * 0.3], [0, $h * 0.48]], $p['hi']);

            return ['top_left' => 'light', 'top_right' => 'light', 'title_top' => 0.54];
        }
        $steep = $v === 3 ? 0.35 : 0.2;
        $this->poly([[0, $h * 0.72], [$w, $h * (0.72 - $steep)], [$w, $h], [0, $h]], $p['c1']);
        $this->poly([[0, $h * 0.66], [$w, $h * (0.66 - $steep)], [$w, $h * (0.72 - $steep)], [0, $h * 0.72]], $p['c2']);
        $this->poly([[0, $h * 0.635], [$w, $h * (0.635 - $steep)], [$w, $h * (0.645 - $steep)], [0, $h * 0.645]], $p['hi']);
        $this->poly([[0, $h * 0.87], [$w, $h * (0.87 - $steep * 0.6)], [$w, $h], [0, $h]], $p['c3'], 0.55);

        return ['title_top' => 0.15, 'meta_tone' => 'light', 'text_width' => $v === 3 ? 0.5 : ($this->land ? 0.55 : 0.72)];
    }

    private function ribbon(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $band = fn ($yl, $yr, $t, $color) => $this->poly([[0, $yl], [$w, $yr], [$w, $yr + $t], [0, $yl + $t]], $color);
        if ($v === 2) {
            $band($h * 0.36, $h * 0.12, $h * 0.08, $p['c2']);
            $band($h * 0.1, $h * 0.42, $h * 0.05, $p['c1']);
            $band($h * 0.48, $h * 0.22, $h * 0.006, $p['hi']);

            return ['title_top' => 0.58, 'text_width' => 0.82];
        }
        if ($v === 3) {
            foreach ([$p['c4'], $p['c3'], $p['c2'], $p['hi'], $p['c1']] as $i => $color) {
                $band($h * (0.86 - $i * 0.035), $h * (0.6 - $i * 0.035), $h * 0.012, $color);
            }

            return ['title_top' => 0.2, 'meta_bottom' => 8, 'meta_width' => 0.4, 'meta_cols' => 2];
        }
        $band($h * 0.4, $h * 0.15, $h * 0.1, $p['c2']);
        $band($h * 0.5, $h * 0.25, $h * 0.03, $p['c1']);
        $band($h * 0.555, $h * 0.305, $h * 0.006, $p['hi']);
        $band($h * 0.35, $h * 0.1, $h * 0.004, $p['c3']);

        return ['title_top' => 0.6, 'text_width' => $this->land ? 0.6 : 0.82, 'title_size' => $this->land ? 30 : 34];
    }

    private function arc(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $base = max($w, $h);
        if ($v === 1) {
            foreach ([[1.05, 0.3], [0.82, 0.35], [0.6, 0.45]] as [$r, $op]) {
                $this->circle($w, $h, $base * $r, $p['c4'], $op);
            }
            $this->circle($w, $h, $base * 0.36, $p['hi'], 0.95);

            return ['title_top' => 0.22, 'text_width' => $this->land ? 0.6 : 0.74, 'meta_width' => 0.42, 'meta_cols' => 2];
        }
        if ($v === 2) {
            foreach ([[0.62, 'c4'], [0.48, 'c3'], [0.34, 'c2'], [0.18, 'hi']] as [$r, $key]) {
                $this->circle($w, 0, $w * $r, $p[$key]);
            }

            return ['title_top' => 0.52, 'top_right' => 'light'];
        }
        $this->circle($w / 2, $h * 1.05, $w * 0.62, $p['c4']);
        $this->circle($w / 2, $h * 1.05, $w * 0.46, $p['c2']);
        $this->ring($w / 2, $h * 1.05, $w * 0.54, $p['hi'], 0.8);

        return ['title_top' => 0.18, 'align' => 'center', 'text_left' => 0.12, 'text_width' => 0.76, 'meta_tone' => 'light',
            'meta_left' => 0.25, 'meta_width' => 0.5, 'meta_cols' => 2, 'meta_bottom' => 14];
    }

    private function duotone(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $other = $this->dark ? '#FFFFFF' : $p['c1'];
        $onOther = $this->dark ? 'dark' : 'light';
        if ($v === 2) {
            $this->rect($w * 0.6, 0, $w * 0.4, $h, $other);
            $this->circle($w * 0.6, $h * 0.42, $w * 0.16, $p['c2']);
            $this->circle($w * 0.73, $h * 0.42 + $w * 0.14, $w * 0.04, $p['hi']);

            return ['title_top' => 0.24, 'text_width' => 0.4, 'title_size' => 28, 'meta_width' => 0.46, 'meta_cols' => 2, 'top_right' => $onOther];
        }
        if ($v === 3) {
            $this->poly([[0, $h * 0.62], [$w, $h * 0.38], [$w, $h], [0, $h]], $other);
            $this->circle($w * 0.78, $h * 0.43, $w * 0.09, $p['c2']);
            $this->circle($w * 0.66, $h * 0.5, $w * 0.025, $p['hi']);

            return ['title_top' => 0.2, 'meta_tone' => $onOther, 'text_width' => 0.56];
        }
        $split = $h * 0.56;
        $this->rect(0, 0, $w, $split, $other);
        $r = min($w * 0.2, $h * 0.2);
        $this->circle($w * 0.8, $split, $r, $p['c2']);
        $this->circle($w * 0.8 - $r * 1.05, $split + $r * 0.75, $r * 0.28, $p['hi']);
        $this->ring($w * 0.8, $split, $r * 1.35, $p['c3'], 0.4, 0.6);

        return ['top_left' => $onOther, 'top_right' => $onOther, 'title_tone' => $onOther,
            'title_top' => $this->land ? 0.2 : 0.22, 'text_width' => $this->land ? 0.44 : 0.54];
    }

    private function split(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        $panel = $this->dark ? Palette::mix($this->c['accent'], '#FFFFFF', 0.9) : $p['c1'];
        $panelText = $this->dark ? 'dark' : 'light';
        $pageText = $this->dark ? 'light' : 'dark';
        if ($v === 2) {
            $px = $w * 0.62;
            $this->rect($px, 0, $w - $px, $h, $panel);
            $this->circle($px + ($w - $px) * 0.5, $h * 0.3, ($w - $px) * 0.32, $p['c2'], 0.5);
            $this->circle($px + ($w - $px) * 0.75, $h * 0.42, ($w - $px) * 0.14, $p['hi']);
            $this->rect($px - 2.2, 0, 2.2, $h, $p['c2']);

            return ['top_right' => $panelText, 'title_top' => 0.32, 'text_width' => 0.5, 'title_size' => 28, 'meta_width' => 0.5, 'meta_cols' => 2];
        }
        if ($v === 3) {
            $this->rect(0, $h * 0.7, $w, $h * 0.3, $panel);
            $this->rect(0, $h * 0.7 - 2, $w * 0.35, 2, $p['hi']);
            $this->circle($w * 0.85, $h * 0.7, $w * 0.08, $p['c2']);

            return ['title_top' => 0.22, 'meta_tone' => $panelText, 'meta_width' => 0.66];
        }
        $pw = $w * ($this->land ? 0.36 : 0.4);
        $this->rect(0, 0, $pw, $h, $panel);
        $this->circle($pw * 0.5, $h * 0.74, $pw * 0.36, $p['c2'], 0.35);
        $this->circle($pw * 0.24, $h * 0.86, $pw * 0.18, $p['hi'], 0.55);
        $this->rect($pw, 0, 2.2, $h, $p['c2']);
        $left = ($pw + 10) / $w;

        return ['top_left' => $panelText, 'top_right' => $pageText, 'title_top' => 0.3, 'text_left' => $left,
            'text_width' => 1 - $left - 0.09, 'title_size' => 28, 'meta_left' => $left, 'meta_width' => 1 - $left - 0.09, 'meta_cols' => 2];
    }

    private function frame(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if (! $this->dark) {
            $this->rect(0, 0, $w, $h, Palette::mix($this->c['accent'], '#FFFDF8', 0.95));
        }
        if ($v === 1) {
            $this->rectStroke(9, 9, $w - 18, $h - 18, $p['c1'], 0.8);
            $this->rectStroke(12, 12, $w - 24, $h - 24, $p['c1'], 0.25);
            foreach ([[$w / 2, 12], [$w / 2, $h - 12]] as [$x, $y]) {
                $this->poly([[$x, $y - 3.2], [$x + 3.2, $y], [$x, $y + 3.2], [$x - 3.2, $y]], $p['c2']);
            }
        } elseif ($v === 2) {
            $l = $w * 0.14;
            foreach ([[10, 10, 1, 1], [$w - 10, 10, -1, 1], [10, $h - 10, 1, -1], [$w - 10, $h - 10, -1, -1]] as [$x, $y, $sx, $sy]) {
                $this->stroke(sprintf('M %s %s L %s %s L %s %s', $this->n($x), $this->n($y + $sy * $l), $this->n($x), $this->n($y), $this->n($x + $sx * $l), $this->n($y)), $p['c2'], 1.4);
            }
        } else {
            $this->rectStroke(14, 14, $w - 28, $h - 28, $p['c2'], 1.6);
            $this->rect(14, $h * 0.36, 8, $h * 0.18, $p['hi']);
        }
        $this->rect($w / 2 - 14, $h * ($this->land ? 0.36 : 0.4) - 7, 28, 0.6, $p['hi']);

        return ['align' => 'center', 'title_top' => $this->land ? 0.36 : 0.4, 'text_left' => 0.14, 'text_width' => 0.72,
            'meta_left' => 0.14, 'meta_width' => 0.72, 'rule' => false, 'meta_bottom' => 24];
    }

    private function numeral(int $v): array
    {
        [$w, $h, $p] = [$this->w, $this->h, $this->p];
        if ($v === 1) {
            $this->rect(0, 0, 3.2, $h, $p['c2']);
            $this->rect($w * 0.08, $h * 0.62, $w * 0.84, 0.5, $p['c1']);
            $this->circle($w * 0.9, $h * 0.62, 2.2, $p['hi']);
        } elseif ($v === 2) {
            $this->rect($w * 0.08, $h * 0.14, 1, $h * 0.72, $p['c2']);
            $this->rect($w * 0.08 - 1.5, $h * 0.3, 4, 18, $p['hi']);
        } else {
            $this->rectStroke($w * 0.5, $h * 0.6, $w * 0.42, $h * 0.3, $p['c2'], 0.8);
            $this->rect($w * 0.5, $h * 0.6, $w * 0.12, 1.6, $p['hi']);
        }

        return ['title_top' => 0.2, 'text_left' => $v === 2 ? 0.13 : null, 'text_width' => $this->land ? 0.6 : 0.78, 'meta_width' => 0.44, 'meta_cols' => 2];
    }


    // ===================================================== ported archetypes
    // Geometry follows the reference generator's 800 x 1131 grid, scaled to the page.
    // Colours: a1 darkest ... a4 lightest, as in the reference palettes.

    private function overlay(int $v): array
    {
        $a = $this->arch();
        $this->path($this->g('M0,700 C250,600 550,850 800,680 L800,1131 L0,1131 Z'), $a[1]);
        $this->path($this->g('M0,820 C300,720 500,960 800,800 L800,1131 L0,1131 Z'), $a[2], 0.85);
        $this->path($this->g('M0,940 C280,880 560,1040 800,920 L800,1131 L0,1131 Z'), $a[3], 0.7);

        return ['title_top' => 0.24, 'text_width' => 0.72, 'meta_card' => true, 'meta_tone' => 'dark', 'meta_width' => 0.6];
    }

    private function splitdiag(int $v): array
    {
        $a = $this->arch();
        $this->poly($this->pts('360,0 800,0 800,1131 140,1131'), $a[0]);
        $this->poly($this->pts('430,0 520,0 300,1131 210,1131'), $a[2], 0.9);
        $this->poly($this->pts('520,0 560,0 340,1131 300,1131'), $a[3]);

        return ['title_top' => 0.22, 'text_width' => 0.25, 'title_size' => 22, 'meta_width' => 0.2, 'meta_cols' => 1,
            'top_right' => 'light'];
    }

    private function cityscape(int $v): array
    {
        $a = $this->arch();
        $this->rect(...$this->box(0, 650, 800, 481), fill: $a[0]);
        foreach ([[60, 540, 110, $a[1], null], [200, 470, 130, $a[2], null], [360, 580, 100, $a[1], null], [490, 430, 150, $a[2], 0.85], [660, 520, 90, $a[3], null]] as [$x, $y, $bw, $fill, $op]) {
            $this->rect(...$this->box($x, $y, $bw, 1131 - $y), fill: $fill, opacity: $op);
        }

        return ['title_top' => 0.16, 'meta_card' => true, 'meta_tone' => 'dark', 'meta_width' => 0.6, 'meta_cols' => 2];
    }

    private function dotgrid(int $v): array
    {
        $a = $this->arch();
        for ($x = 0; $x < 9; $x++) {
            for ($y = 0; $y < 12; $y++) {
                [$cx, $cy] = $this->xy(520 + $x * 28, 80 + $y * 28);
                $this->circle($cx, $cy, 4 * $this->w / 800, $a[2], 0.5);
            }
        }
        [$cx, $cy] = $this->xy(680, 950);
        $this->circle($cx, $cy, 260 * $this->w / 800, $a[1]);
        $this->circle($cx, $cy, 180 * $this->w / 800, $a[3], 0.6);

        return ['title_top' => 0.36, 'text_width' => 0.56, 'meta_width' => 0.4, 'meta_cols' => 2];
    }

    private function geoblocks(int $v): array
    {
        $a = $this->arch();
        $this->rect(...$this->box(480, 0, 320, 320), fill: $a[1]);
        $this->rect(...$this->box(480, 320, 160, 160), fill: $a[3]);
        $this->rect(...$this->box(640, 480, 160, 651), fill: $a[0]);
        $this->rect(...$this->box(320, 971, 320, 160), fill: $a[2]);

        return ['title_top' => 0.42, 'text_width' => 0.66, 'top_right' => 'light', 'meta_width' => 0.36, 'meta_cols' => 2, 'meta_bottom' => 40];
    }

    private function minframe(int $v): array
    {
        $a = $this->arch();
        $this->rect(0, 0, $this->w, $this->h, $this->dark ? $this->p['bg'] : $a[0]);
        $this->rectStroke(...array_merge($this->box(45, 45, 710, 1041), [$a[3], 4 * $this->w / 800]));
        $this->poly($this->pts('800,750 800,1131 450,1131'), $a[2], 0.8);

        return ['top_left' => 'light', 'top_right' => 'light', 'title_tone' => 'light', 'meta_tone' => 'light',
            'title_top' => 0.34, 'text_left' => 0.12, 'text_width' => 0.7, 'meta_left' => 0.12, 'meta_width' => 0.5, 'meta_cols' => 2, 'meta_bottom' => 22];
    }

    private function hexaccent(int $v): array
    {
        $a = $this->arch();
        $this->outline($this->pts('620,120 740,190 740,330 620,400 500,330 500,190'), $a[2], 6 * $this->w / 800);
        $this->poly($this->pts('500,330 620,400 620,540 500,610 380,540 380,400'), $a[3], 0.25);
        $this->outline($this->pts('500,330 620,400 620,540 500,610 380,540 380,400'), $a[1], 4 * $this->w / 800);
        $this->rect(...$this->box(0, 1020, 800, 111), fill: $a[0]);

        return ['title_top' => 0.6, 'text_width' => 0.72, 'meta_tone' => 'light', 'meta_bottom' => 5];
    }

    private function curved(int $v): array
    {
        $a = $this->arch();
        $this->path($this->g('M-50,200 Q400,450 850,150 L850,360 Q400,660 -50,410 Z'), $a[1]);
        $this->path($this->g('M-50,340 Q400,590 850,290 L850,430 Q400,730 -50,480 Z'), $a[3], 0.85);

        return ['title_top' => 0.68, 'text_width' => 0.78, 'title_size' => $this->land ? 30 : 34, 'meta_bottom' => 12];
    }

    private function sidebar(int $v): array
    {
        $a = $this->arch();
        $this->rect(...$this->box(0, 0, 70, 1131), fill: $a[0]);
        $this->rect(...$this->box(70, 0, 28, 1131), fill: $a[2]);
        $this->rect(...$this->box(98, 0, 12, 1131), fill: $a[3]);
        [$cx, $cy] = $this->xy(650, 220);
        $this->circle($cx, $cy, 140 * $this->w / 800, $a[1], 0.15);

        return ['top_left_x' => 0.19, 'title_top' => 0.32, 'text_left' => 0.19, 'text_width' => 0.7,
            'meta_left' => 0.19, 'meta_width' => 0.72, 'meta_cols' => 2];
    }

    private function bracket(int $v): array
    {
        $a = $this->arch();
        $sw = 18 * $this->w / 800;
        $this->stroke($this->g('M550,70 L730,70 L730,250'), $a[1], $sw);
        $this->stroke($this->g('M70,880 L70,1060 L250,1060'), $a[2], $sw);
        $this->poly($this->pts('480,1131 800,811 800,1131'), $a[0]);

        return ['title_top' => 0.34, 'text_width' => 0.7, 'meta_left' => 0.16, 'meta_width' => 0.5, 'meta_cols' => 2, 'meta_bottom' => 36];
    }

    /** Four colours darkest to lightest, matching the reference palette order. */
    private function arch(): array
    {
        if ($this->dark) {
            return [Palette::mix($this->c['accent'], $this->p['bg'], 0.55), $this->c['accent_deep'] === $this->p['bg'] ? $this->c['accent'] : Palette::mix($this->c['accent'], $this->p['bg'], 0.25),
                $this->c['accent'], $this->c['secondary']];
        }

        return [$this->c['accent_dark'], $this->c['accent_deep'], $this->c['accent'], $this->c['secondary']];
    }

    private function xy(float $x, float $y): array
    {
        return [$x * $this->w / 800, $y * $this->h / 1131];
    }

    private function box(float $x, float $y, float $bw, float $bh): array
    {
        return [$x * $this->w / 800, $y * $this->h / 1131, $bw * $this->w / 800, $bh * $this->h / 1131];
    }

    private function pts(string $list): array
    {
        return array_map(function ($pair) {
            [$x, $y] = array_map('floatval', explode(',', $pair));

            return $this->xy($x, $y);
        }, preg_split('/\s+/', trim($list)));
    }

    /** Rescale an SVG path written on the 800 x 1131 grid (absolute commands only). */
    private function g(string $d): string
    {
        return preg_replace_callback('/(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/', function ($m) {
            [$x, $y] = $this->xy((float) $m[1], (float) $m[2]);

            return $this->n($x).','.$this->n($y);
        }, $d);
    }

    // =================================================================== helpers

    /** Deterministic pseudo-random number, so every cover is identical on each render. */
    private function rand(float $min, float $max): float
    {
        $this->seed = ($this->seed * 1103515245 + 12345) & 0x7FFFFFFF;

        return $min + ($this->seed / 0x7FFFFFFF) * ($max - $min);
    }

    /** Gradient substitute: stepped bands from one colour to another. */
    private function bands(float $x, float $y, float $w, float $h, string $from, string $to, int $steps, string $dir): void
    {
        for ($i = 0; $i < $steps; $i++) {
            $color = Palette::mix($from, $to, $i / max(1, $steps - 1));
            if ($dir === 'vertical') {
                $this->rect($x, $y + $h * $i / $steps, $w, $h / $steps + 0.08, $color);
            } else {
                $this->rect($x + $w * $i / $steps, $y, $w / $steps + 0.08, $h, $color);
            }
        }
    }

    private function n(float $v): string
    {
        return rtrim(rtrim(number_format($v, 2, '.', ''), '0'), '.');
    }

    private function op(?float $opacity, string $attr = 'fill-opacity'): string
    {
        return $opacity !== null && $opacity < 1 ? ' '.$attr.'="'.$this->n(max(0, $opacity)).'"' : '';
    }

    private function rect(float $x, float $y, float $w, float $h, string $fill, ?float $opacity = null): void
    {
        $this->parts[] = sprintf('<rect x="%s" y="%s" width="%s" height="%s" fill="%s"%s/>',
            $this->n($x), $this->n($y), $this->n($w), $this->n($h), $fill, $this->op($opacity));
    }

    private function rectStroke(float $x, float $y, float $w, float $h, string $stroke, float $width): void
    {
        $this->parts[] = sprintf('<rect x="%s" y="%s" width="%s" height="%s" fill="none" stroke="%s" stroke-width="%s"/>',
            $this->n($x), $this->n($y), $this->n($w), $this->n($h), $stroke, $this->n($width));
    }

    private function circle(float $cx, float $cy, float $r, string $fill, ?float $opacity = null): void
    {
        $this->parts[] = sprintf('<circle cx="%s" cy="%s" r="%s" fill="%s"%s/>',
            $this->n($cx), $this->n($cy), $this->n($r), $fill, $this->op($opacity));
    }

    private function ring(float $cx, float $cy, float $r, string $stroke, float $width, float $opacity = 1): void
    {
        $this->parts[] = sprintf('<circle cx="%s" cy="%s" r="%s" fill="none" stroke="%s" stroke-width="%s"%s/>',
            $this->n($cx), $this->n($cy), $this->n($r), $stroke, $this->n($width), $this->op($opacity, 'stroke-opacity'));
    }

    private function poly(array $points, string $fill, ?float $opacity = null): void
    {
        $pts = implode(' ', array_map(fn ($pt) => $this->n($pt[0]).','.$this->n($pt[1]), $points));
        $this->parts[] = sprintf('<polygon points="%s" fill="%s"%s/>', $pts, $fill, $this->op($opacity));
    }

    private function outline(array $points, string $stroke, float $width, float $opacity = 1): void
    {
        $pts = implode(' ', array_map(fn ($pt) => $this->n($pt[0]).','.$this->n($pt[1]), $points));
        $this->parts[] = sprintf('<polygon points="%s" fill="none" stroke="%s" stroke-width="%s"%s/>', $pts, $stroke, $this->n($width), $this->op($opacity, 'stroke-opacity'));
    }

    private function path(string $d, string $fill, ?float $opacity = null): void
    {
        $this->parts[] = sprintf('<path d="%s" fill="%s"%s/>', $d, $fill, $this->op($opacity));
    }

    private function stroke(string $d, string $color, float $width, float $opacity = 1): void
    {
        $this->parts[] = sprintf('<path d="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linecap="round"%s/>',
            $d, $color, $this->n($width), $this->op($opacity, 'stroke-opacity'));
    }
}
