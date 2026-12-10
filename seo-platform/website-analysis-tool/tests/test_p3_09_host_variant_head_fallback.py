"""Tests for P3-09: host-variant probe falls back to GET on HEAD 403/405/501.

Some servers reject HEAD with 403, 405 or 501 even though the variant serves (or
redirects) fine, so the old probe recorded that status and the indexability check
flagged the variant as bad. The probe now mirrors the external-link check:
a 403, 405 or 501 on HEAD triggers one GET and the variant is judged on the GET
result; any other HEAD status keeps its current meaning.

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
from crawler.engine import probe_host_variant  # noqa: E402

URL = "http://e.com/"
PREFERRED = "https://e.com/"


def _transport(head_status, get_status, get_location=None):
    """MockTransport answering HEAD with head_status and GET with get_status,
    recording every method used so the tests can prove the fallback fired
    (or did not fire)."""
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == "HEAD":
            return httpx.Response(head_status, request=request)
        headers = {"location": get_location} if get_location else {}
        return httpx.Response(get_status, headers=headers, request=request)

    return httpx.MockTransport(handler), calls


def _probe(head_status, get_status, get_location=None):
    transport, calls = _transport(head_status, get_status, get_location)

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await probe_host_variant(client, URL)

    return asyncio.run(run()), calls


def test_head_405_get_200_records_get_status():
    """HEAD 405 + GET 200: the variant answers, so the probe records 200
    (its true status) instead of the misleading 405."""
    result, calls = _probe(405, 200)
    assert result == {"url": URL, "status": 200, "location": None}
    assert calls == ["HEAD", "GET"]


def test_head_405_get_404_records_get_status():
    """HEAD 405 + GET 404: the variant is genuinely gone, judged on the GET."""
    result, calls = _probe(405, 404)
    assert result == {"url": URL, "status": 404, "location": None}
    assert calls == ["HEAD", "GET"]


def test_head_200_does_not_fall_back_to_get():
    """HEAD 200: no fallback — the variant is judged on the HEAD result and
    no GET is issued."""
    result, calls = _probe(200, 200)
    assert result == {"url": URL, "status": 200, "location": None}
    assert calls == ["HEAD"]


def test_head_405_get_405_records_405():
    """HEAD 405 + GET also 405: the server rejects both, so the variant is
    still recorded as 405 (bad), not silently treated as fine."""
    result, calls = _probe(405, 405)
    assert result == {"url": URL, "status": 405, "location": None}
    assert calls == ["HEAD", "GET"]


def test_head_403_get_200_records_get_status():
    """HEAD 403 + GET 200: the variant answers, so the probe records 200
    (its true status) instead of the misleading 403, with exactly one GET."""
    result, calls = _probe(403, 200)
    assert result == {"url": URL, "status": 200, "location": None}
    assert calls == ["HEAD", "GET"]


def test_head_501_get_404_records_get_status():
    """HEAD 501 + GET 404: the variant is genuinely gone, judged on the GET."""
    result, calls = _probe(501, 404)
    assert result == {"url": URL, "status": 404, "location": None}
    assert calls == ["HEAD", "GET"]


def test_head_403_get_403_records_403():
    """HEAD 403 + GET also 403: the server rejects both, so the variant is
    still recorded as 403 (bad), not silently treated as fine."""
    result, calls = _probe(403, 403)
    assert result == {"url": URL, "status": 403, "location": None}
    assert calls == ["HEAD", "GET"]


# --- check level: a variant that 301s to the preferred origin is quiet ---

def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(probes):
    pages = [_page(PREFERRED, depth=0), _page(PREFERRED + "a"), _page(PREFERRED + "b")]
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats={"probes": probes}),
              site=SimpleNamespace(domain="e.com", start_url=PREFERRED, cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(), sitemap_files={}, templates=[], links=[],
              verification={})
    ctx._links_to = {}
    return ctx


def test_check_quiet_when_get_redirects_to_preferred():
    """HEAD 405 + GET 301 to the preferred origin: the probe records the
    301, so the host-variants issue does not fire. Before the fix the
    recorded 405 flagged this variant as bad."""
    result, _ = _probe(405, 301, get_location=PREFERRED)
    assert result == {"url": URL, "status": 301, "location": PREFERRED}
    ctx = _ctx({"preferred": PREFERRED, "variants": [result]})
    indexability.run(ctx)
    assert next((i for i in ctx.issues if i["key"] == "host-variants"), None) is None
