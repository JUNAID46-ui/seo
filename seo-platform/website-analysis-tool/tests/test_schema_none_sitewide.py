"""Tests for the site-level schema-none-sitewide check (B-N34, RO-05).

Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.schema import run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, html, depth=1):
    p = parse_page(html, url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain="rightonappliance.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return [i["key"] for i in c.issues]


def _html(body="", head=""):
    return f"<html><head><title>t</title>{head}</head><body>{body}</body></html>"


ORG_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Organization", "name": "Right On Appliance"}</script>'
FAQ_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": "How fast?", "acceptedAnswer": {"@type": "Answer", "text": "Same day."}}]}</script>'
BROKEN_JSONLD = '<script type="application/ld+json">{"@type": "LocalBusiness",</script>'


def test_zero_schema_on_all_pages_flagged_once():
    c = _ctx([
        _page("https://rightonappliance.com/", _html("<h1>Appliance Repair in Tucson</h1>"), depth=0),
        _page("https://rightonappliance.com/services/refrigerator-repair/", _html("<h1>Refrigerator Repair</h1>")),
        _page("https://rightonappliance.com/blog/fridge-not-cooling/", _html("<h1>Why your fridge is not cooling</h1>")),
    ])
    run(c)
    assert _keys(c).count("schema-none-sitewide") == 1
    issue = next(i for i in c.issues if i["key"] == "schema-none-sitewide")
    assert issue["evidence"] == {"pages_checked": 3, "pages_with_schema": 0}
    assert "3" in issue["detail"] and "LocalBusiness" in issue["detail"]


def test_homepage_with_organization_schema_is_quiet():
    c = _ctx([
        _page("https://rightonappliance.com/", _html("<h1>Appliance Repair in Tucson</h1>", head=ORG_JSONLD), depth=0),
        _page("https://rightonappliance.com/services/refrigerator-repair/", _html("<h1>Refrigerator Repair</h1>")),
        _page("https://rightonappliance.com/blog/fridge-not-cooling/", _html("<h1>Why your fridge is not cooling</h1>")),
    ])
    run(c)
    assert "schema-none-sitewide" not in _keys(c)


def test_single_blog_post_with_faqpage_is_quiet():
    c = _ctx([
        _page("https://rightonappliance.com/", _html("<h1>Appliance Repair in Tucson</h1>"), depth=0),
        _page("https://rightonappliance.com/services/refrigerator-repair/", _html("<h1>Refrigerator Repair</h1>")),
        _page("https://rightonappliance.com/blog/fridge-not-cooling/", _html("<h1>Why your fridge is not cooling</h1>", head=FAQ_JSONLD)),
    ])
    run(c)
    assert "schema-none-sitewide" not in _keys(c)


def test_only_broken_jsonld_still_flags():
    c = _ctx([
        _page("https://rightonappliance.com/", _html("<h1>Appliance Repair in Tucson</h1>", head=BROKEN_JSONLD), depth=0),
        _page("https://rightonappliance.com/services/refrigerator-repair/", _html("<h1>Refrigerator Repair</h1>")),
    ])
    run(c)
    assert "schema-none-sitewide" in _keys(c)
    assert "schema-invalid" in _keys(c)


def test_empty_crawl_is_quiet():
    c = _ctx([])
    run(c)
    assert c.issues == []
