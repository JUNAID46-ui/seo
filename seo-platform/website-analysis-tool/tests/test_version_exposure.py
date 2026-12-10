"""Tests for the version-exposure check (B-N22). Run: pytest -q

PB-21 (packboxes.co.uk): WordPress + Elementor 4.4.2 on some pages,
4.1.4 on others, the version exposed in the generator meta tag.
Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.site_quality import _version_exposure, run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(head: str = "", body: str = "") -> str:
    return f"<html><head><title>t</title>{head}</head><body>{body}</body></html>"


GENERATOR = _html('<meta name="generator" content="WordPress 6.4.1">')
GENERATOR_BARE = _html('<meta name="generator" content="WordPress">')
SCRIPT_VER = _html('<script src="/wp-includes/js/jquery/jquery.min.js?ver=3.7.1"></script>')
STYLE_VERSION = _html('<link rel="stylesheet" href="/wp-content/plugins/woocommerce/assets/css/woocommerce.css?version=8.5.2">')
COMMENT_VER = _html("", "<!-- WooCommerce 8.5.2 --><p>Shop</p>")
INLINE_SCRIPT_VER = _html("", "<script>/* jQuery JavaScript Library v3.7.1 */ var x = 1;</script><p>Shop</p>")
BODY_TEXT_VERSION = _html("", "<p>Read version 2 of this guide before you start.</p>")
CACHE_BUSTER = _html('<script src="/js/app.js?ver=1"></script>')
CLEAN = _html('<script src="/js/app.js"></script>', "<p>WordPress powers this site.</p>")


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
    return next(i for i in c.issues if i["key"] == "version-exposure")


def _run_one(html):
    c = _ctx([_page("https://packboxes.co.uk/", html)])
    _version_exposure(c)
    return c


# ---------- extraction ----------
def test_generator_version_collected():
    p = parse_page(GENERATOR, "https://packboxes.co.uk/")
    assert p["og"]["generator"] == ["WordPress 6.4.1"]


def test_script_ver_param_collected():
    p = parse_page(SCRIPT_VER, "https://packboxes.co.uk/")
    assert {"type": "script", "url": "https://packboxes.co.uk/wp-includes/js/jquery/jquery.min.js?ver=3.7.1",
            "version": "3.7.1"} in p["res"]["ver_params"]


def test_stylesheet_version_param_collected():
    p = parse_page(STYLE_VERSION, "https://packboxes.co.uk/")
    assert p["res"]["ver_params"] == [
        {"type": "stylesheet",
         "url": "https://packboxes.co.uk/wp-content/plugins/woocommerce/assets/css/woocommerce.css?version=8.5.2",
         "version": "8.5.2"}]


def test_comment_version_collected():
    p = parse_page(COMMENT_VER, "https://packboxes.co.uk/")
    assert {"where": "HTML comment", "software": "WooCommerce", "version": "8.5.2",
            "text": "WooCommerce 8.5.2"} in p["res"]["version_texts"]


def test_inline_script_version_collected():
    p = parse_page(INLINE_SCRIPT_VER, "https://packboxes.co.uk/")
    assert p["res"]["version_texts"] == [
        {"where": "inline script", "software": "jQuery", "version": "3.7.1",
         "text": "/* jQuery JavaScript Library v3.7.1 */ var x = 1;"}]


def test_bare_generator_and_body_text_collect_nothing():
    assert parse_page(GENERATOR_BARE, "https://packboxes.co.uk/")["res"]["version_texts"] == []
    assert parse_page(BODY_TEXT_VERSION, "https://packboxes.co.uk/")["res"]["version_texts"] == []
    assert parse_page(CLEAN, "https://packboxes.co.uk/")["res"]["ver_params"] == []
    assert parse_page(CLEAN, "https://packboxes.co.uk/")["res"]["version_texts"] == []


def test_cache_buster_ver_1_not_collected():
    assert parse_page(CACHE_BUSTER, "https://packboxes.co.uk/")["res"]["ver_params"] == []


# ---------- checks ----------
def test_meta_generator_with_version_flagged():
    c = _run_one(GENERATOR)
    assert "version-exposure" in _keys(c)
    row = _issue(c)["evidence"]["exposures"][0]
    assert row == {"Page": "https://packboxes.co.uk/", "Software": "WordPress", "Version": "6.4.1",
                   "Found in": "meta generator", "Detail": "WordPress 6.4.1"}


def test_script_ver_param_flagged_with_software():
    c = _run_one(SCRIPT_VER)
    assert "version-exposure" in _keys(c)
    row = _issue(c)["evidence"]["exposures"][0]
    assert row["Software"] == "jQuery"
    assert row["Version"] == "3.7.1"
    assert row["Found in"] == "asset ?ver= (script)"
    assert "jquery.min.js?ver=3.7.1" in row["Detail"]


def test_stylesheet_version_param_flagged():
    c = _run_one(STYLE_VERSION)
    assert "version-exposure" in _keys(c)
    row = _issue(c)["evidence"]["exposures"][0]
    assert row["Software"] == "WooCommerce"
    assert row["Version"] == "8.5.2"
    assert row["Found in"] == "asset ?ver= (stylesheet)"


def test_html_comment_with_version_flagged():
    c = _run_one(COMMENT_VER)
    assert "version-exposure" in _keys(c)
    row = _issue(c)["evidence"]["exposures"][0]
    assert row["Software"] == "WooCommerce"
    assert row["Version"] == "8.5.2"
    assert row["Found in"] == "HTML comment"


def test_inline_script_with_version_flagged():
    c = _run_one(INLINE_SCRIPT_VER)
    assert "version-exposure" in _keys(c)
    row = _issue(c)["evidence"]["exposures"][0]
    assert row["Software"] == "jQuery"
    assert row["Version"] == "3.7.1"
    assert row["Found in"] == "inline script"


def test_bare_software_name_without_version_is_quiet():
    assert _keys(_run_one(GENERATOR_BARE)) == set()
    assert _keys(_run_one(CLEAN)) == set()


def test_body_text_version_is_quiet():
    assert _keys(_run_one(BODY_TEXT_VERSION)) == set()


def test_page_with_no_version_signals_is_quiet():
    assert _keys(_run_one(_html("", "<p>Just a shop.</p>"))) == set()


def test_cache_buster_ver_is_quiet():
    assert _keys(_run_one(CACHE_BUSTER)) == set()


def test_version_exposure_survives_missing_res():
    c = _ctx([{"url": "https://packboxes.co.uk/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    _version_exposure(c)  # must not raise
    assert _keys(c) == set()


def test_same_version_on_many_assets_listed_once_per_page():
    html = _html('<script src="/js/a.js?ver=3.7.1"></script><script src="/js/b.js?ver=3.7.1"></script>')
    c = _run_one(html)
    assert "version-exposure" in _keys(c)
    rows = [r for r in _issue(c)["evidence"]["exposures"] if r["Version"] == "3.7.1"]
    assert len(rows) == 1


def test_site_quality_run_reports_version_exposure():
    pages = [_page("https://packboxes.co.uk/", GENERATOR), _page("https://packboxes.co.uk/about/", CLEAN)]
    c = _ctx(pages)
    site_quality_run(c)
    assert "version-exposure" in _keys(c)
    assert "https://packboxes.co.uk/" in _issue(c)["pages"]
