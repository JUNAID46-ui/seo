"""Tests for the template-demo-content check (B-N23).

Johna's audit of junkreliefsquad.com (JR-01) found a junk-removal site
built on the Clany Eco house-cleaning template with the template's
content still live: /palo-alto/ and /hayward/ show "The Ideal Cleaning
Services in Atlanta", Atlanta neighbourhoods, atlanta@clanyeco.com and
a New York address, while /free-quote/ is a house-cleaning booking
form.

Run: SKIP_DB_TESTS=1 pytest tests/test_template_demo_content.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the flags, NAP data and headings the check reads are
the ones a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "junkreliefsquad.com"
HOME_URL = f"https://{DOMAIN}/"
HAYWARD_URL = f"https://{DOMAIN}/hayward/"
SANJOSE_URL = f"https://{DOMAIN}/san-jose/"
PALO_ALTO_URL = f"https://{DOMAIN}/palo-alto/"
FREE_QUOTE_URL = f"https://{DOMAIN}/free-quote/"
ABOUT_URL = f"https://{DOMAIN}/about/"
BLOG_URL = f"https://{DOMAIN}/blog/moving-tips/"

FOOTER = ("<footer>123 Main St, Palo Alto, CA 94301 | "
          "info@junkreliefsquad.com</footer>")


def _html(body: str, title: str, og_site: str = "Junk Relief Squad") -> str:
    return (f"<html><head><title>{title}</title>"
            f"<meta property=\"og:site_name\" content=\"{og_site}\"></head>"
            f"<body>{body}{FOOTER}</body></html>")


HOME = _html(
    """<main><h1>Junk Removal in Palo Alto, Hayward and San Jose</h1>
    <p>Call (800) 749-8706 for a free quote.</p></main>""",
    title="Junk Relief Squad | Junk Removal in the Bay Area")

HAYWARD = _html(
    "<main><h1>Junk Removal in Hayward</h1></main>",
    title="Hayward Junk Removal | Junk Relief Squad")

SANJOSE = _html(
    "<main><h1>Junk Removal in San Jose</h1></main>",
    title="San Jose Junk Removal | Junk Relief Squad")

# JR-01 as crawled: a Palo Alto page headlining Atlanta, with a New
# York address and the template's email in its copy.
PALO_ALTO_TEMPLATE = _html(
    """<main><h1>The Ideal Cleaning Services in Atlanta</h1>
    <p>We serve Atlanta neighborhoods. Email atlanta@clanyeco.com
    or visit 456 Park Ave, New York, NY 10001.</p></main>""",
    title="Palo Alto Junk Removal | Junk Relief Squad")

# The template's quote page still brands itself as the template.
FREE_QUOTE_TEMPLATE = _html(
    """<main><h1>Get a Free Cleaning Quote</h1>
    <p>How many bedrooms? Do you need Airbnb cleaning?</p></main>""",
    title="Free Quote | Clany Eco", og_site="Clany Eco")

# Another brand's name in a heading, on a page that otherwise brands
# itself as the site's own business. The "Clany Eco" in the registry
# comes from FREE_QUOTE_TEMPLATE declaring it above.
ABOUT_BRAND_HEADING = _html(
    """<main><h1>About Clany Eco Cleaning</h1>
    <p>We have cleaned homes since 2015.</p></main>""",
    title="About | Junk Relief Squad")

# A generic city mention in a blog post: Atlanta in the H1, on a page
# whose slug names no city. The blog exemption is what keeps this
# quiet — without it, Atlanta (not a service-area city here) would flag.
BLOG_CITY_MENTION = _html(
    """<main><h1>What Atlanta homeowners should know about junk removal</h1>
    <p>Tips for moving house in any city.</p></main>""",
    title="Moving Tips | Junk Relief Squad")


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
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- foreign city ----------
def test_city_page_headlining_a_foreign_city_flagged():
    c = _ctx([_page(HOME_URL, HOME),
              _page(HAYWARD_URL, HAYWARD),
              _page(SANJOSE_URL, SANJOSE),
              _page(PALO_ALTO_URL, PALO_ALTO_TEMPLATE)])
    run(c)
    assert _keys(c) == {"template-demo-content"}
    issue = _issue(c, "template-demo-content")
    assert issue["pages"] == [PALO_ALTO_URL]
    evidence = str(issue["evidence"])
    assert "Atlanta" in evidence and "New York" in evidence
    assert "atlanta@clanyeco.com" in evidence


# ---------- foreign brand ----------
def test_page_showing_another_brands_name_flagged():
    c = _ctx([_page(HOME_URL, HOME),
              _page(HAYWARD_URL, HAYWARD),
              _page(FREE_QUOTE_URL, FREE_QUOTE_TEMPLATE),
              _page(ABOUT_URL, ABOUT_BRAND_HEADING)])
    run(c)
    assert _keys(c) == {"template-demo-content"}
    issue = _issue(c, "template-demo-content")
    assert set(issue["pages"]) == {FREE_QUOTE_URL, ABOUT_URL}
    assert "Clany Eco" in str(issue["evidence"])


# ---------- quiet cases ----------
def test_pages_with_only_the_sites_own_brand_and_cities_quiet():
    c = _ctx([_page(HOME_URL, HOME),
              _page(HAYWARD_URL, HAYWARD),
              _page(SANJOSE_URL, SANJOSE)])
    run(c)
    assert _keys(c) == set()


def test_generic_city_mention_in_a_blog_post_quiet():
    c = _ctx([_page(HOME_URL, HOME),
              _page(HAYWARD_URL, HAYWARD),
              _page(SANJOSE_URL, SANJOSE),
              _page(BLOG_URL, BLOG_CITY_MENTION)])
    run(c)
    assert _keys(c) == set()


def test_check_survives_missing_data():
    c = _ctx([{"url": f"https://{DOMAIN}/about/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    run(c)  # must not raise
    assert _keys(c) == set()
