// Tab definitions for the SEO Spider. Each tab has a data source, columns and filters.
import { Status, shortUrl } from '../ui';

const yes = (b) => (b ? 'Yes' : 'No');
const list = (a) => (a || []).join(' | ');
const counter = (rows, f) => rows.reduce((m, r) => { const k = f(r); if (k) m.set(k, (m.get(k) || 0) + 1); return m; }, new Map());

const U = { key: 'url', label: 'Address', cls: 'u', w: 280, cell: (r) => shortUrl(r.url), csv: (r) => r.url };
const S = { key: 'status', label: 'Status', cell: (r) => <Status code={r.status} /> };
const IDX = { key: 'indexable', label: 'Indexability', cell: (r) => (r.status === 200 ? (r.indexable ? 'Indexable' : <span style={{ color: 'var(--s4)' }}>Non-indexable</span>) : ''), sort: (r) => (r.indexable ? 1 : 0), csv: (r) => yes(r.indexable) };
const html = (r) => r.status === 200 && /html/.test(r.content_type || '') && r.source !== 'external';

// Derived lookups shared by filters (built once per data load)
export function derive(pages, issues) {
  const h = pages.filter(html);
  const pagesFor = (key) => new Set((issues.find((i) => i.key === key) || {}).pages || []);
  return {
    dupTitle: counter(h, (r) => r.title.trim().toLowerCase()), dupMeta: counter(h, (r) => r.meta.trim().toLowerCase()),
    dupH1: counter(h, (r) => (r.h1_1 || '').trim().toLowerCase()), dupH2: counter(h, (r) => (r.h2[0] || '').trim().toLowerCase()),
    dupBody: counter(h, (r) => r.content_hash), near: pagesFor('duplicate-near'), hreflangRet: pagesFor('hreflang-return'),
    orphan: new Set(pages.filter((p) => p.source === 'sitemap').map((p) => p.url)), byUrl: new Map(pages.map((p) => [p.url, p])),
  };
}

export function buildTabs(d) {
  const dup = (m, k) => k && m.get(k) > 1;
  const canonTarget = (r) => d.byUrl.get(r.canonical_url);
  return [
    { key: 'internal', label: 'Internal', source: 'pages', cols: [U, { key: 'content_type', label: 'Content type' }, S, IDX, { key: 'title', label: 'Title 1', w: 200 },
      { key: 'words', label: 'Word count', r: true }, { key: 'depth', label: 'Crawl depth', r: true }, { key: 'inlinks', label: 'Inlinks', r: true }, { key: 'outlinks', label: 'Outlinks', r: true },
      { key: 'response_ms', label: 'Response ms', r: true }, { key: 'bytes', label: 'Size KB', r: true, cell: (r) => (r.bytes ? (r.bytes / 1024).toFixed(1) : '') }],
      filters: [['All', () => true], ['HTML', (r) => /html/.test(r.content_type)], ['Non-HTML', (r) => r.content_type && !/html/.test(r.content_type)], ['Sitemap only (orphan)', (r) => r.source === 'sitemap']] },

    { key: 'response', label: 'Response Codes', source: 'pages', cols: [U, S, { key: 'index_reason', label: 'Status text', w: 160 }, { key: 'final_url', label: 'Redirect URL', cls: 'u', cell: (r) => (r.final_url ? shortUrl(r.final_url) : '') }, { key: 'inlinks', label: 'Inlinks', r: true }, { key: 'response_ms', label: 'Response ms', r: true }],
      filters: [['All', () => true], ['Blocked by robots.txt', (r) => r.index_reason === 'Blocked by robots.txt'], ['No response', (r) => r.status === 0], ['Success (2xx)', (r) => r.status >= 200 && r.status < 300],
        ['Redirection (3xx)', (r) => r.status >= 300 && r.status < 400], ['Client error (4xx)', (r) => r.status >= 400 && r.status < 500], ['Server error (5xx)', (r) => r.status >= 500],
        ['Bot protection page', (r) => /^Bot protection/.test(r.index_reason || '')], ['Slow (over 1 s)', (r) => r.response_ms > 1000]] },

    { key: 'url', label: 'URL', source: 'pages', cols: [U, S, { key: 'len', label: 'Length', r: true, sort: (r) => r.url.length, cell: (r) => r.url.length }],
      filters: [['All', () => true], ['Uppercase', (r) => /[A-Z]/.test(new URL(r.url).pathname)], ['Underscores', (r) => /_/.test(new URL(r.url).pathname)], ['Multiple slashes', (r) => /\/\//.test(new URL(r.url).pathname)],
        ['Parameters', (r) => r.url.includes('?')], ['Contains a year', (r) => /(^|[\/-])(19|20)\d{2}([\/-]|$)/.test(new URL(r.url).pathname)], ['Over 115 characters', (r) => r.url.length > 115], ['Non ASCII', (r) => /[^\x00-\x7f]/.test(decodeURI(r.url))]] },

    { key: 'titles', label: 'Page Titles', source: 'pages', base: html, cols: [U, { key: 'title', label: 'Title 1', w: 320 }, { key: 'title_len', label: 'Length', r: true }, { key: 'h1_1', label: 'H1 1', w: 180 }, IDX],
      filters: [['All', () => true], ['Missing', (r) => !r.title], ['Duplicate', (r) => dup(d.dupTitle, r.title.trim().toLowerCase())], ['Over 60 characters', (r) => r.title_len > 60],
        ['Below 30 characters', (r) => r.title && r.title_len < 30], ['Same as H1', (r) => r.title && r.title.trim().toLowerCase() === (r.h1_1 || '').trim().toLowerCase()]] },

    { key: 'meta', label: 'Meta Description', source: 'pages', base: html, cols: [U, { key: 'meta', label: 'Meta description 1', w: 380 }, { key: 'meta_len', label: 'Length', r: true }, IDX],
      filters: [['All', () => true], ['Missing', (r) => !r.meta], ['Duplicate', (r) => dup(d.dupMeta, r.meta.trim().toLowerCase())], ['Over 155 characters', (r) => r.meta_len > 155], ['Below 70 characters', (r) => r.meta && r.meta_len < 70]] },

    { key: 'h1', label: 'H1', source: 'pages', base: html, cols: [U, { key: 'h1_1', label: 'H1 1', w: 260 }, { key: 'h1_len', label: 'Length', r: true, sort: (r) => (r.h1_1 || '').length, cell: (r) => (r.h1_1 || '').length }, { key: 'h1_count', label: 'H1 count', r: true }, { key: 'first_heading', label: 'First heading on page', w: 200 }],
      filters: [['All', () => true], ['Missing', (r) => !r.h1_count], ['Duplicate', (r) => dup(d.dupH1, (r.h1_1 || '').trim().toLowerCase())], ['Multiple', (r) => r.h1_count > 1], ['Over 70 characters', (r) => (r.h1_1 || '').length > 70],
        ['Not the first heading', (r) => r.h1_count && r.first_heading && !r.first_heading.startsWith('H1 ')]] },

    { key: 'h2', label: 'H2', source: 'pages', base: html, cols: [U, { key: 'h2a', label: 'H2 1', w: 240, cell: (r) => r.h2[0] || '', sort: (r) => r.h2[0] || '' }, { key: 'h2b', label: 'H2 2', w: 200, cell: (r) => r.h2[1] || '' }, { key: 'h2_count', label: 'H2 count (main)', r: true }],
      filters: [['All', () => true], ['Missing', (r) => !r.h2_count], ['Duplicate', (r) => dup(d.dupH2, (r.h2[0] || '').trim().toLowerCase())], ['Repeated on page', (r) => new Set(r.h2.map((x) => x.toLowerCase())).size < r.h2.length], ['Over 70 characters', (r) => r.h2.some((x) => x.length > 70)]] },

    { key: 'content', label: 'Content', source: 'pages', base: html, cols: [U, { key: 'words', label: 'Word count', r: true }, { key: 'js_words', label: 'Words after JS', r: true }, { key: 'content_hash', label: 'Content hash' }, { key: 'flags', label: 'Leaked code', w: 200, cell: (r) => list(r.flags) }],
      filters: [['All', () => true], ['Low content (under 200 words)', (r) => (r.words || 0) < 200], ['Exact duplicates', (r) => dup(d.dupBody, r.content_hash)], ['Near duplicates', (r) => d.near.has(r.url)], ['Leaked shortcodes or placeholders', (r) => r.flags.length > 0]] },

    { key: 'images', label: 'Images', source: 'images', cols: [{ key: 'src', label: 'Image', cls: 'u', w: 280, cell: (r) => shortUrl(r.src), csv: (r) => r.src }, { key: 'alt', label: 'Alt text', w: 240, cell: (r) => (r.alt === null ? <span className="faint">missing</span> : r.alt === '' ? <span className="faint">empty (decorative)</span> : r.alt) },
      { key: 'alt_len', label: 'Alt length', r: true }, { key: 'pages', label: 'Pages', r: true }, { key: 'missing_alt', label: 'Missing alt', r: true }, { key: 'no_size', label: 'No size attrs', r: true }],
      filters: [['All', () => true], ['Missing alt', (r) => r.missing_alt > 0], ['Alt over 100 characters', (r) => r.alt_len > 100], ['Missing size attributes', (r) => r.no_size > 0],
        ['File name or stock ID as alt', (r) => r.alt && /(^|[\s_-])(img|dsc|pexels|unsplash|shutterstock|istock)[\s_-]|\.(jpe?g|png|webp)\b|^\d{5,}$/i.test(r.alt)], ['Used on 5+ pages', (r) => r.pages >= 5]] },

    { key: 'canonicals', label: 'Canonicals', source: 'pages', base: html, cols: [U, { key: 'canonical_url', label: 'Canonical link element', cls: 'u', w: 260, cell: (r) => (r.canonical_url ? shortUrl(r.canonical_url) : '') }, { key: 'canonical', label: 'Type' }, IDX],
      filters: [['All', () => true], ['Self referencing', (r) => r.canonical === 'self'], ['Canonicalised', (r) => r.canonical === 'other'], ['Missing', (r) => r.canonical === 'none'],
        ['Non-indexable canonical', (r) => r.canonical === 'other' && canonTarget(r) && !canonTarget(r).indexable]] },

    { key: 'directives', label: 'Directives', source: 'pages', base: html, cols: [U, { key: 'meta_robots', label: 'Meta robots', w: 180 }, { key: 'x_robots', label: 'X-Robots-Tag', w: 160 }, IDX],
      filters: [['All', () => true], ['Index', (r) => !/noindex/i.test(r.meta_robots + r.x_robots)], ['Noindex', (r) => /noindex/i.test(r.meta_robots + r.x_robots)], ['Nofollow', (r) => /nofollow/i.test(r.meta_robots + r.x_robots)], ['X-Robots-Tag set', (r) => !!r.x_robots]] },

    { key: 'hreflang', label: 'Hreflang', source: 'pages', base: html, cols: [U, { key: 'lang', label: 'HTML lang' }, { key: 'hreflang', label: 'Hreflang values', w: 240, cell: (r) => list(r.hreflang) }],
      filters: [['All', () => true], ['Contains hreflang', (r) => r.hreflang.length > 0], ['Missing return links', (r) => d.hreflangRet.has(r.url)], ['No HTML lang', (r) => !r.lang]] },

    { key: 'js', label: 'JavaScript', source: 'pages', base: html, cols: [U, { key: 'raw_words', label: 'Words (HTML)', r: true }, { key: 'js_words', label: 'Words (rendered)', r: true }, { key: 'js_title', label: 'Rendered title', w: 200 }, { key: 'scripts', label: 'Scripts', r: true }],
      filters: [['All', () => true], ['Rendered', (r) => r.js_words != null], ['Content only after JavaScript', (r) => r.js_words > 150 && (r.raw_words || 0) < r.js_words * 0.5], ['Title changed by JavaScript', (r) => r.js_title && r.js_title !== r.title && !r.js_mode],
        ['Over 30 scripts', (r) => r.scripts > 30]] },

    { key: 'links', label: 'Links', source: 'pages', base: html, cols: [U, { key: 'depth', label: 'Crawl depth', r: true }, { key: 'inlinks', label: 'Unique inlinks', r: true }, { key: 'outlinks', label: 'Outlinks', r: true }, { key: 'found_from', label: 'First found on', cls: 'u', cell: (r) => (r.found_from ? shortUrl(r.found_from) : '') }],
      filters: [['All', () => true], ['Depth over 3', (r) => r.depth > 3], ['One inlink or less', (r) => r.inlinks <= 1 && r.depth !== 0], ['Over 150 outlinks', (r) => r.outlinks > 150], ['No outlinks', (r) => r.outlinks === 0]] },

    { key: 'schema', label: 'Structured Data', source: 'pages', base: html, cols: [U, { key: 'schema', label: 'Types', w: 280, cell: (r) => list(r.schema) }, { key: 'schema_invalid', label: 'Parse error', cell: (r) => (r.schema_invalid ? <span style={{ color: 'var(--crit)' }}>Invalid JSON-LD</span> : '') }],
      filters: [['All', () => true], ['Contains structured data', (r) => r.schema.length > 0], ['Missing', (r) => !r.schema.length], ['Invalid JSON-LD', (r) => r.schema_invalid],
        ['Organization / LocalBusiness', (r) => r.schema.some((t) => /Organization|LocalBusiness|Repair|Store/.test(t))], ['Article', (r) => r.schema.some((t) => /Article|BlogPosting/.test(t))], ['FAQPage', (r) => r.schema.includes('FAQPage')], ['BreadcrumbList', (r) => r.schema.includes('BreadcrumbList')]] },

    { key: 'social', label: 'Open Graph', source: 'pages', base: html, cols: [U, { key: 'og_title', label: 'og:title', w: 200 }, { key: 'og_type', label: 'og:type' }, { key: 'og_site_name', label: 'og:site_name', w: 160 }, { key: 'og_image', label: 'og:image', cls: 'u', cell: (r) => (r.og_image ? shortUrl(r.og_image) : '') }],
      filters: [['All', () => true], ['Missing og:title', (r) => !r.og_title], ['Missing og:image', (r) => !r.og_image], ['og:type article', (r) => r.og_type === 'article']] },

    { key: 'local', label: 'Local', source: 'pages', base: html, cols: [U, { key: 'phones', label: 'Phones', w: 140, cell: (r) => list(r.phones) }, { key: 'addresses', label: 'Address', w: 220, cell: (r) => list(r.addresses) }, { key: 'hours', label: 'Hours', w: 140, cell: (r) => list(r.hours) }, { key: 'zips', label: 'ZIP list sizes', cell: (r) => list(r.zips) }],
      filters: [['All', () => true], ['Shows a phone', (r) => r.phones.length > 0], ['Shows an address', (r) => r.addresses.length > 0], ['Shows hours', (r) => r.hours.length > 0], ['Has a ZIP list', (r) => r.zips.length > 0], ['No phone', (r) => !r.phones.length]] },

    { key: 'tech', label: 'Development', source: 'pages', base: html, cols: [U, { key: 'generator', label: 'Generator', w: 200 }, { key: 'versions', label: 'Plugin versions', w: 180, cell: (r) => Object.entries(r.versions).map(([k, v]) => `${k} ${v}`).join(', ') }, { key: 'third_party', label: '3rd party hosts', r: true }, { key: 'heavy', label: 'Heavy widgets', w: 160, cell: (r) => list(r.heavy) }, { key: 'forms', label: 'Forms', r: true }],
      filters: [['All', () => true], ['reCAPTCHA without a form', (r) => r.heavy.includes('reCAPTCHA') && !r.forms], ['Google Maps', (r) => r.heavy.includes('Google Maps')], ['Over 8 third party hosts', (r) => r.third_party > 8], ['Leaked shortcodes', (r) => r.flags.length > 0]] },

    { key: 'security', label: 'Security', source: 'pages', base: html, cols: [U, { key: 'hsts', label: 'HSTS', cell: (r) => yes(r.hsts) }, { key: 'xcto', label: 'X-Content-Type-Options', cell: (r) => yes(r.xcto) }, { key: 'referrer', label: 'Referrer-Policy', cell: (r) => yes(r.referrer) }, { key: 'csp', label: 'CSP', cell: (r) => yes(r.csp) }, { key: 'server', label: 'Server' }, { key: 'encoding', label: 'Compression' }],
      filters: [['All', () => true], ['HTTP URL', (r) => r.url.startsWith('http://')], ['Missing HSTS', (r) => !r.hsts], ['Missing X-Content-Type-Options', (r) => !r.xcto], ['Missing Referrer-Policy', (r) => !r.referrer], ['No compression', (r) => !r.encoding]] },

    { key: 'external', label: 'External', source: 'external', cols: [{ key: 'url', label: 'Address', cls: 'u', w: 320 }, { key: 'status', label: 'Status', cell: (r) => (r.checked ? <Status code={r.status} /> : <span className="faint">not checked</span>) }, { key: 'inlinks', label: 'Inlinks', r: true }, { key: 'anchor', label: 'Anchor', w: 180 }, { key: 'first_source', label: 'First found on', cls: 'u', cell: (r) => shortUrl(r.first_source) }],
      filters: [['All', () => true], ['Checked', (r) => r.checked], ['Broken (4xx, 5xx, no response)', (r) => r.checked && (r.status >= 400 || r.status === 0)], ['Redirects', (r) => r.status >= 300 && r.status < 400], ['Nofollow', (r) => r.nofollow > 0]] },

    { key: 'sitemaps', label: 'Sitemaps', source: 'sitemaps', cols: [{ key: 'url', label: 'Address', cls: 'u', w: 280, cell: (r) => shortUrl(r.url), csv: (r) => r.url }, { key: 'status', label: 'Status', cell: (r) => <Status code={r.status} /> }, { key: 'index_reason', label: 'Indexability', w: 160 },
      { key: 'linked', label: 'Linked internally', cell: (r) => yes(r.linked) }, { key: 'sitemap', label: 'Sitemap file', cls: 'u', cell: (r) => shortUrl(r.sitemap) }],
      filters: [['All', () => true], ['Non-indexable in sitemap', (r) => !r.indexable], ['Orphan (not linked)', (r) => !r.linked], ['Redirecting', (r) => r.status >= 300 && r.status < 400], ['Errors', (r) => r.status >= 400 || r.status === 0]] },
  ];
}
