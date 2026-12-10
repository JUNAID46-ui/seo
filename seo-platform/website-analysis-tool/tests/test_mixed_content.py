"""Tests for the mixed-content check (P2-13 / B-N8). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.site_quality import _mixed_content, run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


# https page: one http:// script from another domain, plus one http://
# stylesheet, image and iframe from the site's own domain. The https,
# relative and protocol-relative assets are not mixed content.
MIXED = _html("""
<script src="http://cdn.other-domain.example/lib.js"></script>
<script src="https://packboxes.co.uk/js/app.js"></script>
<script src="/js/local.js"></script>
<script src="//packboxes.co.uk/js/proto.js"></script>
<link rel="stylesheet" href="http://packboxes.co.uk/css/old.css">
<img src="http://packboxes.co.uk/images/box.jpg" alt="A box">
<iframe src="http://packboxes.co.uk/embed.html"></iframe>
""")

# Same assets, but the page itself is http: no mixed content possible.
HTTP_PAGE = MIXED

# https page with only secure, relative or protocol-relative assets.
CLEAN = _html("""
<script src="https://packboxes.co.uk/js/app.js"></script>
<script src="/js/local.js"></script>
<script src="//cdn.other-domain.example/lib.js"></script>
<link rel="stylesheet" href="https://packboxes.co.uk/css/main.css">
<img src="https://packboxes.co.uk/images/box.jpg" alt="A box">
<iframe src="https://packboxes.co.uk/embed.html"></iframe>
""")

IMAGE_ONLY = _html('<img src="http://packboxes.co.uk/images/box.jpg" alt="A box">')
IFRAME_ONLY = _html('<iframe src="http://packboxes.co.uk/embed.html"></iframe>')
STYLE_ONLY = _html('<link rel="stylesheet" href="http://packboxes.co.uk/css/old.css">')


# ---------- extraction ----------
def _insecure(url, html):
    return parse_page(html, url)["res"]["insecure"]


def test_cross_domain_http_script_collected_with_type_and_url():
    found = _insecure("https://packboxes.co.uk/", MIXED)
    assert {"type": "script", "url": "http://cdn.other-domain.example/lib.js"} in found


def test_each_resource_type_collected():
    found = {(a["type"], a["url"]) for a in _insecure("https://packboxes.co.uk/", MIXED)}
    assert ("stylesheet", "http://packboxes.co.uk/css/old.css") in found
    assert ("image", "http://packboxes.co.uk/images/box.jpg") in found
    assert ("iframe", "http://packboxes.co.uk/embed.html") in found


def test_secure_relative_and_protocol_relative_assets_not_collected():
    found = {a["url"] for a in _insecure("https://packboxes.co.uk/", MIXED)}
    assert "https://packboxes.co.uk/js/app.js" not in found
    assert "https://packboxes.co.uk/js/local.js" not in found
    assert "https://packboxes.co.uk/js/proto.js" not in found
    assert "http://packboxes.co.uk/js/local.js" not in found


def test_clean_https_page_collects_nothing():
    assert _insecure("https://packboxes.co.uk/", CLEAN) == []


def test_duplicate_asset_listed_once():
    html = _html('<script src="http://cdn.other-domain.example/lib.js"></script>' * 2)
    assert _insecure("https://packboxes.co.uk/", html) == [
        {"type": "script", "url": "http://cdn.other-domain.example/lib.js"}]


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain="packboxes.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "mixed-content")


# ---------- checks ----------
def test_https_page_with_cross_domain_http_script_flagged():
    c = _ctx([_page("https://packboxes.co.uk/", MIXED)])
    _mixed_content(c)
    assert "mixed-content" in _keys(c)
    issue = _issue(c)
    assert "another domain" in issue["title"]
    assert "https://packboxes.co.uk/" in issue["pages"]
    rows = issue["evidence"]["resources"]
    script = next(r for r in rows if r["Type"] == "script")
    assert script["Resource"] == "http://cdn.other-domain.example/lib.js"
    assert script["Page"] == "https://packboxes.co.uk/"
    assert script["Cross-domain"] == "yes"
    same = next(r for r in rows if r["Resource"] == "http://packboxes.co.uk/css/old.css")
    assert same["Cross-domain"] == "no"


def test_http_page_with_http_assets_is_quiet():
    c = _ctx([_page("http://packboxes.co.uk/", HTTP_PAGE)])
    _mixed_content(c)
    assert _keys(c) == set()


def test_https_page_with_only_secure_assets_is_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", CLEAN)])
    _mixed_content(c)
    assert _keys(c) == set()


def test_http_image_iframe_and_stylesheet_each_flagged_with_type():
    for html, kind in ((IMAGE_ONLY, "image"), (IFRAME_ONLY, "iframe"), (STYLE_ONLY, "stylesheet")):
        c = _ctx([_page("https://packboxes.co.uk/", html)])
        _mixed_content(c)
        assert "mixed-content" in _keys(c)
        assert _issue(c)["evidence"]["resources"][0]["Type"] == kind


def test_same_domain_only_does_not_claim_another_domain():
    c = _ctx([_page("https://packboxes.co.uk/", IMAGE_ONLY)])
    _mixed_content(c)
    assert "another domain" not in _issue(c)["title"]


def test_mixed_content_survives_missing_res():
    c = _ctx([{"url": "https://packboxes.co.uk/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    _mixed_content(c)  # must not raise
    assert _keys(c) == set()


def test_site_quality_run_reports_mixed_content():
    pages = [_page("https://packboxes.co.uk/", MIXED), _page("https://packboxes.co.uk/about/", CLEAN)]
    c = _ctx(pages)
    site_quality_run(c)
    assert "mixed-content" in _keys(c)
