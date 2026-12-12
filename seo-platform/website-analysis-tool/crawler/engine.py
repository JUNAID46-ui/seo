"""Async site crawler (httpx for raw HTML, Playwright for the rendered sample).

Stores every URL it meets in PostgreSQL: crawled pages, sitemap-only URLs and checked external links.
"""
import asyncio
import re
import socket
import time
import zlib
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, insert, select, text, update

from config import settings
from crawler.parse import NON_HTML, bare_host, detect_cms, normalize, parse_page
from crawler.robots import allows
from crawler.guard import detect_block, is_thin
from crawler.ssrf import SSRFBlockedError, validate_crawl_target
from db.models import Crawl, Link, Page, PageHtml, ProgressLog, Site, SitemapUrl
from crawler.sitemap_scope import POSTS_PAGES, is_archive_sitemap, is_archive_url, pick_children
from db.session import session_scope

def log_progress(crawl_id: int, msg: str):
    """Append a progress line to the crawl so the dashboard can poll it.

    P3-07: one INSERT into progress_logs per line (append-only), never a
    read-modify-write of the whole list. The old mechanism rewrote the
    Crawl.progress JSON list in a fresh session per line, so two
    genuinely concurrent writers could lost-update (last writer wins —
    proved in round 26: 3 kept out of 4). A single INSERT cannot drop
    another writer's line, in-process or cross-process, so no lock or
    retry is needed; readers assemble the list ordered by row id.
    """
    with session_scope() as s:
        s.add(ProgressLog(crawl_id=crawl_id, message=msg))


# P2-12: how often a running crawl re-reads its status from the DB to
# notice a cancellation (POST /api/crawls/{id}/cancel). A fresh session is
# used for every check so the worker sees the flag without a restart.
CANCEL_CHECK_INTERVAL_S = 5.0


def crawl_is_cancelled(crawl_id: int) -> bool:
    """True when the crawl row has been marked cancelled."""
    with session_scope() as s:
        c = s.get(Crawl, crawl_id)
        return c is not None and c.status == "cancelled"


def _drain_queue(queue: asyncio.Queue) -> None:
    """Mark every still-queued URL done without fetching it, so a
    queue.join() waiting on the crawl can return once the workers stop."""
    while True:
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        queue.task_done()


# P2-21: PageHtml rows are flushed to the DB during the crawl (every
# HTML_FLUSH_BATCH pages) instead of holding all compressed HTML in RAM
# until the crawl ends — a 5,000-page crawl used to hold >1 GB in
# `html_store`. The final save at the end of the crawl only flushes
# whatever remainder is left.
HTML_FLUSH_BATCH = 100


def flush_html_store(crawl_id: int, html_store: dict[str, bytes], batch_size: int = HTML_FLUSH_BATCH) -> int:
    """Insert every pending PageHtml row in batches and free the memory.

    Rows are dropped from `html_store` only after the insert commits, so a
    failed flush loses nothing: the rows stay in memory and the final save
    at the end of the crawl retries them. Returns the number of rows flushed.
    """
    if not html_store:
        return 0
    rows = [{"crawl_id": crawl_id, "url": u, "html": h} for u, h in html_store.items()]
    try:
        with session_scope() as s:
            for i in range(0, len(rows), batch_size):
                s.execute(insert(PageHtml), rows[i:i + batch_size])
    except Exception as e:  # noqa: BLE001  keep crawling; the final save retries
        try:
            log_progress(crawl_id, f"PageHtml batch insert failed ({e}). Retrying at the end of the crawl.")
        except Exception:  # noqa: BLE001  logging must never break the crawl
            pass
        return 0
    for r in rows:
        html_store.pop(r["url"], None)
    return len(rows)


SITEMAP_GENERATORS = [
    ("Rank Math", re.compile(r"rank math|rank-math|rankmath", re.I)),
    ("Yoast SEO", re.compile(r"yoast", re.I)),
    ("All in One SEO", re.compile(r"aioseo|all in one seo", re.I)),
    ("SEOPress", re.compile(r"seopress", re.I)),
    ("WordPress core", re.compile(r"wp-sitemap", re.I)),
    ("Shopify", re.compile(r"shopify", re.I)),
    ("Wix", re.compile(r"wix\.com|wixstatic", re.I)),
]


def sitemap_generator(url: str, body: str) -> str:
    head = body[:3000]
    for name, rx in SITEMAP_GENERATORS:
        if rx.search(head) or (name == "WordPress core" and "wp-sitemap" in url):
            return name
    return "Unknown"


async def read_sitemaps(client: httpx.AsyncClient, origin: str, robots_txt: str, limit: int = 50000, scope: str | None = None):
    # scope "posts_pages": read only post and page sitemaps and drop archive
    # URLs (tags, categories, authors ...). See crawler/sitemap_scope.py.
    declared = re.findall(r"(?im)^sitemap:\s*(\S+)", robots_txt)
    queue = list(dict.fromkeys(declared + [origin + "/sitemap.xml", origin + "/sitemap_index.xml"]))
    seen, urls, files = [], [], []
    while queue and len(seen) < 60 and len(urls) < limit:
        sm = queue.pop(0)
        if sm in seen:
            continue
        if scope == POSTS_PAGES and is_archive_sitemap(sm):
            continue
        seen.append(sm)
        try:
            r = await readable_get(client, sm, follow_redirects=True, timeout=20)
        except httpx.HTTPError as e:
            files.append({"url": sm, "status": 0, "error": type(e).__name__, "declared": sm in declared})
            continue
        final = str(r.url)
        info = {"url": sm, "final_url": final if final != sm else None, "status": r.status_code, "declared": sm in declared,
                "generator": sitemap_generator(final, r.text) if r.status_code == 200 else None}
        if r.status_code != 200 or not re.search(r"<(urlset|sitemapindex)", r.text[:5000], re.I):
            info["kind"] = "not a sitemap" if r.status_code == 200 else "missing"
            files.append(info)
            continue
        locs = [m.replace("&amp;", "&") for m in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]]+?)\s*(?:\]\]>)?\s*</loc>", r.text, re.I)]
        lastmods = re.findall(r"<lastmod>\s*([^<]+?)\s*</lastmod>", r.text, re.I)
        info.update({"kind": "index" if re.search(r"<sitemapindex", r.text, re.I) else "urlset", "count": len(locs), "lastmod_max": max(lastmods) if lastmods else None})
        files.append(info)
        if info["kind"] == "index":
            children = pick_children(locs) if scope == POSTS_PAGES else locs
            queue.extend(l for l in children if l not in seen)
        else:
            if scope == POSTS_PAGES:
                locs = [u for u in locs if not is_archive_url(u)]
            urls.extend({"url": normalize(u, origin), "sitemap": final} for u in locs)
    return [u for u in urls if u["url"]], seen, files


EXTRACT_JS = """() => ({
    title: document.title,
    words: (document.body?.innerText.match(/[\\p{L}\\p{N}]+/gu) || []).length,
    links: [...document.querySelectorAll('a[href]')].filter(a => a.host === location.host).length,
    h1: document.querySelector('h1')?.innerText.trim().slice(0, 150) || ''
})"""

# Installed with page.add_init_script before navigation so it observes the
# whole page life. No dependency: plain PerformanceObserver, the same
# pattern the web-vitals library uses. LCP is the last paint entry, CLS
# sums layout shifts that were not caused by a recent input, INP is the
# worst interaction latency (processingStart + duration - startTime).
# INP only appears when the page is actually interacted with; a passive
# crawl reports inp_ms null, which means "no interaction observed", not
# "fast". The event observer only reports interactions slower than 16 ms.
CWV_JS = """(() => {
    window.__watCWV = {lcp_ms: null, cls: 0, inp_ms: null};
    try {
        new PerformanceObserver((list) => {
            const entries = list.getEntries();
            const last = entries[entries.length - 1];
            window.__watCWV.lcp_ms = Math.round(last.renderTime || last.loadTime || last.startTime);
        }).observe({type: 'largest-contentful-paint', buffered: true});
        new PerformanceObserver((list) => {
            for (const e of list.getEntries()) {
                if (!e.hadRecentInput) window.__watCWV.cls += e.value;
            }
        }).observe({type: 'layout-shift', buffered: true});
        new PerformanceObserver((list) => {
            for (const e of list.getEntries()) {
                if (e.interactionId || e.entryType === 'first-input') {
                    const d = e.processingStart + e.duration - e.startTime;
                    if (window.__watCWV.inp_ms === null || d > window.__watCWV.inp_ms) window.__watCWV.inp_ms = Math.round(d);
                }
            }
        }).observe({type: 'event', buffered: true, durationThreshold: 16});
    } catch (e) {}
})();"""

CWV_READ_JS = """() => {
    const w = window.__watCWV;
    return w ? {lcp_ms: w.lcp_ms, cls: Math.round(w.cls * 1000) / 1000, inp_ms: w.inp_ms} : null;
}"""

# Caps keep the rendered JSON column small: a page that throws the same
# error on every scroll, or loads dozens of broken assets, is reported
# once per distinct message / URL.
MAX_CONSOLE_ERRORS = 20
MAX_FAILED_REQUESTS = 20
MAX_ERROR_TEXT = 300
MAX_REQUEST_URL = 500


class RenderCapture:
    """Collects what a rendered page does in the browser: console errors,
    failed requests and Core Web Vitals. Attached to one Playwright page;
    the data is merged into the page's rendered dict, so it persists in
    the existing Page.rendered JSON column with no migration.

    Requests the crawler itself blocks (images, media, fonts, analytics
    beacons — see Browser.route) are passed in as `blocked` and are not
    reported as failures: they never left the browser on purpose.
    """

    def __init__(self, blocked=None):
        self.blocked = blocked if blocked is not None else set()
        self.console_errors: list[str] = []
        self.failed_requests: list[dict] = []
        self._seen_failed_urls: set[str] = set()

    def attach(self, page):
        page.on("console", self._on_console)
        page.on("requestfailed", self._on_request_failed)
        page.on("response", self._on_response)

    def _on_console(self, msg):
        if msg.type != "error":
            return
        text = (msg.text or "").strip()[:MAX_ERROR_TEXT]
        if not text or text in self.console_errors or len(self.console_errors) >= MAX_CONSOLE_ERRORS:
            return
        self.console_errors.append(text)

    def _record_failed(self, url: str, **info):
        if not url or url.startswith("data:") or url in self.blocked or url in self._seen_failed_urls:
            return
        if len(self.failed_requests) >= MAX_FAILED_REQUESTS:
            return
        self._seen_failed_urls.add(url)
        self.failed_requests.append({"url": url[:MAX_REQUEST_URL], **info})

    def _on_request_failed(self, request):
        try:
            failure = request.failure
        except Exception:  # noqa: BLE001  a dead request object must not break the render
            failure = None
        self._record_failed(request.url, error=(failure or "request failed")[:200])

    def _on_response(self, response):
        try:
            status = response.status
        except Exception:  # noqa: BLE001
            return
        if status >= 400:
            self._record_failed(response.url, status=status)

    async def read_cwv(self, page):
        """Core Web Vitals observed so far, or None if the page never installed the observer."""
        try:
            return await page.evaluate(CWV_READ_JS)
        except Exception:  # noqa: BLE001
            return None

    def data(self, base: dict | None = None, cwv: dict | None = None) -> dict:
        """Merge the captured data into a rendered dict (never mutates the input)."""
        out = dict(base or {})
        out["console_errors"] = self.console_errors
        out["failed_requests"] = self.failed_requests
        out["cwv"] = cwv
        return out


async def render_sample(urls: list[str], crawl_id: int, concurrency: int = 4) -> dict:
    """Render pages in headless Chromium (in parallel) and return what a JS-capable crawler sees."""
    out = {}
    async with Browser(concurrency) as b:
        async def one(u):
            t0 = time.perf_counter()
            try:
                _, _, _, data = await b.render(u, extract=True)
                out[u] = data
            except Exception as e:  # noqa: BLE001  rendering errors are reported, not fatal
                out[u] = {"error": str(e).splitlines()[0][:200]}
            log_progress(crawl_id, f"Rendered {u} in {time.perf_counter() - t0:.1f}s")
        await asyncio.gather(*(one(u) for u in urls))
    return out


HEADER_KEYS = ("server", "x-powered-by", "cache-control", "content-encoding", "strict-transport-security", "content-security-policy",
               "x-content-type-options", "x-frame-options", "referrer-policy", "permissions-policy", "x-robots-tag", "last-modified",
               "cf-cache-status", "x-cache", "x-litespeed-cache", "age", "vary", "link")


def garbled(text: str) -> bool:
    """True when a body that claims to be HTML is unreadable, for example compressed bytes that were not decoded."""
    head = (text or "")[:2000]
    if not head.strip():
        return False
    bad = head.count("\ufffd") + sum(1 for ch in head if ord(ch) < 9)
    return "<" not in head[:500] or bad > len(head) * 0.05


async def readable_get(client: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    """GET that never hands back an undecoded body: retries without compression if needed."""
    r = await client.get(url, **kw)
    if "html" in r.headers.get("content-type", "").lower() or "xml" in r.headers.get("content-type", "").lower():
        if garbled(r.text):
            r = await client.get(url, headers={"accept-encoding": "identity"}, **kw)
            r.extensions["retried_identity"] = True
    return r


async def probe_soft404(client: httpx.AsyncClient, origin: str) -> tuple[int, str, str]:
    """Fetch a URL that cannot exist and report (final status, final URL, probe URL).

    Redirects are followed: a site that 301s unknown URLs to its homepage
    answers 200 there, so the status alone cannot tell a soft 404 from a
    redirect to a real page — the caller needs the final URL too.
    """
    probe_url = f"{origin}/this-page-should-not-exist-{int(time.time())}"
    r = await client.get(probe_url, follow_redirects=True, timeout=15)
    return r.status_code, str(r.url), probe_url


async def probe_host_variant(client: httpx.AsyncClient, url: str) -> dict:
    """HEAD one http/https, www/non-www host variant and report its status.

    Some servers reject HEAD with 403, 405 or 501 even though the variant
    serves (or redirects) fine, so a 403, 405 or 501 falls back to one GET
    — the same fallback the external-link check uses — and the variant is
    judged on the GET result.
    Any other HEAD status keeps its current meaning. A failed request
    records status 0 and the error type.
    """
    try:
        r = await client.head(url, timeout=10)
        if r.status_code in (403, 405, 501):
            r = await client.get(url, timeout=10)
        return {"url": url, "status": r.status_code, "location": r.headers.get("location")}
    except httpx.HTTPError as e:
        return {"url": url, "status": 0, "error": type(e).__name__}


class CrawlBlocked(Exception):
    """The site returned a protection page instead of content, so nothing reliable can be reported."""


def blocked_message(blocked_pages: int, vendors: set[str]) -> str:
    """Mid-crawl blocked message: name the vendor(s) like the preflight
    message ("Blocked by Cloudflare: ...") does, falling back to the
    condition-only wording when no vendor is determinable."""
    names = ", ".join(sorted(vendors))
    prefix = f"Blocked by {names}: " if names else ""
    return (f"{prefix}Every page returned a bot protection page ({blocked_pages} URLs). "
            "Ask the site owner to allowlist the crawler, then crawl again.")


# Requests that never change title, text or links. Blocking them makes rendering several times faster,
# and analytics beacons are the usual reason a page never reaches "network idle".
BLOCK_TYPES = {"image", "media", "font"}
BLOCK_HOSTS = re.compile(
    r"(google-analytics\.com|googletagmanager\.com|doubleclick\.net|googlesyndication\.com|googleadservices\.com|"
    r"facebook\.net|connect\.facebook|hotjar\.com|clarity\.ms|bat\.bing\.com|tiktok|snapchat|linkedin\.com/px|"
    r"tawk\.to|intercom|crisp\.chat|livechatinc|zopim|zendesk|hubspot|hs-scripts|hs-analytics|callrail|"
    r"youtube\.com/embed|maps\.googleapis\.com|maps\.gstatic\.com|recaptcha)", re.I)


class Browser:
    """One headless Chromium shared by the crawl. Renders up to 4 pages at a time."""

    def __init__(self, concurrency: int = 4):
        self.sem = asyncio.Semaphore(max(1, min(concurrency, 6)))
        self.pw = self.browser = self.ctx = None
        # URLs the route handler aborts on purpose (images, media, fonts,
        # analytics beacons). RenderCapture skips these so they are never
        # reported as failed requests. Bounded: a long crawl clears it.
        self.blocked_urls: set[str] = set()

    async def __aenter__(self):
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(executable_path=settings.chrome_path or None, args=["--no-sandbox", "--disable-dev-shm-usage"])
        self.ctx = await self.browser.new_context(user_agent=settings.user_agent, service_workers="block")

        async def route(r):
            req = r.request
            if req.resource_type in BLOCK_TYPES or BLOCK_HOSTS.search(req.url):
                if len(self.blocked_urls) > 5000:
                    self.blocked_urls.clear()
                self.blocked_urls.add(req.url)
                await r.abort()
            else:
                await r.continue_()
        await self.ctx.route("**/*", route)
        return self

    async def __aexit__(self, *exc):
        if self.browser:
            await self.browser.close()
        if self.pw:
            await self.pw.stop()

    async def render(self, url: str, extract: bool = False):
        """Returns (status, final url, rendered html, extracted data or None).

        Waits for the DOM, then at most 8 s for the load event and 2.5 s of network quiet.
        Pages that keep polling the network are still captured instead of timing out.
        """
        async with self.sem:
            page = await self.ctx.new_page()
            cap = RenderCapture(blocked=self.blocked_urls)
            cap.attach(page)
            try:
                await page.add_init_script(CWV_JS)
            except Exception:  # noqa: BLE001  no CWV observer is not fatal; the render still counts
                pass
            pending = {"n": 0}
            is_data = lambda r: r.resource_type in ("xhr", "fetch")
            page.on("request", lambda r: pending.__setitem__("n", pending["n"] + 1) if is_data(r) else None)
            done = lambda r: pending.__setitem__("n", max(0, pending["n"] - 1)) if is_data(r) else None
            page.on("requestfinished", done)
            page.on("requestfailed", done)
            try:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.wait_for_load_state("load", timeout=8000)
                except Exception:  # noqa: BLE001  a busy page is fine, we capture what is there
                    pass
                # Ready when the visible text and link count stop changing AND no data request (fetch/XHR) is in flight.
                # Checked every 300 ms for at most 6 s. Analytics beacons finish instantly, so they do not hold this up,
                # while an app that is still loading its content from an API does.
                last, t_end = -1, time.monotonic() + 6
                while time.monotonic() < t_end:
                    size = await page.evaluate("() => (document.body ? document.body.innerText.length : 0) + document.querySelectorAll('a[href]').length")
                    if size == last and pending["n"] == 0:
                        break
                    last = size
                    await page.wait_for_timeout(300)
                data = await page.evaluate(EXTRACT_JS) if extract else None
                if data is not None:
                    data = cap.data(data, cwv=await cap.read_cwv(page))
                return (resp.status if resp else None), page.url, await page.content(), data
            finally:
                await page.close()

    async def html(self, url: str) -> tuple[int | None, str, str]:
        st, final, html, _ = await self.render(url)
        return st, final, html


async def _ssrf_check(crawl_id: int, url: str) -> None:
    """SSRF pre-check for one crawl target (crawler/ssrf.py).

    Runs the blocking DNS lookup in a thread so the event loop is not
    stalled. A target resolving to a non-public address stops the crawl
    (CrawlBlocked, reported like any other preflight failure). A host
    that does not resolve at all is NOT stopped here: the fetch below
    fails on its own with "Could not connect", and stopping here would
    turn every mistyped host into a different error. The check is
    still the guard for the case that matters: a hostname that DOES
    resolve, to a private address.
    """
    try:
        await asyncio.to_thread(validate_crawl_target, url)
    except SSRFBlockedError as e:
        raise CrawlBlocked(str(e))
    except (socket.gaierror, OSError) as e:
        try:
            log_progress(crawl_id, f"SSRF pre-check could not resolve {urlsplit(url).hostname}: {e}. Continuing; the fetch will fail on its own if the host is unreachable.")
        except Exception:  # noqa: BLE001  logging must never break the crawl
            pass


async def crawl_site(crawl_id: int) -> dict:
    with session_scope() as s:
        crawl = s.get(Crawl, crawl_id)
        site = s.get(Site, crawl.site_id)
        opts = crawl.options or {}
        start = normalize(site.start_url, site.start_url)
        # P2-12: cancelled while still queued (or before the worker picked
        # it up) — exit at once instead of crawling and overwriting the flag.
        if crawl.status == "cancelled":
            return {"crawl_id": crawl_id, "cancelled": True}
        crawl.status = "running"
        # Retry safety (PageHtml): a re-run of crawl_site on this crawl_id
        # must replace the previous attempt's stored HTML, not accumulate
        # it. PageHtml rows are flushed to the DB during the crawl
        # (flush_html_store, P2-21), so they can only be cleared here,
        # before any fetch or flush — clearing them in the final save
        # would delete this run's own flushed rows, which are no longer
        # in html_store and would never be re-inserted. Pages and links
        # are only written in the final save, so those are cleared there,
        # just before the bulk inserts.
        s.execute(delete(PageHtml).where(PageHtml.crawl_id == crawl_id))
    max_pages = int(opts.get("max_pages", 300))
    concurrency = int(opts.get("concurrency", 4))
    delay = float(opts.get("delay_ms", 150)) / 1000
    respect_robots = opts.get("respect_robots", True)
    rendering = opts.get("rendering", "auto")  # auto | raw | js
    list_urls = [u for u in (normalize(x, start) for x in (opts.get("list_urls") or [])) if u]
    list_mode = bool(list_urls)
    sitemap_scope = opts.get("sitemap_scope") or None
    origin = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
    host = bare_host(urlsplit(start).hostname)
    internal = lambda u: bare_host(urlsplit(u).hostname or "") == host

    # SSRF guard: the API already checks the target at create time, but
    # the worker can run without the API (Celery task, pipeline), so the
    # engine checks again before fetching anything. One check per
    # distinct host: the start URL and every list-mode URL. Per-URL
    # checks inside the fetch loop are deliberately NOT done: every
    # followed link is same-host by construction (internal() above),
    # and a blocking DNS lookup per fetched page would stall the crawl.
    # See _ssrf_check and crawler/ssrf.py for the residual DNS-rebinding
    # risk and the redirect note below.
    await _ssrf_check(crawl_id, start)
    seen_hosts = {urlsplit(start).hostname}
    for u in list_urls:
        h = urlsplit(u).hostname
        if h and h not in seen_hosts:
            seen_hosts.add(h)
            await _ssrf_check(crawl_id, u)

    # No manual accept-encoding: httpx only advertises encodings it can decode (br needs the brotli package)
    headers = {"user-agent": settings.user_agent}
    limits = httpx.Limits(max_connections=concurrency * 2)
    async with httpx.AsyncClient(headers=headers, timeout=25, limits=limits, follow_redirects=False) as client:
        robots_txt = ""
        try:
            r = await client.get(origin + "/robots.txt", follow_redirects=True, timeout=10, headers={"accept-encoding": "identity"})
            if r.status_code == 200 and "<html" not in r.text[:500].lower():
                robots_txt = r.text
        except httpx.HTTPError:
            pass
        log_progress(crawl_id, "Reading sitemaps")
        sm_urls, sitemaps, sitemap_files = await read_sitemaps(client, origin, robots_txt, scope=sitemap_scope)
        with session_scope() as s:
            if sm_urls:
                s.execute(insert(SitemapUrl), [{"crawl_id": crawl_id, **u} for u in sm_urls])
        log_progress(crawl_id, f"Sitemap: {len(sm_urls)} URLs in {len(sitemaps)} files")

        # Preflight: make sure the crawler sees the real homepage before crawling anything else
        log_progress(crawl_id, f"Checking {start}")
        try:
            r0 = await readable_get(client, start, follow_redirects=True)
        except httpx.HTTPError as e:
            raise CrawlBlocked(f"Could not connect to {start}: {type(e).__name__}. Check the address and that the site is online.")
        final0 = normalize(str(r0.url), start)
        if bare_host(urlsplit(final0).hostname) != host:
            log_progress(crawl_id, f"{start} redirects to another host: {final0}. Crawling that host instead.")
            start, host = final0, bare_host(urlsplit(final0).hostname)
            origin = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
            # Redirected to another host: re-check it before crawling on.
            # The single preflight request above has already been made to
            # that host (httpx followed the redirect); this stops the
            # crawl from continuing there. See crawler/ssrf.py.
            await _ssrf_check(crawl_id, start)
        block0 = detect_block(r0.status_code, r0.headers, r0.text if "html" in r0.headers.get("content-type", "") else "")
        if block0:
            raise CrawlBlocked(f"Blocked by {block0['vendor']}: {block0['reason']}. The crawler did not receive the real homepage, so no findings were produced. "
                               "Ask the site owner to allowlist the crawler (its IP address or user agent) in the firewall, CDN or security plugin, then crawl again.")
        p0 = parse_page(r0.text, final0) if "html" in r0.headers.get("content-type", "") else {}
        raw_links0 = sum(1 for l in p0.get("links", []) if internal(l["to"]))
        mode = "raw"
        if rendering == "js":
            mode = "js"
        elif rendering == "auto" and p0 and is_thin(p0, raw_links0):
            log_progress(crawl_id, f"Homepage HTML is nearly empty ({p0.get('word_count', 0)} words, {raw_links0} internal links). Rendering it in a browser to compare.")
            try:
                async with Browser(1) as b:
                    st, fu, html_js = await b.html(final0)
                bj = detect_block(st or 200, {}, html_js)
                if bj:
                    raise CrawlBlocked(f"Blocked by {bj['vendor']}: even a real browser received a protection page. Ask the site owner to allowlist the crawler, then crawl again.")
                pj = parse_page(html_js, final0)
                js_links = sum(1 for l in pj["links"] if internal(l["to"]))
                if js_links > raw_links0 + 2 or pj["word_count"] > max(150, 3 * p0.get("word_count", 0)):
                    mode = "js"
                    log_progress(crawl_id, f"Content is built by JavaScript ({pj['word_count']} words and {js_links} links after rendering). Crawling every page in a browser.")
                else:
                    log_progress(crawl_id, "Rendering did not reveal more content. The homepage really is this thin.")
            except CrawlBlocked:
                raise
            except Exception as e:  # noqa: BLE001
                log_progress(crawl_id, f"Browser rendering failed ({e}). Continuing with raw HTML.")
        browser = Browser(6) if mode == "js" else None
        if browser:
            concurrency = max(concurrency, 6)  # fetch workers must keep the 6 browser tabs busy
        if browser:
            await browser.__aenter__()
        blocked_pages = 0
        blocked_vendors: set[str] = set()

        pages: dict[str, dict] = {}
        html_store: dict[str, bytes] = {}
        # Guards the mid-crawl PageHtml flush: several fetch workers can hit
        # the threshold at once, and only one may drain the store at a time.
        html_flush_lock = asyncio.Lock()
        links: list[dict] = []
        # After the preflight, so `host` is the final host (example.com may
        # redirect to www.example.com, which is what the sitemap lists).
        if sitemap_scope == POSTS_PAGES and not list_mode:
            # Crawl exactly the post and page URLs from the sitemap, like list
            # mode: no link following, so tags and categories are never reached.
            scoped = list(dict.fromkeys(u["url"] for u in sm_urls if internal(u["url"])))[:max_pages]
            if scoped:
                list_urls, list_mode = scoped, True
                log_progress(crawl_id, f"Sitemap mode: crawling {len(scoped)} post and page URLs only (no tags, categories or authors)")
            else:
                list_urls, list_mode = [start], True
                log_progress(crawl_id, "Sitemap mode: no post or page URLs found in the sitemap, so only the start URL is crawled")
        externals: dict[str, str] = {}
        # In list mode the dashboard sends the first listed URL as `start` too,
        # so pre-seeding `seen` with `start` would silently drop that URL (and
        # a one-URL list would crawl nothing while still reporting "done").
        seen: dict[str, int] = {} if list_mode else {start: 0}
        parent: dict[str, str] = {}
        queue: asyncio.Queue = asyncio.Queue()
        if list_mode:
            for u in list_urls:
                if u not in seen:
                    seen[u] = 0
                    await queue.put((u, 0, "crawl"))
        else:
            await queue.put((start, 0, "crawl"))
        cms = None

        async def fetch_one(url: str, depth: int | None, source: str):
            nonlocal cms
            path = urlsplit(url).path + (("?" + urlsplit(url).query) if urlsplit(url).query else "")
            if respect_robots and robots_txt and not allows(robots_txt, "WebsiteAnalysisTool", path)[0]:
                pages[url] = {"url": url, "source": source, "depth": depth, "index_reason": "Blocked by robots.txt"}
                return
            head = bool(NON_HTML.search(urlsplit(url).path))
            t0 = time.perf_counter()
            try:
                r = await (client.head(url) if head else readable_get(client, url))
            except httpx.HTTPError as e:
                pages[url] = {"url": url, "source": source, "depth": depth, "status": 0, "index_reason": f"Fetch failed: {type(e).__name__}"}
                return
            ms = int((time.perf_counter() - t0) * 1000)
            ct = r.headers.get("content-type", "")
            hdrs = {k: r.headers.get(k)[:300] for k in HEADER_KEYS if r.headers.get(k)}
            base = {"headers": hdrs, "url": url, "source": source, "depth": depth, "status": r.status_code, "content_type": ct, "response_ms": ms,
                    "bytes": len(r.content), "x_robots": r.headers.get("x-robots-tag")}
            if 300 <= r.status_code < 400:
                to = normalize(r.headers.get("location", ""), url)
                pages[url] = {**base, "final_url": to, "index_reason": f"Redirect {r.status_code}"}
                if to and internal(to) and to not in seen and source == "crawl":
                    seen[to] = depth
                    parent[to] = url
                    await queue.put((to, depth, source))
                return
            if "html" not in ct.lower() or head:
                pages[url] = {**base, "index_reason": "Not HTML" if r.status_code == 200 else f"HTTP {r.status_code}"}
                return
            html = r.text
            nonlocal blocked_pages, blocked_vendors
            blk = detect_block(r.status_code, r.headers, html)
            if blk:
                blocked_pages += 1
                blocked_vendors.add(blk["vendor"])
                pages[url] = {**base, "content_type": "blocked", "indexable": False, "index_reason": f"Bot protection: {blk['vendor']}"}
                return
            raw = None
            if browser:
                raw = parse_page(html, url)
                try:
                    _, _, html = await browser.html(url)
                except Exception as e:  # noqa: BLE001
                    log_progress(crawl_id, f"Render failed for {url}: {e}")
            p = parse_page(html, url)
            if raw is not None:
                p["rendered"] = {"words": p["word_count"], "title": p["title"], "links": len(p["links"]), "raw_words": raw["word_count"], "raw_title": raw["title"], "mode": "js"}
            if cms is None and depth == 0:
                cms = detect_cms(html, r.headers)
            noindex = "noindex" in f"{p['meta_robots']} {base['x_robots'] or ''}".lower()
            canon_other = bool(p["canonical"]) and p["canonical"].rstrip("/") != url.rstrip("/")
            indexable = r.status_code == 200 and not noindex and not canon_other
            reason = (f"HTTP {r.status_code}" if r.status_code != 200 else "noindex" if noindex
                      else "Canonicalised to another URL" if canon_other else "Indexable")
            page_links = p.pop("links")
            pages[url] = {**base, **p, "indexable": indexable, "index_reason": reason}
            html_store[url] = zlib.compress(html.encode("utf-8", "replace"), 6)
            # P2-21: flush PageHtml to the DB as the crawl goes instead of
            # holding every page's HTML in RAM until the end. Re-checked
            # under the lock: another worker may have flushed first.
            if len(html_store) >= HTML_FLUSH_BATCH:
                async with html_flush_lock:
                    if len(html_store) >= HTML_FLUSH_BATCH:
                        flush_html_store(crawl_id, html_store)
            links.extend({"crawl_id": crawl_id, "from_url": url, "to_url": l["to"], "anchor": l["anchor"], "internal": internal(l["to"]), "nofollow": l["nofollow"], "zone": l["zone"]} for l in page_links)
            if source != "crawl" or list_mode:
                return
            for l in page_links:
                if internal(l["to"]):
                    if l["to"] not in seen and len(seen) < max_pages:
                        seen[l["to"]] = depth + 1
                        parent[l["to"]] = url
                        await queue.put((l["to"], depth + 1, "crawl"))
                elif len(externals) < 2000:
                    externals.setdefault(l["to"], url)

        # P2-12: cancellation watcher. The DB flag is re-read at most every
        # CANCEL_CHECK_INTERVAL_S (a DB error never kills the crawl — the
        # check just reports "not cancelled" and retries later). `force`
        # bypasses the throttle for the join points, where the crawl is
        # about to move on to the next phase.
        cancel_state = {"cancelled": False, "last_check": 0.0}

        def _cancel_requested(force: bool = False) -> bool:
            if cancel_state["cancelled"]:
                return True
            now = time.monotonic()
            if not force and now - cancel_state["last_check"] < CANCEL_CHECK_INTERVAL_S:
                return False
            cancel_state["last_check"] = now
            try:
                if crawl_is_cancelled(crawl_id):
                    cancel_state["cancelled"] = True
                    return True
            except Exception:  # noqa: BLE001  a DB error must never kill a running crawl
                pass
            return False

        async def worker():
            while True:
                url, depth, source = await queue.get()
                try:
                    try:
                        await fetch_one(url, depth, source)
                    except Exception as e:  # noqa: BLE001  one bad page must not stop the crawl
                        pages[url] = {"url": url, "source": source, "depth": depth, "status": 0, "index_reason": f"Parser error: {e}"[:200]}
                    if len(pages) % 25 == 0:
                        log_progress(crawl_id, f"Crawled {len(pages)} URLs ({queue.qsize()} queued)")
                    # P2-12: stop fetching promptly once cancelled. Draining
                    # the queue lets queue.join() return; the remaining
                    # workers are cancelled by the caller right after.
                    if _cancel_requested():
                        log_progress(crawl_id, f"Crawl cancelled by user after {len(pages)} URLs")
                        _drain_queue(queue)
                        return
                    await asyncio.sleep(delay)
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
        await queue.join()
        # P2-12: a cancel that landed after the last fetch (or while the
        # queue was briefly empty) is caught here, before the next phase.
        cancelled = _cancel_requested(force=True)
        log_progress(crawl_id, f"Crawl {'cancelled' if cancelled else 'finished'}: {len(pages)} URLs")

        # Sitemap URLs never reached by links = orphan candidates. Fetch them to know their status.
        # Skipped when cancelled: the partial crawl is saved as-is.
        orphans = [] if (cancelled or sitemap_scope == POSTS_PAGES) else list(dict.fromkeys(u["url"] for u in sm_urls if u["url"] not in seen and internal(u["url"])))[: int(opts.get("sitemap_check", max(200, max_pages - len(pages))))]
        if orphans:
            log_progress(crawl_id, f"Checking {len(orphans)} sitemap URLs not found by crawling")
            for u in orphans:
                await queue.put((u, None, "sitemap"))
            await queue.join()
            cancelled = cancelled or _cancel_requested(force=True)
        for w in workers:
            w.cancel()
        if browser:
            await browser.__aexit__(None, None, None)
        crawled_html = sum(1 for p in pages.values() if p.get("source") == "crawl" and p.get("status") == 200 and "html" in (p.get("content_type") or ""))
        if crawled_html == 0 and blocked_pages and not cancelled:
            raise CrawlBlocked(blocked_message(blocked_pages, blocked_vendors))

        if cancelled:
            # P2-12: no external checks, mobile comparison or probes — save
            # the partial results below and mark the crawl cancelled.
            html_pages = []
            probes = {"cancelled": True, "preferred": origin + "/", "robots_txt": robots_txt[:5000],
                      "sitemaps": sitemaps, "sitemap_files": sitemap_files, "list_mode": list_mode}
        else:
            # External link sample (HEAD, fall back to GET)
            ext = list(externals)[: int(opts.get("external_check", 60))]
            if ext:
                log_progress(crawl_id, f"Checking {len(ext)} external links")
                sem = asyncio.Semaphore(6)

                async def check(u):
                    async with sem:
                        try:
                            r = await client.head(u, timeout=12)
                            if r.status_code in (403, 405, 501):
                                r = await client.get(u, timeout=12)
                            pages[u] = {"url": u, "source": "external", "status": r.status_code, "index_reason": "External", "final_url": r.headers.get("location")}
                        except httpx.HTTPError as e:
                            pages[u] = {"url": u, "source": "external", "status": 0, "index_reason": type(e).__name__}
                await asyncio.gather(*(check(u) for u in ext))

            # Mobile user agent comparison on a sample (parallel, same
            # semaphore pattern as the external-link check above)
            html_pages = sorted([p for p in pages.values() if p.get("status") == 200 and "html" in (p.get("content_type") or "")],
                                key=lambda p: (p["depth"] is None, p["depth"] or 0))
            mobile_pages = html_pages[: int(opts.get("mobile_count", 5))]
            if mobile_pages:
                log_progress(crawl_id, f"Comparing {len(mobile_pages)} pages with a mobile user agent")
                sem = asyncio.Semaphore(6)

                async def check_mobile(p):
                    async with sem:
                        try:
                            r = await client.get(p["url"], headers={"user-agent": settings.mobile_user_agent}, timeout=25)
                            mp = parse_page(r.text, p["url"]) if r.status_code == 200 and "html" in r.headers.get("content-type", "") else {}
                            p["mobile"] = {"status": r.status_code, "title": mp.get("title"), "words": mp.get("word_count"), "links": len(mp.get("links", []))}
                        except httpx.HTTPError:
                            pass
                await asyncio.gather(*(check_mobile(p) for p in mobile_pages))

            # Soft 404 probe and http / www variants
            probes = {"preferred": origin + "/", "robots_txt": robots_txt[:5000], "sitemaps": sitemaps, "sitemap_files": sitemap_files, "list_mode": list_mode}
            try:
                rl = await readable_get(client, origin + "/llms.txt", follow_redirects=True, timeout=10)
                probes["llms_txt"] = rl.status_code == 200 and "<html" not in rl.text[:300].lower() and len(rl.text.strip()) > 20
            except httpx.HTTPError:
                probes["llms_txt"] = None
            try:
                probes["soft404"], probes["soft404_final_url"], probes["soft404_probe_url"] = await probe_soft404(client, origin)
            except httpx.HTTPError:
                probes["soft404"] = None
            probes["variants"] = []
            # No www. variant for an IP or localhost: "www.127.0.0.1" is not a
            # host, and probing it only produces a DNS failure.
            _hn = (urlsplit(f"//{host}").hostname or "").strip("[]")
            _www = ("",) if _hn == "localhost" or re.fullmatch(r"[\d.]+|[0-9a-f:]+", _hn or "x", re.I) else ("", "www.")
            for v in dict.fromkeys(f"{sch}://{w}{host}/" for sch in ("http", "https") for w in _www):
                probes["variants"].append(await probe_host_variant(client, v))

    # JS rendering comparison (outside the httpx client)
    render_n = 0 if mode == "js" else int(opts.get("render_count", 10))
    if render_n and html_pages:
        try:
            rendered = await render_sample([p["url"] for p in html_pages[:render_n]], crawl_id)
            for u, d in rendered.items():
                pages[u]["rendered"] = d
        except Exception as e:  # noqa: BLE001
            log_progress(crawl_id, f"JS rendering skipped: {e}")

    for u, p in pages.items():
        p["found_from"] = parent.get(u)

    # Save everything
    with session_scope() as s:
        # Retry safety: crawl_site can run twice for one crawl_id — a
        # Celery retry after a transient error, or a broker redelivery
        # when the worker restarts mid-crawl (task_acks_late: the task is
        # only acked on completion, and the redelivery runs no cleanup).
        # The per-run `pages` dict is unique within one run, but the
        # previous attempt's rows are still in the DB, so a plain bulk
        # insert hits uq_pages_crawl_url_md5 (live: crawl #12,
        # herbalgiza.pk, seed URL). Delete-then-insert replaces the
        # previous attempt's rows; this matches the Round 34
        # full-replacement approach for retry stats. PageHtml is cleared
        # at the start of crawl_site instead (see above).
        s.execute(delete(Page).where(Page.crawl_id == crawl_id))
        s.execute(delete(Link).where(Link.crawl_id == crawl_id))
        cols = {c.name for c in Page.__table__.columns}
        rows = [{k: v for k, v in {**p, "crawl_id": crawl_id}.items() if k in cols} for p in pages.values()]
        for i in range(0, len(rows), 1000):
            s.execute(insert(Page), rows[i:i + 1000])
        for i in range(0, len(links), 5000):
            s.execute(insert(Link), links[i:i + 5000])
        html_rows = [{"crawl_id": crawl_id, "url": u, "html": h} for u, h in html_store.items()]
        for i in range(0, len(html_rows), 200):
            s.execute(insert(PageHtml), html_rows[i:i + 200])
        s.execute(text("""
            UPDATE pages p SET
              inlinks = COALESCE((SELECT COUNT(DISTINCT l.from_url) FROM links l WHERE l.crawl_id = p.crawl_id AND md5(l.to_url) = md5(p.url) AND l.to_url = p.url AND l.from_url <> p.url), 0),
              outlinks = COALESCE((SELECT COUNT(*) FROM links l WHERE l.crawl_id = p.crawl_id AND md5(l.from_url) = md5(p.url) AND l.from_url = p.url), 0)
            WHERE p.crawl_id = :cid"""), {"cid": crawl_id})
        c = s.get(Crawl, crawl_id)
        # Round 34 (P3-13 follow-up): full replacement, not a merge. A
        # retry re-runs crawl_site on the same row, and merging would let
        # a previous attempt's keys (e.g. "blocked": True from a blocked
        # first attempt) survive into the new attempt's stats. Every key
        # this attempt writes is listed here, so the saved dict is
        # exactly this attempt's crawl data.
        c.stats = {"fetched": len(pages), "probes": probes, "cms": cms, "mode": mode, "blocked_pages": blocked_pages,
                   "html_pages": crawled_html}
        if cancelled:
            # P2-12: partial results are kept; the crawl ends as cancelled,
            # never failed, so the dashboard can show what was fetched.
            c.status = "cancelled"
            c.finished_at = datetime.now(timezone.utc)
        s.execute(update(Site).where(Site.id == c.site_id).values(cms=cms))
    return {"crawl_id": crawl_id, "domain": host, "origin": origin, "cancelled": cancelled}
