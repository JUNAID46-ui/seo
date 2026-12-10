"""Tests for the city-name typo check (B-N31) and the shared
business-city helper it shares with B-N35.

Evidence: rightonappliance.com (RO-01) — a Tucson appliance-repair
site whose Washing Machine, Stove, Microwave and Freezer pages use
"tucosn" in the H1, with the typo carrying into the intro copy and the
og:description, so Google sees no Tucson in the main heading of those
pages.

Run: SKIP_DB_TESTS=1 pytest tests/test_city_typo.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the NAP data, headings and og tags the check reads are
the ones a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import _city_name_typo_check, business_city, run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "rightonappliance.com"
WASHER_URL = f"https://{DOMAIN}/washing-machine-repair-in-tucson/"
DRYER_URL = f"https://{DOMAIN}/dryer-repair-in-tucson/"
FREEZER_URL = f"https://{DOMAIN}/freezer-repair/"
MICROWAVE_URL = f"https://{DOMAIN}/microwave-repair-in-tucson/"

# The Tucson NAP block, as it appears in the site footer on every page.
FOOTER = ("<footer>Right On Appliance Repair, 123 E Speedway Blvd, "
          "Tucson, AZ 85712 | (520) 555-0100</footer>")


def _html(body: str, title: str, og_desc: str | None = None) -> str:
    desc = (f"<meta property=\"og:description\" content=\"{og_desc}\">"
            if og_desc else "")
    return (f"<html><head><title>{title}</title>{desc}</head>"
            f"<body>{body}{FOOTER}</body></html>")


def _html_no_nap(body: str, title: str, og_desc: str | None = None) -> str:
    desc = (f"<meta property=\"og:description\" content=\"{og_desc}\">"
            if og_desc else "")
    return (f"<html><head><title>{title}</title>{desc}</head>"
            f"<body>{body}</body></html>")


# RO-01 as crawled: the H1 misspells the city.
WASHER_TYPO = _html(
    "<main><h1>Washing Machine Repair in tucosn</h1></main>",
    title="Washing Machine Repair in Tucson | Right On Appliance")

# The same page with the city spelled correctly.
DRYER_OK = _html(
    "<main><h1>Dryer Repair in Tucson</h1></main>",
    title="Dryer Repair in Tucson | Right On Appliance")

# A heading naming another real city (Tulsa) and an ordinary word
# starting with T — neither is a misspelling of Tucson.
TULSA_PAGE = _html(
    "<main><h1>Custom Washing Machine Repair in Tulsa</h1></main>",
    title="Custom Repair in Tulsa | Right On Appliance")

# Title typo only: the H1 is correct, the title is not.
TITLE_TYPO = _html(
    "<main><h1>Microwave Repair in Tucson</h1></main>",
    title="Microwave Repair in tucosn | Right On Appliance")

# og:description typo only: H1 and title are correct.
OG_DESC_TYPO = _html(
    "<main><h1>Stove Repair in Tucson</h1></main>",
    title="Stove Repair in Tucson | Right On Appliance",
    og_desc="Appliance repair in tucosn. Call today for same-day service.")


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
    return next(i for i in c.issues if i["key"] == "city-name-typo")


def _check(pages, **kw):
    c = _ctx(pages, **kw)
    _city_name_typo_check(c)
    return c


# ---------- B-N31 ----------
def test_h1_typo_flagged_names_intended_city():
    c = _check([_page(WASHER_URL, WASHER_TYPO)])
    assert "city-name-typo" in _keys(c)
    issue = _issue(c)
    assert "Tucson" in issue["title"]
    assert WASHER_URL in issue["pages"]
    assert "tucosn" in issue["evidence"][WASHER_URL]
    assert "Tucson" in issue["evidence"][WASHER_URL]


def test_correct_city_is_quiet():
    assert "city-name-typo" not in _keys(_check([_page(DRYER_URL, DRYER_OK)]))


def test_unrelated_word_is_quiet():
    assert "city-name-typo" not in _keys(_check([_page(WASHER_URL, TULSA_PAGE)]))


def test_title_and_meta_typo_flagged():
    c = _check([_page(MICROWAVE_URL, TITLE_TYPO),
                _page(f"https://{DOMAIN}/stove-repair-in-tucson/", OG_DESC_TYPO)])
    assert "city-name-typo" in _keys(c)
    issue = _issue(c)
    assert MICROWAVE_URL in issue["pages"]
    assert f"https://{DOMAIN}/stove-repair-in-tucson/" in issue["pages"]
    assert "tucosn" in issue["evidence"][MICROWAVE_URL]


def test_no_business_city_is_quiet():
    # "tucosn" in the H1, but nothing on the site says what the
    # business city is — no NAP, no Google listing, no city in any
    # slug or heading — so there is nothing to judge the typo against.
    html = _html_no_nap(
        "<main><h1>Freezer Repair in tucosn</h1></main>",
        title="Freezer Repair | Right On Appliance")
    assert "city-name-typo" not in _keys(_check([_page(FREEZER_URL, html)]))


def test_fallback_city_from_slugs_flags_typo():
    # No NAP anywhere: the business city comes from the slugs and
    # headings of the other pages, which both name Tucson.
    p1 = _page(WASHER_URL, _html_no_nap(
        "<main><h1>Washing Machine Repair in Tucson</h1></main>",
        title="Washing Machine Repair in Tucson | Right On Appliance"))
    p2 = _page(DRYER_URL, _html_no_nap(
        "<main><h1>Dryer Repair in Tucson</h1></main>",
        title="Dryer Repair in Tucson | Right On Appliance"))
    p3 = _page(FREEZER_URL, _html_no_nap(
        "<main><h1>Freezer Repair in tucosn</h1></main>",
        title="Freezer Repair | Right On Appliance"))
    c = _check([p1, p2, p3])
    assert "city-name-typo" in _keys(c)
    assert _issue(c)["pages"] == [FREEZER_URL]


def test_run_wires_city_typo():
    c = _ctx([_page(WASHER_URL, WASHER_TYPO)])
    run(c)
    assert "city-name-typo" in _keys(c)


# ---------- shared business-city helper ----------
def test_business_city_from_nap_address():
    c = _ctx([_page(WASHER_URL, WASHER_TYPO)])
    assert business_city(c) == "Tucson"


def test_business_city_from_google_listing():
    # No NAP on the site at all; the Google listing's address names it.
    html = _html_no_nap(
        "<main><h1>Washing Machine Repair in Tucson</h1></main>",
        title="Washing Machine Repair | Right On Appliance")
    c = _ctx([_page(WASHER_URL, html)],
             nap_listing={"address": "456 E Congress St, Tucson, AZ 85701, USA",
                          "name": "Right On Appliance Repair"})
    assert business_city(c) == "Tucson"


def test_business_city_from_slugs_and_headings():
    p1 = _page(WASHER_URL, _html_no_nap(
        "<main><h1>Washing Machine Repair in Tucson</h1></main>",
        title="Washing Machine Repair in Tucson | Right On Appliance"))
    p2 = _page(DRYER_URL, _html_no_nap(
        "<main><h1>Dryer Repair in Tucson</h1></main>",
        title="Dryer Repair in Tucson | Right On Appliance"))
    assert business_city(_ctx([p1, p2])) == "Tucson"


def test_business_city_undeterminable():
    html = _html_no_nap(
        "<main><h1>Freezer Repair in tucosn</h1></main>",
        title="Freezer Repair | Right On Appliance")
    assert business_city(_ctx([_page(FREEZER_URL, html)])) == ""


def test_business_city_needs_two_mentions():
    # One page naming Tucson once is a claim about that page, not the
    # business's home city — the fallback stays quiet on it.
    p1 = _page(WASHER_URL, _html_no_nap(
        "<main><h1>Washing Machine Repair</h1></main>",
        title="Washing Machine Repair | Right On Appliance"))
    assert business_city(_ctx([p1])) == ""
