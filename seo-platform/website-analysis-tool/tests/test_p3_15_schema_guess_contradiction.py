"""Tests for P3-15: the schema page-type guess from the URL path must not
fire on a page that positively declares a different type itself.

A blog post living under /services/ carries Article / BlogPosting schema
(or og:type article) and must no longer be flagged "missing Service
schema". A genuine service page under /services/ still is, and a page
with no contradicting signal behaves exactly as before.

Run: pytest -q tests/test_p3_15_schema_guess_contradiction.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.schema import run as run_schema  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, html, depth=1):
    p = parse_page(html, url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="example.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return [i["key"] for i in c.issues]


def _issue(c, key):
    return next((i for i in c.issues if i["key"] == key), None)


def _html(title, body="", head=""):
    return f"<html lang=\"en\"><head><title>{title}</title>{head}</head><body>{body}</body></html>"


ARTICLE_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "BlogPosting", "headline": "Why drains clog every winter"}</script>'
SERVICE_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Service", "name": "Drain cleaning"}</script>'
PRODUCT_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Product", "name": "Drain snake"}</script>'
FAQ_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": "How fast?", "acceptedAnswer": {"@type": "Answer", "text": "Same day."}}]}</script>'
OG_ARTICLE = '<meta property="og:type" content="article">'
OG_PRODUCT = '<meta property="og:type" content="product">'


# ---------- blog post under /services/ ----------

def test_blog_post_under_services_with_article_schema_not_flagged_as_service():
    c = _ctx([_page("https://example.com/services/why-drains-clog/",
                    _html("Why drains clog every winter", "<h1>Why drains clog every winter</h1><p>By Jane, 3 March 2026.</p>", head=ARTICLE_JSONLD))])
    run_schema(c)
    assert "schema-service" not in _keys(c)


def test_blog_post_under_services_with_og_type_article_not_flagged_as_service():
    c = _ctx([_page("https://example.com/services/why-drains-clog/",
                    _html("Why drains clog every winter", "<h1>Why drains clog every winter</h1><p>By Jane, 3 March 2026.</p>", head=OG_ARTICLE))])
    run_schema(c)
    assert "schema-service" not in _keys(c)


def test_product_page_under_services_with_product_schema_not_flagged_as_service():
    c = _ctx([_page("https://example.com/services/drain-snake/",
                    _html("Drain snake for sale", "<h1>Drain snake</h1><p>$29.</p>", head=PRODUCT_JSONLD))])
    run_schema(c)
    assert "schema-service" not in _keys(c)


# ---------- genuine pages still flagged ----------

def test_genuine_service_page_under_services_still_flagged():
    c = _ctx([_page("https://example.com/services/drain-cleaning/",
                    _html("Drain cleaning in Dallas", "<h1>Drain cleaning</h1><p>Same-day service.</p>"))])
    run_schema(c)
    issue = _issue(c, "schema-service")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/services/drain-cleaning/"]


def test_genuine_blog_post_under_blog_still_flagged():
    c = _ctx([_page("https://example.com/blog/why-drains-clog/",
                    _html("Why drains clog every winter", "<h1>Why drains clog every winter</h1><p>By Jane.</p>"))])
    run_schema(c)
    issue = _issue(c, "schema-article")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/blog/why-drains-clog/"]


# ---------- no contradicting signal: behaves as before ----------

def test_faq_schema_alone_does_not_contradict_service_guess():
    c = _ctx([_page("https://example.com/services/drain-cleaning/",
                    _html("Drain cleaning in Dallas", "<h1>Drain cleaning</h1><p>Same-day service.</p>", head=FAQ_JSONLD))])
    run_schema(c)
    assert _issue(c, "schema-service")["pages"] == ["https://example.com/services/drain-cleaning/"]


def test_og_type_product_does_not_contradict_product_guess():
    c = _ctx([_page("https://example.com/shop/drain-snake/",
                    _html("Drain snake for sale", "<h1>Drain snake</h1><p>$29.</p>", head=OG_PRODUCT))])
    run_schema(c)
    assert _issue(c, "schema-product")["pages"] == ["https://example.com/shop/drain-snake/"]


def test_service_page_under_blog_with_service_schema_not_flagged_as_article():
    c = _ctx([_page("https://example.com/blog/drain-cleaning/",
                    _html("Drain cleaning in Dallas", "<h1>Drain cleaning</h1><p>Same-day service.</p>", head=SERVICE_JSONLD))])
    run_schema(c)
    assert "schema-article" not in _keys(c)
