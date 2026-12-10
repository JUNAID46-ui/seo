"""Tests for the deep performance checks (P1-12): render-blocking, heavy
JS/CSS and third-party bloat measured from the crawl itself, no PSI key.
Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.performance import run as performance_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}, "response_ms": 100})
    return p


def _ctx(pages, domain="example.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[], psi=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _head(*tags):
    return "<html><head><title>t</title>" + "".join(tags) + "</head><body><h1>Hi</h1><p>Text.</p></body></html>"


BLOCKING_PAGE = _head(
    '<script src="/js/a.js"></script>',
    '<script src="/js/b.js"></script>',
    '<script src="/js/c.js"></script>',
    '<link rel="stylesheet" href="/css/a.css">',
    '<link rel="stylesheet" href="/css/b.css">',
    '<link rel="stylesheet" href="/css/c.css">',
)

# Same resource counts as BLOCKING_PAGE, but nothing blocks: async, defer,
# module scripts and a print stylesheet do not delay first paint.
NON_BLOCKING_PAGE = _head(
    '<script async src="/js/a.js"></script>',
    '<script defer src="/js/b.js"></script>',
    '<script type="module" src="/js/c.js"></script>',
    '<link rel="stylesheet" media="print" href="/css/a.css">',
    '<link rel="stylesheet" href="/css/b.css">',
    '<link rel="stylesheet" href="/css/c.css">',
)

CLEAN_PAGE = _head(
    '<script async src="/js/a.js"></script>',
    '<link rel="stylesheet" href="/css/a.css">',
)

HEAVY_PAGE = _head(*[f'<script src="/js/lib{i}.js"></script>' for i in range(12)] +
                   [f'<link rel="stylesheet" href="/css/part{i}.css">' for i in range(10)])

INLINE_HEAVY_PAGE = ("<html><head><title>t</title></head><body><h1>Hi</h1>"
                     "<script>" + "var x = 1; " * 12000 + "</script></body></html>")

THIRD_PARTY_PAGE = _head(
    '<script src="https://www.googletagmanager.com/gtm.js"></script>',
    '<script src="https://connect.facebook.net/en_US/sdk.js"></script>',
    '<script src="https://cdn.jsdelivr.net/npm/widget.js"></script>',
)


# ---------- extraction ----------
def test_blocking_scripts_and_styles_counted_in_head_only():
    r = parse_page(BLOCKING_PAGE, "https://example.co.uk/")["res"]
    assert r["blocking_scripts"] == 3 and r["blocking_styles"] == 3
    assert r["scripts"] == 3 and r["styles"] == 3


def test_async_defer_module_and_print_stylesheet_do_not_block():
    r = parse_page(NON_BLOCKING_PAGE, "https://example.co.uk/")["res"]
    assert r["blocking_scripts"] == 0 and r["blocking_styles"] == 2  # the two screen stylesheets
    r2 = parse_page(CLEAN_PAGE, "https://example.co.uk/")["res"]
    assert r2["blocking_scripts"] == 0 and r2["blocking_styles"] == 1


def test_body_scripts_do_not_count_as_render_blocking():
    html = ("<html><head><title>t</title></head><body><h1>Hi</h1>"
            '<script src="/js/a.js"></script><script src="/js/b.js"></script></body></html>')
    r = parse_page(html, "https://example.co.uk/")["res"]
    assert r["blocking_scripts"] == 0 and r["scripts"] == 2


def test_inline_js_css_bytes_measured():
    r = parse_page(INLINE_HEAVY_PAGE, "https://example.co.uk/")["res"]
    assert r["inline_js_bytes"] >= 100_000
    assert r["inline_css_bytes"] == 0
    r2 = parse_page("<html><head><style>" + "a{color:red}" * 100 + "</style></head><body></body></html>",
                    "https://example.co.uk/")["res"]
    assert r2["inline_css_bytes"] == len("a{color:red}" * 100)


# ---------- checks ----------
def test_render_blocking_page_flagged_with_worst_page_counts():
    c = _ctx([_page("https://example.co.uk/", BLOCKING_PAGE),
              _page("https://example.co.uk/about/", CLEAN_PAGE)])
    performance_run(c)
    assert "render-blocking-resources" in _keys(c)
    issue = _issue(c, "render-blocking-resources")
    assert "1 page" in issue["title"]
    row = issue["evidence"]["pages"][0]
    assert row["Blocking scripts"] == 3 and row["Blocking stylesheets"] == 3 and row["Total"] == 6
    assert issue["pages"] == ["https://example.co.uk/"]


def test_async_defer_page_is_not_render_blocking():
    c = _ctx([_page("https://example.co.uk/", NON_BLOCKING_PAGE)])
    performance_run(c)
    assert "render-blocking-resources" not in _keys(c)


def test_heavy_page_flagged_by_file_count_and_by_inline_bytes():
    c = _ctx([_page("https://example.co.uk/", HEAVY_PAGE)])
    performance_run(c)
    assert "heavy-js-css" in _keys(c)
    issue = _issue(c, "heavy-js-css")
    assert issue["evidence"]["pages"][0]["JS/CSS files"] == 22
    assert "not measured" in issue["detail"]  # external file sizes: honest about the limit
    c2 = _ctx([_page("https://example.co.uk/", INLINE_HEAVY_PAGE)])
    performance_run(c2)
    assert "heavy-js-css" in _keys(c2)
    assert "KB" in _issue(c2, "heavy-js-css")["evidence"]["pages"][0]["Inline JS/CSS"]


def test_third_party_aggregate_names_dominant_host_and_share():
    pages = [_page(f"https://example.co.uk/p{i}/", THIRD_PARTY_PAGE) for i in range(4)]
    c = _ctx(pages)
    performance_run(c)
    assert "third-party-bloat" in _keys(c)
    issue = _issue(c, "third-party-bloat")
    # All three hosts are on every page (a tie); the top one is named with its share.
    assert issue["title"].split(" loads on ")[0] in ("googletagmanager.com", "connect.facebook.net", "cdn.jsdelivr.net")
    assert "4 of 4 pages (100%)" in issue["title"]
    assert issue["evidence"]["hosts"][0]["Pages"] == 4


def test_third_party_quiet_when_no_host_dominates():
    # Four pages, four different hosts: none is on half the pages.
    pages = [_page(f"https://example.co.uk/{h}/",
                   _head(f'<script src="https://{h}.example.com/x.js"></script>'))
             for h in ("a", "b", "c", "d")]
    c = _ctx(pages)
    performance_run(c)
    assert "third-party-bloat" not in _keys(c)


def test_clean_fast_page_is_quiet():
    c = _ctx([_page("https://example.co.uk/", CLEAN_PAGE)])
    performance_run(c)
    assert _keys(c) == set()


def test_deep_checks_survive_missing_res():
    c = _ctx([{"url": "https://example.co.uk/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True, "response_ms": 100}])
    performance_run(c)  # must not raise
    assert _keys(c) == set()


def test_issue_keys_are_stable_no_url_in_key():
    c = _ctx([_page("https://example.co.uk/", BLOCKING_PAGE),
              _page("https://example.co.uk/heavy/", HEAVY_PAGE)] +
             [_page(f"https://example.co.uk/p{i}/", THIRD_PARTY_PAGE) for i in range(4)])
    performance_run(c)
    for key in _keys(c):
        assert "http" not in key and "example.co.uk" not in key
