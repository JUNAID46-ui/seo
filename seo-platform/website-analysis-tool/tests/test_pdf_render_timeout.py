"""P3-05: reports/pdf.py render_pdf is bounded by a timeout.

The render previously drove headless Chromium with no timeout at all, so a
huge report could hang the API worker forever. Now the whole render
(launch + content + print) is bounded by PDF_RENDER_TIMEOUT_S (120 s):
per-call timeouts are passed to launch/set_content, and asyncio.wait_for
is the backstop for page.pdf, which takes no timeout parameter in
Playwright 1.49. A timeout raises a clear TimeoutError and the browser is
still closed. Mocks/synthetic data only: no live browser, crawl or API.

Run: SKIP_DB_TESTS=1 pytest tests/test_pdf_render_timeout.py -q
"""
import asyncio
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reports import pdf  # noqa: E402

DOMAIN = "example.com"
HTML = "<html><body><h1>Report</h1></body></html>"
FAKE_PDF = b"%PDF-1.4 fake"


class _FakePage:
    """Mimics the async Page surface render_pdf uses. set_default_timeout
    is a plain (non-async) method in the async API, like the real one."""

    def __init__(self, pdf_side_effect=None):
        self.set_default_timeout = MagicMock()
        self.set_content = AsyncMock()
        self.evaluate = AsyncMock()
        if pdf_side_effect is not None:
            self.pdf = AsyncMock(side_effect=pdf_side_effect)
        else:
            self.pdf = AsyncMock(return_value=FAKE_PDF)


class _FakeBrowser:
    def __init__(self, page):
        self._page = page
        self.new_page = AsyncMock(return_value=page)
        self.close = AsyncMock()


class _FakePlaywright:
    """Mimics async_playwright() as an async context manager."""

    def __init__(self, browser):
        self.chromium = MagicMock()
        self.chromium.launch = AsyncMock(return_value=browser)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _patched(page):
    """Patch playwright.async_api.async_playwright to yield fakes for one page."""
    browser = _FakeBrowser(page)
    fake_pw = _FakePlaywright(browser)
    return patch("playwright.async_api.async_playwright", return_value=fake_pw), fake_pw, browser


def test_render_passes_timeout_through_and_returns_pdf():
    page = _FakePage()
    cm, fake_pw, browser = _patched(page)
    with cm:
        assert pdf.render_pdf(HTML, DOMAIN) == FAKE_PDF
    assert fake_pw.chromium.launch.await_args.kwargs["timeout"] == pdf.PDF_RENDER_TIMEOUT_MS
    page.set_default_timeout.assert_called_once_with(pdf.PDF_RENDER_TIMEOUT_MS)
    assert page.set_content.await_args.kwargs == {"wait_until": "load", "timeout": pdf.PDF_RENDER_TIMEOUT_MS}
    page.evaluate.assert_awaited_once_with("document.fonts.ready")
    browser.close.assert_awaited_once()


def test_set_content_timeout_raises_clear_error_and_closes_browser():
    page = _FakePage()
    page.set_content = AsyncMock(side_effect=PlaywrightTimeoutError("Timeout 120000ms exceeded"))
    cm, fake_pw, browser = _patched(page)
    with cm, pytest.raises(TimeoutError, match="PDF report for example.com timed out after 120s"):
        pdf.render_pdf(HTML, DOMAIN)
    browser.close.assert_awaited_once()


def test_slow_pdf_is_bounded_by_wall_clock_and_closes_browser(monkeypatch):
    """page.pdf takes no timeout parameter, so only the wait_for backstop
    bounds it: a pdf step that never returns must still fail fast."""
    async def _never_returns(**kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(pdf, "PDF_RENDER_TIMEOUT_S", 0.2)
    monkeypatch.setattr(pdf, "PDF_RENDER_TIMEOUT_MS", 200)
    page = _FakePage(pdf_side_effect=_never_returns)
    cm, fake_pw, browser = _patched(page)
    start = time.monotonic()
    with cm, pytest.raises(TimeoutError, match="PDF report for example.com timed out after 0.2s"):
        pdf.render_pdf(HTML, DOMAIN)
    assert time.monotonic() - start < 5
    browser.close.assert_awaited_once()


def test_launch_timeout_raises_clear_error():
    page = _FakePage()
    browser = _FakeBrowser(page)
    fake_pw = _FakePlaywright(browser)
    fake_pw.chromium.launch = AsyncMock(side_effect=PlaywrightTimeoutError("Timeout 120000ms exceeded"))
    with patch("playwright.async_api.async_playwright", return_value=fake_pw), \
            pytest.raises(TimeoutError, match="PDF report for example.com timed out after 120s"):
        pdf.render_pdf(HTML, DOMAIN)
