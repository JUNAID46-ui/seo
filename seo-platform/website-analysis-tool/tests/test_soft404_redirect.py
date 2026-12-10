"""Tests for P2-01: soft-404 probe must follow redirects.

The old probe used the shared client (follow_redirects=False) and stored
only the status, so a site that 301s unknown URLs to its homepage returned
301 for the probe and the soft-404 issue never fired. The probe now follows
redirects and records the final URL, and the check fires when the final
200 is the probe URL itself or the homepage — but not when the probe
redirects to some other live page.

All tests use httpx.MockTransport / synthetic rows only — no live HTTP,
no live crawl, no database.
"""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import indexability  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.engine import probe_soft404  # noqa: E402

ORIGIN = "https://e.com"
HOME = ORIGIN + "/"
PROBE_PREFIX = "/this-page-should-not-exist-"


def _transport(scenario):
    """MockTransport answering the probe per scenario, plus homepage/other pages."""

    def handler(request):
        path = request.url.path
        if path.startswith(PROBE_PREFIX):
            if scenario == "direct-200":
                return httpx.Response(200, request=request)
            if scenario == "gone-404":
                return httpx.Response(404, request=request)
            if scenario == "redirect-home":
                return httpx.Response(301, headers={"location": "/"}, request=request)
            if scenario == "redirect-other":
                return httpx.Response(301, headers={"location": "/other-page"}, request=request)
            raise AssertionError(f"unknown scenario {scenario}")
        if path in ("/", "/other-page"):
            return httpx.Response(200, request=request)
        return httpx.Response(404, request=request)

    return httpx.MockTransport(handler)


async def _probe(scenario):
    # Production client has follow_redirects=False; the probe opts in per request.
    async with httpx.AsyncClient(transport=_transport(scenario), follow_redirects=False) as client:
        return await probe_soft404(client, ORIGIN)


def _run_probe(scenario):
    return asyncio.run(_probe(scenario))


def test_probe_redirect_to_homepage_is_soft404():
    """301 to the homepage ending in 200: status 200, final URL is home."""
    status, final_url, probe_url = _run_probe("redirect-home")
    assert status == 200
    assert final_url == HOME
    assert probe_url.startswith(ORIGIN + PROBE_PREFIX)


def test_probe_direct_200_is_soft404():
    """Probe URL answers 200 directly: status 200, final URL is the probe URL."""
    status, final_url, probe_url = _run_probe("direct-200")
    assert status == 200
    assert final_url == probe_url


def test_probe_404_is_not_soft404():
    """Probe URL answers 404: status 404, final URL is the probe URL."""
    status, final_url, probe_url = _run_probe("gone-404")
    assert status == 404
    assert final_url == probe_url


def test_probe_redirect_to_other_page_is_not_soft404():
    """301 to a different live page ending in 200: final URL is that page."""
    status, final_url, probe_url = _run_probe("redirect-other")
    assert status == 200
    assert final_url == ORIGIN + "/other-page"
    assert final_url != probe_url


# --- check level: the indexability check reads probes from c.stats ---

def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(probes):
    pages = [_page(HOME, depth=0), _page(ORIGIN + "/a"), _page(ORIGIN + "/b")]
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats={"probes": probes}),
              site=SimpleNamespace(domain="e.com", start_url=HOME, cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(), sitemap_files={}, templates=[], links=[],
              verification={})
    ctx._links_to = {}
    return ctx


def _by_key(ctx, key):
    return next((i for i in ctx.issues if i["key"] == key), None)


def _probes(status, final_url=None, probe_url=None):
    p = {"soft404": status, "preferred": HOME}
    if final_url is not None:
        p["soft404_final_url"] = final_url
    if probe_url is not None:
        p["soft404_probe_url"] = probe_url
    return p


def test_check_redirect_to_homepage_fires():
    """Probe 301 -> homepage 200 is a soft 404."""
    ctx = _ctx(_probes(200, HOME, ORIGIN + "/this-page-should-not-exist-1"))
    indexability.run(ctx)
    assert _by_key(ctx, "soft-404") is not None


def test_check_direct_200_fires():
    """Probe URL answering 200 directly is still a soft 404."""
    probe = ORIGIN + "/this-page-should-not-exist-1"
    ctx = _ctx(_probes(200, probe, probe))
    indexability.run(ctx)
    assert _by_key(ctx, "soft-404") is not None


def test_check_404_is_quiet():
    """A genuine 404 for the probe URL is not a soft 404."""
    probe = ORIGIN + "/this-page-should-not-exist-1"
    ctx = _ctx(_probes(404, probe, probe))
    indexability.run(ctx)
    assert _by_key(ctx, "soft-404") is None


def test_check_redirect_to_other_page_is_quiet():
    """Probe 301 -> a different live page ending in 200 is not a soft 404."""
    ctx = _ctx(_probes(200, ORIGIN + "/other-page", ORIGIN + "/this-page-should-not-exist-1"))
    indexability.run(ctx)
    assert _by_key(ctx, "soft-404") is None


def test_check_legacy_probe_without_final_url_still_fires():
    """Stored probes from before the final URL was recorded: a stored 200
    could only be a direct 200, so it still fires."""
    ctx = _ctx(_probes(200))
    indexability.run(ctx)
    assert _by_key(ctx, "soft-404") is not None
