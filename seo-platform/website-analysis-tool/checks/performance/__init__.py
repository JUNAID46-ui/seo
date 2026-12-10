"""Module 3: performance. Field data (CrUX) confirms, lab data (Lighthouse) explains."""
from collections import Counter

from checks.context import Ctx
from scoring.root_cause import n

FIXES = {
    "render-blocking-resources": "Defer non critical JS, inline critical CSS and load the rest asynchronously.",
    "render-blocking-insight": "Defer non critical JS, inline critical CSS and load the rest asynchronously.",
    "unused-javascript": "Remove unused plugins and libraries and load scripts only where they are used.",
    "unused-css-rules": "Purge unused CSS.",
    "modern-image-formats": "Convert images to WebP or AVIF.",
    "image-delivery-insight": "Convert to WebP/AVIF, compress, and serve correctly sized images with srcset.",
    "uses-responsive-images": "Serve correctly sized images with srcset and sizes.",
    "offscreen-images": 'Add loading="lazy" to images below the fold.',
    "server-response-time": "Add page caching, a CDN, and faster hosting.",
    "uses-long-cache-ttl": "Cache versioned static files for one year.",
    "cache-insight": "Cache versioned static files for one year.",
    "uses-text-compression": "Enable Brotli or Gzip.",
    "lcp-discovery-insight": 'Put the LCP image in the HTML with fetchpriority="high" and without loading="lazy".',
    "prioritize-lcp-image": 'Preload the LCP image with fetchpriority="high".',
    "third-parties-insight": "Delay chat widgets, pixels and embeds until user interaction.",
    "third-party-summary": "Delay chat widgets, pixels and embeds until user interaction.",
}


def run(c: Ctx):
    times = sorted(p["response_ms"] for p in c.html if p["response_ms"])
    median = times[len(times) // 2] if times else 0
    if median > 800:
        c.add(key="slow-ttfb", module="Performance", title=f"Slow server response (median {median} ms across {len(times)} pages)", impact=3, effort=3,
              confidence="Likely", source="Crawler timing",
              detail="Measured from the machine running the audit, so location matters. Above 800 ms is slow by web.dev guidance.",
              fix="Full page caching, a CDN, and faster hosting. For WordPress add an object cache (Redis).")
    # One merged row per key (P2-03 follow-up): several poor pages used to
    # emit one same-key row each. Rows are collected per key first, then a
    # single row is emitted listing every affected page.
    _field, _lab = {}, []
    for r in c.psi:
        if r.get("error"):
            continue
        f = r.get("field") or r.get("origin_field")
        lab = r.get("lab") or {}
        fixes = " ".join(FIXES.get(o["id"], o["title"]) for o in lab.get("opportunities", [])[:3])
        lcp_el = f" LCP element: {lab['lcp_element'][:150]}" if lab.get("lcp_element") else ""
        src = "CrUX field data (page)" if r.get("field") else "CrUX field data (whole origin)"
        if f:
            poor = [m for m in f["metrics"] if m["category"] == "SLOW"]
            avg = [m for m in f["metrics"] if m["category"] == "AVERAGE"]
            if poor:
                _field.setdefault("cwv-poor", []).append((r["url"], r["strategy"], poor, fixes, lcp_el, src))
            elif avg:
                _field.setdefault("cwv-avg", []).append((r["url"], r["strategy"], avg, fixes, lcp_el, src))
        elif lab and lab.get("score", 100) < 50:
            _lab.append((r["url"], r["strategy"], lab, fixes))
    if _field.get("cwv-poor"):
        _add_field(c, "cwv-poor", _field["cwv-poor"], impact=4, effort=4, phrase="poor for real users")
    if _field.get("cwv-avg"):
        _add_field(c, "cwv-avg", _field["cwv-avg"], impact=3, effort=3, phrase="need improvement")
    if _lab:
        _add_lab(c, _lab)
    _deep(c)


def _uniq(seq):
    return list(dict.fromkeys(seq))


def _ev_add(ev, url, strategy, text):
    # ev: url -> [(strategy, text)]. Same URL twice (e.g. mobile + desktop
    # rows) keeps both readings; the strategy label is only added when a URL
    # actually has more than one reading, so the usual single reading stays
    # exactly the old per-page wording.
    ev.setdefault(url, []).append((strategy, text))


def _ev_build(ev):
    return {u: "; ".join(f"({s}) {t}" if len(parts) > 1 else t for s, t in parts)
            for u, parts in ev.items()}


def _add_field(c, key, rows, impact, effort, phrase):
    # rows: (url, strategy, metrics, fixes, lcp_el, source). Metric wording
    # is unchanged from the old per-page rows, one sentence per page.
    pages = _uniq(r[0] for r in rows)
    metrics = _uniq(m["metric"] for _, _, ms, _, _, _ in rows for m in ms)
    strategies = _uniq(r[1] for r in rows)
    srcs = _uniq(r[5] for r in rows)
    ev = {}
    detail = []
    for url, strategy, ms, _, lcp_el, _ in rows:
        # Same metric wording as the old per-page rows.
        frag = ", ".join(f"{m['metric']} p75 {m['p75']}{m['unit']}" + (f" (good is under {m['good']}{m['unit']})" if key == "cwv-poor" else "") for m in ms)
        _ev_add(ev, url, strategy, frag)
        detail.append(f"{url}: {frag}." + lcp_el)
    fixes = " ".join(_uniq(f for _, _, _, f, _, _ in rows if f))
    c.add(key=key, module="Performance",
          title=f"Core Web Vitals {phrase} on {n(len(pages), 'page')}: {', '.join(metrics)} ({', '.join(strategies)})",
          impact=impact, effort=effort, source=srcs[0] if len(srcs) == 1 else "CrUX field data",
          pages=pages, evidence=_ev_build(ev),
          fix=fixes or ("See the PageSpeed report." if key == "cwv-poor" else ""),
          detail=" ".join(detail))


def _add_lab(c, rows):
    # rows: (url, strategy, lab, fixes).
    pages = _uniq(r[0] for r in rows)
    strategies = _uniq(r[1] for r in rows)
    ev = {}
    detail = []
    for url, strategy, lab, _ in rows:
        text = ", ".join(f"{m['title']} {m['value']}" for m in lab["metrics"])
        _ev_add(ev, url, strategy, f"Lab score {lab['score']}; {text}")
        detail.append(f"{url} has too little Chrome traffic for CrUX field data. Lab: {text}")
    c.add(key="lab-slow", module="Performance",
          title=f"Lab performance score {min(lab['score'] for _, _, lab, _ in rows)} on {n(len(pages), 'page')} ({', '.join(strategies)}), no real user data yet",
          impact=3, effort=3, confidence="Likely", source="Lighthouse lab (PageSpeed API)",
          pages=pages, evidence=_ev_build(ev), fix=" ".join(_uniq(f for _, _, _, f in rows if f)),
          detail=" ".join(detail))


# ---------- Deep performance from the crawl itself (P1-12) ----------
# PageSpeed only covers the top psi_pages pages and only when a PSI key is
# set, so a 300-page site gets lab data for 3 of them. These aggregates come
# from the crawl instead: every HTML page already carries its resource counts
# in res, so all pages are measured, no key needed. PSI stays the lab-data
# source — in particular unused CSS/JS cannot be measured from a static
# crawl (it needs runtime coverage), so it is deliberately NOT estimated
# here; PSI opportunities still report it for the pages they cover.
BLOCKING_MIN = 5            # render-blocking <script>/<link> in <head> on one page
HEAVY_RESOURCES_MIN = 20    # external JS + CSS files on one page
HEAVY_INLINE_BYTES = 100_000  # inline JS + CSS bytes on one page (~100 KB)
THIRD_PARTY_HOSTS_MIN = 3   # distinct third-party hosts site-wide
THIRD_PARTY_SHARE_MIN = 0.5  # top host appears on at least half the pages


def _kb(b: int) -> str:
    return f"{b / 1024:.0f} KB"


def _deep(c: Ctx):
    pages = [p for p in c.html if p.get("res")]
    if not pages:
        return

    def res(p):
        return p.get("res") or {}

    # Render-blocking resources in <head>: scripts without async/defer and
    # stylesheets, counted per page at crawl time (extract.resources).
    blocked = []
    for p in pages:
        r = res(p)
        total = (r.get("blocking_scripts") or 0) + (r.get("blocking_styles") or 0)
        if total >= BLOCKING_MIN:
            blocked.append((total, r.get("blocking_scripts") or 0, r.get("blocking_styles") or 0, p))
    if blocked:
        blocked.sort(key=lambda t: -t[0])
        c.add(key="render-blocking-resources", module="Performance",
              title=f"{n(len(blocked), 'page')} with {BLOCKING_MIN}+ render-blocking resources in <head>",
              impact=3, effort=2, source="Crawler (head scripts and stylesheets)",
              detail="Scripts in <head> without async/defer and stylesheets in <head> delay first paint on every visit. "
                     f"Worst page has {blocked[0][0]} blocking resources ({blocked[0][1]} scripts, {blocked[0][2]} stylesheets).",
              fix="Defer non critical JS, inline critical CSS and load the rest asynchronously.",
              pages=[p["url"] for _, _, _, p in blocked],
              evidence={"pages": [{"Page": p["url"], "Blocking scripts": b, "Blocking stylesheets": s, "Total": t}
                                  for t, b, s, p in blocked[:5]]})

    # Heavy JS/CSS: many external files, or a lot of inline JS/CSS.
    # External file sizes are NOT measured — the crawler fetches HTML only,
    # never the linked files — so the check says so instead of guessing.
    heavy = []
    for p in pages:
        r = res(p)
        files = (r.get("scripts") or 0) + (r.get("styles") or 0)
        inline = (r.get("inline_js_bytes") or 0) + (r.get("inline_css_bytes") or 0)
        if files >= HEAVY_RESOURCES_MIN or inline >= HEAVY_INLINE_BYTES:
            heavy.append((files, inline, p))
    if heavy:
        heavy.sort(key=lambda t: (-t[0], -t[1]))
        files, inline, worst = heavy[0]
        c.add(key="heavy-js-css", module="Performance",
              title=f"{n(len(heavy), 'page')} load {HEAVY_RESOURCES_MIN}+ JS/CSS files or {HEAVY_INLINE_BYTES // 1000} KB+ inline JS/CSS",
              impact=2, effort=2, source="Crawler (resource counts and inline bytes)",
              detail=f"Worst page loads {files} JS/CSS files with {_kb(inline)} inline JS/CSS. "
                     "External JS/CSS file sizes are not measured: the crawler fetches HTML only, so totals are file counts plus measured inline bytes.",
              fix="Remove unused plugins and libraries, bundle what remains, and load scripts only where they are used.",
              pages=[p["url"] for _, _, p in heavy],
              evidence={"pages": [{"Page": p["url"], "JS/CSS files": f, "Inline JS/CSS": _kb(i)} for f, i, p in heavy[:5]]})

    # Third-party bloat: which hosts dominate, and on what share of pages.
    # (site_quality already flags a high average host count as
    # third-party-heavy; this one fires on dominance — one host everywhere.)
    counts = Counter(h for p in pages for h in (res(p).get("third_party") or []))
    if len(counts) >= THIRD_PARTY_HOSTS_MIN and counts:
        top_host, top_n = counts.most_common(1)[0]
        share = top_n / len(pages)
        if share >= THIRD_PARTY_SHARE_MIN:
            c.add(key="third-party-bloat", module="Performance",
                  title=f"{top_host} loads on {top_n} of {len(pages)} pages ({share:.0%}) across {len(counts)} third-party hosts",
                  impact=2, effort=2, source="Crawler (third-party hosts per page)",
                  detail=f"{top_host} is on {share:.0%} of pages; {len(counts)} distinct third-party hosts appear site-wide. "
                         "Each host adds DNS, connection and script work on every page that loads it.",
                  fix="Delay chat widgets, pixels and embeds until user interaction.",
                  pages=[p["url"] for p in pages if top_host in (res(p).get("third_party") or [])],
                  evidence={"hosts": [{"Host": h, "Pages": k, "Share": f"{k / len(pages):.0%}"}
                                      for h, k in counts.most_common(10)]})
