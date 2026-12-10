"""Tests for the B-N30 extensions (JR-12, junkreliefsquad.com).

BreadcrumbList schema was absent on service/city pages and og:image was
missing on the homepage, contact and quote pages. Both checks already
existed; this covers only the new work:

- schema-breadcrumb now also covers depth-1 service/city pages
  (/junk-removal/, /san-francisco/) — other depth-1 pages are unchanged.
- og-missing now calls out key pages (homepage / contact / quote) missing
  og:image by name, in the detail and evidence, with a higher impact —
  other pages are unchanged.

Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.schema import run as schema_run  # noqa: E402
from checks.site_quality import run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "junkreliefsquad.com"
BASE = f"https://{DOMAIN}"


def _html(head="", body="<p>content</p>"):
    return f"<html><head><title>t</title>{head}</head><body>{body}</body></html>"


def _og_html(**tags):
    metas = "".join(f'<meta property="{k}" content="{v}">' for k, v in tags.items())
    return _html(head=metas)


BREADCRUMB_JSONLD = ('<script type="application/ld+json">{"@context": "https://schema.org", '
                     '"@type": "BreadcrumbList", "itemListElement": []}</script>')
GOOD_OG = _og_html(**{"og:title": "Junk Relief Squad", "og:type": "website",
                      "og:image": f"{BASE}/images/share-1200x630.jpg"})
OG_TITLE_ONLY = _og_html(**{"og:title": "Junk Relief Squad", "og:type": "website"})
NO_OG = _html()


def _page(url, html, depth=1):
    p = parse_page(html, url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=DOMAIN, start_url=f"{BASE}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _issue(c, key):
    return next((i for i in c.issues if i["key"] == key), None)


# ---------- schema-breadcrumb: depth-1 service/city pages ----------
SERVICE_CITY_DEPTH1 = [
    "/junk-removal/", "/furniture-removal/", "/appliance-removal/",
    "/hot-tub-removal/", "/property-cleanout/", "/san-francisco/",
]
NON_SERVICE_DEPTH1 = [
    "/about/", "/contact/", "/blog/", "/privacy-policy/", "/terms/", "/our-team/",
]
DEPTH2 = [
    "/services/junk-removal/", "/services/furniture-removal/",
    "/locations/san-francisco/", "/locations/oakland/",
    "/services/appliance-removal/", "/services/hot-tub-removal/",
]


def test_depth1_service_city_pages_without_breadcrumbs_now_flag():
    c = _ctx([_page(f"{BASE}{s}", NO_OG) for s in SERVICE_CITY_DEPTH1])
    schema_run(c)
    issue = _issue(c, "schema-breadcrumb")
    assert issue is not None
    for s in SERVICE_CITY_DEPTH1:
        assert f"{BASE}{s}" in issue["pages"]


def test_depth1_non_service_pages_unchanged():
    c = _ctx([_page(f"{BASE}{s}", NO_OG) for s in NON_SERVICE_DEPTH1])
    schema_run(c)
    assert _issue(c, "schema-breadcrumb") is None


def test_depth2_pages_still_flag_as_before():
    c = _ctx([_page(f"{BASE}{s}", NO_OG, depth=2) for s in DEPTH2])
    schema_run(c)
    issue = _issue(c, "schema-breadcrumb")
    assert issue is not None
    for s in DEPTH2:
        assert f"{BASE}{s}" in issue["pages"]


def test_depth1_service_pages_with_breadcrumb_schema_stay_quiet():
    c = _ctx([_page(f"{BASE}{s}", _html(head=BREADCRUMB_JSONLD)) for s in SERVICE_CITY_DEPTH1])
    schema_run(c)
    assert _issue(c, "schema-breadcrumb") is None


def test_fewer_than_six_pages_without_breadcrumbs_stays_quiet():
    # The >5 threshold is existing behaviour: a handful of pages without
    # breadcrumbs is not reported, depth-1 or deeper.
    c = _ctx([_page(f"{BASE}{s}", NO_OG) for s in SERVICE_CITY_DEPTH1[:3]])
    schema_run(c)
    assert _issue(c, "schema-breadcrumb") is None


# ---------- og-missing: key pages called out ----------
def test_key_pages_missing_og_image_are_named_and_raised():
    pages = [
        _page(f"{BASE}/", NO_OG, depth=0),
        _page(f"{BASE}/contact/", OG_TITLE_ONLY),
        _page(f"{BASE}/free-quote/", NO_OG),
        _page(f"{BASE}/category/news/", NO_OG),
        _page(f"{BASE}/tag/junk/", NO_OG),
    ]
    c = _ctx(pages)
    site_quality_run(c)
    issue = _issue(c, "og-missing")
    assert issue is not None
    assert issue["impact"] == 2
    assert issue["evidence"]["key_pages_missing_og_image"] == [
        f"{BASE}/", f"{BASE}/contact/", f"{BASE}/free-quote/"]
    for url in (f"{BASE}/", f"{BASE}/contact/", f"{BASE}/free-quote/"):
        assert url in issue["detail"]
    assert f"{BASE}/category/news/" in issue["pages"]


def test_non_key_pages_missing_og_unchanged():
    pages = [
        _page(f"{BASE}/category/news/", NO_OG),
        _page(f"{BASE}/tag/junk/", NO_OG),
        _page(f"{BASE}/blog/page/2/", NO_OG),
    ]
    c = _ctx(pages)
    site_quality_run(c)
    issue = _issue(c, "og-missing")
    assert issue is not None
    assert issue["impact"] == 1
    assert "key_pages_missing_og_image" not in issue["evidence"]
    assert "key page" not in issue["detail"]


def test_key_pages_with_og_image_stay_quiet():
    pages = [
        _page(f"{BASE}/", GOOD_OG, depth=0),
        _page(f"{BASE}/contact/", GOOD_OG),
        _page(f"{BASE}/free-quote/", GOOD_OG),
    ]
    c = _ctx(pages)
    site_quality_run(c)
    assert _issue(c, "og-missing") is None


def test_key_page_missing_only_og_title_is_not_a_key_image_callout():
    # A key page with og:image but no og:title still belongs to og-missing,
    # but it is not a key page missing og:image, so no callout and no raise.
    pages = [_page(f"{BASE}/contact/", _og_html(**{"og:image": f"{BASE}/images/share.jpg"}))]
    c = _ctx(pages)
    site_quality_run(c)
    issue = _issue(c, "og-missing")
    assert issue is not None
    assert issue["impact"] == 1
    assert "key_pages_missing_og_image" not in issue["evidence"]
