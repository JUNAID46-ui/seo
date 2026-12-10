"""Round 35: the exposed-file probe on a blackholed / very slow host.

_probe_exposed_urls already had a 30s overall budget (deadline loop,
same pattern as _probe_images), so a hanging host cannot stall the
audit past the budget — but _probe_exposed used to drop the paths the
budget cut off silently, reporting a clean bill of health for a site
whose server hangs instead of refusing (the round-30 E6 failure, now
fixed the same way as _img_broken). Mocks only, never live HTTP or
live crawls. Run: pytest -q"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import site_quality  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import (  # noqa: E402
    _probe_exposed,
    _probe_exposed_one,
    _probe_exposed_urls,
    EXPOSED_PATHS,
)

BASE = "https://example.co.uk/"


def _ctx():
    p = {"url": BASE, "headers": {}, "res": {}, "nap": {}, "images": [],
         "depth": 0, "status": 200, "content_type": "text/html", "indexable": True}
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain="example.co.uk", start_url=BASE, cms=None),
               pages=[p], by_url={p["url"]: p}, html=[p], indexable=[p],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _urls():
    return [BASE.rstrip("/") + p for p in EXPOSED_PATHS]  # production code strips the trailing slash too


def _issue(c):
    assert len(c.issues) == 1, f"expected exactly one issue, got {[i['key'] for i in c.issues]}"
    assert c.issues[0]["key"] == "exposed-file"
    return c.issues[0]


# ---------- the budget bounds the stall ----------

def test_probe_exposed_urls_returns_within_budget_on_blackholed_host(monkeypatch):
    monkeypatch.setattr(site_quality, "EXPOSED_PROBE_BUDGET_S", 0.5)

    def handler(request):
        time.sleep(2.0)  # host hangs; the per-request timeout cannot
        return httpx.Response(200, text="DB_HOST=x\n")  # interrupt a hung transport
    start = time.monotonic()
    out = _probe_exposed_urls(_urls(), transport=httpx.MockTransport(handler))
    elapsed = time.monotonic() - start
    # The audit must not wait for the hung probes: it returns at the
    # budget with nothing probed, instead of stalling for 6 paths x
    # per-request timeout.
    assert elapsed < 3.0, f"probe stalled the audit: took {elapsed:.1f}s"
    assert out == {}


def test_probe_exposed_one_costs_one_request_on_timeout_not_two():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectTimeout("timed out", request=request)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _probe_exposed_one(client, BASE + ".env") == (False, "unreachable (ConnectTimeout)")
    assert calls["n"] == 1  # HEAD only: GET to a timing-out host fails the same way


def test_probe_exposed_one_costs_one_request_on_connect_error():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("connection refused", request=request)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _probe_exposed_one(client, BASE + ".env") == (False, "unreachable (ConnectError)")
    assert calls["n"] == 1


def test_probe_exposed_one_still_retries_get_for_other_transport_errors():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if request.method == "HEAD":
            raise httpx.RemoteProtocolError("server dropped HEAD", request=request)
        return httpx.Response(200, text="DB_HOST=localhost\nDB_PASSWORD=hunter2\n")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        ok, detail = _probe_exposed_one(client, BASE + ".env")
    assert ok is True and "KEY=value" in detail
    assert calls["n"] == 2


# ---------- budget expiry is reported, not silent ----------

def test_all_paths_hang_reports_unchecked_within_budget(monkeypatch):
    monkeypatch.setattr(site_quality, "EXPOSED_PROBE_BUDGET_S", 0.5)

    def handler(request):
        time.sleep(2.0)
        return httpx.Response(200, text="DB_HOST=x\n")
    c = _ctx()
    start = time.monotonic()
    _probe_exposed(c, transport=httpx.MockTransport(handler))
    elapsed = time.monotonic() - start
    # Old code: no issue at all, silently. The check must still flag
    # the site, honestly labelled unchecked rather than confirmed
    # exposed.
    assert elapsed < 3.0, f"probe stalled the audit: took {elapsed:.1f}s"
    issue = _issue(c)
    assert issue["confidence"] == "Likely"
    assert issue["impact"] == 3
    assert "could not be checked" in issue["title"]
    assert "6 of 6 unchecked" in issue["title"]
    assert issue["evidence"]["checked"] == 0
    assert issue["evidence"]["unchecked"] == 6
    assert [r["Path"] for r in issue["evidence"]["files"]] == sorted(EXPOSED_PATHS)
    assert all(r["Found"] == "not checked before probe budget expired"
               for r in issue["evidence"]["files"])
    assert issue["pages"] == sorted(_urls())


def test_partial_cutoff_keeps_found_and_marks_unchecked(monkeypatch):
    monkeypatch.setattr(site_quality, "EXPOSED_PROBE_BUDGET_S", 0.5)

    def handler(request):
        if str(request.url).endswith("/.env"):
            return httpx.Response(200, text="DB_HOST=localhost\nDB_PASSWORD=hunter2\n")
        time.sleep(2.0)
        return httpx.Response(404)
    c = _ctx()
    _probe_exposed(c, transport=httpx.MockTransport(handler))
    issue = _issue(c)
    # The exposed file is still confirmed exactly as before; the five
    # paths the budget cut off are listed as unchecked, not dropped.
    assert issue["confidence"] == "Confirmed"
    assert issue["impact"] == 4
    assert issue["title"] == "1 sensitive file is publicly reachable"
    assert "5 more paths were not checked" in issue["detail"]
    assert issue["evidence"]["checked"] == 1
    assert issue["evidence"]["unchecked"] == 5
    rows = issue["evidence"]["files"]
    assert rows[0] == {"Path": "/.env", "URL": BASE + ".env", "Found": "HTTP 200, contains KEY=value lines"}
    assert [r["Path"] for r in rows[1:]] == sorted(p for p in EXPOSED_PATHS if p != "/.env")
    assert all(r["Found"] == "not checked before probe budget expired" for r in rows[1:])
    assert issue["pages"] == sorted(_urls())


def test_fast_host_still_reports_all_paths_checked(monkeypatch):
    # Regression guard: with a fast host the new evidence keys must not
    # change the old behaviour — nothing unchecked, same title.
    def handler(request):
        return httpx.Response(404)
    c = _ctx()
    _probe_exposed(c, transport=httpx.MockTransport(handler))
    assert c.issues == []  # nothing exposed and nothing unchecked: quiet, as before
