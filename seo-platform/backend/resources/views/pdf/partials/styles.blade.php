@php
  $c = $colors; $p = $page;
  $hf = "'".$fonts['heading']."'"; $bf = "'".$fonts['body']."'";
  $serifHeading = in_array($fonts['heading'], ['Playfair Display', 'Libre Baskerville'], true);
@endphp
@foreach($font_faces as $face)
@font-face { font-family: '{{ $face['family'] }}'; src: url('{{ $face['src'] }}') format('truetype'); font-weight: {{ $face['weight'] }}; font-style: {{ $face['style'] }}; }
@endforeach

@page { margin: {{ $p['margin_top'] }}mm {{ $p['margin_side'] }}mm {{ $p['margin_bottom'] }}mm {{ $p['margin_side'] }}mm; }

* { box-sizing: border-box; }
body { margin: 0; padding: 0; }
body { font-family: {!! $bf !!}, 'DejaVu Sans', sans-serif; font-size: 9.6pt; line-height: 1.62; color: {{ $c['body'] }}; }
.sheet { position: relative; }
table { border-collapse: collapse; width: 100%; }
td, th { vertical-align: top; padding: 0; }
.right { text-align: right; }
.muted { color: {{ $c['muted'] }}; }
.small { font-size: 7.6pt; }
.strong { font-weight: 600; }
.newpage, .pagebreak { page-break-before: always; }
.kicker { font-size: 7pt; font-weight: 700; letter-spacing: 1.6pt; text-transform: uppercase; color: {{ $c['accent_text'] }}; }
h1, h2, h3 { font-family: {!! $hf !!}, 'DejaVu Sans', sans-serif; color: {{ $c['ink'] }}; font-weight: 700; margin: 0; }
p { margin: 0 0 3.4mm 0; }
strong { font-weight: 700; color: {{ $c['ink'] }}; }

/* ---------- Masthead (no cover) ---------- */
.masthead { border-bottom: 1pt solid {{ $c['line'] }}; padding-bottom: 7mm; margin-bottom: 9mm; }
.masthead-table td { vertical-align: middle; }
.masthead-logo { max-height: 11mm; max-width: 36mm; vertical-align: middle; margin-right: 3mm; }
.masthead-company { font-weight: 700; color: {{ $c['ink'] }}; font-size: 10pt; vertical-align: middle; }
.inv-brand { margin-bottom: 4mm; }
.invoice .data td { padding-top: 1.8mm; padding-bottom: 1.8mm; }
.inv-end { height: 4mm; font-size: 1pt; line-height: 1pt; }
.masthead-title { font-size: 26pt; line-height: 1.15; margin-top: 9mm; }
.lede { font-size: 11.5pt; color: {{ $c['muted'] }}; margin-top: 3mm; margin-bottom: 0; }

/* ---------- Cover (shared) ---------- */
.cover { position: absolute; overflow: hidden; background: {{ $c['paper'] }}; color: {{ $c['ink'] }}; }
.cover-inner { position: relative; }
.cover-top td { vertical-align: middle; }
.cover-logo { max-height: 14mm; max-width: 42mm; vertical-align: middle; margin-right: 4mm; }
.cover-company { font-weight: 700; font-size: 10pt; letter-spacing: 0.3pt; vertical-align: middle; }
.cover-category { font-size: 7pt; letter-spacing: 1.8pt; text-transform: uppercase; font-weight: 700; color: {{ $c['accent_text'] }}; }
.cover-kicker { font-size: 8pt; letter-spacing: 1.4pt; text-transform: uppercase; color: {{ $c['muted'] }}; margin-bottom: 5mm; }
.cover-title { font-size: {{ $p['orientation'] === 'landscape' ? 36 : 40 }}pt; line-height: 1.08; letter-spacing: -0.6pt; width: {{ $p['orientation'] === 'landscape' ? '70%' : '88%' }}; }
.cover-accent-rule { width: 18mm; height: 1.6mm; background: {{ $c['accent'] }}; margin: 8mm 0 7mm 0; }
.cover-subtitle { font-size: 12.5pt; line-height: 1.55; color: {{ $c['muted'] }}; width: {{ $p['orientation'] === 'landscape' ? '58%' : '78%' }}; margin: 0; }
.cover-meta { position: absolute; border-top: 0.8pt solid {{ $c['line'] }}; padding-top: 5mm; }
.cover-meta-table td { padding-right: 5mm; }
.cover-meta-label { font-size: 6.6pt; letter-spacing: 1.4pt; text-transform: uppercase; color: {{ $c['muted'] }}; margin-bottom: 1.2mm; }
.cover-meta-value { font-size: 9pt; font-weight: 600; color: {{ $c['ink'] }}; }

/* ---------- Contents ---------- */
.toc-title { font-size: 26pt; margin: 3mm 0 10mm 0; }
.toc-table td { border-bottom: 0.7pt solid {{ $c['line'] }}; padding: 3.8mm 0; vertical-align: middle; }
.toc-num { width: 14mm; font-size: 8pt; font-weight: 700; color: {{ $c['accent_text'] }}; letter-spacing: 1pt; }
.toc-name { font-size: 11.5pt; color: {{ $c['ink'] }}; font-family: {!! $hf !!}; }
.toc-fill { width: 10mm; }

/* ---------- Sections ---------- */
.section { margin-bottom: 9mm; }
.keep { page-break-inside: avoid; }
.section-head { margin-bottom: 6mm; padding-bottom: 4mm; border-bottom: 0.8pt solid {{ $c['line'] }}; page-break-after: avoid; }
.section-num { font-family: {!! $bf !!}; font-size: 9pt; font-weight: 700; color: {{ $c['accent_text'] }}; letter-spacing: 1pt; padding-right: 5mm; }
.section-title { font-size: 20pt; line-height: 1.2; }
.section-body h3 { font-size: 12pt; margin: 6mm 0 2.5mm 0; page-break-after: avoid; }

/* Lists (block based: Dompdf breaks pages more reliably outside tables) */
.list { margin: 0 0 4mm 0; }
.li { position: relative; padding: 0.9mm 0 0.9mm 6mm; }
.li-dot { position: absolute; left: 0; top: 2.9mm; width: 1.6mm; height: 1.6mm; background: {{ $c['accent'] }}; }
.li-num { position: absolute; left: 0; top: 0.9mm; font-weight: 700; color: {{ $c['accent_text'] }}; font-size: 8.6pt; }
.ordered .li { padding-left: 7mm; }

/* Quote */
.quote { margin: 5mm 0 6mm 0; padding: 5mm 8mm 4mm 14mm; position: relative; background: {{ $c['accent_tint'] }}; }
.quote-mark { position: absolute; left: 4mm; top: 0mm; font-size: 36pt; line-height: 1; color: {{ $c['accent'] }}; font-family: {!! $hf !!}; }
.quote-text { font-family: {!! $hf !!}; font-size: 12.5pt; line-height: 1.5; color: {{ $c['ink'] }}; margin-bottom: 2mm; }
.quote-cite { font-size: 7.6pt; letter-spacing: 1.2pt; text-transform: uppercase; color: {{ $c['muted'] }}; margin: 0; }

/* Data tables */
.data { margin: 2mm 0 6mm 0; font-size: 8.8pt; }
.data th { text-align: left; font-size: 6.8pt; letter-spacing: 1.2pt; text-transform: uppercase; font-weight: 700; color: {{ $c['ink'] }}; padding: 2.6mm 3mm; border-bottom: 1.2pt solid {{ $c['ink'] }}; }
.data td { padding: 2.6mm 3mm; border-bottom: 0.6pt solid {{ $c['line'] }}; }
.data .num { text-align: right; }
.data tr.odd td { background: #FAFBFC; }
.data tr { page-break-inside: avoid; }

/* KPI cards */
.kpis { margin: 2mm 0 3mm 0; }
.kpi { padding: 0 2.6mm 2.6mm 0; }
.kpi.last { padding-right: 0; }
.kpi-inner { background: {{ $c['accent_tint'] }}; border-top: 1.4mm solid {{ $c['accent'] }}; padding: 4mm 4mm 3.6mm 4mm; }
.kpi-value { font-family: {!! $hf !!}; font-size: 20pt; line-height: 1.1; font-weight: 700; color: {{ $c['ink'] }}; }
.kpi-label { font-size: 7.4pt; font-weight: 700; text-transform: uppercase; letter-spacing: 1pt; color: {{ $c['body'] }}; margin-top: 2mm; }
.kpi-note { font-size: 7.6pt; color: {{ $c['muted'] }}; margin-top: 1mm; line-height: 1.4; }

/* Charts (SVG shapes + HTML labels) */
.chart { margin: 3mm 0 6mm 0; padding: 5mm 5.2mm 4mm 5.2mm; border: 0.7pt solid {{ $c['line'] }}; page-break-inside: avoid; }
.chart-title { font-size: 7.4pt; font-weight: 700; letter-spacing: 1.2pt; text-transform: uppercase; color: {{ $c['ink'] }}; margin-bottom: 4mm; }
.chart-table td { padding: 0.9mm 0; vertical-align: middle; }
.chart-table tr.chart-row-end td { padding-bottom: 2mm; }
.chart-label { width: 28%; font-size: 8.4pt; padding-right: 3mm !important; }
.chart-track { width: 56%; }
.chart-rail { background: {{ $c['accent_tint'] }}; }
.chart-bar { background: {{ $c['accent'] }}; }
.chart-value { width: 16%; text-align: right; font-weight: 700; font-size: 8.4pt; color: {{ $c['ink'] }}; }
.plot { position: relative; }
.plot-img { position: absolute; top: 0; }
.plot-tick { position: absolute; left: 0; text-align: right; font-size: 6.6pt; line-height: 3.2mm; color: {{ $c['muted'] }}; }
.plot-value { position: absolute; text-align: center; font-size: 7pt; font-weight: 700; line-height: 3.6mm; color: {{ $c['ink'] }}; }
.plot-cats { margin-top: 1.6mm; table-layout: fixed; }
.plot-cats td { text-align: center; font-size: 7.4pt; color: {{ $c['body'] }}; padding: 0 0.5mm; line-height: 1.3; }
.plot-cats.dense td { font-size: 6.4pt; }
.chart-legend { margin-top: 3.5mm; font-size: 7.6pt; color: {{ $c['body'] }}; }
.legend-item { padding-right: 5mm; white-space: nowrap; }
.legend-dot { display: inline-block; width: 2.4mm; height: 2.4mm; border-radius: 1.2mm; margin-right: 1.5mm; vertical-align: -0.5mm; }
.pie-table td { vertical-align: middle; }
.donut-center { text-align: center; }
.donut-total { font-family: {!! $hf !!}; font-weight: 700; font-size: 15pt; line-height: 1.1; color: {{ $c['ink'] }}; }
.donut-caption { font-size: 6.4pt; margin-top: 0.6mm; letter-spacing: 1.2pt; text-transform: uppercase; color: {{ $c['muted'] }}; }
.legend-table td { padding: 1.6mm 0; border-bottom: 0.6pt solid {{ $c['line'] }}; font-size: 8.4pt; vertical-align: middle; }
.legend-swatch { width: 6mm; }
.legend-swatch span { display: block; width: 3mm; height: 3mm; border-radius: 0.8mm; }
.legend-value { text-align: right; color: {{ $c['body'] }}; padding-right: 3mm !important; }
.legend-pct { width: 13mm; text-align: right; font-weight: 700; color: {{ $c['ink'] }}; }
.progress-item { margin-bottom: 3.4mm; }
.progress-head td { font-size: 8.4pt; padding-bottom: 1.2mm; }
.progress-label { color: {{ $c['ink'] }}; font-weight: 600; }
.progress-value { text-align: right; font-weight: 700; color: {{ $c['ink'] }}; }
.progress-rail { height: 3mm; background: {{ $c['accent_tint'] }}; border-radius: 1.5mm; }
.progress-bar { height: 3mm; border-radius: 1.5mm; }
.gauge-table td { text-align: center; vertical-align: top; }
.cl { position: absolute; font-size: 6.8pt; line-height: 3.2mm; color: {{ $c['body'] }}; }
.cl-axis { color: {{ $c['muted'] }}; font-size: 6.4pt; }
.cl-cat { font-size: 7pt; color: {{ $c['body'] }}; }
.cl-val { font-weight: 700; color: {{ $c['ink'] }}; font-size: 7pt; }
.cl-inv { color: #FFFFFF; font-weight: 700; font-size: 7pt; }
.cl-big { font-family: {!! $hf !!}; font-weight: 700; font-size: 13pt; line-height: 5mm; color: {{ $c['ink'] }}; }
.cl-two { line-height: 3mm; font-size: 6.8pt; }
.cl-two b { color: inherit; font-weight: 700; }
.cl-inv.cl-two b, .cl-inv b { color: #FFFFFF; }
.map-table { margin-top: 3mm; }
.map-table td { width: 25%; }
.heatmap td, .heatmap th { padding: 2mm 2.4mm; }
.hm-label { font-weight: 600; color: {{ $c['ink'] }}; }
.hm-scale { margin-top: 2mm; font-size: 7pt; }
.hm-swatch { display: inline-block; width: 10mm; height: 2.4mm; vertical-align: -0.3mm; margin: 0 1mm; }
.gauge-box { position: relative; margin: 0 auto; }
.gauge-value { position: absolute; left: 0; width: 100%; top: 14mm; text-align: center; font-family: {!! $hf !!}; font-weight: 700; font-size: 14pt; line-height: 1; color: {{ $c['ink'] }}; }
.gauge-label { font-size: 7.6pt; color: {{ $c['body'] }}; margin-top: 1.6mm; }

/* Timeline */
.timeline { margin: 3mm 0 6mm 0; }
.timeline tr { page-break-inside: avoid; }
.tl-when { width: 24mm; font-size: 7.4pt; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8pt; color: {{ $c['accent_text'] }}; padding-top: 1.2mm !important; }
.tl-axis { width: 12mm; border-left: 0.8pt solid {{ $c['accent_soft'] }}; }
.tl-axis.last { border-left-color: transparent; }
.tl-dot { margin-left: -2mm; margin-top: 1.3mm; width: 3.6mm; height: 3.6mm; background: {{ $c['accent'] }}; border-radius: 1.8mm; }}; background: {{ $c['accent'] }}; border-radius: 3.2mm; }
.tl-body { padding-bottom: 5mm !important; }
.tl-title { font-weight: 700; color: {{ $c['ink'] }}; font-size: 10pt; }
.tl-detail { color: {{ $c['body'] }}; font-size: 8.8pt; margin-top: 0.8mm; }

/* Callouts */
.callout { margin: 4mm 0 6mm 0; padding: 4.6mm 6mm 1.4mm 6mm; border-left: 1.2mm solid {{ $c['accent'] }}; background: {{ $c['accent_tint'] }}; page-break-inside: avoid; }
.callout.tone-success { border-left-color: #16866A; background: #EEF7F3; }
.callout.tone-warning { border-left-color: #C47A2C; background: #FBF4EA; }
.callout-title { font-weight: 700; color: {{ $c['ink'] }}; font-size: 9.6pt; margin-bottom: 1.6mm; }
.callout p { margin-bottom: 3mm; }

/* ---------- Invoice ---------- */
.inv-head td { vertical-align: bottom; }
.inv-title { font-size: 21pt; margin-top: 1.5mm; font-family: {!! $bf !!}; }
.inv-due-label { font-size: 7pt; letter-spacing: 1.4pt; text-transform: uppercase; color: {{ $c['muted'] }}; }
.inv-due { font-family: {!! $bf !!}; font-size: 21pt; font-weight: 700; color: {{ $c['accent_text'] }}; line-height: 1.15; }
.inv-parties { margin: 5mm 0 4mm 0; border-top: 0.8pt solid {{ $c['line'] }}; border-bottom: 0.8pt solid {{ $c['line'] }}; }
.inv-parties > tr > td, .inv-parties td { padding: 3.2mm 5mm 3.2mm 0; }
.inv-parties td.inv-dates { width: 34%; padding-right: 0; }
.inv-date-row { font-size: 8.6pt; padding: 0.6mm 0; text-align: right; }
.inv-date-row .inv-label { float: left; padding-top: 0.6mm; }
.inv-label { font-size: 6.6pt; letter-spacing: 1.3pt; text-transform: uppercase; color: {{ $c['muted'] }}; font-weight: 700; }
.inv-party { font-weight: 700; color: {{ $c['ink'] }}; font-size: 10.5pt; margin-top: 1.5mm; }
.inv-address { font-size: 8.4pt; color: {{ $c['body'] }}; margin-top: 0.8mm; line-height: 1.45; }
.inv-item { font-weight: 600; color: {{ $c['ink'] }}; }
.inv-item-details { font-size: 7.8pt; color: {{ $c['muted'] }}; margin-top: 0.6mm; }
.inv-notes { font-size: 8.4pt; margin-top: 1.4mm; line-height: 1.55; }
.inv-summary { margin-top: 2mm; page-break-inside: avoid; }
.inv-side { float: left; width: 46%; font-size: 8.4pt; padding-top: 1mm; }
.inv-totals { float: right; width: 46%; }
.clear { clear: both; height: 0; font-size: 0; line-height: 0; }
.inv-totals td { padding: 1.15mm 0; font-size: 9pt; border-bottom: 0.6pt solid {{ $c['line'] }}; }
.inv-totals .num { text-align: right; }
.inv-totals .inv-total td { font-weight: 700; color: {{ $c['ink'] }}; border-bottom: 1.2pt solid {{ $c['ink'] }}; }
.inv-totals .inv-balance td { font-weight: 700; font-size: 11pt; color: {{ $c['on_accent'] }}; background: {{ $c['accent'] }}; padding: 2.4mm 3mm; border: 0; }
.inv-totals tr { page-break-inside: avoid; }
.stamp { display: inline-block; border: 1.4pt solid #16866A; color: #16866A; font-weight: 700; letter-spacing: 2pt; text-transform: uppercase; font-size: 9pt; padding: 1mm 4mm; margin-bottom: 3mm; }

/* ---------- Sign-off ---------- */
.signoff { margin-top: 10mm; page-break-inside: avoid; }
.signoff-title { font-size: 18pt; margin: 2mm 0 3mm 0; }
.signoff-table > tr > td, .signoff-table td { width: 50%; padding-right: 10mm; }
.sig-party { font-weight: 700; color: {{ $c['ink'] }}; margin-top: 6mm; }
.sig-line { border-bottom: 0.8pt solid {{ $c['ink'] }}; height: 16mm; margin-bottom: 3mm; }
.sig-fields td { width: 50%; font-size: 8.6pt; padding-right: 4mm; }

/* =====================================================================
   Template families
   ===================================================================== */

/* Atelier: warm editorial, generous whitespace */
.tpl-atelier .cover-title { font-weight: {{ $serifHeading ? 700 : 700 }}; }
.tpl-atelier .section-head { border-bottom: 0; padding-bottom: 0; }
.tpl-atelier .section-num { font-size: 21pt; font-family: {!! $hf !!}; color: {{ $c['accent_soft'] }}; letter-spacing: 0; font-weight: 400; }
.tpl-atelier .section-title { font-size: 21pt; }

/* Northstar: corporate, dark cover with accent band */
.tpl-northstar .cover { background: {{ $c['accent_dark'] }}; color: #FFFFFF; }
.tpl-northstar .deco-band { position: absolute; left: 0; top: 0; width: 9mm; background: {{ $c['accent'] }}; }
.tpl-northstar .cover-title, .tpl-northstar .cover-company, .tpl-northstar .cover-meta-value { color: #FFFFFF; }
.tpl-northstar .cover-subtitle, .tpl-northstar .cover-kicker, .tpl-northstar .cover-meta-label { color: #B9C2D3; }
.tpl-northstar .cover-category { color: #FFFFFF; }
.tpl-northstar .cover-meta { border-top-color: #3A4660; }
.tpl-northstar .section-head { border-bottom: 0; padding: 0 0 0 4mm; border-left: 1.4mm solid {{ $c['accent'] }}; }
.tpl-northstar .data th { background: {{ $c['accent_dark'] }}; color: #FFFFFF; border-bottom: 0; }
.tpl-northstar .kpi-inner { background: {{ $c['accent_dark'] }}; border-top-color: {{ $c['accent'] }}; }
.tpl-northstar .kpi-value { color: #FFFFFF; }
.tpl-northstar .kpi-label { color: #D5DBE6; }
.tpl-northstar .kpi-note { color: #9EA9BD; }

/* Monograph: minimal, typographic, almost monochrome */
.tpl-monograph .cover { background: #FFFFFF; }
.tpl-monograph .cover-title-block { border-top: 0.8pt solid #111111; padding-top: 6mm; }
.tpl-monograph .cover-title { font-weight: 400; font-size: {{ $p['orientation'] === 'landscape' ? 40 : 46 }}pt; letter-spacing: -1pt; }
.tpl-monograph .cover-category, .tpl-monograph .kicker, .tpl-monograph .section-num, .tpl-monograph .toc-num, .tpl-monograph .li-num, .tpl-monograph .tl-when { color: #111111; }
.tpl-monograph .cover-meta { border-top-color: #111111; }
.tpl-monograph h2, .tpl-monograph .section-title { font-weight: 400; }
.tpl-monograph .section-title { font-size: 22pt; }
.tpl-monograph .section-head { border-bottom-color: #111111; }
.tpl-monograph .li-dot { background: #111111; width: 1.2mm; height: 1.2mm; }
.tpl-monograph .kpi-inner { background: #FFFFFF; border: 0.8pt solid #111111; border-top: 0.8pt solid #111111; }
.tpl-monograph .kpi-value { font-weight: 400; font-size: 22pt; }
.tpl-monograph .quote { background: #FFFFFF; border-top: 0.8pt solid #111111; border-bottom: 0.8pt solid #111111; }
.tpl-monograph .quote-mark { color: #111111; }
.tpl-monograph .callout { background: #F6F6F6; border-left-color: #111111; }
.tpl-monograph .chart-rail { background: #EEEEEE; }
.tpl-monograph .tl-dot { margin-left: -2mm; margin-top: 1.3mm; width: 3.6mm; height: 3.6mm; background: {{ $c['accent'] }}; border-radius: 1.8mm; }
.tpl-monograph .tl-axis { border-left-color: #BBBBBB; }

/* Signal: bold full-colour cover and section bars */
.tpl-signal .cover { background: {{ $c['accent'] }}; color: {{ $c['on_accent'] }}; }
.tpl-signal .deco-orb { position: absolute; background: {{ $c['accent_deep'] }}; border-radius: 50%; }
.tpl-signal .cover-title { font-size: {{ $p['orientation'] === 'landscape' ? 40 : 46 }}pt; letter-spacing: -1pt; }
.tpl-signal .cover-title, .tpl-signal .cover-company, .tpl-signal .cover-category, .tpl-signal .cover-meta-value { color: {{ $c['on_accent'] }}; }
.tpl-signal .cover-subtitle, .tpl-signal .cover-kicker, .tpl-signal .cover-meta-label { color: {{ $c['on_accent'] }}; }
.tpl-signal .cover-accent-rule { background: {{ $c['on_accent'] }}; }
.tpl-signal .cover-meta { border-top-color: {{ $c['on_accent'] }}; }
.tpl-signal .section-head { background: {{ $c['accent'] }}; padding: 4mm 5mm; border-bottom: 0; }
.tpl-signal .section-num, .tpl-signal .section-title { color: {{ $c['on_accent'] }}; }
.tpl-signal .section-title { font-size: 17pt; }
.tpl-signal .data th { background: {{ $c['accent'] }}; color: {{ $c['on_accent'] }}; border-bottom: 0; }
.tpl-signal .kpi-inner { background: {{ $c['accent'] }}; border-top-color: {{ $c['accent_deep'] }}; }
.tpl-signal .kpi-value, .tpl-signal .kpi-label, .tpl-signal .kpi-note { color: {{ $c['on_accent'] }}; }

/* Gridline: technical, drafting-grid cover, data-first */
.tpl-gridline .deco-grid { position: absolute; left: 0; top: 0; }
.tpl-gridline .deco-grid { table-layout: fixed; }
.tpl-gridline .deco-grid td { border: 0.5pt solid #D3DAE3; font-size: 1pt; line-height: 1pt; }
.tpl-gridline .cover-title { font-size: {{ $p['orientation'] === 'landscape' ? 34 : 38 }}pt; }
.tpl-gridline .cover-accent-rule { width: 100%; height: 0.8pt; }
.tpl-gridline .cover-kicker, .tpl-gridline .kicker, .tpl-gridline .section-num, .tpl-gridline .cover-category { font-family: 'DejaVu Sans Mono', monospace; letter-spacing: 0.6pt; }
.tpl-gridline .section-head { border-bottom: 0.8pt solid {{ $c['ink'] }}; }
.tpl-gridline .section-num:before { content: "§ "; }
.tpl-gridline .data { border: 0.8pt solid {{ $c['ink'] }}; }
.tpl-gridline .data th { background: {{ $c['ink'] }}; color: #FFFFFF; border-bottom: 0; font-family: 'DejaVu Sans Mono', monospace; letter-spacing: 0.3pt; }
.tpl-gridline .data td { border-right: 0.4pt solid {{ $c['line'] }}; }
.tpl-gridline .kpi-inner { background: #FFFFFF; border: 0.8pt solid {{ $c['ink'] }}; border-top: 1.4mm solid {{ $c['accent'] }}; }
.tpl-gridline .kpi-value { font-family: 'DejaVu Sans Mono', monospace; font-size: 17pt; }
.tpl-gridline .chart { border-color: {{ $c['ink'] }}; }

/* Canvas: creative, soft colour and organic shapes */
.tpl-canvas .deco-circle-a { position: absolute; background: {{ $c['accent_soft'] }}; border-radius: 50%; }
.tpl-canvas .deco-circle-b { position: absolute; background: {{ $c['accent'] }}; border-radius: 50%; }
.tpl-canvas .cover-meta { border-top: 0; background: #FFFFFF; padding: 5mm 6mm; border-radius: 3mm; }
.tpl-canvas .section-head { border-bottom: 0; }
.tpl-canvas .section-num { background: {{ $c['accent'] }}; color: {{ $c['on_accent'] }}; padding: 0.6mm 2.4mm; border-radius: 2.4mm; margin-right: 4mm; }
.tpl-canvas .kpi-inner { border-top: 0; border-radius: 3mm; background: {{ $c['accent_tint'] }}; }
.tpl-canvas .callout { border-left: 0; border-radius: 3mm; }
.tpl-canvas .chart { border: 0; background: {{ $c['accent_tint'] }}; border-radius: 3mm; }
.tpl-canvas .chart-rail { background: #FFFFFF; }
.tpl-canvas .chart-rail, .tpl-canvas .chart-bar { border-radius: 1.3mm; }
.tpl-canvas .quote { border-radius: 3mm; }

/* =====================================================================
   Cover gallery (SVG art + HTML text). Tone classes beat template defaults.
   ===================================================================== */
.cover-art .cover-art-img { position: absolute; top: 0; left: 0; }
.cover-art .ca-top, .cover-art .ca-title, .cover-art .ca-meta { position: absolute; }
.cover-art .ca-top td { vertical-align: middle; }
.cover-art .cover-meta-table td { padding: 0 4mm 3mm 0; vertical-align: top; }
.cover-art .ca-meta { border-top: 0.8pt solid {{ $c['line'] }}; padding-top: 5mm; }
.cover-art .ca-meta-card { background: #FFFFFF; border: 0; padding: 5mm 6mm 2mm 6mm; }
.cover-art .tone-dark .cover-title, .cover-art .tone-dark .cover-company, .cover-art .tone-dark .cover-meta-value { color: {{ $c['ink'] }}; }
.cover-art .tone-dark .cover-subtitle, .cover-art .tone-dark .cover-kicker, .cover-art .tone-dark .cover-meta-label { color: {{ $c['muted'] }}; }
.cover-art .tone-dark .cover-category { color: {{ $c['accent_text'] }}; }
.cover-art .tone-dark .cover-accent-rule { background: {{ $c['accent'] }}; }
.cover-art .tone-light .cover-title, .cover-art .tone-light .cover-company, .cover-art .tone-light .cover-meta-value, .cover-art .tone-light .cover-category { color: #FFFFFF; }
.cover-art .tone-light .cover-subtitle, .cover-art .tone-light .cover-kicker, .cover-art .tone-light .cover-meta-label { color: #FFFFFF; }
.cover-art .tone-light .cover-subtitle { opacity: 0.86; }
.cover-art .tone-light .cover-accent-rule { background: {{ $c['secondary'] }}; }
.cover-art.align-center .cover-accent-rule { margin-left: auto; margin-right: auto; }
.cover-art .ca-meta.tone-light { border-top-color: rgba(255, 255, 255, 0.35); }
.cover-art .cover-title { font-weight: 700; letter-spacing: -0.6pt; line-height: 1.08; }
.cover-numeral { position: absolute; font-family: {!! $hf !!}; font-weight: 700; font-size: 150pt; line-height: 1; color: {{ $c['accent_soft'] }}; letter-spacing: -6pt; }

/* =====================================================================
   Browser preview mode: same document, shown as a paper sheet.
   Page breaks become visible separators; final pagination is the PDF's.
   ===================================================================== */
@if($mode === 'preview')
html { background: #E7E9EE; }
body { padding: 10mm 0 16mm 0; }
.sheet { width: {{ $p['width'] }}mm; margin: 0 auto; background: #FFFFFF; padding: {{ $p['margin_top'] }}mm {{ $p['margin_side'] }}mm {{ $p['margin_bottom'] }}mm {{ $p['margin_side'] }}mm; box-shadow: 0 8px 30px rgba(15, 20, 30, .14); }
.cover { position: relative !important; top: auto !important; left: auto !important; margin: -{{ $p['margin_top'] }}mm -{{ $p['margin_side'] }}mm 0 -{{ $p['margin_side'] }}mm; }
.newpage, .pagebreak { margin-top: {{ $p['margin_top'] }}mm; padding-top: {{ $p['margin_top'] }}mm; position: relative; }
.newpage:before, .pagebreak:before { content: "Page break"; position: absolute; top: 0; left: -{{ $p['margin_side'] }}mm; right: -{{ $p['margin_side'] }}mm; height: 6mm; line-height: 6mm; background: #E7E9EE; color: #8A93A3; font: 600 7pt/6mm 'Inter', sans-serif; letter-spacing: 1.5pt; text-transform: uppercase; text-align: center; }
.cover + .newpage, .cover + .newpage:before { margin-top: 0; }
@endif
