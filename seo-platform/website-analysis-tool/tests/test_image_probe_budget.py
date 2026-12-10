"""Tests that the image probe time budget is actually enforced.

A slow host must not stall the audit: once IMG_PROBE_BUDGET_S passes,
_probe_images returns with only the results collected so far instead of
waiting for the queued probes to finish. Run: pytest -q
"""
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import site_quality  # noqa: E402
from checks.site_quality import _probe_images  # noqa: E402


def _urls(n):
    return [f"https://example.co.uk/img{i}.jpg" for i in range(n)]


def _hanging_transport(sleep_s):
    """Every probe hangs for sleep_s (a transport that ignores timeouts)."""
    def handler(request):
        time.sleep(sleep_s)
        return httpx.Response(200)
    return httpx.MockTransport(handler)


def test_probe_images_returns_within_budget_when_transport_hangs(monkeypatch):
    monkeypatch.setattr(site_quality, "IMG_PROBE_BUDGET_S", 1.0)
    start = time.monotonic()
    out = _probe_images(_urls(25), transport=_hanging_transport(5.0))
    elapsed = time.monotonic() - start
    # Nothing finished before the 1s budget, but the call must not wait
    # for the 25 hung probes (the old code stalled ~15s here).
    assert out == {}
    assert elapsed < 5.0, f"budget not enforced: took {elapsed:.1f}s"


def test_probe_images_returns_only_finished_results_when_budget_cuts_off(monkeypatch):
    monkeypatch.setattr(site_quality, "IMG_PROBE_BUDGET_S", 0.6)

    def handler(request):
        time.sleep(0.5)
        return httpx.Response(404 if "img0." in request.url.path else 200)
    transport = httpx.MockTransport(handler)

    start = time.monotonic()
    out = _probe_images(_urls(30), transport=transport)
    elapsed = time.monotonic() - start
    # The first wave of 10 finishes at ~0.5s, inside the 0.6s budget; the
    # remaining waves would finish at ~1.0s and ~1.5s, past the budget.
    assert 0 < len(out) < 30, f"expected a partial result, got {len(out)} of 30"
    assert all(v == (True, "200") or v == (False, "HTTP 404") for v in out.values())
    assert set(out) <= set(_urls(30))
    assert elapsed < 3.0, f"budget not enforced: took {elapsed:.1f}s"
