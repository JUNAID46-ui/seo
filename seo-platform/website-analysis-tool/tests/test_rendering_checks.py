"""Tests for the browser/runtime deep-audit checks (P1-09): JS console
errors, failed network requests and lab Core Web Vitals captured during
the Playwright render.

No real browser, live crawl or live API call: the Playwright page is a
fake that records the listeners RenderCapture registers and fires them
by hand; the checks run against synthetic rendered dicts. Run: pytest -q
"""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.rendering import _browser_runtime, poor_cwv, run as rendering_run  # noqa: E402
from crawler.engine import CWV_JS, CWV_READ_JS, MAX_CONSOLE_ERRORS, MAX_FAILED_REQUESTS, RenderCapture  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


# ---------- fake Playwright page ----------
class _FakeMsg:
    def __init__(self, type, text):
        self.type = type
        self.text = text


class _FakeRequest:
    def __init__(self, url, failure=None):
        self.url = url
        self.failure = failure


class _FakeResponse:
    def __init__(self, url, status):
        self.url = url
        self.status = status


class _FakePage:
    """Records page.on listeners; evaluate returns the canned CWV dict."""

    def __init__(self, cwv=None, evaluate_raises=False):
        self.handlers = {}
        self.init_scripts = []
        self._cwv = cwv
        self._evaluate_raises = evaluate_raises

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    async def add_init_script(self, script):
        self.init_scripts.append(script)

    async def evaluate(self, js):
        if self._evaluate_raises:
            raise RuntimeError("page closed")
        return dict(self._cwv) if self._cwv is not None else None

    def fire(self, event, arg):
        for h in self.handlers.get(event, []):
            h(arg)


def _capture(blocked=None):
    cap = RenderCapture(blocked=blocked)
    page = _FakePage()
    cap.attach(page)
    return cap, page


# ---------- RenderCapture: console ----------
def test_console_error_recorded_and_other_types_ignored():
    cap, page = _capture()
    page.fire("console", _FakeMsg("log", "just logging"))
    page.fire("console", _FakeMsg("warning", "a warning"))
    page.fire("console", _FakeMsg("error", "Uncaught TypeError: x is not a function"))
    assert cap.console_errors == ["Uncaught TypeError: x is not a function"]


def test_console_errors_deduped_and_capped():
    cap, page = _capture()
    page.fire("console", _FakeMsg("error", "same error"))
    page.fire("console", _FakeMsg("error", "same error"))
    for i in range(30):
        page.fire("console", _FakeMsg("error", f"error {i}"))
    assert cap.console_errors[0] == "same error"
    assert len(cap.console_errors) == MAX_CONSOLE_ERRORS
    assert "error 29" not in cap.console_errors  # cap hit before the tail


def test_console_error_text_truncated():
    cap, page = _capture()
    page.fire("console", _FakeMsg("error", "x" * 500))
    assert len(cap.console_errors[0]) == 300


# ---------- RenderCapture: failed requests ----------
def test_requestfailed_recorded_with_error_text():
    cap, page = _capture()
    page.fire("requestfailed", _FakeRequest("https://packboxes.co.uk/api/cart", "net::ERR_NAME_NOT_RESOLVED"))
    assert cap.failed_requests == [{"url": "https://packboxes.co.uk/api/cart", "error": "net::ERR_NAME_NOT_RESOLVED"}]


def test_blocked_and_data_urls_are_not_failed_requests():
    blocked = {"https://packboxes.co.uk/logo.png"}
    cap, page = _capture(blocked=blocked)
    page.fire("requestfailed", _FakeRequest("https://packboxes.co.uk/logo.png", "net::ERR_FAILED"))
    page.fire("requestfailed", _FakeRequest("data:image/png;base64,aaaa", "net::ERR_FAILED"))
    assert cap.failed_requests == []


def test_failed_response_recorded_and_ok_response_ignored():
    cap, page = _capture()
    page.fire("response", _FakeResponse("https://packboxes.co.uk/app.js", 500))
    page.fire("response", _FakeResponse("https://packboxes.co.uk/missing.css", 404))
    page.fire("response", _FakeResponse("https://packboxes.co.uk/", 200))
    page.fire("response", _FakeResponse("https://packboxes.co.uk/app.js", 500))  # same URL twice: once
    assert cap.failed_requests == [
        {"url": "https://packboxes.co.uk/app.js", "status": 500},
        {"url": "https://packboxes.co.uk/missing.css", "status": 404},
    ]
    assert len(cap.failed_requests) <= MAX_FAILED_REQUESTS


# ---------- RenderCapture: CWV ----------
def test_cwv_observer_script_covers_lcp_cls_inp():
    assert CWV_JS.startswith("(() => {") and CWV_JS.rstrip().endswith("})();")
    for entry in ("largest-contentful-paint", "layout-shift", "event"):
        assert entry in CWV_JS
    assert "PerformanceObserver" in CWV_JS and "__watCWV" in CWV_JS
    assert "__watCWV" in CWV_READ_JS and "lcp_ms" in CWV_READ_JS and "inp_ms" in CWV_READ_JS


def test_read_cwv_returns_evaluated_values_and_none_on_failure():
    cap = RenderCapture()
    good = _FakePage(cwv={"lcp_ms": 3200, "cls": 0.05, "inp_ms": None})
    assert asyncio.run(cap.read_cwv(good)) == {"lcp_ms": 3200, "cls": 0.05, "inp_ms": None}
    broken = _FakePage(evaluate_raises=True)
    assert asyncio.run(cap.read_cwv(broken)) is None


def test_capture_data_merges_without_mutating_base():
    cap, page = _capture()
    page.fire("console", _FakeMsg("error", "boom"))
    base = {"title": "Boxes", "words": 42}
    out = cap.data(base, cwv={"lcp_ms": 1200, "cls": 0.0, "inp_ms": None})
    assert out == {"title": "Boxes", "words": 42, "console_errors": ["boom"],
                   "failed_requests": [], "cwv": {"lcp_ms": 1200, "cls": 0.0, "inp_ms": None}}
    assert base == {"title": "Boxes", "words": 42}


# ---------- poor_cwv thresholds (same as CrUX in integrations/pagespeed.py) ----------
def test_poor_cwv_thresholds():
    assert [m["metric"] for m in poor_cwv({"lcp_ms": 5200, "cls": 0.05, "inp_ms": None})] == ["LCP"]
    assert [m["metric"] for m in poor_cwv({"lcp_ms": 2400, "cls": 0.31, "inp_ms": 620})] == ["CLS", "INP"]
    assert poor_cwv({"lcp_ms": 4000, "cls": 0.25, "inp_ms": 500}) == []  # exactly at poor is not over it
    assert poor_cwv({"lcp_ms": 2500, "cls": 0.1, "inp_ms": 200}) == []  # good values are quiet
    assert poor_cwv(None) == [] and poor_cwv({}) == []
    assert poor_cwv({"lcp_ms": None, "cls": None, "inp_ms": None}) == []


# ---------- fake crawl context ----------
def _page(url, rendered, html="<html><head><title>Boxes</title></head><body><h1>Boxes</h1><p>Custom boxes.</p></body></html>"):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "outlinks": len(p["links"]), "mobile": None, "rendered": rendered})
    return p


def _rendered(**extra):
    base = {"words": 3, "title": "Boxes", "links": 0, "raw_words": 3, "raw_title": "Boxes",
            "console_errors": [], "failed_requests": [], "cwv": {"lcp_ms": 1200, "cls": 0.02, "inp_ms": None}}
    base.update(extra)
    return base


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="packboxes.co.uk", start_url="https://packboxes.co.uk/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


# ---------- checks ----------
def test_console_error_surfaces_as_issue_with_error_text():
    c = _ctx([_page("https://packboxes.co.uk/", _rendered(console_errors=["Uncaught TypeError: x is not a function"]))])
    _browser_runtime(c)
    assert "js-console-errors" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "js-console-errors")
    assert "Uncaught TypeError: x is not a function" in issue["evidence"]["https://packboxes.co.uk/"][0]
    assert issue["pages"] == ["https://packboxes.co.uk/"]


def test_failed_request_surfaces_with_url_and_status():
    c = _ctx([_page("https://packboxes.co.uk/", _rendered(failed_requests=[
        {"url": "https://packboxes.co.uk/app.js", "status": 500},
        {"url": "https://packboxes.co.uk/api/cart", "error": "net::ERR_NAME_NOT_RESOLVED"}]))])
    _browser_runtime(c)
    assert "js-failed-requests" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "js-failed-requests")
    ev = issue["evidence"]["https://packboxes.co.uk/"]
    assert any("app.js" in e and "500" in e for e in ev)
    assert any("api/cart" in e and "ERR_NAME_NOT_RESOLVED" in e for e in ev)


def test_poor_lcp_surfaces_as_cwv_lab_poor_with_thresholds():
    c = _ctx([_page("https://packboxes.co.uk/", _rendered(cwv={"lcp_ms": 5200, "cls": 0.05, "inp_ms": None}))])
    _browser_runtime(c)
    assert "cwv-lab-poor" in _keys(c)
    issue = next(i for i in c.issues if i["key"] == "cwv-lab-poor")
    assert "LCP 5200 ms" in issue["evidence"]["https://packboxes.co.uk/"]
    assert "4000 ms" in issue["evidence"]["https://packboxes.co.uk/"]
    assert "lab" in issue["detail"].lower()


def test_clean_render_is_quiet_through_full_run():
    c = _ctx([_page("https://packboxes.co.uk/", _rendered()),
              _page("https://packboxes.co.uk/about/", _rendered())])
    rendering_run(c)
    assert _keys(c) == set()


def test_render_error_page_and_js_mode_render_are_skipped():
    pages = [_page("https://packboxes.co.uk/", {"error": "Timeout 30000ms exceeded"}),
             _page("https://packboxes.co.uk/about/", {"words": 3, "title": "Boxes", "links": 0,
                                                      "raw_words": 3, "raw_title": "Boxes", "mode": "js"})]
    c = _ctx(pages)
    _browser_runtime(c)
    assert _keys(c) == set()


def test_checks_survive_missing_capture_keys():
    c = _ctx([_page("https://packboxes.co.uk/", {"words": 3, "title": "Boxes", "links": 0})])
    _browser_runtime(c)  # old rendered dicts without console_errors/failed_requests/cwv
    assert _keys(c) == set()
