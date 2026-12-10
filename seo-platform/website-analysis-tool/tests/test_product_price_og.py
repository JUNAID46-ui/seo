"""Tests for the WooCommerce Open Graph price source (B-N20 follow-up).

Round 8 built product-price-bad on the Product schema offers only, with
the stated limitation that WooCommerce product:price:amount /
product:price:currency OG meta was not collected. open_graph now
collects it into the og dict, and the check judges it by the same
rules as the schema price, alongside it: a $0.00 or wrong-currency OG
price flags even when the schema price is fine.

Run: SKIP_DB_TESTS=1 pytest tests/test_product_price_og.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the OG price data the check reads is what a real crawl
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


def _og_product_page(og_amount=None, og_currency=None, price=None, currency=None):
    """A product page with WooCommerce OG price meta and, optionally, a
    Product schema Offer alongside it. og:type product is always set:
    WooCommerce emits it with the price meta."""
    og = '<meta property="og:type" content="product">'
    if og_amount is not None:
        og += f'<meta property="product:price:amount" content="{og_amount}">'
    if og_currency is not None:
        og += f'<meta property="product:price:currency" content="{og_currency}">'
    ld = ""
    if price is not None or currency is not None:
        offer = {"@type": "Offer"}
        if price is not None:
            offer["price"] = price
        if currency is not None:
            offer["priceCurrency"] = currency
        ld = ('<script type="application/ld+json">'
              f'{json.dumps({"@type": "Product", "name": "Custom Mailer Box", "offers": offer})}</script>')
    return (f"<html><head><title>Custom Mailer Box | Pack Boxes UK</title>{og}{ld}</head>"
            f"<body><main><h1>Custom Mailer Box</h1></main></body></html>")


HOME_UK = ("<html><head><title>Pack Boxes UK | Custom Boxes</title></head>"
           "<body><main><h1>Custom boxes made to order</h1></main></body></html>")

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


def _evidence(c):
    return str(_issue(c, "product-price-bad")["evidence"])


# ---------- extraction (the crawler must record the OG price meta) ----------
def test_extractor_records_og_price_amount_and_currency():
    p = parse_page(_og_product_page(og_amount="0.00", og_currency="USD"),
                   "https://packboxes.co.uk/custom-mailer-box/")
    assert p["og"]["product:price:amount"] == "0.00"
    assert p["og"]["product:price:currency"] == "USD"
    assert p["og"]["og:type"] == "product"


def test_extractor_records_og_price_without_currency():
    p = parse_page(_og_product_page(og_amount="19.99"),
                   "https://packboxes.co.uk/custom-mailer-box/")
    assert p["og"]["product:price:amount"] == "19.99"
    assert "product:price:currency" not in p["og"]


def test_extractor_has_no_og_price_keys_without_the_meta():
    p = parse_page(HOME_UK, "https://packboxes.co.uk/")
    assert "product:price:amount" not in p["og"]
    assert "product:price:currency" not in p["og"]


# ---------- OG price on its own (no Product schema) ----------
def test_og_zero_price_flags():
    c = _uk_ctx(_og_product_page(og_amount="0.00", og_currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    evidence = _evidence(c)
    assert "product:price:amount" in evidence and "0.00" in evidence


def test_og_zero_price_flags_without_currency():
    # $0.00 is bad whatever the currency: no currency shown is not a pass.
    c = _uk_ctx(_og_product_page(og_amount="0.00"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "product:price:amount" in _evidence(c) and "0.00" in _evidence(c)


def test_og_wrong_currency_flags():
    c = _uk_ctx(_og_product_page(og_amount="19.99", og_currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    evidence = _evidence(c)
    assert "product:price:currency" in evidence
    assert "USD" in evidence and "expected GBP" in evidence


def test_og_valid_price_matching_currency_quiet():
    c = _uk_ctx(_og_product_page(og_amount="19.99", og_currency="GBP"))
    run(c)
    assert _keys(c) == set()


def test_og_zero_price_flags_with_unknown_country():
    # $0.00 flags even where the currency is never guessed (.com, no
    # country signal anywhere): only the currency judgement needs one.
    c = _ctx([_page("https://example.com/", HOME_COM),
              _page("https://example.com/widget/", _og_product_page(og_amount="0.00", og_currency="USD"))],
             domain="example.com")
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "product:price:amount" in _evidence(c)


def test_og_wrong_currency_quiet_with_unknown_country():
    # No country signal: a non-zero OG price in another currency is not
    # guessed at, same as the schema rule.
    c = _ctx([_page("https://example.com/", HOME_COM),
              _page("https://example.com/widget/", _og_product_page(og_amount="19.99", og_currency="USD"))],
             domain="example.com")
    run(c)
    assert _keys(c) == set()


def test_og_unparseable_amount_quiet():
    # An amount with no number in it is not a price the crawl can judge.
    c = _uk_ctx(_og_product_page(og_amount="free", og_currency="GBP"))
    run(c)
    assert _keys(c) == set()


# ---------- OG price alongside schema offers ----------
def test_og_and_schema_agree_quiet():
    c = _uk_ctx(_og_product_page(og_amount="19.99", og_currency="GBP",
                                 price="19.99", currency="GBP"))
    run(c)
    assert _keys(c) == set()


def test_og_zero_while_schema_real_price_flags_with_og_named():
    # The schema price is fine, but the OG meta still says $0.00: the
    # page flags, and the evidence names the OG value, not the schema.
    c = _uk_ctx(_og_product_page(og_amount="0.00", og_currency="USD",
                                 price="19.99", currency="GBP"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    evidence = _evidence(c)
    assert "product:price:amount" in evidence and "0.00" in evidence
    assert "no price" not in evidence


def test_og_wrong_currency_while_schema_ok_flags():
    c = _uk_ctx(_og_product_page(og_amount="19.99", og_currency="USD",
                                 price="19.99", currency="GBP"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "product:price:currency" in _evidence(c)


def test_schema_bad_while_og_ok_still_flags():
    # A valid OG price never excuses a bad schema price.
    c = _uk_ctx(_og_product_page(og_amount="19.99", og_currency="GBP",
                                 price="0.00", currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    assert "price is 0.00" in _evidence(c)


# ---------- no OG price meta: existing behaviour unchanged ----------
def test_no_og_price_meta_schema_zero_still_flags_as_before():
    c = _uk_ctx(_og_product_page(price="0.00", currency="USD"))
    run(c)
    assert _keys(c) == {"product-price-bad"}
    evidence = _evidence(c)
    assert "price is 0.00" in evidence
    assert "Open Graph" not in evidence


def test_no_og_price_meta_schema_valid_still_quiet():
    c = _uk_ctx(_og_product_page(price="19.99", currency="GBP"))
    run(c)
    assert _keys(c) == set()


def test_og_type_product_without_schema_or_og_price_still_quiet():
    # og:type product with neither a schema price nor OG price meta:
    # the price is not visible, not necessarily missing.
    og_only = ("<html><head><title>Custom Mailer Box | Pack Boxes UK</title>"
               '<meta property="og:type" content="product"></head>'
               "<body><main><h1>Custom Mailer Box</h1></main></body></html>")
    c = _ctx([_page("https://packboxes.co.uk/", HOME_UK),
              _page("https://packboxes.co.uk/custom-mailer-box/", og_only)])
    run(c)
    assert _keys(c) == set()
