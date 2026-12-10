"""Accuracy layer: re-check error URLs so temporary failures are not reported as real problems.

Runs up to 6 re-checks at a time, so a site with hundreds of errors is verified in seconds, not minutes.
"""
import asyncio
import time
import zlib

import httpx
from sqlalchemy import insert, select, update

from config import settings
from crawler.guard import detect_block
from crawler.parse import parse_page
from db.models import Page, PageHtml, INTERNAL_PAGE_SOURCES
from db.session import session_scope

# The re-check queue is capped: only the worst errors are re-checked, and the
# rest are reported as unknown (persistent=None), never as verified-persistent.
MAX_RECHECK = 500
# A page that recovered on re-check but whose content could not be re-fetched
# (GET failed, non-HTML, bot protection): its old content fields are empty,
# so it must not be counted as a dirty sitemap URL — see sitemap-dirty in
# checks/indexability.
RECOVERED_UNPARSED = "Recovered on re-check (content not re-fetched)"


async def _recheck(client: httpx.AsyncClient, sem: asyncio.Semaphore, url: str, status: int) -> tuple[str, dict]:
    async with sem:
        tries = 1 if 400 <= status < 500 else 2
        statuses = [status]
        for _ in range(tries):
            await asyncio.sleep(2 if status == 0 or status >= 500 else 0.3)
            try:
                statuses.append((await client.head(url)).status_code)
            except httpx.HTTPError:
                statuses.append(0)
        last = statuses[-1]
        return url, {"statuses": statuses,
                     "persistent": all(x == status or (x >= 500 and status >= 500) for x in statuses),
                     "recovered": 200 <= last < 400,
                     "checked": True}


async def _verify(bad: list[tuple[str, int]], client: httpx.AsyncClient) -> dict:
    sem = asyncio.Semaphore(6)
    return dict(await asyncio.gather(*(_recheck(client, sem, u, st) for u, st in bad)))


async def _refetch(client: httpx.AsyncClient, sem: asyncio.Semaphore, url: str) -> dict | None:
    """GET a recovered URL and parse it the way the crawler would.

    Returns the Page fields to store (plus the raw HTML under "html"), or
    None when the content could not be re-fetched: transport error, non-200,
    non-HTML, or a bot protection page. Links found on the page are
    deliberately NOT stored: verification runs after the crawl queue has
    closed, so they are never followed, and the inlink/outlink counts
    computed at the end of the crawl stay consistent.
    """
    async with sem:
        t0 = time.perf_counter()
        try:
            r = await client.get(url)
        except httpx.HTTPError:
            return None
        ms = int((time.perf_counter() - t0) * 1000)
        ct = r.headers.get("content-type", "")
        if r.status_code != 200 or "html" not in ct.lower():
            return None
        html = r.text
        x_robots = r.headers.get("x-robots-tag")
        hdrs = {k: r.headers.get(k)[:300] for k in
                ("server", "x-powered-by", "cache-control", "content-encoding", "strict-transport-security",
                 "content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy",
                 "permissions-policy", "x-robots-tag", "last-modified") if r.headers.get(k)}
        blk = detect_block(r.status_code, r.headers, html)
        if blk:
            return {"status": 200, "content_type": "blocked", "indexable": False,
                    "index_reason": f"Bot protection: {blk['vendor']}", "response_ms": ms,
                    "bytes": len(r.content), "x_robots": x_robots, "headers": hdrs}
        p = parse_page(html, url)
        p.pop("links")
        noindex = "noindex" in f"{p['meta_robots']} {x_robots or ''}".lower()
        canon_other = bool(p["canonical"]) and p["canonical"].rstrip("/") != url.rstrip("/")
        indexable = not noindex and not canon_other
        reason = "noindex" if noindex else "Canonicalised to another URL" if canon_other else "Indexable"
        return {**p, "status": 200, "content_type": ct, "x_robots": x_robots, "headers": hdrs,
                "indexable": indexable, "index_reason": reason, "response_ms": ms,
                "bytes": len(r.content), "html": html}


async def _refetch_recovered(client: httpx.AsyncClient, urls: list[str]) -> dict:
    sem = asyncio.Semaphore(6)
    out = {}
    for u, values in zip(urls, await asyncio.gather(*(_refetch(client, sem, u) for u in urls))):
        if values is not None:
            out[u] = values
    return out


async def _verify_all(bad: list[tuple[str, int]]) -> tuple[dict, dict]:
    """Re-check the error URLs, then re-fetch + parse the ones that recovered with a 200.

    Returns (verification dict, {url: parsed Page fields} for recovered pages).
    """
    async with httpx.AsyncClient(headers={"user-agent": settings.user_agent}, timeout=20, follow_redirects=False) as client:
        result = await _verify(bad, client)
        recovered200 = [u for u, r in result.items() if r["recovered"] and r["statuses"][-1] == 200]
        parsed = await _refetch_recovered(client, recovered200) if recovered200 else {}
        return result, parsed


def _rank_errors(rows: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Worst first: 5xx/timeouts before 4xx, most-linked first within each group, URL as tie-break."""
    return sorted(rows, key=lambda r: (0 if r[1] == 0 or r[1] >= 500 else 1, -(r[2] or 0), r[0]))


def verify(crawl_id: int, log=lambda m: None) -> dict:
    with session_scope() as s:
        rows = [(p.url, p.status, p.inlinks or 0) for p in s.scalars(select(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES),
                   (Page.status == 0) | (Page.status >= 400)))]
    if not rows:
        return {}
    ranked = _rank_errors(rows)
    bad, skipped = ranked[:MAX_RECHECK], ranked[MAX_RECHECK:]
    log(f"Verification pass: re-checking {len(bad)} error URLs" +
        (f" ({len(skipped)} more not re-checked — reported as unknown)" if skipped else ""))
    result, parsed = asyncio.run(_verify_all([(u, st) for u, st, _ in bad]))
    # URLs past the cap were never re-checked: persistent=None (unknown), so
    # no check may report them as verified-persistent.
    for u, st, _ in skipped:
        result[u] = {"statuses": [st], "persistent": None, "recovered": False, "checked": False}
    recovered = [(u, r["statuses"][-1]) for u, r in result.items() if r.get("checked") and r["recovered"]]
    if recovered:
        cols = {c.name for c in Page.__table__.columns}
        with session_scope() as s:
            for u, st in recovered:
                values = parsed.get(u)
                if values is not None:
                    html = values.pop("html", None)
                    s.execute(update(Page).where(Page.crawl_id == crawl_id, Page.url == u)
                              .values(**{k: v for k, v in values.items() if k in cols}))
                    if html is not None:
                        s.execute(insert(PageHtml).values(crawl_id=crawl_id, url=u,
                                                          html=zlib.compress(html.encode("utf-8", "replace"), 6)))
                else:
                    # Re-fetch failed (or the recovery was a redirect): keep the
                    # recovered status, but say plainly the content was not
                    # re-fetched instead of leaving an empty 200 behind.
                    reason = RECOVERED_UNPARSED if st == 200 else "Recovered on re-check"
                    s.execute(update(Page).where(Page.crawl_id == crawl_id, Page.url == u).values(status=st, index_reason=reason))
    return result
