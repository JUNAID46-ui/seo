"""Edge case 6: crawl where every image host is down.

img-broken must still report, and the audit must still complete inside
the probe budget (see P0-01). Hosts can fail fast (connection refused,
5xx) or slow (they hang, so the budget runs out before any probe
finishes): the slow case used to report nothing at all. Run: pytest -q
"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import site_quality  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import _img_broken, _probe_images, _probe_one, run as site_quality_run  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402


def _page(url, images):
    return {"url": url, "nap": {}, "images": images, "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True, "title": "T",
            "og": {}, "heads": [], "footers": [], "hidden_blocks": [], "flags": [],
            "res": {}, "headers": {}, "schema_types": []}


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="example.co.uk", start_url="https://example.co.uk/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


HOSTS = ["https://img-a.down.test", "https://img-b.down.test"]


def _images(n_per_host=4):
    return [{"src": f"{h}/pic{i}.jpg", "alt": "x"} for h in HOSTS for i in range(n_per_host)]


def _pages():
    imgs = _images()
    return [_page("https://example.co.uk/a", imgs[:4]), _page("https://example.co.uk/b", imgs[4:])]


def _issue(c):
    assert len(c.issues) == 1, f"expected exactly one issue, got {[i['key'] for i in c.issues]}"
    assert c.issues[0]["key"] == "img-broken"
    return c.issues[0]


# ---------- fast failure: every host refuses / errors ----------

def test_all_hosts_down_connect_error_reports_every_image():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)
    c = _ctx(_pages())
    _img_broken(c, transport=httpx.MockTransport(handler))
    issue = _issue(c)
    assert "8 of 8 checked" in issue["title"]
    assert issue["evidence"]["broken"] == 8
    assert issue["evidence"]["checked"] == 8
    assert issue["evidence"]["unchecked"] == 0
    assert issue["evidence"]["images"][0]["Problem"] == "unreachable (ConnectError)"
    assert sorted(issue["pages"]) == ["https://example.co.uk/a", "https://example.co.uk/b"]


def test_all_hosts_down_502_reports_every_image():
    c = _ctx(_pages())
    _img_broken(c, transport=httpx.MockTransport(lambda r: httpx.Response(502)))
    issue = _issue(c)
    assert "8 of 8 checked" in issue["title"]
    assert issue["evidence"]["broken"] == 8
    assert issue["evidence"]["unchecked"] == 0


# ---------- slow failure: hosts hang, budget runs out ----------

def test_all_hosts_hang_reports_unchecked_within_budget(monkeypatch):
    monkeypatch.setattr(site_quality, "IMG_PROBE_BUDGET_S", 0.5)

    def handler(request):
        time.sleep(2.0)
        return httpx.Response(200)
    c = _ctx(_pages())
    start = time.monotonic()
    _img_broken(c, transport=httpx.MockTransport(handler))
    elapsed = time.monotonic() - start
    # The audit must not wait for the hung probes (old code: no issue
    # at all, silently). It returns at the budget and still flags the
    # images, honestly labelled unchecked rather than confirmed broken.
    assert elapsed < 3.0, f"probe stalled the audit: took {elapsed:.1f}s"
    issue = _issue(c)
    assert issue["evidence"]["broken"] == 0
    assert issue["evidence"]["checked"] == 0
    assert issue["evidence"]["unchecked"] == 8
    assert issue["confidence"] == "Likely"
    assert "could not be checked" in issue["title"]
    assert issue["evidence"]["images"][0]["Problem"] == "not checked before probe budget expired"
    assert sorted(issue["pages"]) == ["https://example.co.uk/a", "https://example.co.uk/b"]


def test_partial_budget_cutoff_counts_only_probed_images(monkeypatch):
    monkeypatch.setattr(site_quality, "IMG_PROBE_BUDGET_S", 0.7)

    def handler(request):
        time.sleep(0.3)
        raise httpx.ConnectTimeout("timed out", request=request)
    urls = [f"https://img-a.down.test/p{i}.jpg" for i in range(25)]
    c = _ctx([_page("https://example.co.uk/a", [{"src": u, "alt": "x"} for u in urls])])
    start = time.monotonic()
    _img_broken(c, transport=httpx.MockTransport(handler))
    elapsed = time.monotonic() - start
    assert elapsed < 3.0, f"probe stalled the audit: took {elapsed:.1f}s"
    issue = _issue(c)
    ev = issue["evidence"]
    # Only the probes that finished count as checked; the rest are
    # unchecked, not silently dropped and not counted as checked.
    assert 0 < ev["broken"] < 25
    assert ev["checked"] == ev["broken"]
    assert ev["unchecked"] == 25 - ev["broken"]
    assert f"{ev['broken']} of {ev['checked']} checked" in issue["title"]
    assert "not checked" in issue["detail"]


# ---------- a dead host must not cost two requests per image ----------

def test_probe_one_does_not_retry_get_on_connect_error():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("down", request=request)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _probe_one(client, "https://img-a.down.test/x.jpg") == (False, "unreachable (ConnectError)")
    assert calls["n"] == 1  # HEAD only: GET to a dead host fails the same way


def test_probe_one_still_retries_get_for_other_transport_errors():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if request.method == "HEAD":
            raise httpx.RemoteProtocolError("server dropped HEAD", request=request)
        return httpx.Response(200)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _probe_one(client, "https://img-a.down.test/x.jpg") == (True, "200")
    assert calls["n"] == 2


# ---------- the audit still completes (c) ----------

def test_full_site_quality_run_completes_with_all_images_down(monkeypatch):
    # Probes are stubbed (as in test_image_filename_city) so this stays
    # synthetic-only; the point is run() finishes and img-broken is in
    # the result instead of the check taking the audit down with it.
    monkeypatch.setattr(site_quality, "_probe_images",
                        lambda urls, transport=None: {u: (False, "unreachable (ConnectError)") for u in urls})
    monkeypatch.setattr(site_quality, "_probe_exposed_urls", lambda urls, transport=None: {})
    c = _ctx(_pages())
    start = time.monotonic()
    site_quality_run(c)  # must not raise
    assert time.monotonic() - start < 10.0
    assert "img-broken" in {i["key"] for i in c.issues}


def test_probe_images_never_raises_on_all_hosts_down():
    def handler(request):
        raise httpx.ConnectError("down", request=request)
    out = _probe_images([i["src"] for i in _images()], transport=httpx.MockTransport(handler))
    assert len(out) == 8 and all(not v[0] for v in out.values())


# ---------- root cause must not summarise unchecked as "0 images" ----------

def test_broken_images_root_cause_counts_unchecked_images():
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[], site=SimpleNamespace(cms="WordPress"))
    issues = [{"key": "img-broken", "impact": 3,
               "pages": ["https://example.co.uk/a", "https://example.co.uk/b"],
               "evidence": {"broken": 0, "checked": 0, "unchecked": 8,
                            "images": [{"Image": "https://img-a.down.test/pic0.jpg",
                                        "Problem": "not checked before probe budget expired"}]}}]
    e = Engine(ctx, issues)
    e.broken_images()
    assert [c["key"] for c in e.causes] == ["broken-images"]
    assert "8 images" in e.causes[0]["summary"]
