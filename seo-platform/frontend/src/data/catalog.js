export const TYPES = [
  { id: 'company', name: 'Company Profile', desc: 'Story, services and proof', icon: '◈' },
  { id: 'proposal', name: 'Business Proposal', desc: 'Scope, plan and investment', icon: '▤' },
  { id: 'seo', name: 'SEO Audit & Report', desc: 'Findings and action plan', icon: '⌕' },
  { id: 'social_media', name: 'Social Media Plan', desc: 'Channels and calendar', icon: '◎' },
  { id: 'marketing', name: 'Marketing Strategy', desc: 'Audience, channels, budget', icon: '↗' },
  { id: 'development', name: 'Development Proposal', desc: 'Requirements and delivery', icon: '⌘' },
  { id: 'report', name: 'Business Report', desc: 'Metrics and recommendations', icon: '▥' },
  { id: 'invoice', name: 'Invoice / Estimate', desc: 'Line items, tax and totals', icon: '＄' },
];

export const TEMPLATES = [
  { id: 'atelier', name: 'Atelier', desc: 'Editorial, warm paper cover', tag: 'Editorial' },
  { id: 'northstar', name: 'Northstar', desc: 'Corporate, dark cover with band', tag: 'Corporate' },
  { id: 'monograph', name: 'Monograph', desc: 'Minimal and typographic', tag: 'Minimal' },
  { id: 'signal', name: 'Signal', desc: 'Bold full-colour cover', tag: 'Bold' },
  { id: 'gridline', name: 'Gridline', desc: 'Technical drafting grid', tag: 'Technical' },
  { id: 'canvas', name: 'Canvas', desc: 'Creative, soft shapes', tag: 'Creative' },
];

/** Curated two-colour themes: accent drives the document, secondary adds contrast in covers and charts. */
/** The ten reference palettes (darkest to lightest). Main colour = 3rd, secondary = 4th. */
export const REFERENCE_PALETTES = [
  { id: 'corporate_blue', name: 'Corporate Blue', colors: ['#0B2545', '#134074', '#1D65B8', '#4EA8DE'] },
  { id: 'elegant_navy', name: 'Elegant Navy', colors: ['#081426', '#102542', '#1C3F6E', '#3B6998'] },
  { id: 'purple_dream', name: 'Purple Dream', colors: ['#2E1065', '#5B21B6', '#7C3AED', '#A78BFA'] },
  { id: 'business_green', name: 'Business Green', colors: ['#14532D', '#15803D', '#22C55E', '#86EFAC'] },
  { id: 'bold_orange', name: 'Bold Orange', colors: ['#7C2D12', '#C2410C', '#EA580C', '#FB923C'] },
  { id: 'classic_red', name: 'Classic Red', colors: ['#7F1D1D', '#B91C1C', '#DC2626', '#F87171'] },
  { id: 'minimal_gray', name: 'Minimal Gray', colors: ['#111827', '#374151', '#6B7280', '#D1D5DB'] },
  { id: 'luxury_gold', name: 'Luxury Gold', colors: ['#451A03', '#92400E', '#D97706', '#FBBF24'] },
  { id: 'fresh_teal', name: 'Fresh Teal', colors: ['#134E4A', '#0F766E', '#14B8A6', '#5EEAD4'] },
  { id: 'creative_gradient', name: 'Creative Gradient', colors: ['#9D174D', '#7E22CE', '#2563EB', '#38BDF8'] },
];

export const THEMES = [
  ...REFERENCE_PALETTES.map((p) => ({ name: p.name, accent: p.colors[2], secondary: p.colors[3], chart: p.id, group: 'Signature palettes', swatch: p.colors })),
  { name: 'Cobalt', accent: '#4568F5', secondary: '#F5A524', group: 'Blue' },
  { name: 'Navy', accent: '#1F3A5F', secondary: '#C47A2C', group: 'Blue' },
  { name: 'Royal', accent: '#1D4ED8', secondary: '#E5484D', group: 'Blue' },
  { name: 'Sky', accent: '#0284C7', secondary: '#F97316', group: 'Blue' },
  { name: 'Ocean', accent: '#087E9B', secondary: '#F4A261', group: 'Teal' },
  { name: 'Teal', accent: '#0F766E', secondary: '#E9C46A', group: 'Teal' },
  { name: 'Emerald', accent: '#16866A', secondary: '#F5A524', group: 'Green' },
  { name: 'Forest', accent: '#2F5D3A', secondary: '#D4A373', group: 'Green' },
  { name: 'Olive', accent: '#5F6F2B', secondary: '#B5651D', group: 'Green' },
  { name: 'Amber', accent: '#C47A2C', secondary: '#1F3A5F', group: 'Warm' },
  { name: 'Gold', accent: '#A87B1E', secondary: '#2E2E38', group: 'Warm' },
  { name: 'Coral', accent: '#E76F51', secondary: '#264653', group: 'Warm' },
  { name: 'Terracotta', accent: '#B5532E', secondary: '#3D5A40', group: 'Warm' },
  { name: 'Crimson', accent: '#B74755', secondary: '#2B2D42', group: 'Red' },
  { name: 'Ruby', accent: '#9B1B30', secondary: '#D4A373', group: 'Red' },
  { name: 'Rose', accent: '#C2185B', secondary: '#4568F5', group: 'Red' },
  { name: 'Violet', accent: '#7955C7', secondary: '#14B8A6', group: 'Purple' },
  { name: 'Plum', accent: '#6B2D5C', secondary: '#F0A202', group: 'Purple' },
  { name: 'Indigo', accent: '#4338CA', secondary: '#F472B6', group: 'Purple' },
  { name: 'Slate', accent: '#475569', secondary: '#0EA5E9', group: 'Neutral' },
  { name: 'Graphite', accent: '#1F2937', secondary: '#F59E0B', group: 'Neutral' },
  { name: 'Charcoal', accent: '#2E2E38', secondary: '#E5484D', group: 'Neutral' },
  { name: 'Mocha', accent: '#6F4E37', secondary: '#A3B18A', group: 'Neutral' },
  { name: 'Stone', accent: '#57534E', secondary: '#B08D57', group: 'Neutral' },
];

/**
 * THE standard chart colours — the basic colours charts generally
 * use, in order: blue, green, yellow, orange, red, purple, teal,
 * pink. Johna's rule (2026-11-29): "Design jaisa bhi ho, graph to
 * basic colors ka hona chahiye" — whatever the document design is,
 * charts ALWAYS use these colours, never the design palette. The
 * backend mirror is Palette::STANDARD_CHART_COLORS; keep the two in
 * sync. Series take colours from this list in order, cycling if
 * there are more series than colours.
 */
export const STANDARD_CHART_COLORS = [
  '#2563EB', // blue
  '#16A34A', // green
  '#EAB308', // yellow
  '#EA580C', // orange
  '#DC2626', // red
  '#7C3AED', // purple
  '#0D9488', // teal
  '#DB2777', // pink
];

/**
 * Chart palettes. There is only one now: every chart uses the
 * standard basic colours (see STANDARD_CHART_COLORS). The list is
 * kept as an array so the Design panel can render it the same way;
 * a stored chart_palette value from an older document is accepted
 * for compatibility but no longer changes chart colours.
 */
export const CHART_PALETTES = [
  { id: 'standard', name: 'Standard basic colours', colors: STANDARD_CHART_COLORS },
];

export const FONTS = [
  { id: 'Modern Sans', sample: 'Inter', css: "'Inter', system-ui, sans-serif", note: 'Inter throughout' },
  { id: 'Classic Serif', sample: 'Baskerville', css: "'Libre Baskerville', Georgia, serif", note: 'Libre Baskerville' },
  { id: 'Editorial Serif', sample: 'Playfair', css: "'Playfair Display', Georgia, serif", note: 'Playfair + Inter' },
  { id: 'Geometric', sample: 'Poppins', css: "'Poppins', system-ui, sans-serif", note: 'Poppins + Inter' },
];

export const STATUSES = [
  { id: 'none', name: 'None' }, { id: 'draft', name: 'Draft' },
  { id: 'confidential', name: 'Confidential' }, { id: 'approved', name: 'Approved' }, { id: 'paid', name: 'Paid' },
];

export const CURRENCIES = {
  USD: '$', EUR: '€', GBP: '£', CAD: 'CA$', AUD: 'A$', AED: 'AED ', SAR: 'SAR ', PKR: 'Rs ', INR: '₹',
};

export const LIMITS = { sections: 30, sectionBody: 20000, invoiceItems: 100, logoBytes: 3 * 1024 * 1024 };

/** Snippets inserted by the section toolbar. Kept in sync with backend ContentParser. */
/** Snippets inserted by the section toolbar. Kept in sync with backend ContentParser. */
export const SNIPPETS = [
  { id: 'subheading', label: 'Subheading', icon: 'H', text: '## Subheading' },
  { id: 'bullets', label: 'Bullet list', icon: '•', text: '- First point\n- Second point\n- Third point' },
  { id: 'numbers', label: 'Numbered list', icon: '1.', text: '1. First step\n2. Second step\n3. Third step' },
  { id: 'table', label: 'Table', icon: '▦', text: '| Item | Detail | Value |\n|---|---|---|\n| Row one | Description | $1,000 |\n| Row two | Description | $2,000 |' },
  { id: 'kpis', label: 'KPI cards', icon: '#', text: '::: kpis\n120% | Metric name | Short context\n4.8 | Second metric | Short context\n32 | Third metric | Short context\n:::' },
  { id: 'timeline', label: 'Timeline', icon: '⟶', text: '::: timeline\nWeek 1 | Milestone | What happens\nWeek 2 | Milestone | What happens\n:::' },
  { id: 'callout', label: 'Callout', icon: '!', text: '::: callout Key point\nThe one thing the reader must remember.\n:::' },
  { id: 'quote', label: 'Quote', icon: '“', text: '> A short quote or testimonial.\n> -- Name, Role' },
  { id: 'pagebreak', label: 'Page break', icon: '⤓', text: '[page-break]' },
];

/** All chart types, grouped for the "Chart" menu. Example data shows each row format. */
export const CHART_GROUPS = [
  { name: 'Compare', charts: [
    { id: 'column', label: 'Column', desc: 'Compare values', text: '::: column Monthly revenue\nJan | $42k\nFeb | $48k\nMar | $51k\nApr | $58k\n:::' },
    { id: 'grouped', label: 'Grouped columns', desc: 'Compare series', text: '::: column Revenue by region\nQuarter | North | South | West\nQ1 | 120 | 90 | 60\nQ2 | 140 | 100 | 75\nQ3 | 160 | 95 | 88\n:::' },
    { id: 'bar', label: 'Horizontal bars', desc: 'Ranked lists', text: '::: bar Market share\nBrand A | 34%\nBrand B | 27%\nUs | 22%\n:::' },
    { id: 'radar', label: 'Radar', desc: 'Profile on many axes', text: '::: radar Capability assessment\nSkill | Us | Competitor\nStrategy | 85 | 70\nDesign | 90 | 65\nEngineering | 75 | 85\nSupport | 80 | 60\nPricing | 65 | 80\n:::' },
    { id: 'bullet', label: 'Bullet', desc: 'Actual vs target vs range', text: '::: bullet KPIs vs target\nRevenue ($k) | 412 | 500 | 600\nProfit ($k) | 86 | 90 | 120\n:::' },
    { id: 'heatmap', label: 'Table heatmap', desc: 'Colour-coded table', text: '::: heatmap Weekly sessions\nDay | Morning | Afternoon | Evening\nMon | 320 | 540 | 210\nTue | 340 | 590 | 260\nWed | 300 | 610 | 280\n:::' },
  ] },
  { name: 'Trend', charts: [
    { id: 'line', label: 'Line', desc: 'Trend over time', text: '::: line Website sessions\nJan | 12,400\nFeb | 13,900\nMar | 15,200\nApr | 17,600\n:::' },
    { id: 'area', label: 'Area', desc: 'Volume over time', text: '::: area Traffic sources\nWeek | Search | Social\nW1 | 320 | 140\nW2 | 410 | 180\nW3 | 520 | 260\n:::' },
    { id: 'combo', label: 'Combo', desc: 'Columns + line, two axes', text: '::: combo Revenue and margin\nMonth | Revenue ($k) | Margin %\nJan | 420 | 18\nFeb | 460 | 21\nMar | 510 | 24\nApr | 490 | 22\n:::' },
    { id: 'waterfall', label: 'Waterfall', desc: 'Bridge from start to end', text: '::: waterfall Profit bridge ($k)\nRevenue | 1,240\nCost of sales | -520\nSalaries | -310\nOther income | 45\nNet profit | =\n:::' },
    { id: 'candlestick', label: 'Candlestick', desc: 'Open, high, low, close', text: '::: candlestick Share price\nMon | 102 | 108 | 99 | 106\nTue | 106 | 110 | 104 | 105\nWed | 105 | 107 | 98 | 99\nThu | 99 | 104 | 97 | 103\n:::' },
    { id: 'gantt', label: 'Gantt', desc: 'Project schedule', text: '::: gantt Project plan\nTask | Start | End\nDiscovery | 2026-01-05 | 2026-01-23\nDesign | 2026-01-19 | 2026-02-20\nBuild | 2026-02-09 | 2026-04-10\nLaunch | 2026-04-27 | 2026-05-08\n:::' },
  ] },
  { name: 'Part of a whole', charts: [
    { id: 'pie', label: 'Pie', desc: 'Share of a whole', text: '::: pie Budget allocation\nSearch ads | $36,000\nSEO & content | $30,000\nLinkedIn | $24,000\nEvents | $18,000\n:::' },
    { id: 'donut', label: 'Doughnut', desc: 'Share with a headline', text: '::: donut Customer mix\nEnterprise | 48%\nMid-market | 32%\nSmall business | 20%\n:::' },
    { id: 'stacked', label: 'Stacked columns', desc: 'Parts of each total', text: '::: stacked Leads by channel\nMonth | Organic | Paid | Referral\nJan | 120 | 80 | 30\nFeb | 140 | 85 | 42\nMar | 160 | 90 | 50\n:::' },
    { id: 'stackedbar', label: 'Stacked bars', desc: 'Horizontal parts', text: '::: stackedbar Revenue mix by region\nRegion | Product | Services | Licences\nNorth | 120 | 60 | 30\nSouth | 90 | 45 | 20\n:::' },
    { id: 'percent', label: '100% stacked', desc: 'Mix as percentages', text: '::: percent Channel share\nQuarter | Organic | Paid | Referral\nQ1 | 50 | 35 | 15\nQ2 | 45 | 38 | 17\nQ3 | 48 | 32 | 20\n:::' },
    { id: 'polar', label: 'Polar area', desc: 'Share by angle and size', text: '::: polar Traffic by source\nSearch | 4200\nDirect | 2600\nSocial | 1800\nReferral | 1200\n:::' },
    { id: 'treemap', label: 'Tree map', desc: 'Nested proportions', text: '::: treemap Revenue by product\nPlatform | $1.2M\nConsulting | $640k\nTraining | $310k\nSupport | $280k\nIntegrations | $190k\n:::' },
    { id: 'sunburst', label: 'Sunburst', desc: 'Two-level breakdown', text: '::: sunburst Budget breakdown\nMarketing > Paid ads | $36,000\nMarketing > Content | $22,000\nProduct > Design | $28,000\nProduct > Engineering | $54,000\nOperations > Support | $18,000\n:::' },
  ] },
  { name: 'Distribution', charts: [
    { id: 'scatter', label: 'Scatter', desc: 'Relationship of two values', text: '::: scatter Spend vs revenue\nCampaign | Spend ($k) | Revenue ($k)\nSearch | 40 | 160\nSocial | 25 | 70\nEmail | 8 | 55\nEvents | 30 | 60\n:::' },
    { id: 'bubble', label: 'Bubble', desc: 'Three values per point', text: '::: bubble Market opportunity\nMarket | Growth % | Margin % | Size\nNorth America | 12 | 28 | 420\nEurope | 8 | 24 | 310\nAPAC | 21 | 19 | 380\n:::' },
    { id: 'boxplot', label: 'Box plot', desc: 'Min, quartiles, max', text: '::: boxplot Delivery time (days)\nDesign | 2 | 4 | 5 | 7 | 11\nBuild | 4 | 6 | 8 | 11 | 16\nQA | 1 | 2 | 3 | 4 | 6\n:::' },
  ] },
  { name: 'Flow & structure', charts: [
    { id: 'funnel', label: 'Funnel', desc: 'Stage conversion', text: '::: funnel Sales funnel\nVisitors | 48,000\nLeads | 6,400\nQualified | 2,100\nCustomers | 210\n:::' },
    { id: 'pyramid', label: 'Pyramid', desc: 'Tiers, top to base', text: '::: pyramid Customer tiers\nStrategic | 12 accounts\nKey | 48 accounts\nGrowth | 180 accounts\nCore | 940 accounts\n:::' },
    { id: 'sankey', label: 'Sankey', desc: 'Flows between stages', text: '::: sankey Lead flow\nSource | Target | Leads\nSearch | Qualified | 820\nSearch | Lost | 380\nSocial | Qualified | 310\nQualified | Won | 540\nQualified | Nurture | 590\n:::' },
    { id: 'hierarchy', label: 'Hierarchy', desc: 'Org chart', text: '::: hierarchy Leadership team\nName | Reports to | Role\nSara Malik | | CEO\nOmar Khan | Sara Malik | COO\nLena Ortiz | Sara Malik | CFO\nRavi Shah | Sara Malik | CTO\n:::' },
    { id: 'map', label: 'World map', desc: 'Values by country or continent', text: '::: map Revenue by country ($k)\nUnited States | 820\nUnited Kingdom | 340\nGermany | 290\nIndia | 260\nAustralia | 150\n:::' },
  ] },
  { name: 'Indicators', charts: [
    { id: 'gauge', label: 'Gauge', desc: 'Score out of 100', text: '::: gauge Health scores\nCustomer satisfaction | 86\nSite speed | 72\nUptime | 99.9%\n:::' },
    { id: 'ring', label: 'Donut progress', desc: 'Percent complete', text: '::: ring Quarter goals\nNew clients | 18 | 25\nRevenue | 412 | 500\nRetention | 94 | 100\n:::' },
    { id: 'progress', label: 'Progress bars', desc: 'Value vs target', text: '::: progress Goals this quarter\nNew clients | 18 | 25\nRevenue | $412k | $500k\nRetention | 94% | 95%\n:::' },
    { id: 'thermometer', label: 'Thermometer', desc: 'Fill toward a goal', text: '::: thermometer Fundraising\nSpring appeal | 72 | 100\nGala | 45 | 60\nOnline | 18 | 40\n:::' },
  ] },
];
export const CHARTS = CHART_GROUPS.flatMap((g) => g.charts);
