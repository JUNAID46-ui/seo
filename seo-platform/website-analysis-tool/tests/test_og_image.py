"""Tests for the og:image quality check (B-N12). Run: pytest -q

Evidence: packboxes.co.uk (PB-12) — og:image is a client-logo
thumbnail with no dimensions. The fix: a branded 1200x630 og:image
with og:image:width/height. The check uses only data the crawl
already collected (the og:* meta tags); it never fetches the image,
so an undeclared size is reported as unknown, not guessed.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.site_quality import _og_image_quality, run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _og_html(**tags):
    metas = "".join(f'<meta property="{k}" content="{v}">' for k, v in tags.items())
    return f"<html><head><title>t</title>{metas}</head><body><p>content</p></body></html>"


GOOD = _og_html(**{"og:title": "Pack Boxes UK", "og:type": "website",
                   "og:image": "https://packboxes.co.uk/images/share-1200x630.jpg",
                   "og:image:width": "1200", "og:image:height": "630"})
BIGGER = _og_html(**{"og:title": "Pack Boxes UK",
                     "og:image": "https://packboxes.co.uk/images/share.jpg",
                     "og:image:width": "1600", "og:image:height": "900"})
NO_DIMS = _og_html(**{"og:title": "Pack Boxes UK",
                      "og:image": "https://packboxes.co.uk/images/share.jpg"})
THUMB_URL = _og_html(**{"og:title": "Pack Boxes UK",
                        "og:image": "https://packboxes.co.uk/images/client-logo-150x150.png"})
THUMB_WORD = _og_html(**{"og:title": "Pack Boxes UK",
                         "og:image": "https://packboxes.co.uk/images/logo-thumb.png"})
TOO_SMALL = _og_html(**{"og:title": "Pack Boxes UK",
                        "og:image": "https://packboxes.co.uk/images/share.jpg",
                        "og:image:width": "800", "og:image:height": "400"})
SMALL_WIDTH_PARAM = _og_html(**{"og:title": "Pack Boxes UK",
                                "og:image": "https://packboxes.co.uk/images/share.jpg?w=300"})
MISSING_IMAGE = _og_html(**{"og:title": "Pack Boxes UK", "og:type": "website"})
NO_OG_AT_ALL = "<html><head><title>t</title></head><body><p>content</p></body></html>"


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
    return next(i for i in c.issues if i["key"] == "og-image-quality")


def _check(url, html):
    c = _ctx([_page(url, html)])
    _og_image_quality(c)
    return c


# ---------- checks ----------
def test_og_image_1200x630_is_quiet():
    assert "og-image-quality" not in _keys(_check("https://packboxes.co.uk/", GOOD))


def test_og_image_bigger_than_minimum_is_quiet():
    assert "og-image-quality" not in _keys(_check("https://packboxes.co.uk/", BIGGER))


def test_og_image_with_no_dimensions_flagged_as_unknown_size():
    c = _check("https://packboxes.co.uk/", NO_DIMS)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["Page"] == "https://packboxes.co.uk/"
    assert row["og:image"] == "https://packboxes.co.uk/images/share.jpg"
    assert row["Size"] == "unknown"
    assert "No dimensions" in row["Problem"]


def test_og_image_thumbnail_url_flagged_with_size_from_name():
    c = _check("https://packboxes.co.uk/", THUMB_URL)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["Size"] == "150x150 (size in file name)"
    assert "Too small: 150x150" in row["Problem"]


def test_og_image_thumbnail_word_flagged():
    c = _check("https://packboxes.co.uk/", THUMB_WORD)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["Size"] == "unknown"
    assert "Thumbnail image" in row["Problem"]


def test_og_image_with_declared_dimensions_below_minimum_flagged():
    c = _check("https://packboxes.co.uk/", TOO_SMALL)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["Size"] == "800x400 (og:image:width/height)"
    assert "Too small: 800x400" in row["Problem"]


def test_og_image_small_width_in_url_params_flagged():
    c = _check("https://packboxes.co.uk/", SMALL_WIDTH_PARAM)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["Size"] == "width 300 (width in URL parameters)"
    assert "Too small" in row["Problem"]


def test_missing_og_image_on_content_page_with_other_og_tags_flagged():
    c = _check("https://packboxes.co.uk/custom-boxes/", MISSING_IMAGE)
    assert "og-image-quality" in _keys(c)
    row = _issue(c)["evidence"]["images"][0]
    assert row["og:image"] == "—"
    assert "No og:image" in row["Problem"]


def test_missing_og_image_on_login_page_is_quiet():
    # Non-content pages (login, account, cart, checkout, search, ...)
    # are never shared, so no og:image is expected on them.
    c = _check("https://packboxes.co.uk/login/", MISSING_IMAGE)
    assert "og-image-quality" not in _keys(c)
    c = _check("https://packboxes.co.uk/my-account/", MISSING_IMAGE)
    assert "og-image-quality" not in _keys(c)


def test_page_with_no_og_tags_at_all_is_quiet_for_this_check():
    # og-missing owns pages with no og tags; this check only covers
    # pages that have an og:image (or other og tags without one).
    assert "og-image-quality" not in _keys(_check("https://packboxes.co.uk/", NO_OG_AT_ALL))


def test_og_image_quality_survives_missing_og():
    c = _ctx([{"url": "https://packboxes.co.uk/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    _og_image_quality(c)  # must not raise
    assert _keys(c) == set()


def test_site_quality_run_reports_og_image_quality():
    pages = [_page("https://packboxes.co.uk/", NO_DIMS), _page("https://packboxes.co.uk/about/", GOOD)]
    c = _ctx(pages)
    site_quality_run(c)
    assert "og-image-quality" in _keys(c)
    assert _issue(c)["module"] == "Social"
    assert "https://packboxes.co.uk/" in _issue(c)["pages"]
    assert "https://packboxes.co.uk/about/" not in _issue(c)["pages"]
