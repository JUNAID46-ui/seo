"""Tests for the repeated identical image check (B-N36).

Evidence: rightonappliance.com (RO-06) — the brand slider loads the
same 5 logos three times on a page, the carousel duplicating its
markup in a loop.

Run: SKIP_DB_TESTS=1 pytest tests/test_image_repeated.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the image srcs the check reads are the ones a real
crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import checks.site_quality as site_quality  # noqa: E402
from checks.site_quality import _image_repeated, run as site_quality_run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "rightonappliance.com"
HOME_URL = f"https://{DOMAIN}/"
DRYER_URL = f"https://{DOMAIN}/dryer-repair-in-tucson/"

# RO-06 as crawled: the same 5 brand logos, three times each.
LOGOS = [f"/images/brand-{n}.png" for n in range(1, 6)]
LOGO_3X = [s for s in LOGOS for _ in range(3)]


def _html(imgs: list[str], title: str = "Appliance Repair in Tucson | Right On Appliance") -> str:
    tags = "".join(f"<img src=\"{s}\" alt=\"\">" for s in imgs)
    return (f"<html><head><title>{title}</title></head>"
            f"<body><main><h1>Appliance Repair in Tucson</h1>{tags}</main></body></html>")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[],
               nap_listing=None)


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "image-repeated")


def _check(pages):
    c = _ctx(pages)
    _image_repeated(c)
    return c


# ---------- B-N36 ----------
def test_brand_slider_three_times_flags():
    c = _check([_page(HOME_URL, _html(LOGO_3X))])
    assert "image-repeated" in _keys(c)
    issue = _issue(c)
    assert issue["pages"] == [HOME_URL]
    rows = issue["evidence"]["images"]
    assert len(rows) == 5
    assert {r["Times"] for r in rows} == {3}
    assert {r["Image"] for r in rows} == {f"https://{DOMAIN}{s}" for s in LOGOS}


def test_same_image_twice_is_quiet():
    # Header logo + footer logo is ordinary reuse, not a duplicated slider.
    c = _check([_page(HOME_URL, _html(["/images/logo.png", "/images/logo.png"]))])
    assert "image-repeated" not in _keys(c)


def test_different_images_are_quiet():
    c = _check([_page(HOME_URL, _html(LOGOS + ["/images/hero.jpg", "/images/team.jpg"]))])
    assert "image-repeated" not in _keys(c)


def test_same_image_once_per_page_is_quiet():
    # The same logo once on each of three pages is normal chrome, not a
    # repeat: counting is per page, not site-wide.
    pages = [_page(f"https://{DOMAIN}/page-{n}/", _html(["/images/logo.png"]))
             for n in range(1, 4)]
    c = _check(pages)
    assert "image-repeated" not in _keys(c)


def test_cache_buster_query_variants_merge():
    # ?v= / ?ver= differ only in the cache-buster, so they are the same file.
    c = _check([_page(HOME_URL, _html(["/images/logo.png?v=1",
                                       "/images/logo.png?v=2",
                                       "/images/logo.png?ver=3"]))])
    assert "image-repeated" in _keys(c)
    assert _issue(c)["evidence"]["images"][0]["Times"] == 3


def test_cdn_resize_params_do_not_merge():
    # ?w=300 vs ?w=1200 delivers a different image, so these stay separate.
    c = _check([_page(HOME_URL, _html(["/images/photo.jpg?w=300",
                                       "/images/photo.jpg?w=600",
                                       "/images/photo.jpg?w=1200"]))])
    assert "image-repeated" not in _keys(c)


def test_srcset_variants_are_quiet():
    # One <img> with a srcset of responsive variants counts once: the
    # crawl records only the src, never the srcset entries.
    html = (f"<html><head><title>Repair | Right On Appliance</title></head><body><main>"
            f"<h1>Repair</h1><img src=\"/images/logo.png\" "
            f"srcset=\"/images/logo-1x.png 1x, /images/logo-2x.png 2x\" alt=\"\"></main></body></html>")
    c = _check([_page(HOME_URL, html)])
    assert "image-repeated" not in _keys(c)


def test_lazy_image_counts_once():
    # An <img> with both src and data-src is one image, not two: the
    # parser falls back to data-src only when src is absent.
    html = (f"<html><head><title>Repair | Right On Appliance</title></head><body><main>"
            f"<h1>Repair</h1>"
            f"<img src=\"/images/logo.png\" data-src=\"/images/logo.png\" alt=\"\">"
            f"<img src=\"/images/logo.png\" data-src=\"/images/logo.png\" alt=\"\"></main></body></html>")
    c = _check([_page(HOME_URL, html)])
    assert "image-repeated" not in _keys(c)


def test_empty_src_is_quiet():
    c = _check([_page(HOME_URL, _html(["", "", ""]))])
    assert "image-repeated" not in _keys(c)


def test_only_the_repeating_page_is_listed():
    p1 = _page(HOME_URL, _html(LOGO_3X))
    p2 = _page(DRYER_URL, _html(LOGOS))
    c = _check([p1, p2])
    assert "image-repeated" in _keys(c)
    assert _issue(c)["pages"] == [HOME_URL]
    assert all(r["Page"] == HOME_URL for r in _issue(c)["evidence"]["images"])


def test_run_wires_image_repeated(monkeypatch):
    # site_quality run() also probes images and exposed files over the
    # network; those are mocked out here so this stays synthetic-only.
    monkeypatch.setattr(site_quality, "_probe_images", lambda urls, transport=None: {})
    monkeypatch.setattr(site_quality, "_probe_exposed_urls", lambda urls, transport=None: {})
    c = _ctx([_page(HOME_URL, _html(LOGO_3X))])
    site_quality_run(c)
    assert "image-repeated" in _keys(c)
