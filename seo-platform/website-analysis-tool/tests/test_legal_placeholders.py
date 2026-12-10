"""Tests for the legal-page placeholder and brand-variant checks (B-N18).

Run: SKIP_DB_TESTS=1 pytest tests/test_legal_placeholders.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the flags the check reads are the ones a real crawl
would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _html(body: str, title: str = "Pack Boxes UK", og_site: str = "Pack Boxes UK") -> str:
    return (f"<html><head><title>{title}</title>"
            f"<meta property=\"og:site_name\" content=\"{og_site}\"></head>"
            f"<body>{body}</body></html>")


HOME = _html("<main><h1>Custom boxes made to order</h1></main>",
             title="Pack Boxes UK | Custom Boxes")
ABOUT = _html("<main><h1>About Pack Boxes UK</h1></main>",
              title="About | Pack Boxes UK")

PRIVACY_PLACEHOLDER = _html(
    """<main><h1>Privacy Policy</h1>
    <p>Pack Boxes UK ("we", "us") holds your data at [Your Company Address].</p>
    <p>Contact our data team at the address above.</p></main>""",
    title="Privacy Policy | Pack Boxes UK")

TERMS_PLACEHOLDER = _html(
    """<main><h1>Terms of Service</h1>
    <p>These terms are between you and [Company Name].</p></main>""",
    title="Terms of Service | Pack Boxes UK")

PRIVACY_CLEAN = _html(
    """<main><h1>Privacy Policy</h1>
    <p>Pack Boxes UK, Unit 4, Trading Estate, Birmingham B1 1AA, holds your data.</p></main>""",
    title="Privacy Policy | Pack Boxes UK")

ABOUT_PLACEHOLDER = _html(
    """<main><h1>About us</h1>
    <p>Visit us at [Your Company Address].</p></main>""",
    title="About | Pack Boxes UK")

TERMS_INSERT_TODO_LOREM = _html(
    """<main><h1>Terms and Conditions</h1>
    <p>[Insert your address here]</p>
    <p>[TODO: add the registered office]</p>
    <p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>""",
    title="Terms and Conditions | Pack Boxes UK")

PRIVACY_ORDINARY_BRACKETS = _html(
    """<main><h1>Privacy Policy</h1>
    <p>Last updated [Updated 2024]. See clause [1] and section [2] for details.</p></main>""",
    title="Privacy Policy | Pack Boxes UK")

PRIVACY_BRAND_VARIANT = _html(
    """<main><h1>Privacy Policy</h1>
    <h2>How Pack Boxes Co UK uses your data</h2>
    <p>Pack Boxes Co UK ("we", "us") holds your data.</p></main>""",
    title="Privacy Policy | Pack Boxes Co UK", og_site="Pack Boxes Co UK")

PRIVACY_SAME_BRAND_TWO_WAYS = _html(
    """<main><h1>Privacy Policy</h1>
    <p>pack boxes uk holds your data.</p></main>""",
    title="Privacy Policy | pack boxes uk", og_site="Pack Boxes UK.")


# ---------- extraction (the crawler must record the placeholder) ----------
def test_extractor_records_bracketed_placeholders():
    flags = parse_page(PRIVACY_PLACEHOLDER, "https://packboxes.co.uk/privacy/")["flags"]
    assert any(f["match"] == "[Your Company Address]" for f in flags)
    flags = parse_page(TERMS_PLACEHOLDER, "https://packboxes.co.uk/terms/")["flags"]
    assert any(f["match"] == "[Company Name]" for f in flags)


def test_extractor_leaves_ordinary_brackets_alone():
    flags = parse_page(PRIVACY_ORDINARY_BRACKETS, "https://packboxes.co.uk/privacy/")["flags"]
    assert flags == []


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


# ---------- legal-placeholder ----------
def test_privacy_page_with_company_address_placeholder_flagged():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/privacy/", PRIVACY_PLACEHOLDER)])
    run(c)
    assert _keys(c) == {"legal-placeholder"}
    issue = _issue(c, "legal-placeholder")
    assert "https://packboxes.co.uk/privacy/" in issue["pages"]
    assert "[Your Company Address]" in str(issue["evidence"])


def test_terms_page_with_company_name_placeholder_flagged():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/terms-of-service/", TERMS_PLACEHOLDER)])
    run(c)
    assert _keys(c) == {"legal-placeholder"}
    assert "[Company Name]" in str(_issue(c, "legal-placeholder")["evidence"])


def test_insert_todo_and_lorem_leftovers_flagged_on_legal_page():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/terms-and-conditions/", TERMS_INSERT_TODO_LOREM)])
    run(c)
    assert _keys(c) == {"legal-placeholder"}
    evidence = str(_issue(c, "legal-placeholder")["evidence"])
    assert "[Insert your address here]" in evidence
    assert "[TODO: add the registered office]" in evidence
    assert "Lorem ipsum" in evidence


def test_clean_legal_page_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/privacy/", PRIVACY_CLEAN)])
    run(c)
    assert _keys(c) == set()


def test_non_legal_page_with_brackets_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/about/", ABOUT_PLACEHOLDER)])
    run(c)
    assert _keys(c) == set()


def test_ordinary_brackets_on_legal_page_stay_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/privacy/", PRIVACY_ORDINARY_BRACKETS)])
    run(c)
    assert _keys(c) == set()


# ---------- legal-brand-mismatch ----------
def test_legal_page_with_two_brand_variants_flagged_with_both():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/about/", ABOUT),
              _page("https://packboxes.co.uk/privacy/", PRIVACY_BRAND_VARIANT)])
    run(c)
    assert _keys(c) == {"legal-brand-mismatch"}
    issue = _issue(c, "legal-brand-mismatch")
    assert "https://packboxes.co.uk/privacy/" in issue["pages"]
    evidence = str(issue["evidence"])
    assert "Pack Boxes UK" in evidence and "Pack Boxes Co UK" in evidence


def test_same_brand_written_two_ways_quiet():
    c = _ctx([_page("https://packboxes.co.uk/", HOME),
              _page("https://packboxes.co.uk/about/", ABOUT),
              _page("https://packboxes.co.uk/privacy/", PRIVACY_SAME_BRAND_TWO_WAYS)])
    run(c)
    assert _keys(c) == set()


def test_check_survives_missing_data():
    c = _ctx([{"url": "https://packboxes.co.uk/privacy/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    run(c)  # must not raise
    assert _keys(c) == set()
