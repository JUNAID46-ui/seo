"""Tests for the product price / currency check (B-N20, audit PB-19).

packboxes.co.uk showed $0.00 (USD) in its product metadata on a UK
site. The check flags product pages whose Product schema price is
$0.00 / 0, missing, or in the wrong currency for the site's country.

Run: SKIP_DB_TESTS=1 pytest tests/test_product_price.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the price data the check reads is what a real crawl
would record. Never a live crawl.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _product_page(price=None, currency=None, offers=None, og_product=False):
    """A product page: Product JSON-LD with an Offer, unless offers is
    given outright (list / AggregateOffer). No offers key at all when
    neither price nor currency is given — a Product schema with no price."""
    ld = {"@type": "Product", "name": "Custom Mailer Box"}
    if offers is not None:
        ld["offers"] = offers
    elif price is not None or currency is not None:
        offer = {"@type": "Offer"}
        if price is not None:
            offer["price"] = price
        if currency is not None:
            offer["priceCurrency"] = currency
        ld["offers"] = offer
    og = '<meta property="og:type" content="product">' if og_product else ""
    return (f"<html><head><title>Custom Mailer Box | Pack Boxes UK</title>{og}"
            f'<script type="application/ld+json">{json.dumps(ld)}</script></head>'
            f"<body><main><h1>Custom Mailer Box</h1></main></body></html>")


HOME_UK = ("<html><head><title>Pack Boxes UK | Custom Boxes</title></head>"
           "<body><main><h1>Custom boxes made to order</h1></main></body></html>")

# A US site states its country in LocalBusiness schema (the signal the
# check reads first); the domain alone (.com) says nothing either way.
HOME_US = ("<html><head><title>Example Co</title>"
           '<script type="application/ld+json">'
           '{"@type": "LocalBusiness", "name": "Example Co", '
           '"address": {"@type": "PostalAddress", "addressCountry": "US"}}</script></head>'
           "<body><main><h1>Example Co</h1></main></body></html>")

HOME_COM = ("<html><head><title>Example Co</title></head>"
            "<body><main><h1>Example Co</h1></main></body></html>")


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


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _uk_ctx(product_html):
    return _ctx([_page("https://packboxes.co.uk/", HOME_UK),
                 _page("https://packboxes.co.uk/custom-mailer-box/", product_html)])


# ---------- extraction (the crawler must record the schema price) ----------
def test_extractor_records_product_price_and_currency():
    p = parse_page(_product_page(price="0.00", currency="USD"), "https://packboxes.co.uk/custom-mailer-box/")
    assert p["nap"]["schema"]["product"] == {"price": "0.00", "currency": "USD"}


def test_extractor_records_numeric_zero_price():
    p = parse_page(_product_page(price=0, currency="USD"), "https://packboxes.co.uk/custom-mailer-box/")
    assert p["nap"]["schema"]["product"] == {"price": "0", "currency": "USD"}


def test_extractor_reads_aggregate_offer_low_price():
    p = parse_page(_product_page(offers={"@type": "AggregateOffer", "lowPrice": "5.00", "priceCurrency": "GBP"}),
                   "https://packboxes.co.uk/custom-mailer-box/")
    assert p["nap"]["schema"]["product"] == {"price": "5.00", "currency": "GBP"}


def test_extractor_prefers_an_offer_that_has_a_price():
    p = parse_page(_product_page(offers=[{"@type": "Offer", "priceCurrency": "GBP"},
                                         {"@type": "Offer", "price": "12.50", "priceCurrency": "GBP"}]),
                   "https://packboxes.co.uk/custom-mailer-box/")
    assert p["nap"]["schema"]["product"] == {"price": "12.50", "currency": "GBP"}


def test_extractor_leaves_product_none_without_product_schema():
    p = parse_page(HOME_UK, "https://packboxes.co.uk/")
    assert p["nap"]["schema"]["product"] is None


# ---------- product-price-bad ----------
def test_uk_product_at_zero_dollars_flagged():
    c = _uk_ctx(_product_page(price="0.00", currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    issue = _issue(c, "product-price-bad")
    assert "https://packboxes.co.uk/custom-mailer-box/" in issue["pages"]
    evidence = str(issue["evidence"])
    assert "0.00" in evidence and "USD" in evidence and "GBP" in evidence


def test_uk_product_in_usd_flagged_with_expected_gbp():
    c = _uk_ctx(_product_page(price="19.99", currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    evidence = str(_issue(c, "product-price-bad")["evidence"])
    assert "USD" in evidence and "expected GBP" in evidence


def test_uk_product_in_gbp_quiet():
    c = _uk_ctx(_product_page(price="19.99", currency="GBP"))
    run(c)
    assert _keys(c) == set()


def test_us_product_in_usd_quiet():
    c = _ctx([_page("https://example.com/", HOME_US),
              _page("https://example.com/widget/", _product_page(price="19.99", currency="USD"))],
             domain="example.com")
    run(c)
    assert _keys(c) == set()


def test_us_product_in_gbp_flagged_with_expected_usd():
    c = _ctx([_page("https://example.com/", HOME_US),
              _page("https://example.com/widget/", _product_page(price="19.99", currency="GBP"))],
             domain="example.com")
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "expected USD" in str(_issue(c, "product-price-bad")["evidence"])


def test_product_with_no_price_flagged():
    c = _uk_ctx(_product_page())
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "no price" in str(_issue(c, "product-price-bad")["evidence"])


def test_non_product_page_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HOME_UK),
              _page("https://packboxes.co.uk/about/", HOME_UK)])
    run(c)
    assert _keys(c) == set()


# ---------- country unknown: only $0.00 / missing, never a currency guess ----------
def test_unknown_country_product_in_usd_quiet():
    # .com, no schema country, no postcode, no state: the currency is
    # not guessed, so a non-zero USD price is left alone.
    c = _ctx([_page("https://example.com/", HOME_COM),
              _page("https://example.com/widget/", _product_page(price="19.99", currency="USD"))],
             domain="example.com")
    run(c)
    assert _keys(c) == set()


def test_unknown_country_zero_price_still_flagged():
    c = _ctx([_page("https://example.com/", HOME_COM),
              _page("https://example.com/widget/", _product_page(price="$0.00", currency="USD"))],
             domain="example.com")
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "0.00" in str(_issue(c, "product-price-bad")["evidence"])


def test_og_type_product_without_schema_price_quiet():
    # og:type product but no Product schema: the price is not visible to
    # the crawl, so it is not called missing.
    og_only = ("<html><head><title>Custom Mailer Box | Pack Boxes UK</title>"
               '<meta property="og:type" content="product"></head>'
               "<body><main><h1>Custom Mailer Box</h1></main></body></html>")
    c = _ctx([_page("https://packboxes.co.uk/", HOME_UK),
              _page("https://packboxes.co.uk/custom-mailer-box/", og_only)])
    run(c)
    assert _keys(c) == set()
