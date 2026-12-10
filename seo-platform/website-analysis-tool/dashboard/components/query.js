// Filter language for the URL grid.
//   status:4xx  status:301  depth:>3  inlinks:<=1  words:100..300  indexable:no
//   canonical:other  robots:noindex  template:/blog/*  title:"free shipping"  -source:sitemap
// Bare words match the URL or title. A leading "-" negates a term.

export const FIELDS = {
  status: { key: 'status', type: 'status' },
  depth: { key: 'depth', type: 'num' },
  inlinks: { key: 'inlinks', type: 'num' },
  outlinks: { key: 'outlinks', type: 'num' },
  words: { key: 'word_count', type: 'num' },
  ms: { key: 'response_ms', type: 'num' },
  bytes: { key: 'bytes', type: 'num' },
  titlelen: { key: 'title_len', type: 'num' },
  metalen: { key: 'meta_len', type: 'num' },
  h1: { key: 'h1_count', type: 'num' },
  jswords: { key: 'js_words', type: 'num' },
  indexable: { key: 'indexable', type: 'bool' },
  canonical: { key: 'canonical', type: 'text' },
  robots: { key: 'meta_robots', type: 'text' },
  template: { key: 'template', type: 'text' },
  source: { key: 'source', type: 'text' },
  title: { key: 'title', type: 'text' },
  url: { key: 'url', type: 'text' },
  schema: { key: 'schema', type: 'text' },
  reason: { key: 'index_reason', type: 'text' },
};

function tokens(q) {
  return (q.match(/-?[\w]+:"[^"]*"|-?[\w]+:\S+|"[^"]*"|\S+/g) || []).map((t) => t.replace(/"/g, ''));
}

function numTest(expr) {
  let m;
  if ((m = expr.match(/^(\d+(?:\.\d+)?)\.\.(\d+(?:\.\d+)?)$/))) return (v) => v != null && v >= +m[1] && v <= +m[2];
  if ((m = expr.match(/^(>=|<=|>|<|=)?(\d+(?:\.\d+)?)$/))) {
    const n = +m[2];
    return { '>': (v) => v > n, '<': (v) => v < n, '>=': (v) => v >= n, '<=': (v) => v <= n }[m[1]] || ((v) => v === n);
  }
  return null;
}

function textTest(expr) {
  const e = expr.toLowerCase();
  if (e.includes('*')) {
    const re = new RegExp('^' + e.split('*').map((s) => s.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$');
    return (v) => re.test(String(v ?? '').toLowerCase());
  }
  return (v) => String(v ?? '').toLowerCase().includes(e);
}

// Returns { test(row) => bool, error }
export function compile(q) {
  const tests = [];
  for (const raw of tokens(q.trim())) {
    const neg = raw.startsWith('-') && raw.length > 1;
    const t = neg ? raw.slice(1) : raw;
    const m = t.match(/^(\w+):(.*)$/);
    let fn;
    if (m && FIELDS[m[1].toLowerCase()]) {
      const f = FIELDS[m[1].toLowerCase()];
      const val = m[2];
      if (f.type === 'num') {
        const n = numTest(val);
        if (!n) return { error: `"${m[1]}" needs a number, a comparison (>3, <=1) or a range (100..300)` };
        fn = (r) => n(r[f.key]);
      } else if (f.type === 'bool') {
        const want = /^(yes|true|1)$/i.test(val);
        if (!/^(yes|no|true|false|1|0)$/i.test(val)) return { error: `"${m[1]}" takes yes or no` };
        fn = (r) => Boolean(r[f.key]) === want;
      } else if (f.type === 'status') {
        if (/^[1-5]xx$/i.test(val)) { const c = +val[0]; fn = (r) => r.status != null && Math.floor(r.status / 100) === c; }
        else if (val === 'error' || val === '0') fn = (r) => r.status === 0 || r.status == null;
        else { const n = numTest(val); if (!n) return { error: 'status takes 200, 4xx, >=400 or error' }; fn = (r) => n(r.status); }
      } else fn = ((tt) => (r) => tt(r[f.key]))(textTest(val));
    } else if (m) {
      return { error: `Unknown field "${m[1]}". Press ? for the field list.` };
    } else {
      const tt = textTest(t);
      fn = (r) => tt(r.url) || tt(r.title);
    }
    tests.push(neg ? (r) => !fn(r) : fn);
  }
  return { test: (r) => tests.every((f) => f(r)) };
}
