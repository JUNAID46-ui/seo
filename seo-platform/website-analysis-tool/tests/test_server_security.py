"""Tests for the P1-10 server + security checks: security headers sampled
across pages, exposed-file probing, outdated libraries. Mocks only, never
live HTTP or live crawls. Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import site_quality  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import (  # noqa: E402
    _outdated_libraries,
    _probe_exposed,
    _probe_exposed_one,
    _security_headers_pages,
    _ver_lt,
    run as site_quality_run,
)

DOMAIN = "packboxes.co.uk"
BASE = f"https://{DOMAIN}/"
FULL_HEADERS = {"strict-transport-security": "max-age=31536000", "content-security-policy": "default-src 'self'",
                "x-content-type-options": "nosniff", "referrer-policy": "same-origin", "x-frame-options": "DENY",
                "cache-control": "max-age=3600", "content-encoding": "gzip"}


def _page(url, headers=None, versions=None, depth=1):
    return {"url": url, "headers": headers if headers is not None else dict(FULL_HEADERS),
            "res": {"versions": versions or {}}, "nap": {}, "images": [], "depth": depth,
            "status": 200, "content_type": "text/html", "indexable": True}


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=DOMAIN, start_url=BASE, cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _full_page(url, headers=None, versions=None, depth=1):
    """A page dict complete enough for site_quality_run (built by the real
    parser, then headers/versions overridden)."""
    from crawler.parse import parse_page
    html = ('<html><head><title>PackBoxes</title>'
            '<meta property="og:title" content="PackBoxes">'
            '<meta property="og:image" content="https://packboxes.co.uk/og.jpg">'
            '</head><body><main><h1>Boxes</h1><p>Custom boxes made to order.</p></main></body></html>')
    p = parse_page(html, url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": headers if headers is not None else dict(FULL_HEADERS)})
    p["res"] = {**p.get("res", {}), "versions": versions or {}}
    return p


def _keys(c):
    return {i["key"] for i in c.issues}


# ---------- version comparison ----------
def test_ver_lt_handles_different_lengths_and_double_digits():
    assert _ver_lt("3.18.1", "3.18.2")
    assert _ver_lt("3.9.0", "3.18.2")   # numeric, not lexicographic
    assert _ver_lt("28.8", "28.9")
    assert not _ver_lt("4.4.1", "4.4.1")
    assert not _ver_lt("4.4.2", "4.4.1")
    assert not _ver_lt("11.3.1", "11.3")


# ---------- security headers across pages ----------
def test_headers_pages_flags_inner_page_missing_hsts():
    home = _full_page(BASE, depth=0)
    inner = _full_page(BASE + "boxes/", headers={k: v for k, v in FULL_HEADERS.items() if k != "strict-transport-security"})
    c = _ctx([home, inner])
    _security_headers_pages(c)
    assert "security-headers-pages" in _keys(c)
    issue = c.issues[0]
    assert issue["pages"] == [BASE + "boxes/"]
    assert "HSTS" in issue["evidence"]["pages"][0]["Missing"]
    assert issue["impact"] == 2


def test_headers_pages_quiet_when_every_sampled_page_has_headers():
    c = _ctx([_page(BASE, depth=0), _page(BASE + "boxes/"), _page(BASE + "about/")])
    _security_headers_pages(c)
    assert c.issues == []


def test_headers_pages_quiet_when_no_inner_page_stores_headers():
    home = _page(BASE, depth=0)
    inner = _page(BASE + "boxes/", headers={})
    c = _ctx([home, inner])
    _security_headers_pages(c)
    assert c.issues == []


def test_run_homepage_pass_no_longer_enough():
    """Homepage has every header, so the old check stays quiet — but an
    inner page missing HSTS must still be flagged."""
    home = _full_page(BASE, depth=0)
    inner = _full_page(BASE + "boxes/", headers={k: v for k, v in FULL_HEADERS.items() if k != "strict-transport-security"})
    c = _ctx([home, inner])
    # _probe_exposed does live HTTP in run(): point it at the mock transport.
    orig = site_quality._probe_exposed
    site_quality._probe_exposed = lambda ctx, transport=None: orig(ctx, transport=_transport())
    try:
        site_quality_run(c)
    finally:
        site_quality._probe_exposed = orig
    assert "security-headers" not in _keys(c)      # homepage passes, untouched
    assert "security-headers-pages" in _keys(c)    # inner page still caught


# ---------- exposed-file probe (mocked transport) ----------
def _transport():
    def handler(request):
        url = str(request.url)
        if url.endswith("/.env"):
            return httpx.Response(200, text="DB_HOST=localhost\nDB_PASSWORD=hunter2\n")
        if url.endswith("/wp-config.php"):
            # HEAD refused, GET serves the raw file
            return httpx.Response(405) if request.method == "HEAD" else httpx.Response(200, text="<?php\ndefine('DB_NAME', 'shop');\n")
        if url.endswith("/.git/HEAD"):
            return httpx.Response(200, text="<html><head><title>Packboxes</title></head><body>home</body></html>")
        if url.endswith("/phpinfo.php"):
            return httpx.Response(200, text="")  # 200 but empty: not exposure
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_probe_exposed_one_flags_env_and_405_fallback():
    client = httpx.Client(transport=_transport())
    ok, detail = _probe_exposed_one(client, BASE + ".env")
    assert ok is True and "KEY=value" in detail
    ok, detail = _probe_exposed_one(client, BASE + "wp-config.php")
    assert ok is True  # HEAD 405 fell back to GET, which served the file
    ok, detail = _probe_exposed_one(client, BASE + ".git/HEAD")
    assert ok is False and "soft 404" in detail  # 200 with homepage HTML is not exposure
    ok, detail = _probe_exposed_one(client, BASE + "phpinfo.php")
    assert ok is False and "empty" in detail
    ok, detail = _probe_exposed_one(client, BASE + ".svn/entries")
    assert ok is False and detail == "HTTP 404"


def test_probe_exposed_flags_files_and_lists_them():
    c = _ctx([_page(BASE, depth=0)])
    _probe_exposed(c, transport=_transport())
    assert "exposed-file" in _keys(c)
    issue = c.issues[0]
    assert issue["impact"] == 4 and issue["confidence"] == "Confirmed"
    paths = [r["Path"] for r in issue["evidence"]["files"]]
    assert paths == ["/.env", "/wp-config.php"]
    assert issue["pages"] == [BASE + ".env", BASE + "wp-config.php"]


def test_probe_exposed_quiet_when_nothing_is_exposed():
    def handler(request):
        return httpx.Response(404)
    c = _ctx([_page(BASE, depth=0)])
    _probe_exposed(c, transport=httpx.MockTransport(handler))
    assert c.issues == []


# ---------- outdated libraries ----------
def test_outdated_library_flags_old_elementor_with_minimum():
    pages = [_page(BASE + "a", versions={"elementor": "3.18.1"}),
             _page(BASE + "b", versions={"elementor": "3.18.1", "woocommerce": "11.3.1"})]
    c = _ctx(pages)
    _outdated_libraries(c)
    assert "outdated-library" in _keys(c)
    row = c.issues[0]["evidence"]["libraries"][0]
    assert row["Library"] == "Elementor" and row["Found"] == "3.18.1"
    assert row["Minimum safe"] == "4.4.1" and row["Pages"] == 2
    assert "woocommerce" not in str(c.issues[0]["evidence"])  # current version stays quiet


def test_outdated_library_quiet_for_current_versions_and_unknown_slugs():
    pages = [_page(BASE, versions={"elementor": "4.4.1", "contact-form-7": "6.2.4", "some-plugin": "0.1"})]
    c = _ctx(pages)
    _outdated_libraries(c)
    assert c.issues == []


def test_outdated_library_uses_lowest_version_and_ignores_garbage():
    pages = [_page(BASE + "a", versions={"wordpress-seo": "28.8"}),
             _page(BASE + "b", versions={"wordpress-seo": "28.9"}),
             _page(BASE + "c", versions={"seo-by-rank-math": "latest"})]
    c = _ctx(pages)
    _outdated_libraries(c)
    assert "outdated-library" in _keys(c)
    rows = c.issues[0]["evidence"]["libraries"]
    assert [r["Library"] for r in rows] == ["Yoast SEO"]  # garbage version ignored, not crashed on
    assert rows[0]["Found"] == "28.8" and rows[0]["Minimum safe"] == "28.9"


def test_outdated_library_runs_inside_site_quality_run():
    pages = [_full_page(BASE, depth=0, versions={"elementor": "3.16.0"})]
    c = _ctx(pages)
    orig = site_quality._probe_exposed
    site_quality._probe_exposed = lambda ctx, transport=None: orig(ctx, transport=_transport())
    try:
        site_quality_run(c)
    finally:
        site_quality._probe_exposed = orig
    assert "outdated-library" in _keys(c)
