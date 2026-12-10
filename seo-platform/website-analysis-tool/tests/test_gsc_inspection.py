"""Tests that one bad URL does not kill the whole GSC inspection batch.

Before the fix, the inspection loop in pipeline.py did
``except Exception: log("Inspection stopped"); break`` — a single flaky
URL (timeout, 500) aborted every remaining inspection. Now only a
rate-limit (429 / quota) stops the batch; other per-URL errors are
skipped and counted. All Google calls are mocked. Run: pytest -q
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pipeline  # noqa: E402
from integrations import gsc as gsc_api  # noqa: E402


def _urls(n):
    return [f"https://example.co.uk/page{i}" for i in range(n)]


def _fake_inspect(fail_at=None, error="GSC 500: backend error"):
    """A fake gsc_api.inspect that raises on its fail_at-th call (1-based)."""
    calls = []

    def fake(sa, prop, url):
        calls.append(url)
        if fail_at is not None and len(calls) == fail_at:
            raise RuntimeError(error)
        return {"url": url, "verdict": "PASS"}

    return fake, calls


def test_non_429_failure_skips_only_that_url(monkeypatch):
    fake, calls = _fake_inspect(fail_at=2)
    monkeypatch.setattr(gsc_api, "inspect", fake)
    logs = []
    out, skipped = pipeline._gsc_inspect({"client_email": "x"}, "sc-domain:example.co.uk", _urls(5), logs.append)
    # The 2nd URL failed, but the other 4 inspections still completed.
    assert [r["url"] for r in out] == [_urls(5)[i] for i in (0, 2, 3, 4)]
    assert skipped == 1
    assert calls == _urls(5), "every URL must still be attempted"
    assert any("Inspection skipped" in m for m in logs)
    assert any("1 skipped" in m for m in logs)


def test_429_breaks_the_batch_with_backoff(monkeypatch):
    fake, calls = _fake_inspect(fail_at=2, error="GSC 429: quota exceeded")
    monkeypatch.setattr(gsc_api, "inspect", fake)
    monkeypatch.setattr(pipeline, "GSC_RATE_LIMIT_BACKOFF_S", 0)
    slept = []
    monkeypatch.setattr(pipeline.time, "sleep", slept.append)
    logs = []
    out, skipped = pipeline._gsc_inspect({"client_email": "x"}, "sc-domain:example.co.uk", _urls(5), logs.append)
    # Only the 1st inspection completed; the 429 stopped the rest.
    assert [r["url"] for r in out] == [_urls(5)[0]]
    assert calls == _urls(5)[:2], "no URL after the 429 may be attempted"
    assert skipped == 0
    assert slept == [0], "a backoff must happen before giving up"
    assert any("Inspection stopped" in m for m in logs)


def test_all_urls_succeed_reports_zero_skipped(monkeypatch):
    fake, calls = _fake_inspect()
    monkeypatch.setattr(gsc_api, "inspect", fake)
    logs = []
    out, skipped = pipeline._gsc_inspect({"client_email": "x"}, "sc-domain:example.co.uk", _urls(5), logs.append)
    assert len(out) == 5
    assert skipped == 0
    assert calls == _urls(5)
    assert not any("skipped" in m for m in logs)
