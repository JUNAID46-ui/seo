"""Raw HTML vs JavaScript rendered vs mobile user agent. Also what the
browser itself sees while rendering: console errors, failed requests and
lab Core Web Vitals (captured by crawler.engine.RenderCapture)."""
from checks.context import Ctx

# Poor thresholds match the CrUX thresholds in integrations/pagespeed.py
# (good LCP 2500 ms / CLS 0.1 / INP 200 ms). The lab render is measured in
# headless Chromium on the machine running the audit, so it is lab data,
# not real-user field data — the issue says so.
CWV_POOR = {"lcp_ms": 4000, "cls": 0.25, "inp_ms": 500}
CWV_GOOD = {"lcp_ms": 2500, "cls": 0.1, "inp_ms": 200}
CWV_LABEL = {"lcp_ms": "LCP", "cls": "CLS", "inp_ms": "INP"}
CWV_UNIT = {"lcp_ms": " ms", "cls": "", "inp_ms": " ms"}


def poor_cwv(cwv: dict | None) -> list[dict]:
    """Metrics in a rendered page's CWV dict that are over the poor threshold.
    A missing or null metric (e.g. INP, which needs a real interaction)
    is never flagged."""
    if not cwv:
        return []
    out = []
    for key, poor in CWV_POOR.items():
        v = cwv.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > poor:
            out.append({"metric": CWV_LABEL[key], "value": v, "unit": CWV_UNIT[key], "poor": poor, "good": CWV_GOOD[key]})
    return out


def _browser_runtime(c: Ctx):
    """Issues from what the browser saw while rendering the sample: console
    errors, failed requests and lab Core Web Vitals. Pages whose render
    failed carry rendered.error and are skipped; pages rendered in js mode
    have no capture keys and are quiet by default."""
    r = [p for p in c.html if p.get("rendered") and not p["rendered"].get("error")]
    errs = [(p, p["rendered"].get("console_errors") or []) for p in r]
    errs = [(p, e) for p, e in errs if e]
    if errs:
        c.add(key="js-console-errors", module="Rendering",
              title=f"JavaScript errors in the browser console on {len(errs)} sampled page{'s' if len(errs) != 1 else ''}",
              impact=4, effort=3, source="Crawler + headless Chromium",
              detail="The page loads, but its JavaScript throws errors in the browser. A broken script can stop menus, forms, carts and tracking from working, and Google's renderer sees the same errors.",
              fix="Open each page in a browser, read the console error, and fix the script it names (usually a missing file, a wrong variable, or a third-party script that failed to load).",
              pages=[p["url"] for p, _ in errs], evidence={p["url"]: e[:5] for p, e in errs})
    failed = [(p, p["rendered"].get("failed_requests") or []) for p in r]
    failed = [(p, f) for p, f in failed if f]
    if failed:
        c.add(key="js-failed-requests", module="Rendering",
              title=f"{sum(len(f) for _, f in failed)} requests fail in the browser on {len(failed)} sampled page{'s' if len(failed) != 1 else ''}",
              impact=3, effort=3, source="Crawler + headless Chromium",
              detail="Requests the page itself makes (scripts, APIs, images, fonts) return 4xx/5xx or never complete. A page can look fine in raw HTML while the content its JavaScript fetches is missing. Requests the crawler blocks on purpose (images, fonts, analytics beacons) are not counted.",
              fix="Fix or remove the failing URLs: restore the missing file or API endpoint, or drop the request if it is no longer needed.",
              pages=[p["url"] for p, _ in failed],
              evidence={p["url"]: [f"{x.get('url')} ({x.get('status') or x.get('error')})" for x in f[:5]] for p, f in failed})
    poor = [(p, poor_cwv(p["rendered"].get("cwv"))) for p in r]
    poor = [(p, m) for p, m in poor if m]
    if poor:
        c.add(key="cwv-lab-poor", module="Rendering",
              title=f"Core Web Vitals poor in the lab render on {len(poor)} sampled page{'s' if len(poor) != 1 else ''}",
              impact=4, effort=4, source="Crawler + headless Chromium",
              detail="Lab measurement in headless Chromium on the machine running the audit, not real-user CrUX field data — treat it as a pointer to slow pages, then confirm with PageSpeed field data. Poor is LCP over 4000 ms, CLS over 0.25, INP over 500 ms (good is under 2500 ms / 0.1 / 200 ms). INP only appears when the page is interacted with, so a passive render usually has no INP.",
              fix="For slow LCP: preload the hero image or text, remove render-blocking scripts above the fold, and speed up the server response. For CLS: give images and embeds fixed width and height and stop injecting content above existing content. For INP: split long JavaScript tasks and defer third-party scripts.",
              pages=[p["url"] for p, _ in poor],
              evidence={p["url"]: "; ".join(f"{m['metric']} {m['value']}{m['unit']} (poor is over {m['poor']}{m['unit']}, good is under {m['good']}{m['unit']})" for m in ms) for p, ms in poor})


def run(c: Ctx):
    r = [p for p in c.html if p["rendered"] and not p["rendered"].get("error")]
    raw_words = lambda p: p["rendered"].get("raw_words", p["word_count"] or 0)
    js = [p for p in r if p["rendered"]["words"] > 150 and raw_words(p) < p["rendered"]["words"] * 0.5]
    if js:
        c.add(key="js-content", module="Rendering", title=f"Main content only appears after JavaScript on {len(js)} sampled pages", impact=4, effort=4,
              detail="Googlebot renders JavaScript later in a second wave, and most AI crawlers do not run it at all.", fix="Server render or prerender the main content.",
              pages=[p["url"] for p in js], evidence={p["url"]: f"raw {raw_words(p)} words, rendered {p['rendered']['words']}" for p in js}, source="Crawler + headless Chromium")
    title = [p for p in r if p["rendered"].get("title") and p["rendered"]["title"] != p["rendered"].get("raw_title", p["title"])]
    if title:
        c.add(key="js-title", module="Rendering", title=f"Title changes after JavaScript on {len(title)} pages", impact=3, effort=3, confidence="Likely",
              detail="Raw and rendered titles differ, so different crawlers may see different titles.", fix="Output the final title in the server HTML.",
              pages=[p["url"] for p in title], evidence={p["url"]: f'raw "{p["rendered"].get("raw_title", p["title"])}" vs rendered "{p["rendered"]["title"]}"' for p in title}, source="Crawler + headless Chromium")
    links = [p for p in r if p["rendered"].get("mode") != "js" and p["rendered"].get("links", 0) > 10 and p["outlinks"] < p["rendered"]["links"] * 0.5]
    if links:
        c.add(key="js-links", module="Rendering", title=f"Most internal links are injected by JavaScript on {len(links)} pages", impact=3, effort=3,
              detail="Links that only exist after JS are discovered later or not at all.", fix="Render navigation and content links as plain <a href> in the server HTML.",
              pages=[p["url"] for p in links], source="Crawler + headless Chromium")
    desk = lambda p: (p["rendered"] or {}).get("raw_words", p["word_count"] or 0)
    mob = [p for p in c.html if p["mobile"] and (p["mobile"].get("status") != p["status"] or (p["mobile"].get("words") is not None and desk(p) > 100 and p["mobile"]["words"] < desk(p) * 0.7))]
    if mob:
        c.add(key="mobile-mismatch", module="Rendering", title=f"Mobile version differs from desktop on {len(mob)} sampled pages", impact=3, effort=3, confidence="Needs manual check",
              detail="Google uses mobile first indexing, so the mobile HTML is what gets indexed.", fix="Serve the same main content to mobile and desktop.",
              pages=[p["url"] for p in mob], evidence={p["url"]: f"desktop {p['status']}/{desk(p)} words, mobile {p['mobile'].get('status')}/{p['mobile'].get('words')} words" for p in mob})
    _browser_runtime(c)
