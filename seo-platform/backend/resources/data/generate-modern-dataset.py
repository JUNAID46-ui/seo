#!/usr/bin/env python3
"""Generate the modern design dataset: backend/resources/data/templates-modern-5800.jsonl

Replicates App\\Support\\TemplateVariants::all() exactly (same cover
catalogue order, palette order, typography order and template cycling),
so the file contains the same 6,320 combinations the app generates:

    158 covers x 10 named palettes x 4 typography options = 6,320 records

Differences from the generated variants (deliberate, documented):
  - id is "mod-0001".."mod-6320" (imported records keep their own id;
    generated variants use "tpl-0001".."tpl-6320").
  - each record carries a category, cycled proposal / report / seo /
    social_media, so the dataset is usable per report type.
  - design_tokens records the palette set, cover family/tone/variant and
    the source images.

Honesty note (also in README): these are GENERATED modern design
combinations built from the app's own design system + Johna's brief
(2026-11-29: "Dataset tum le lo, tumhare paas itni info ha" — he will
not send a dataset file). They are not 5,800 hand-designed templates
sent by a client, and no Canva or other platform's templates were
copied. The 158 covers are the tool's own covers; the 10 palettes are
the named palettes in Johna's design reference images:
  Professional_PDF_Design_Library.jpg,
  Professional_PDF_Design_Showcase.jpg,
  100_Modern_PDF_Cover_Templates_Grid.png

Reproduce / regenerate:
    python3 backend/resources/data/generate-modern-dataset.py
Import:
    php artisan templates:import backend/resources/data/templates-modern-5800.jsonl
The artisan command `php artisan templates:generate` writes the same
6,320 combinations (with tpl- ids) — the counts must agree.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "templates-modern-5800.jsonl")

# CoverArt::FAMILIES, in catalogue order (23 motif families x light/dark x
# 3 variants = 138, + 10 archetypes x light/dark x 1 variant = 20 -> 158).
FAMILIES = [
    ("swoosh", "Swoosh curves"), ("skyline", "City skyline"), ("slabs", "Angled slabs"),
    ("chevron", "Chevrons"), ("fold", "Folded panels"), ("waves", "Waves"),
    ("lines", "Flow lines"), ("hex", "Hexagons"), ("network", "Network"),
    ("glow", "Glow orbs"), ("orbit", "Orbit rings"), ("halftone", "Halftone dots"),
    ("bars", "Rising bars"), ("blocks", "Colour blocks"), ("mosaic", "Mosaic"),
    ("prism", "Corner prisms"), ("diagonal", "Diagonal bands"), ("ribbon", "Ribbons"),
    ("arc", "Bold arcs"), ("duotone", "Duotone"), ("split", "Split panel"),
    ("frame", "Classic frame"), ("numeral", "Big year"),
    ("overlay", "Wave overlay"), ("splitdiag", "Diagonal split"),
    ("cityscape", "Cityscape bars"), ("dotgrid", "Dot grid modern"),
    ("geoblocks", "Geometric blocks"), ("minframe", "Minimal frame"),
    ("hexaccent", "Hexagon accent"), ("curved", "Curved ribbon"),
    ("sidebar", "Sidebar stripe"), ("bracket", "Corner bracket"),
]
SINGLE_VARIANT = {"overlay", "splitdiag", "cityscape", "dotgrid", "geoblocks",
                  "minframe", "hexaccent", "curved", "sidebar", "bracket"}
TONES = ["light", "dark"]
VARIANTS = [1, 2, 3]

# Palette::REFERENCE, in order (darkest to lightest, as supplied).
PALETTES = [
    ("corporate_blue", "Corporate Blue", ["#0B2545", "#134074", "#1D65B8", "#4EA8DE"]),
    ("elegant_navy", "Elegant Navy", ["#081426", "#102542", "#1C3F6E", "#3B6998"]),
    ("purple_dream", "Purple Dream", ["#2E1065", "#5B21B6", "#7C3AED", "#A78BFA"]),
    ("business_green", "Business Green", ["#14532D", "#15803D", "#22C55E", "#86EFAC"]),
    ("bold_orange", "Bold Orange", ["#7C2D12", "#C2410C", "#EA580C", "#FB923C"]),
    ("classic_red", "Classic Red", ["#7F1D1D", "#B91C1C", "#DC2626", "#F87171"]),
    ("minimal_gray", "Minimal Gray", ["#111827", "#374151", "#6B7280", "#D1D5DB"]),
    ("luxury_gold", "Luxury Gold", ["#451A03", "#92400E", "#D97706", "#FBBF24"]),
    ("fresh_teal", "Fresh Teal", ["#134E4A", "#0F766E", "#14B8A6", "#5EEAD4"]),
    ("creative_gradient", "Creative Gradient", ["#9D174D", "#7E22CE", "#2563EB", "#38BDF8"]),
]

# DocumentOptions::TYPOGRAPHY keys, in order.
TYPOGRAPHIES = ["Modern Sans", "Classic Serif", "Editorial Serif", "Geometric"]
# DocumentOptions::TEMPLATES keys, in order (cycled by global index).
TEMPLATES = ["atelier", "northstar", "monograph", "signal", "gridline", "canvas"]
# Dataset categories, cycled so the file is usable per report type.
CATEGORIES = ["proposal", "report", "seo", "social_media"]

SOURCE_IMAGES = [
    "Professional_PDF_Design_Library.jpg",
    "Professional_PDF_Design_Showcase.jpg",
    "100_Modern_PDF_Cover_Templates_Grid.png",
]

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
COVER_RE = re.compile(r"^[a-z]+-(light|dark)-[123]$")


def catalogue():
    """CoverArt::catalogue() — id, family, tone, variant, name."""
    out = []
    for family, name in FAMILIES:
        for tone in TONES:
            for v in ([1] if family in SINGLE_VARIANT else VARIANTS):
                out.append({
                    "id": f"{family}-{tone}-{v}",
                    "family": family, "tone": tone, "variant": v,
                    "name": f"{name} {tone} {v}",
                })
    return out


def validate(record):
    """Mirror of TemplateVariants::validateDatasetRecord()."""
    errors = []
    if not record.get("name") or not isinstance(record["name"], str):
        errors.append("name is required.")
    if record.get("category") not in CATEGORIES:
        errors.append("category is not a known document type.")
    if record.get("template_id") not in TEMPLATES:
        errors.append("template_id must be one of: " + ", ".join(TEMPLATES) + ".")
    if not record.get("cover_style") or not COVER_RE.match(record["cover_style"]):
        errors.append("cover_style is not a known cover style.")
    if not record.get("accent") or not HEX.match(record["accent"]):
        errors.append("accent must be a hex colour like #4568F5.")
    if record.get("secondary") and not HEX.match(record["secondary"]):
        errors.append("secondary must be a hex colour.")
    if record.get("typography") not in TYPOGRAPHIES:
        errors.append("typography must be one of: " + ", ".join(TYPOGRAPHIES) + ".")
    return errors


def main():
    covers = catalogue()
    assert len(covers) == 158, f"expected 158 covers, got {len(covers)}"
    records = []
    index = 0
    for cover in covers:
        for palette_id, palette_name, colors in PALETTES:
            for typography in TYPOGRAPHIES:
                template_id = TEMPLATES[index % len(TEMPLATES)]
                records.append({
                    "id": "mod-%04d" % (index + 1),
                    "name": "%s · %s · %s" % (cover["name"], palette_name, typography),
                    "category": CATEGORIES[index % len(CATEGORIES)],
                    "template_id": template_id,
                    "cover_style": cover["id"],
                    "accent": colors[2].upper(),
                    "secondary": colors[3].upper(),
                    "typography": typography,
                    "palette": palette_id,
                    "design_tokens": {
                        "palette_set": "modern",
                        "family": cover["family"],
                        "tone": cover["tone"],
                        "variant": cover["variant"],
                        "source_images": SOURCE_IMAGES,
                    },
                })
                index += 1

    assert len(records) == 158 * 10 * 4 == 6320, len(records)
    for i, r in enumerate(records):
        errs = validate(r)
        assert not errs, f"record {i + 1} invalid: {errs} — {r}"
    # Spot-checks against TemplateVariants::all() ordering.
    assert records[0]["name"] == "Swoosh curves light 1 · Corporate Blue · Modern Sans"
    assert records[0]["template_id"] == "atelier"
    assert records[6319]["name"] == "Corner bracket dark 1 · Creative Gradient · Geometric"
    assert records[6319]["template_id"] == TEMPLATES[6319 % 6]  # northstar
    assert len({r["cover_style"] for r in records}) == 158
    assert len({r["palette"] for r in records}) == 10
    assert len({r["typography"] for r in records}) == 4
    assert len({r["template_id"] for r in records}) == 6

    with open(OUT, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Wrote {len(records)} records to {OUT}")
    print("Formula: 158 covers × 10 palettes × 4 typography options = 6,320 variants")
    return 0


if __name__ == "__main__":
    sys.exit(main())
