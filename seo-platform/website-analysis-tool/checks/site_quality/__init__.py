"""Checks found in manual audits that crawlers usually miss.

Sitemap systems, leaked shortcodes, heading hygiene, Open Graph and brand name consistency, image alt quality,
URL hygiene, local business data (NAP, hours, ZIP lists), third party scripts and plugin versions,
security headers and AI search readiness. Everything is rule based and reproducible.
"""
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from difflib import SequenceMatcher
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from checks.contact import _site_domain
from checks.content_integrity import _find_cities, _norm_text, business_city
from checks.context import Ctx
from checks.onpage import PLACEHOLDER_FLAG_KINDS  # onpage imports only checks.context + crawler.parse: no cycle
from scoring.root_cause import n
from crawler.extract import SHARED_BLOCK_KIND, SOFTWARE_LABELS, SOFTWARE_VERSION, US_STATES, alt_problems
from crawler.parse import bare_host
from crawler.robots import allows

ARTICLE_PATH = re.compile(r"/(blog|blogs|news|articles?|posts?|insights|guides?)/", re.I)
SEARCH_BOTS = [("Googlebot", "Google Search and AI Overviews", 5), ("Bingbot", "Bing and Copilot", 4), ("OAI-SearchBot", "ChatGPT search", 4),
               ("PerplexityBot", "Perplexity", 4), ("Claude-SearchBot", "Claude search", 3), ("GPTBot", "OpenAI model training", 1), ("Google-Extended", "Gemini training", 1)]
SECURITY = [("strict-transport-security", "HSTS", 2), ("x-content-type-options", "X-Content-Type-Options", 1), ("referrer-policy", "Referrer-Policy", 1),
            ("content-security-policy", "Content-Security-Policy", 1), ("x-frame-options", "X-Frame-Options or CSP frame-ancestors", 1)]


def _pages(c: Ctx):
    for p in c.html:
        p["og"] = p.get("og") or {}
        p["heads"] = p.get("heads") or []
        p["footers"] = p.get("footers") or []
        p["hidden_blocks"] = p.get("hidden_blocks") or []
        p["flags"] = p.get("flags") or []
        p["res"] = p.get("res") or {}
        p["nap"] = p.get("nap") or {}
        p["headers"] = p.get("headers") or {}
    return c.html


# ---------- Broken images (probed, not guessed) ----------
# Alt text checks cannot see a missing file. Every unique image URL is
# fetched once (HEAD, GET fallback for servers that refuse HEAD) so a 404
# is reported with the image and the pages that show it. The whole step
# is time boxed: a slow host must not stall the audit.
IMG_PROBE_MAX = 2000
IMG_PROBE_WORKERS = 10
IMG_PROBE_TIMEOUT_S = 10.0
IMG_PROBE_BUDGET_S = 120.0


def _probe_one(client: httpx.Client, url: str) -> tuple[bool, str]:
    try:
        r = client.head(url)
        if r.status_code in (405, 501):
            r = client.get(url)
    except httpx.HTTPError as e:
        # A dead host fails GET the same way it failed HEAD (connection
        # refused, DNS failure, timeout), so retrying doubles the cost of
        # every probe on a down host and halves how many images fit in
        # the probe budget. Only retry for other transport errors, where
        # HEAD itself may be the problem (e.g. the server drops HEAD).
        if isinstance(e, (httpx.ConnectError, httpx.TimeoutException)):
            return False, f"unreachable ({type(e).__name__})"
        try:
            r = client.get(url)
        except httpx.HTTPError as e:
            return False, f"unreachable ({type(e).__name__})"
    if r.status_code >= 400:
        return False, f"HTTP {r.status_code}"
    return True, str(r.status_code)


def _probe_images(urls, transport=None) -> dict:
    seen = list(dict.fromkeys(u for u in urls if u and u.startswith(("http://", "https://"))))[:IMG_PROBE_MAX]
    if not seen:
        return {}
    out = {}
    deadline = time.monotonic() + IMG_PROBE_BUDGET_S
    with httpx.Client(timeout=httpx.Timeout(IMG_PROBE_TIMEOUT_S, connect=5.0), follow_redirects=True, transport=transport) as client:
        # No `with` on the executor: leaving one waits for every queued
        # probe, which defeats the budget. Cancel the probes that never
        # started and return without waiting for the rest.
        ex = ThreadPoolExecutor(max_workers=IMG_PROBE_WORKERS)
        try:
            futs = {ex.submit(_probe_one, client, u): u for u in seen}
            pending = set(futs)
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                done, pending = wait(pending, timeout=remaining, return_when=FIRST_COMPLETED)
                for fut in done:
                    try:
                        out[futs[fut]] = fut.result()
                    except Exception:  # noqa: BLE001 - a single probe must never break the audit
                        out[futs[fut]] = (False, "probe error")
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    return out


def _img_broken(c: Ctx, transport=None):
    on_pages = {}
    for p in c.html:
        for i in p.get("images") or []:
            src = (i.get("src") or "").strip()
            if src:
                on_pages.setdefault(src, set()).add(p["url"])
    if not on_pages:
        return
    results = _probe_images(on_pages.keys(), transport=transport)
    bad = {u: v for u, v in results.items() if not v[0]}
    # Images the probe budget ran out on were never checked: dropping
    # them silently would report a clean bill of health for a site whose
    # image hosts are all down but slow to fail (they hang instead of
    # refusing). Report them as unchecked, distinct from confirmed
    # broken, so the audit still flags the site instead of saying
    # nothing. "checked" is the number actually probed, not the total.
    unchecked = sorted(u for u in on_pages if u not in results)
    if not bad and not unchecked:
        return
    total = len(on_pages)
    checked = len(results)
    if bad:
        title = f"{n(len(bad), 'image returns', 'images return')} an error or {'does' if len(bad) == 1 else 'do'} not load ({len(bad)} of {checked} checked)"
        detail = f"{len(bad)} of {checked} unique images probed across the site failed to load. Visitors see a broken image icon instead of the product or photo, and the page looks unfinished."
    else:
        title = f"{n(len(unchecked), 'image could', 'images could')} not be checked, the image host did not respond ({len(unchecked)} of {total} unchecked)"
        detail = f"{len(unchecked)} of {total} unique images could not be checked at all: their hosts did not answer within the probe budget, so they may be broken or just very slow. A visitor's browser would also give up waiting, so treat them as broken until a re-check loads them."
    if unchecked and bad:
        detail += f" {len(unchecked)} more {'image was' if len(unchecked) == 1 else 'images were'} not checked before the probe budget ran out and are listed as unchecked, not confirmed broken."
    c.add(key="img-broken", module="Images", title=title,
          impact=3, effort=2,
          confidence="Likely" if not bad else "Confirmed",
          detail=detail,
          fix="Re-upload the missing files to the same paths (or update the image URLs to the files that exist) and check the media library for files deleted during a migration. If the images are only unchecked, check the image hosts are up and re-run the audit.",
          pages=sorted({u for src in list(bad) + unchecked for u in on_pages[src]}),
          evidence={"broken": len(bad), "checked": checked, "unchecked": len(unchecked),
                    "images": ([{"Image": u, "Problem": v[1], "Pages": len(on_pages[u])} for u, v in sorted(bad.items())]
                               + [{"Image": u, "Problem": "not checked before probe budget expired", "Pages": len(on_pages[u])} for u in unchecked])[:30]})


def _footers(c: Ctx):
    """Duplicate and hidden footers, plus hidden main content and hidden headings.

    A page should have exactly one visible footer. Two footers usually
    mean the theme footer and a page builder footer are both active; a
    hidden one usually means the spare was hidden instead of removed.
    Hiding is only what the HTML itself shows (inline style, the hidden
    attribute, aria-hidden): a footer hidden only by an external
    stylesheet class cannot be seen statically. The same hiding test
    (crawler.extract.headings) marks hidden headings, e.g. leftover
    popup headings (B-N26, JR-07).
    """
    dup, hidden, hidden_content, hidden_heads = [], [], [], []
    for p in c.html:
        fs = p.get("footers") or []
        if len(fs) > 1:
            dup.append((p, fs))
        for f in fs:
            if f.get("hidden"):
                hidden.append((p, f))
        for b in p.get("hidden_blocks") or []:
            hidden_content.append((p, b))
        # B-N26 (JR-07): headings hidden inside an unused popup ("Inactive"
        # H2, "Cleaning Proccess") are invisible to visitors but still in
        # the DOM and still counted as headings. They are not main content
        # blocks, so they get their own issue rather than being folded into
        # hidden-content, whose evidence is main/article blocks of 300+
        # chars. Hidden state comes from crawler.extract.headings, which
        # records it with the same _hidden_how helper as footers.
        for h in p.get("heads") or []:
            if h.get("hidden"):
                hidden_heads.append((p, h))
    if dup:
        c.add(key="duplicate-footer", module="On-page",
              title=f"{n(len(dup), 'page has', 'pages have')} more than one footer",
              impact=2, effort=1,
              detail="Two footers render on the same page, so the links, contact details and copyright repeat. It is usually a theme footer plus a page builder footer, or a footer block pasted twice. Two footers with identical text still count: rendered twice is itself the bug.",
              fix="Keep one footer. In the theme customiser or the page builder's Theme Builder, disable the footer location you do not use and delete the duplicate block.",
              pages=[p["url"] for p, _ in dup],
              evidence={"pages": [{"Page": p["url"], "Footers": len(fs),
                                   "Footer 1": (fs[0].get("text") or "")[:120],
                                   "Footer 2": (fs[1].get("text") or "")[:120]} for p, fs in dup[:20]]})
    if hidden:
        hidden_links = sum(f.get("links", 0) for _, f in hidden)
        c.add(key="hidden-footer", module="On-page",
              title=f"{n(len(hidden), 'footer is', 'footers are')} hidden on {n(len({p['url'] for p, _ in hidden}), 'page')}",
              impact=2, effort=1, confidence="Confirmed",
              detail=f"A footer exists in the HTML but is hidden, so visitors never see its links or contact details while crawlers still read them. {hidden_links} links sit inside hidden footers; hidden links are a classic spam signal.",
              fix="Either show the footer (remove the hiding style or attribute) or delete it. Do not leave a second footer hidden in the page.",
              pages=sorted({p["url"] for p, _ in hidden}),
              evidence={"footers": [{"Page": p["url"], "Hidden by": f.get("hidden"), "Links inside": f.get("links", 0),
                                     "Text": (f.get("text") or "")[:120]} for p, f in hidden[:30]]})
    if hidden_content:
        c.add(key="hidden-content", module="On-page",
              title=f"{n(len(hidden_content), 'main content block is', 'main content blocks are')} hidden on {n(len({p['url'] for p, _ in hidden_content}), 'page')}",
              impact=3, effort=1, confidence="Confirmed",
              detail="The main content of the page is hidden with display:none, visibility:hidden, the hidden attribute or aria-hidden, so visitors see an empty page while the text is still in the HTML.",
              fix="Remove the hiding style or attribute from the main content, or delete the block if it should not be there.",
              pages=sorted({p["url"] for p, _ in hidden_content}),
              evidence={"blocks": [{"Page": p["url"], "Tag": b.get("tag"), "Hidden by": b.get("hidden"),
                                    "Characters": b.get("chars")} for p, b in hidden_content[:30]]})
    if hidden_heads:
        c.add(key="hidden-headings", module="On-page",
              title=f"{n(len(hidden_heads), 'heading is', 'headings are')} hidden on {n(len({p['url'] for p, _ in hidden_heads}), 'page')}",
              impact=2, effort=1, confidence="Confirmed",
              detail="Headings exist in the HTML but are hidden with display:none, visibility:hidden, the hidden attribute or aria-hidden, so visitors never see them while crawlers still read them as the page outline. Leftover headings from an unused popup or modal are the usual cause: they repeat on every page that uses the template.",
              fix="Delete the unused popup or modal block from the template, or remove the hiding style or attribute from headings that should be visible. Do not leave hidden headings in the page.",
              pages=sorted({p["url"] for p, _ in hidden_heads}),
              evidence={"headings": [{"Page": p["url"], "Level": f"H{h.get('l')}", "Heading": (h.get("t") or "")[:120],
                                     "Hidden by": h.get("hidden")} for p, h in hidden_heads[:30]]})


# ---------- Mixed content (P2-13 / B-N8) ----------
# Browsers block active mixed content (scripts, iframes) outright and
# warn on passive mixed content (images, stylesheets), so an https page
# can render broken or insecure while its HTML looks fine. The check
# uses only the http:// asset URLs the extractor already collected
# (crawler/extract.py resources(): "insecure") — nothing is fetched.
# An http:// asset from another domain is the worst case: the page
# hands its visitors to a host the site does not control.
ACTIVE_MIXED = {"script", "iframe"}


def _mixed_content(c: Ctx):
    rows = []
    for p in c.html:
        if urlsplit(p["url"]).scheme != "https":
            continue
        host = bare_host(urlsplit(p["url"]).hostname)
        for a in (p.get("res") or {}).get("insecure") or []:
            url = (a.get("url") or "").strip()
            if not url:
                continue
            rows.append({"Page": p["url"], "Type": a.get("type") or "", "Resource": url,
                         "Cross-domain": "yes" if bare_host(urlsplit(url).hostname) != host else "no"})
    if not rows:
        return
    pages = len({r["Page"] for r in rows})
    xd = sum(1 for r in rows if r["Cross-domain"] == "yes")
    active = any(r["Type"] in ACTIVE_MIXED for r in rows)
    title = f"{n(len(rows), 'http:// resource loads', 'http:// resources load')} on {n(pages, 'https page')}"
    if xd:
        title += f" — {xd} from another domain"
    c.add(key="mixed-content", module="Security",
          title=title,
          impact=3 if active else 2, effort=1,
          detail=(f"{len(rows)} insecure resource{'s' if len(rows) > 1 else ''} load over http:// on https pages. "
                  "Browsers block http:// scripts and iframes on a secure page outright, so that content never runs, "
                  "and warn on http:// images and stylesheets. "
                  + (f"{xd} of them come from another domain, so the page hands its visitors to a host the site does not control. " if xd else "")
                  + "Mixed content also breaks the padlock, so visitors see the page as not secure."),
          fix="Serve every asset over https:// — change http:// URLs in templates, plugins and content to https:// (or a protocol-relative URL), and host third-party files locally if the source has no https version. Then re-crawl to confirm nothing insecure remains.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"resources": rows[:30]})


def _missing_security_headers(headers: dict) -> list[str]:
    h = {k.lower(): v for k, v in (headers or {}).items()}
    return [label for key, label, _w in SECURITY
            if key not in h and not (key == "x-frame-options" and "frame-ancestors" in (h.get("content-security-policy") or ""))]


# ---------- Security headers across pages (P1-10) ----------
# The homepage check in run() is not enough: inner pages served by a
# different template, plugin or CDN rule can miss HSTS while the home
# page passes. Sample the shallowest non-home pages and reuse the
# headers the crawler already stored for them (HEADER_KEYS), so this
# costs no extra requests. Cache-Control / content-encoding are shown
# in the evidence but not flagged: a dynamic page may legitimately
# have no cache or no compression.
HEADER_SAMPLE_PAGES = 10


def _security_headers_pages(c: Ctx):
    if not c.html:
        return
    home = next((p for p in c.html if p["depth"] == 0), c.html[0])
    sampled = sorted((p for p in c.html if p is not home and (p.get("headers") or {})),
                     key=lambda p: (p.get("depth") is None, p.get("depth") or 0))[:HEADER_SAMPLE_PAGES]
    rows = []
    for p in sampled:
        missing = _missing_security_headers(p["headers"])
        if missing:
            rows.append({"Page": p["url"], "Missing": ", ".join(missing),
                         "Cache-Control": (p["headers"].get("cache-control") or "none")[:60],
                         "Compression": p["headers"].get("content-encoding") or "none"})
    if not rows:
        return
    c.add(key="security-headers-pages", module="Security",
          title=f"{len(rows)} of {len(sampled)} sampled pages are missing security headers",
          impact=2 if any("HSTS" in r["Missing"] for r in rows) else 1, effort=1,
          detail="The homepage sends the security headers, but these inner pages do not. A visitor who lands directly on one of them (from search, a link or an ad) gets no HSTS downgrade protection, no MIME sniffing protection and no clickjacking protection on that page.",
          fix="Apply the headers site-wide, not just on the homepage: in the server or CDN config (or the security plugin) so every response carries Strict-Transport-Security, Content-Security-Policy, X-Content-Type-Options, Referrer-Policy and X-Frame-Options.",
          pages=[r["Page"] for r in rows], evidence={"pages": rows})


# ---------- Exposed files (P1-10, probed, not guessed) ----------
# A short fixed list of well-known sensitive paths, probed on the audited
# site only (the crawl already confirmed permission). No brute-forcing
# and no scanning beyond this list. A 200 alone is not enough: many
# sites answer every unknown path with the homepage (soft 404), so the
# body must also contain content only the real file has.
EXPOSED_PATHS = ("/.env", "/.git/HEAD", "/.git/config", "/wp-config.php", "/phpinfo.php", "/.svn/entries")
EXPOSED_MARKERS = {
    "/.env": (re.compile(r"^[A-Z_][A-Z0-9_]*=", re.M), "KEY=value lines"),
    "/.git/HEAD": (re.compile(r"^ref:\s*refs/", re.M), "a git ref"),
    "/.git/config": (re.compile(r"^\[core\]", re.M), "a [core] section"),
    "/wp-config.php": (re.compile(r"DB_NAME|<\?php", re.I), "WordPress config constants"),
    "/phpinfo.php": (re.compile(r"phpinfo\(\)|PHP Version", re.I), "phpinfo() output"),
    "/.svn/entries": (re.compile(r"^\d+\s*$|<entry", re.M), "svn entries"),
}
EXPOSED_PROBE_WORKERS = 4
EXPOSED_PROBE_TIMEOUT_S = 10.0
# Overall budget for the six probes (round 35): 6 paths, 4 workers, a
# 10s per-request timeout. A path that answers HEAD slowly and then
# needs a GET for its body can cost 20s, so two waves of probes could
# cost 40s without a cap. 30s covers a full slow first wave plus the
# start of the second, and is far below the image probe's 120s budget
# for up to 2000 URLs, so a blackholed host can never stall the audit
# for more than 30s. Paths the budget cuts off are reported as
# unchecked by _probe_exposed, not silently dropped (round 30 E6
# pattern, same as _img_broken).
EXPOSED_PROBE_BUDGET_S = 30.0


def _probe_exposed_one(client: httpx.Client, url: str) -> tuple[bool, str]:
    try:
        r = client.head(url)
        if r.status_code in (405, 501):
            r = client.get(url)
        elif r.status_code == 200:
            r = client.get(url)  # HEAD has no body; the body is what proves exposure
    except httpx.HTTPError as e:
        # Same as _probe_one (round 30 E6): a dead host fails GET the
        # same way it failed HEAD (connection refused, DNS failure,
        # timeout), so retrying doubles the cost of every probe on a
        # down host and halves how many of the six paths fit in the
        # probe budget. Only retry for other transport errors, where
        # HEAD itself may be the problem (e.g. the server drops HEAD).
        if isinstance(e, (httpx.ConnectError, httpx.TimeoutException)):
            return False, f"unreachable ({type(e).__name__})"
        try:
            r = client.get(url)
        except httpx.HTTPError as e:
            return False, f"unreachable ({type(e).__name__})"
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}"
    body = (r.text or "").strip()
    if len(body) < 10:
        return False, "HTTP 200 but empty"
    rx, what = EXPOSED_MARKERS.get(urlsplit(url).path, (None, ""))
    if rx and not rx.search(body):
        return False, "HTTP 200 but no exposed content (soft 404 page?)"
    return True, f"HTTP 200, contains {what}"


def _probe_exposed_urls(urls, transport=None) -> dict:
    seen = list(dict.fromkeys(u for u in urls if u and u.startswith(("http://", "https://"))))
    if not seen:
        return {}
    out = {}
    deadline = time.monotonic() + EXPOSED_PROBE_BUDGET_S
    with httpx.Client(timeout=httpx.Timeout(EXPOSED_PROBE_TIMEOUT_S, connect=5.0), follow_redirects=True, transport=transport) as client:
        # Same budget pattern as _probe_images: never wait for queued
        # probes past the deadline.
        ex = ThreadPoolExecutor(max_workers=EXPOSED_PROBE_WORKERS)
        try:
            futs = {ex.submit(_probe_exposed_one, client, u): u for u in seen}
            pending = set(futs)
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                done, pending = wait(pending, timeout=remaining, return_when=FIRST_COMPLETED)
                for fut in done:
                    try:
                        out[futs[fut]] = fut.result()
                    except Exception:  # noqa: BLE001 - a single probe must never break the audit
                        out[futs[fut]] = (False, "probe error")
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    return out


def _probe_exposed(c: Ctx, transport=None):
    base = (getattr(c.site, "start_url", "") or "").rstrip("/")
    if not base.startswith(("http://", "https://")):
        return
    wanted = [base + p for p in EXPOSED_PATHS]
    results = _probe_exposed_urls(wanted, transport=transport)
    found = {u: v for u, v in results.items() if v[0]}
    # Paths the probe budget ran out on were never checked: dropping
    # them silently would report a clean bill of health for a site
    # whose server hangs instead of refusing. Report them as unchecked,
    # distinct from confirmed exposed, so the audit still flags the
    # site instead of saying nothing (same pattern as _img_broken).
    unchecked = sorted(u for u in wanted if u not in results)
    if not found and not unchecked:
        return
    unchecked_rows = [{"Path": urlsplit(u).path, "URL": u, "Found": "not checked before probe budget expired"}
                      for u in unchecked]
    if found:
        detail = (f"{len(found)} file{'s' if len(found) > 1 else ''} that should never be web accessible return real content: "
                  f"{', '.join(urlsplit(u).path for u in sorted(found))}. Anyone can read them — an exposed .env leaks database and API credentials, "
                  f".git/HEAD lets an attacker reconstruct the repository, wp-config.php leaks database credentials.")
        if unchecked:
            detail += (f" {len(unchecked)} more {'path was' if len(unchecked) == 1 else 'paths were'} not checked before the probe budget "
                       f"ran out and are listed as unchecked, not confirmed exposed.")
        c.add(key="exposed-file", module="Security",
              title=f"{n(len(found), 'sensitive file is', 'sensitive files are')} publicly reachable",
              impact=4, effort=1, confidence="Confirmed",
              detail=detail,
              fix="Remove these files from the web root (or move them outside it) and block the paths in the server or CDN config, e.g. deny access to hidden files and to wp-config.php. Then rotate every credential that was in an exposed file.",
              pages=sorted(set(found) | set(unchecked)),
              evidence={"files": [{"Path": urlsplit(u).path, "URL": u, "Found": v[1]} for u, v in sorted(found.items())] + unchecked_rows,
                        "checked": len(results), "unchecked": len(unchecked)})
        return
    c.add(key="exposed-file", module="Security",
          title=f"{n(len(unchecked), 'sensitive file could', 'sensitive files could')} not be checked, the server did not respond ({len(unchecked)} of {len(wanted)} unchecked)",
          impact=3, effort=1, confidence="Likely",
          detail=f"{len(unchecked)} of {len(wanted)} sensitive paths could not be checked at all: the server did not answer within the probe budget, so they may be exposed or just very slow. A visitor's browser would also give up waiting, so treat them as unconfirmed until a re-check loads them.",
          fix="Check the server is up and re-run the audit. If a listed path turns out to be reachable, remove the file from the web root (or move it outside it) and block the path in the server or CDN config, then rotate every credential that was in an exposed file.",
          pages=unchecked,
          evidence={"files": unchecked_rows, "checked": len(results), "unchecked": len(unchecked)})


# ---------- Outdated libraries with known CVEs (P1-10) ----------
# First version that fixes the latest known serious CVE for each plugin
# the extractor collects (crawler/extract.py resources(): only these six
# slugs, from ?ver= on asset URLs). Snapshot: December 2026 — refresh
# the floors when a new serious CVE is published for one of them.
# jQuery is NOT collected by the extractor, so it is not covered here.
OUTDATED_MINIMUM = {
    "elementor": ("4.4.1", "CVE-2026-109878, reflected XSS, no login needed"),
    "elementor-pro": ("4.2.2", "CVE-2026-32475, actively exploited"),
    "woocommerce": ("11.3.1", "CVE-2026-125801 and the 11.3.1 security release"),
    "contact-form-7": ("6.2.4", "CVE-2026-114432, unauthenticated file upload, CVSS 9.8"),
    "wordpress-seo": ("28.9", "CVE-2026-120413, unauthenticated information disclosure"),
    "seo-by-rank-math": ("1.0.281", "stored XSS in versions up to 1.0.280"),
}
PLUGIN_LABELS = {"elementor": "Elementor", "elementor-pro": "Elementor Pro", "woocommerce": "WooCommerce",
                 "contact-form-7": "Contact Form 7", "wordpress-seo": "Yoast SEO", "seo-by-rank-math": "Rank Math SEO"}
_VERSION_RE = re.compile(r"^\d+(\.\d+)*$")


def _ver_tuple(v: str) -> tuple:
    return tuple(int(x) for x in str(v).strip().split("."))


def _ver_lt(a: str, b: str) -> bool:
    ta, tb = _ver_tuple(a), _ver_tuple(b)
    n = max(len(ta), len(tb))
    return (ta + (0,) * (n - len(ta))) < (tb + (0,) * (n - len(tb)))


def _outdated_libraries(c: Ctx):
    vers = defaultdict(Counter)
    for p in c.html:
        for k, v in ((p.get("res") or {}).get("versions") or {}).items():
            vers[k][v] += 1
    rows = []
    for plugin, cnt in vers.items():
        if plugin not in OUTDATED_MINIMUM:
            continue
        minimum, why = OUTDATED_MINIMUM[plugin]
        known = [(v, n) for v, n in cnt.items() if _VERSION_RE.match(str(v).strip())]
        if not known:
            continue
        found, pages = min(known, key=lambda vn: _ver_tuple(vn[0]))
        if _ver_lt(found, minimum):
            rows.append({"Library": PLUGIN_LABELS.get(plugin, plugin), "Found": found,
                         "Minimum safe": minimum, "Why": why, "Pages": pages})
    if not rows:
        return
    c.add(key="outdated-library", module="Security",
          title=f"{n(len(rows), 'library is', 'libraries are')} outdated with a known security fix available",
          impact=4, effort=1,
          detail="These plugins run versions with publicly disclosed vulnerabilities that already have a fix. Attackers scan for exactly these versions.",
          fix="Update each library to at least the minimum safe version (Dashboard > Updates), on a staging copy first if the site is a shop, then re-crawl to confirm the new version is served.",
          evidence={"libraries": rows})


# ---------- Version exposure in the HTML layer (B-N22) ----------
# PB-21: WordPress + Elementor 4.4.2 on some pages, 4.1.4 on others,
# the version exposed in the generator meta tag. A version string tells
# an attacker exactly which known vulnerabilities to try. Only three
# places are read, all from data the crawl already collected: the meta
# generator tag (og), ?ver=/version= parameters on script and stylesheet
# URLs (res.ver_params), and HTML comments / inline scripts
# (res.version_texts, matched during extraction). Body text is never
# read: "version 2 of this guide" in page copy is content, not
# exposure, and a bare software name with no version number is not
# flagged either. Round 4 P1-10 (outdated-library above) covers
# outdated plugin versions with known CVEs; this is the HTML-layer
# extension: any exposed version, not just a vulnerable one.
_VERSION_URL_SLUGS = (("woocommerce", "WooCommerce"), ("elementor", "Elementor"), ("wordpress", "WordPress"),
                      ("drupal", "Drupal"), ("joomla", "Joomla"), ("jquery", "jQuery"))


def _software_from_url(url: str) -> str:
    """Best-guess software for a versioned asset URL, or "asset" when unknown."""
    low = (url or "").lower()
    if "wp-content" in low or "wp-includes" in low:
        for slug, label in _VERSION_URL_SLUGS:
            if slug in low:
                return label
        return "WordPress"
    for slug, label in _VERSION_URL_SLUGS:
        if slug in low:
            return label
    return "asset"


def _version_exposure(c: Ctx):
    rows, seen = [], set()
    for p in c.html:
        for g in (p.get("og") or {}).get("generator") or []:
            m = SOFTWARE_VERSION.search(g or "")
            if m:
                rows.append({"Page": p["url"], "Software": SOFTWARE_LABELS[m.group(1).lower()],
                             "Version": m.group(2), "Found in": "meta generator", "Detail": (g or "")[:120]})
        for a in (p.get("res") or {}).get("ver_params") or []:
            rows.append({"Page": p["url"], "Software": _software_from_url(a.get("url") or ""),
                         "Version": a.get("version") or "", "Found in": f"asset ?ver= ({a.get('type') or ''})",
                         "Detail": a.get("url") or ""})
        for t in (p.get("res") or {}).get("version_texts") or []:
            rows.append({"Page": p["url"], "Software": t.get("software") or "",
                         "Version": t.get("version") or "", "Found in": t.get("where") or "",
                         "Detail": (t.get("text") or "")[:120]})
    deduped = []
    for r in rows:
        key = (r["Page"], r["Software"], r["Version"], r["Found in"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    if not deduped:
        return
    pages = len({r["Page"] for r in deduped})
    c.add(key="version-exposure", module="Security",
          title=f"Software versions are exposed in the HTML on {n(pages, 'page')}",
          impact=2, effort=1,
          detail=(f"{len(deduped)} version exposure{'s' if len(deduped) > 1 else ''} on {pages} page{'s' if pages > 1 else ''}: "
                  "a meta generator tag, a ?ver= parameter on an asset, or a version string in a comment or inline script. "
                  "Anyone can read the exact version and look up the vulnerabilities published for it."),
          fix="Remove the meta generator tag (or strip the version from it), remove ?ver= parameters from asset URLs — use a content hash for cache-busting instead — and delete version strings from HTML comments and inline scripts. Then re-crawl to confirm nothing still exposes a version.",
          pages=sorted({r["Page"] for r in deduped}),
          evidence={"exposures": deduped[:30]})


# ---------- og:image quality (B-N12) ----------
# Facebook, LinkedIn and WhatsApp crop the share image to 1200x630. A
# small thumbnail (a logo, a 150x150 crop) renders as a tiny or stretched
# preview, and an image with no og:image:width/height leaves the crop to
# the platform. Only data the crawl already collected is used: the og:*
# meta tags (crawler/extract.py open_graph) — the image file itself is
# never fetched, so a size declared nowhere is reported as unknown, not
# guessed. The <img> width/height attributes in parse.py are display
# sizes, not the file's intrinsic size, so they are not used here.
OG_MIN_WIDTH = 1200
OG_MIN_HEIGHT = 630
# A page that is never shared: no og:image is expected on it. Matched
# against whole URL path segments, so /cart-toppers/ is not excluded
# while /my-account/ is.
NON_CONTENT_SEGMENTS = {"login", "log-in", "signin", "sign-in", "signup", "sign-up", "register", "account",
                        "my-account", "cart", "checkout", "search", "thank-you", "thanks", "wp-admin", "wp-login",
                        "reset-password", "forgot-password", "lost-password"}
# B-N30 (JR-12): the pages people actually share — the homepage and the
# contact / quote pages. A missing og:image on one of these is not the
# same as on an archive page, so og-missing names them and raises its
# impact. Matched against whole URL path segments.
KEY_PAGE_SEGMENTS = {"contact", "contact-us", "quote", "quotes", "free-quote",
                     "get-a-quote", "get-quote", "request-a-quote", "instant-quote"}


def _is_key_page(p: dict) -> bool:
    """Homepage, contact or quote page: the pages a visitor actually shares."""
    if (p.get("depth") or 0) == 0 or not urlsplit(p["url"]).path.strip("/"):
        return True
    return any(seg.lower() in KEY_PAGE_SEGMENTS for seg in urlsplit(p["url"]).path.split("/"))


# The other og tags that mark a page as meant to be shared: a page with
# none of these is owned by og-missing, not by this check.
OG_OTHER_TAGS = ("og:title", "og:type", "og:description", "og:site_name", "og:url", "twitter:card")
# A word in the file name that marks a small variant, e.g. logo-thumb.png.
THUMB_WORD = re.compile(r"(?:^|[/_.\-])(thumb|thumbnail|small|icon|avatar)(?:[/_.\-]|$)", re.I)
# A size baked into the file name, e.g. logo-150x150.png, img_300x250.jpg.
SIZE_IN_NAME = re.compile(r"[-_](\d{2,4})x(\d{2,4})(?=\.[a-z0-9]{2,5}(?:[?#]|$)|[?#]|$)", re.I)


def _og_size_from_url(url: str) -> tuple:
    """(width, height, how) the og:image URL itself declares, or (None, None, None).

    A WxH suffix in the file name (logo-150x150.png) or w/h query
    parameters (?w=300&h=200) state the size. A single dimension below
    its minimum is decisive on its own — the other dimension cannot
    rescue it — so it is returned alone; a single dimension at or above
    its minimum leaves the other dimension unknown and returns nothing.
    """
    m = SIZE_IN_NAME.search(urlsplit(url).path or "")
    if m:
        return int(m.group(1)), int(m.group(2)), "size in file name"

    def _param(*names):
        for nm in names:
            for v in parse_qs(urlsplit(url).query).get(nm, []):
                mm = re.match(r"(\d+)", v.strip())
                if mm:
                    return int(mm.group(1))
        return None
    w, h = _param("w", "width"), _param("h", "height")
    if w is not None and h is not None:
        return w, h, "size in URL parameters"
    if w is not None and w < OG_MIN_WIDTH:
        return w, None, "width in URL parameters"
    if h is not None and h < OG_MIN_HEIGHT:
        return None, h, "height in URL parameters"
    return None, None, None


def _og_image_quality(c: Ctx):
    rows = []
    for p in c.indexable:
        og = p.get("og") or {}
        img = (og.get("og:image") or "").strip()
        if not img:
            # Only a page that is meant to be shared: it has other og
            # tags, and it is not a login / account / cart style page.
            if any(seg.lower() in NON_CONTENT_SEGMENTS for seg in urlsplit(p["url"]).path.split("/")):
                continue
            if not any((og.get(t) or "").strip() for t in OG_OTHER_TAGS):
                continue
            rows.append({"Page": p["url"], "og:image": "—", "Size": "—",
                         "Problem": "No og:image, but the page has other Open Graph tags"})
            continue
        wm = re.match(r"(\d+)", (og.get("og:image:width") or "").strip())
        hm = re.match(r"(\d+)", (og.get("og:image:height") or "").strip())
        w = int(wm.group(1)) if wm else None
        h = int(hm.group(1)) if hm else None
        how = "og:image:width/height" if (w is not None or h is not None) else None
        if w is None or h is None:
            uw, uh, uhow = _og_size_from_url(img)
            if w is None:
                w = uw
            if h is None:
                h = uh
            if how is None and (uw is not None or uh is not None):
                how = uhow
        if w is not None and h is not None:
            if w >= OG_MIN_WIDTH and h >= OG_MIN_HEIGHT:
                continue
            rows.append({"Page": p["url"], "og:image": img, "Size": f"{w}x{h} ({how})",
                         "Problem": f"Too small: {w}x{h}, the recommended share size is 1200x630"})
            continue
        if (w is not None and w < OG_MIN_WIDTH) or (h is not None and h < OG_MIN_HEIGHT):
            known = f"width {w}" if w is not None else f"height {h}"
            rows.append({"Page": p["url"], "og:image": img, "Size": f"{known} ({how})",
                         "Problem": f"Too small: {known}, the recommended share size is 1200x630"})
            continue
        if w is not None or h is not None:
            known = ", ".join(x for x in (f"width {w}" if w is not None else None,
                                          f"height {h}" if h is not None else None) if x)
            rows.append({"Page": p["url"], "og:image": img, "Size": f"{known} ({how})",
                         "Problem": f"Dimensions incomplete: only {known} declared, the other dimension is unknown"})
            continue
        fname = (urlsplit(img).path or "").rsplit("/", 1)[-1]
        if THUMB_WORD.search(fname):
            rows.append({"Page": p["url"], "og:image": img, "Size": "unknown",
                         "Problem": f"Thumbnail image: the file name ({fname}) suggests a thumbnail, and no dimensions are declared"})
            continue
        rows.append({"Page": p["url"], "og:image": img, "Size": "unknown",
                     "Problem": "No dimensions declared (no og:image:width/height), so social platforms guess the crop"})
    if not rows:
        return
    c.add(key="og-image-quality", module="Social",
          title=f"{n(len(rows), 'page has', 'pages have')} an og:image that is too small, a thumbnail, or has no dimensions",
          impact=2, effort=1,
          detail="Facebook, LinkedIn and WhatsApp crop the share image to 1200x630. A small or thumbnail image renders as a tiny or stretched preview, and an image with no declared dimensions leaves the crop to the platform. No image file was fetched to check this — the size is only what the page itself declares (og:image:width/height, or a size in the file name or URL).",
          fix="Use one branded 1200x630 image as the default og:image (set it in the SEO plugin), and add og:image:width 1200 and og:image:height 630. On product and post templates use the featured image at 1200x630, not a logo or thumbnail.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"images": rows[:30]})


# ---------- Image filenames naming another city (B-N35, audit RO-06) ----------
# rightonappliance.com (Tucson) ships an image named
# Dryer-Repair-in-Largo-FL — a Florida city on a Tucson site. A
# filename is a deliberate label, so a city in one is a claim about
# where the photo was taken, and it tells Google the same. Only a
# recognisable city counts: a gazetteer city anywhere in the name
# ("Dryer-Repair-in-Atlanta"), or a word in the "in <City> <ST>"
# pattern with a real US state code — the state code is what makes a
# non-gazetteer name such as Largo recognisable as a city. Stock names
# (pexels-curtis-adams, XXL_height-1) carry no city and stay quiet, as
# does the business's own city, and with no determinable business city
# the check stays quiet too.
_FILENAME_CITY_STATE = re.compile(r"-in-([A-Za-z]+(?:-[A-Za-z]+){0,2})-([A-Za-z]{2})(?![A-Za-z])", re.I)
_FILENAME_GENERIC = {"service", "services", "repair", "store", "shop", "home", "area", "city", "town",
                     "usa", "us", "online", "stock", "photo", "image", "pic", "picture", "img", "logo"}


def _filename_city(filename: str, city: str) -> str | None:
    """A city named in this image filename that is not the business city, or None."""
    for named in _find_cities((filename or "").replace("-", " ").replace("_", " ")):
        if _norm_text(named) != _norm_text(city):
            return named
    m = _FILENAME_CITY_STATE.search(filename or "")
    if m and m.group(2).upper() in US_STATES:
        named = m.group(1).replace("-", " ")
        if (_norm_text(named) != _norm_text(city)
                and _norm_text(named) not in _FILENAME_GENERIC):
            return named.title()
    return None


def _image_filename_city(c: Ctx):
    city = business_city(c)
    if not city:
        return
    bad: dict[str, dict] = {}
    for p in c.html:
        for img in (p.get("images") or []):
            src = (img.get("src") or "").strip()
            if not src:
                continue
            fname = (urlsplit(src).path or "").rsplit("/", 1)[-1]
            named = _filename_city(fname, city)
            if named:
                entry = bad.setdefault(src, {"src": src, "file": fname, "city": named, "pages": 0})
                entry["pages"] += 1
    if not bad:
        return
    rows = sorted(bad.values(), key=lambda r: -r["pages"])
    c.add(key="image-filename-wrong-city", module="Images",
          title=f"{n(len(rows), 'image has', 'images have')} a filename naming another city",
          detail=(f"These images are named for a city the business is not in — for example \"{rows[0]['file']}\" "
                  f"names {rows[0]['city']} on a {city} site (audit RO-06). A filename is a label the site itself "
                  f"chose, so Google reads it as where the photo was taken, and a visitor who opens the image sees "
                  f"another city's name on it. Only filenames naming a recognisable city are flagged — stock names "
                  f"and the business's own city are left alone."),
          fix="Rename the files on re-upload to the service and the business's own city (for example "
              f"Dryer-Repair-in-{city.replace(' ', '-')}.jpg), update the image URLs on the pages below, and delete "
              f"the old files so the wrong-city names stop being served. Then re-crawl to confirm no image still "
              f"names another city.",
          impact=2, effort=1,
          pages=sorted({p["url"] for p in c.html
                        for img in (p.get("images") or [])
                        if (img.get("src") or "").strip() in bad}),
          evidence={"images": [{"Image": r["src"], "Filename": r["file"], "City named": r["city"],
                                "Pages": r["pages"]} for r in rows[:30]]})


# ---------- Repeated identical images on one page (B-N36, audit RO-06) ----------
# rightonappliance.com loads the same 5 brand logos three times on a
# page: the brand slider duplicates its markup in a loop. No
# duplicate-image check existed. This reads only the images the crawl
# already stored per page (crawler/parse.py parse_page: one entry per
# <img>, src normalised to an absolute URL, first 150 <img> tags) —
# no new column, no migration.
# Threshold: the same image 3+ times on one page flags. Twice stays
# quiet: a header logo repeated in the footer, or a product image
# reused as its own thumbnail, are ordinary. Counting is per page, not
# site-wide: the same logo once on every page is normal chrome.
# Normalisation (on top of the stored src, which already has tracking
# parameters stripped by crawler.parse.normalize): cache-buster query
# parameters are dropped — v, ver, version, rev, timestamp, ts, cb,
# cache, _, mtime — and the query is dropped entirely when nothing is
# left, so logo.png?v=1 and logo.png?v=2 count as the same file. Any
# other query parameter is kept: a CDN resize (?w=300 vs ?w=1200)
# delivers a different image, so those do not merge. The fragment was
# already stripped at parse time; scheme, host and path case are kept
# as stored (paths are case-sensitive on most servers).
# srcset: parse.py records only src (or data-src when src is absent)
# per <img> and never records srcset, so responsive variants of one
# image never enter the count — and a lazy-loaded image counts once,
# not once per src/data-src. CSS background images are not collected
# either, so they are out of scope here.
REPEATED_IMAGE_MIN = 3
_CACHE_BUSTER_PARAMS = {"v", "ver", "version", "rev", "timestamp", "ts", "cb", "cache", "_", "mtime"}


def _image_key(src: str) -> str:
    """Identity of an image URL for repeat counting: cache-busters stripped."""
    u = urlsplit(src)
    kept = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
            if k.lower() not in _CACHE_BUSTER_PARAMS]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(kept), ""))


def _image_repeated(c: Ctx):
    rows = []
    for p in c.html:
        counts: dict[str, dict] = {}
        for img in (p.get("images") or []):
            src = (img.get("src") or "").strip()
            # An <img> with an empty src (or just "#") normalises to the
            # page URL itself at parse time — that is a broken src, not
            # a repeated image, so it is skipped, not counted.
            if not src or src == p["url"]:
                continue
            entry = counts.setdefault(_image_key(src), {"src": src, "times": 0})
            entry["times"] += 1
        for entry in counts.values():
            if entry["times"] >= REPEATED_IMAGE_MIN:
                rows.append({"Page": p["url"], "Image": entry["src"], "Times": entry["times"]})
    if not rows:
        return
    rows.sort(key=lambda r: (-r["Times"], r["Page"], r["Image"]))
    pages = len({r["Page"] for r in rows})
    c.add(key="image-repeated", module="Images",
          title=f"{n(len(rows), 'image repeats', 'images repeat')} 3 or more times on {n(pages, 'page')}",
          detail=(f"{len(rows)} image{'s' if len(rows) > 1 else ''} appear{'s' if len(rows) == 1 else ''} 3 or more times on the same page. "
                  "The usual cause is a slider or carousel that duplicates its markup in a loop (audit RO-06: the same 5 brand logos three times), "
                  "so the browser downloads the same file again for each copy and the page carries dead weight. "
                  "An image used twice is left alone — a logo in the header and the footer, or a product image reused as its thumbnail, is ordinary — "
                  "and responsive srcset variants are never counted, because the crawl records only each <img> tag's src."),
          fix="Stop the slider or template duplicating the markup: render each image once and let the carousel loop the slides in JavaScript (or with CSS) instead of pasting the same slides again. Then re-crawl to confirm no image still repeats 3 or more times on a page.",
          impact=2, effort=1,
          pages=sorted({r["Page"] for r in rows}),
          evidence={"images": rows[:30]})


def run(c: Ctx):
    html = _pages(c)
    if not html:
        return
    probes = c.stats.get("probes", {})
    home = next((p for p in html if p["depth"] == 0), html[0])

    # ---------- Sitemaps ----------
    files = probes.get("sitemap_files") or []
    ok = [f for f in files if f.get("kind") in ("index", "urlset")]
    gens = sorted({f["generator"] for f in ok if f.get("generator") and f["generator"] != "Unknown"})
    roots = [f for f in ok if f.get("kind") == "index" or f["url"].rstrip("/").endswith(("sitemap.xml", "sitemap_index.xml"))]
    if len(gens) >= 2:
        c.add(key="sitemap-conflict", module="Indexability", title=f"{len(gens)} sitemap systems are live at once: {', '.join(gens)}", impact=4, effort=1,
              detail="Two generators publish separate sitemaps with different URL lists. Google receives conflicting signals about which URLs matter, and the stale one keeps old URLs alive.",
              fix="Keep one system (normally the SEO plugin). Disable the other, delete any physical sitemap files left in the web root, point robots.txt at the one you keep and resubmit it in Search Console.",
              evidence={"files": [{"Sitemap": f["url"], "Generator": f.get("generator"), "Type": f.get("kind"), "URLs": f.get("count"), "Latest lastmod": f.get("lastmod_max")} for f in ok][:20]})
    declared = [f for f in files if f.get("declared")]
    for f in declared:
        if f.get("kind") not in ("index", "urlset"):
            c.add(key="robots-sitemap-broken", module="Indexability", title="robots.txt points to a sitemap that does not load", impact=3, effort=1,
                  detail=f"robots.txt declares {f['url']}, which returned {f.get('status')} ({f.get('kind') or f.get('error')}).", fix="Point the Sitemap line in robots.txt to the sitemap your SEO plugin generates.")
    plugin = [f for f in roots if f.get("generator") not in (None, "Unknown", "WordPress core")]
    if declared and plugin and all(f.get("generator") == "WordPress core" for f in declared if f.get("generator")) and any(f.get("generator") == "WordPress core" for f in declared):
        c.add(key="robots-sitemap-wrong", module="Indexability", title=f"robots.txt points to the WordPress core sitemap, not the {plugin[0]['generator']} sitemap", impact=3, effort=1,
              detail=f"Declared: {', '.join(f['url'] for f in declared)}. The SEO plugin publishes {plugin[0]['url']}.", fix=f"Change the robots.txt line to: Sitemap: {plugin[0]['url']}")
    # Stale URLs grouped by the file that lists them
    sm_file = defaultdict(list)
    for u, f in c.sitemap_files.items():
        p = c.by_url.get(u)
        if p and (p["status"] != 200 or not p["indexable"]) and (p["index_reason"] or "").strip().lower() != "blocked by robots.txt":
            sm_file[f].append(u)
    if sm_file:
        c.add(key="sitemap-stale-files", module="Indexability", title=f"Stale URLs are listed in {len(sm_file)} sitemap file{'s' if len(sm_file) > 1 else ''}", impact=3, effort=1,
              detail="These files list URLs that redirect, error or are not indexable, which points to a cached or leftover sitemap.",
              fix="Regenerate or delete the files below. A file full of old URLs is usually a physical file left from the previous site or a stale plugin cache.",
              pages=[u for us in sm_file.values() for u in us], evidence={"by_file": [{"Sitemap file": f, "Stale URLs": len(us), "Examples": ", ".join(urlsplit(u).path for u in us[:4])} for f, us in sm_file.items()]})

    # ---------- Leaked shortcodes ----------
    # Placeholder flag kinds are excluded here: placeholder-content in
    # onpage owns them (P2-25), so a lorem page is reported once, under
    # placeholder-content, with that check's fix — not under content-leak
    # with "activate the plugin" advice that does not apply to lorem.
    # Repeated content blocks are excluded the same way: the
    # repeated-content-block check in content_integrity owns them
    # (B-N51/B-N53), and a repeated sentence is not a leak either.
    # Content blocks are excluded the same way again: the
    # copy-paste-contamination check in content_integrity owns them
    # (B-N33), and a sentence recorded as a cross-page signature is
    # ordinary copy, not leaked code.
    leaks = [(p, f) for p in html for f in p["flags"]
             if f["kind"] not in PLACEHOLDER_FLAG_KINDS
             and f["kind"] != "Repeated content block"
             and f["kind"] != SHARED_BLOCK_KIND]
    if leaks:
        kinds = Counter(f["kind"] for _, f in leaks)
        c.add(key="content-leak", module="Content", title=f"Code or placeholders printed as text on {n(len({p['url'] for p, _ in leaks}), 'page')}", impact=4, effort=1,
              detail="Visitors see raw shortcodes or template variables instead of the form or content they should render. A shortcode printed as text usually means the plugin that provides it is not active. " + ", ".join(f"{k} x{n}" for k, n in kinds.items()),
              fix="Activate the plugin that owns the shortcode, or replace it with a working widget.",
              pages=list(dict.fromkeys(p["url"] for p, _ in leaks)), evidence={p["url"]: f["match"] for p, f in leaks[:30]})

    # ---------- Headings ----------
    before_h1 = [p for p in html if p["heads"] and any(h["l"] == 1 for h in p["heads"]) and p["heads"][0]["l"] != 1 and p["heads"][0]["z"] == "main"]
    if before_h1:
        c.add(key="heading-before-h1", module="On-page", title=f"{n(len(before_h1), 'page puts', 'pages put')} another heading above the H1", impact=1, effort=1,
              detail="A kicker or label is marked up as a heading (for example an H6 above the H1), so the outline does not start with the page topic.",
              fix="Turn decorative labels and step numbers into p or span elements with a class.", pages=[p["url"] for p in before_h1],
              evidence={p["url"]: f"H{p['heads'][0]['l']} \"{p['heads'][0]['t']}\" before the H1" for p in before_h1[:20]})
    chrome = Counter((h["l"], h["t"]) for p in html for h in {(x["l"], x["t"]): x for x in p["heads"] if x["z"] in ("header", "footer", "nav") and x["l"] <= 3}.values())
    sitewide = [(lt, n) for lt, n in chrome.items() if n >= max(3, 0.5 * len(html))]
    if sitewide:
        c.add(key="heading-in-chrome", module="On-page", title=f"{len(sitewide)} headings in the header or footer repeat on every page", impact=1, effort=1,
              detail="Footer and header column titles marked up as H2 or H3 appear in the outline of every page and dilute its real headings.",
              fix="Change these titles to plain text styled with CSS in the header and footer templates.",
              evidence={"headings": [{"Heading": f"H{l} {t}", "Pages": n} for (l, t), n in sitewide[:15]]})
    dup_h2 = []
    for p in html:
        cnt = Counter(h["t"].lower() for h in p["heads"] if h["l"] == 2 and h["t"] and h["z"] == "main")
        d = [t for t, n in cnt.items() if n > 1]
        if d:
            dup_h2.append((p, d))
    if dup_h2:
        c.add(key="h2-repeated", module="On-page", title=f"{n(len(dup_h2), 'page repeats', 'pages repeat')} the same H2", impact=1, effort=1, detail="The same section heading appears twice on one page, usually a duplicated template block.",
              fix="Remove the duplicate block or give each section a distinct heading.", pages=[p["url"] for p, _ in dup_h2], evidence={p["url"]: ", ".join(d[:3]) for p, d in dup_h2[:20]})

    # ---------- Footer ----------
    _footers(c)

    # ---------- Mixed content ----------
    _mixed_content(c)

    # ---------- Open Graph and brand name ----------
    no_og = [p for p in c.indexable if not p["og"].get("og:title") or not p["og"].get("og:image")]
    # B-N30 (JR-12): key pages missing og:image are called out by name —
    # the homepage, contact and quote pages are the ones people share,
    # so a missing share image there matters more than on an archive page.
    key_no_img = [p for p in no_og if not (p.get("og") or {}).get("og:image") and _is_key_page(p)]
    if no_og:
        c.add(key="og-missing", module="Social", title=f"{n(len(no_og), 'page is', 'pages are')} missing og:title or og:image", impact=2 if key_no_img else 1, effort=1,
              detail="Shared links on Facebook, LinkedIn and WhatsApp show no title or image."
                     + (f" That includes {n(len(key_no_img), 'key page', 'key pages')} people actually share with no og:image at all: {', '.join(p['url'] for p in key_no_img[:5])}"
                        + (" and more" if len(key_no_img) > 5 else "") + "." if key_no_img else ""),
              fix="Enable Open Graph output in the SEO plugin and set a default share image.", pages=[p["url"] for p in no_og],
              evidence={"key_pages_missing_og_image": [p["url"] for p in key_no_img]} if key_no_img else {})
    _og_image_quality(c)
    wrong_type = [p for p in c.indexable if (p["og"].get("og:type") or "").lower() == "article" and not ARTICLE_PATH.search(urlsplit(p["url"]).path)
                  and not any(re.search(r"Article|BlogPosting", t) for t in p["schema_types"]) and p["depth"] is not None and p["depth"] <= 1]
    if wrong_type:
        c.add(key="og-type-article", module="Social", title=f"{len(wrong_type)} main pages are typed as og:type article", impact=1, effort=1, confidence="Likely",
              detail="Service and landing pages declare themselves as articles. This also often means they were created as blog posts rather than pages.",
              fix="Set og:type to website for pages in the SEO plugin's per post type settings, and move landing pages out of the blog post type.", pages=[p["url"] for p in wrong_type])
    suffixes = Counter()
    for p in c.indexable:
        parts = re.split(r"\s[|\-–—:]\s", p["title"] or "")
        if len(parts) > 1:
            suffixes[parts[-1].strip()] += 1
    brand = suffixes.most_common(1)[0][0] if suffixes else None
    site_names = Counter((p["og"].get("og:site_name") or "").strip() for p in html if p["og"].get("og:site_name"))
    if brand:
        first = brand.lower().split()[0]
        # A variant is another spelling of the same name, so it must start with the brand's first word
        variants = [(v, n) for v, n in suffixes.items() if v != brand and v.lower().split()[:1] == [first] and SequenceMatcher(None, v.lower(), brand.lower()).ratio() > 0.55]
        typos = [(v, n) for v, n in site_names.items() if v.lower() != brand.lower() and SequenceMatcher(None, v.lower(), brand.lower()).ratio() > 0.85]
        if variants or typos:
            c.add(key="brand-inconsistent", module="Entity", title=f"The business name is written {1 + len(variants) + len(typos)} different ways", impact=2, effort=1,
                  detail=f"Most titles use \"{brand}\". Search engines and AI assistants match the business across sources by its exact name, so variants and typos weaken the entity.",
                  fix="Use one exact name everywhere: titles, og:site_name, schema, footer and Google Business Profile. Fix it in the SEO plugin's global settings.",
                  evidence={"variants": [{"Where": "Title suffix", "Text": v, "Pages": n} for v, n in variants] + [{"Where": "og:site_name", "Text": v, "Pages": n} for v, n in typos]})

    # ---------- Image alt quality ----------
    states = Counter(s for p in html for s in (p["nap"].get("states") or []))
    site_state = states.most_common(1)[0][0] if states else None
    bad_alts = {}
    for p in html:
        for a in alt_problems(p["images"], site_state):
            bad_alts.setdefault(a["src"], {**a, "pages": 0})["pages"] += 1
    if bad_alts:
        c.add(key="alt-quality", module="Images", title=f"{n(len(bad_alts), 'image has', 'images have')} misleading alt text", impact=2, effort=2,
              detail="Alt text is a file name, a stock photo ID or names a location the business does not serve. It gives search engines wrong or no information about the image.",
              fix="Write a short description of what the image shows, including the service and city where it is true.",
              evidence={"images": [{"Image": v["src"], "Alt": v["alt"], "Why": v["why"], "Pages": v["pages"]} for v in list(bad_alts.values())[:30]]})

    # ---------- Image filenames naming another city (B-N35) ----------
    _image_filename_city(c)

    # ---------- Repeated identical images on one page (B-N36) ----------
    _image_repeated(c)

    # Probing makes real requests: it must never break the rest of the audit.
    try:
        _img_broken(c)
    except Exception:  # noqa: BLE001
        pass

    # ---------- URL hygiene ----------
    year = [p for p in c.indexable if re.search(r"(?:^|[/-])(19|20)\d{2}(?:[/-]|$)", urlsplit(p["url"]).path) and not re.search(r"/\d{4}/\d{2}/", urlsplit(p["url"]).path)]
    if year:
        c.add(key="url-year", module="On-page", title=f"{n(len(year), 'URL contains', 'URLs contain')} a year", impact=1, effort=2, detail="A year in the slug makes the page look outdated next January and forces a redirect when it is refreshed.",
              fix="Keep the year in the title only. Change the slug and add a 301 from the old URL.", pages=[p["url"] for p in year])
    ugly = [p for p in c.indexable if re.search(r"[A-Z_]|//", urlsplit(p["url"]).path)]
    if ugly:
        c.add(key="url-format", module="On-page", title=f"{n(len(ugly), 'URL uses', 'URLs use')} uppercase letters, underscores or double slashes", impact=1, effort=2,
              detail="Mixed case and underscores create duplicate URL variants and are harder to read.", fix="Use lowercase words separated by hyphens.", pages=[p["url"] for p in ugly])

    # ---------- Local business data ----------
    phones = Counter(ph for p in html for ph in set(p["nap"].get("phones") or []))
    if len(phones) > 1:
        c.add(key="nap-phones", module="Local SEO", title=f"{len(phones)} different phone numbers appear on the site", impact=2, effort=1, confidence="Needs manual check",
              detail="One business should show one main number. Several numbers are fine only for separate locations or call tracking with matching Google Business Profile data.",
              fix="Use the number on the Google Business Profile in the header, footer and schema.", evidence={"phones": [{"Phone": k, "Pages": n} for k, n in phones.most_common(10)]})
    hours_pages = [p for p in html if p["nap"].get("hours") or (p["nap"].get("schema") or {}).get("hours")]
    if not hours_pages and (phones or any(p["nap"].get("addresses") for p in html)):
        c.add(key="nap-hours", module="Local SEO", title="Opening hours are not shown anywhere", impact=3, effort=1,
              detail="No page shows business hours in text or in LocalBusiness schema. Local competitors that show hours look more trustworthy and AI answers often quote them.",
              fix="Add hours that match the Google Business Profile to the footer, the contact page and the LocalBusiness schema (openingHoursSpecification).")
    addr_pages = [p for p in html if p["nap"].get("addresses")]
    if addr_pages and len(addr_pages) == 1 and len(html) > 5:
        c.add(key="nap-address", module="Local SEO", title="The business address appears on only one page", impact=1, effort=1, detail=f"Found only on {addr_pages[0]['url']}.",
              fix="Show the full address (as on Google Business Profile) in the footer so it is on every page.", pages=[addr_pages[0]["url"]])
    zl = [(p["url"], tuple(z)) for p in html for z in (p["nap"].get("zip_lists") or [])]
    distinct = defaultdict(list)
    for u, z in zl:
        distinct[z].append(u)
    if len(distinct) >= 2:
        allz = set().union(*map(set, distinct))
        c.add(key="nap-zip-lists", module="Local SEO", title=f"{len(distinct)} different service area ZIP lists are published", impact=3, effort=1,
              detail="Pages list different ZIP codes as the service area. Customers may see they are served on one page and be turned away on another, and search engines get mixed area signals.",
              fix="Use one ZIP list that matches the Google Business Profile service area everywhere, ideally from one shared block.",
              pages=list(dict.fromkeys(u for us in distinct.values() for u in us)),
              evidence={"lists": [{"Page": us[0], "ZIPs": len(z), "Missing compared to the full set": ", ".join(sorted(allz - set(z))) or "none"} for z, us in distinct.items()][:10]})
    lb = [p for p in html if (p["nap"].get("schema") or {}).get("local_business")]
    gaps = [p for p in lb if not (p["nap"]["schema"].get("telephone") and p["nap"]["schema"].get("address") and p["nap"]["schema"].get("hours"))]
    if gaps:
        c.add(key="schema-localbusiness-incomplete", module="Schema", title=f"LocalBusiness schema is incomplete on {n(len(gaps), 'page')}", impact=2, effort=1,
              detail="The markup is missing telephone, address or opening hours, which are the fields local results and AI answers use most.", fix="Fill telephone, address and openingHoursSpecification in the SEO plugin's Local SEO settings.",
              pages=[p["url"] for p in gaps])

    # ---------- Third party scripts and plugin versions ----------
    vers = defaultdict(Counter)
    for p in html:
        for k, v in (p["res"].get("versions") or {}).items():
            vers[k][v] += 1
    for plugin, cnt in vers.items():
        if len(cnt) > 1:
            c.add(key=f"version-mismatch-{plugin}", module="Development", title=f"Pages load different {plugin} versions: {', '.join(cnt)}", impact=2, effort=1,
                  detail="Some pages are served from an old cache or an old build after an update, so they can look and behave differently.",
                  fix="Clear the page cache, CDN cache and the plugin's own CSS cache, then regenerate CSS (Elementor > Tools > Regenerate files).",
                  evidence={"versions": [{"Version": v, "Pages": n} for v, n in cnt.most_common()]})
    recap = [p for p in html if "reCAPTCHA" in (p["res"].get("heavy") or []) and not p["res"].get("forms")]
    if recap:
        c.add(key="recaptcha-everywhere", module="Performance", title=f"reCAPTCHA loads on {n(len(recap), 'page that has', 'pages that have')} no form", impact=2, effort=1,
              detail="reCAPTCHA adds several hundred KB of JavaScript and slows interaction (INP) even where no form exists.", fix="Load it only on pages with a form, or delay it until the form is focused.",
              pages=[p["url"] for p in recap])
    maps = [p for p in html if "Google Maps" in (p["res"].get("heavy") or [])]
    if maps:
        c.add(key="maps-embed", module="Performance", title=f"Google Maps loads on {n(len(maps), 'page')}", impact=1, effort=1, confidence="Likely",
              detail="An embedded map is one of the heaviest third party widgets.", fix="Replace it with a static map image that loads the live map on click.", pages=[p["url"] for p in maps])
    avg3 = sum(len(p["res"].get("third_party") or []) for p in html) / len(html)
    if avg3 >= 8:
        c.add(key="third-party-heavy", module="Performance", title=f"Pages load scripts from {avg3:.0f} third party hosts on average", impact=2, effort=2,
              detail="Each host adds DNS, connection and script work.", fix="Remove unused tags in Google Tag Manager and delay non essential widgets until interaction.",
              evidence={"hosts": [{"Host": h, "Pages": n} for h, n in Counter(h for p in html for h in (p["res"].get("third_party") or [])).most_common(15)]})

    # ---------- Security headers (homepage) ----------
    h = {k.lower(): v for k, v in (home.get("headers") or {}).items()}
    if home.get("headers") is not None and h:
        missing = [(label, w) for key, label, w in SECURITY if key not in h and not (key == "x-frame-options" and "frame-ancestors" in (h.get("content-security-policy") or ""))]
        if missing:
            c.add(key="security-headers", module="Security", title=f"{len(missing)} security headers are missing", impact=max(w for _, w in missing), effort=1,
                  detail="Missing: " + ", ".join(l for l, _ in missing) + ". These protect visitors against downgrade, sniffing and clickjacking attacks.",
                  fix="Add them in the server, CDN or a security plugin. Example: Strict-Transport-Security: max-age=31536000; includeSubDomains", pages=[home["url"]])
        if h.get("x-powered-by") or re.search(r"\d", h.get("server") or ""):
            c.add(key="server-versions", module="Security", title="The server reveals software versions", impact=1, effort=1,
                  detail=f"Server: {h.get('server', '')} X-Powered-By: {h.get('x-powered-by', '')}", fix="Hide version numbers in the server and PHP configuration.", pages=[home["url"]])

    # ---------- Security headers across pages, outdated libraries (P1-10) ----------
    _security_headers_pages(c)
    _outdated_libraries(c)

    # ---------- Version exposure in the HTML layer (B-N22) ----------
    _version_exposure(c)

    # Probing makes real requests: it must never break the rest of the audit.
    try:
        _probe_exposed(c)
    except Exception:  # noqa: BLE001
        pass

    # ---------- AI search readiness ----------
    rt = probes.get("robots_txt", "")
    blocked = [(bot, use, w) for bot, use, w in SEARCH_BOTS if rt and not allows(rt, bot, "/")[0]]
    if blocked:
        c.add(key="ai-bots-blocked", module="GEO", title=f"robots.txt blocks {', '.join(b for b, _, _ in blocked)}", impact=max(w for _, _, w in blocked), effort=1,
              detail="Blocked: " + "; ".join(f"{b} ({u})" for b, u, _ in blocked) + ". Blocking search crawlers removes the site from those engines' answers. Blocking training bots only is a business choice.",
              fix="Remove the Disallow rules for search crawlers. Keep training bots blocked only if that is intended.")
    if probes.get("llms_txt") is False:
        c.add(key="llms-txt", module="GEO", title="No llms.txt file", impact=1, effort=1, confidence="Likely",
              detail="llms.txt is a proposed standard that gives AI tools a short map of the site. No major AI provider has confirmed using it yet, so it is cheap and optional.",
              fix="Add /llms.txt with a one paragraph business summary and links to the main service and area pages.")
    org = [p for p in html if (p["nap"].get("schema") or {}).get("names")]
    if org and max((p["nap"]["schema"].get("same_as") or 0) for p in org) < 2:
        c.add(key="entity-sameas", module="GEO", title="Organization schema has fewer than 2 sameAs profiles", impact=1, effort=1,
              detail="sameAs links (Google Business Profile, Facebook, Yelp, BBB, LinkedIn) tell search engines and AI assistants which profiles belong to this business.",
              fix="Add the official profile URLs to sameAs in the Organization or LocalBusiness schema.")
