"""Tests for the image-filename wrong-city check (B-N35).

Evidence: rightonappliance.com (RO-06) — a Tucson appliance-repair
site shipping an image named Dryer-Repair-in-Largo-FL, a Florida city
on a Tucson site, alongside stock filenames such as
pexels-curtis-adams and XXL_height-1.

Run: SKIP_DB_TESTS=1 pytest tests/test_image_filename_city.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the image srcs and NAP data the check reads are the
ones a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import checks.site_quality as site_quality  # noqa: E402
from checks.site_quality import _image_filename_city, run as site_quality_run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "rightonappliance.com"
DRYER_URL = f"https://{DOMAIN}/dryer-repair-in-tucson/"
WASHER_URL = f"https://{DOMAIN}/washing-machine-repair-in-tucson/"
FREEZER_URL = f"https://{DOMAIN}/freezer-repair/"

FOOTER = ("<footer>Right On Appliance Repair, 123 E Speedway Blvd, "
          "Tucson, AZ 85712 | (520) 555-0100</footer>")


def _html(imgs: list[str], title: str = "Dryer Repair in Tucson | Right On Appliance") -> str:
    tags = "".join(f"<img src=\"{s}\" alt=\"\">" for s in imgs)
    return (f"<html><head><title>{title}</title></head>"
            f"<body><main><h1>Dryer Repair in Tucson</h1>{tags}</main>"
            f"{FOOTER}</body></html>")


def _html_no_nap(imgs: list[str], url: str) -> str:
    tags = "".join(f"<img src=\"{s}\" alt=\"\">" for s in imgs)
    return (f"<html><head><title>Repair | Right On Appliance</title></head>"
            f"<body><main><h1>Repair</h1>{tags}</main></body></html>")


# RO-06 as crawled: a Florida city in the filename, on a Tucson site.
LARGO_IMG = "/images/Dryer-Repair-in-Largo-FL.jpg"
TUCSON_IMG = "/images/Dryer-Repair-in-Tucson-AZ.jpg"
TUCSON_IMG_NO_STATE = "/images/Dryer-Repair-in-Tucson.jpg"
ATLANTA_IMG = "/images/Dryer-Repair-in-Atlanta.jpg"
STOCK_IMG = "/images/pexels-curtis-adams.jpg"
STOCK_IMG_2 = "/images/XXL_height-1.jpg"


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain=DOMAIN, nap_listing=None):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[],
               nap_listing=nap_listing)


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "image-filename-wrong-city")


def _check(pages, **kw):
    c = _ctx(pages, **kw)
    _image_filename_city(c)
    return c


# ---------- B-N35 ----------
def test_largo_filename_flagged():
    c = _check([_page(DRYER_URL, _html([LARGO_IMG]))])
    assert "image-filename-wrong-city" in _keys(c)
    issue = _issue(c)
    assert DRYER_URL in issue["pages"]
    rows = issue["evidence"]["images"]
    assert len(rows) == 1
    assert rows[0]["City named"] == "Largo"
    assert rows[0]["Filename"] == "Dryer-Repair-in-Largo-FL.jpg"


def test_own_city_filename_is_quiet():
    c = _check([_page(DRYER_URL, _html([TUCSON_IMG, TUCSON_IMG_NO_STATE]))])
    assert "image-filename-wrong-city" not in _keys(c)


def test_stock_filename_is_quiet():
    c = _check([_page(DRYER_URL, _html([STOCK_IMG, STOCK_IMG_2]))])
    assert "image-filename-wrong-city" not in _keys(c)


def test_gazetteer_city_filename_flagged():
    # Atlanta is in the gazetteer, so it flags without a state code.
    c = _check([_page(DRYER_URL, _html([ATLANTA_IMG]))])
    assert "image-filename-wrong-city" in _keys(c)
    assert _issue(c)["evidence"]["images"][0]["City named"] == "Atlanta"


def test_no_business_city_is_quiet():
    c = _check([_page(FREEZER_URL, _html_no_nap([LARGO_IMG], FREEZER_URL))])
    assert "image-filename-wrong-city" not in _keys(c)


def test_fallback_city_flags_filename():
    # No NAP anywhere: the business city comes from the slugs and
    # headings of the other pages, which both name Tucson.
    p1 = _page(WASHER_URL, _html_no_nap([], WASHER_URL).replace(
        "<h1>Repair</h1>", "<h1>Washing Machine Repair in Tucson</h1>"))
    p2 = _page(DRYER_URL, _html_no_nap([], DRYER_URL).replace(
        "<h1>Repair</h1>", "<h1>Dryer Repair in Tucson</h1>"))
    p3 = _page(FREEZER_URL, _html_no_nap([LARGO_IMG], FREEZER_URL))
    c = _check([p1, p2, p3])
    assert "image-filename-wrong-city" in _keys(c)
    assert _issue(c)["pages"] == [FREEZER_URL]


def test_run_wires_image_filename_city(monkeypatch):
    # site_quality run() also probes images and exposed files over the
    # network; those are mocked out here so this stays synthetic-only.
    monkeypatch.setattr(site_quality, "_probe_images", lambda urls, transport=None: {})
    monkeypatch.setattr(site_quality, "_probe_exposed_urls", lambda urls, transport=None: {})
    c = _ctx([_page(DRYER_URL, _html([LARGO_IMG]))])
    site_quality_run(c)
    assert "image-filename-wrong-city" in _keys(c)
