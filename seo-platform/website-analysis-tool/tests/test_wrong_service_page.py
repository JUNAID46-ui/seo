"""Tests for the wrong-service-page check (B-N32). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, h1):
    html = (f"<html><head><title>{h1}</title></head><body><main><h1>{h1}</h1>"
            "<p>Enough real content to read here for this service page.</p>"
            "</main></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="rightonappliance.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# Real case: audit RO-02, rightonappliance.com -- the Freezer page H1 reads
# "Refrigerator Repair in tucosn" and the body talks about refrigerators.
# It competes with the site's own Fridge page and leaves freezer repair
# Tucson uncovered. The crawl below mirrors the real site: the refrigerator
# service exists on its own page, so "refrigerator" is a known service.
FREEZER_URL = "https://rightonappliance.com/freezer-repair/"
FRIDGE_URL = "https://rightonappliance.com/refrigerator-repair/"
MICROWAVE_URL = "https://rightonappliance.com/microwave-repair/"
DRYER_URL = "https://rightonappliance.com/dryer-repair/"


def _site_pages():
    return [_page(FREEZER_URL, "Refrigerator Repair in Tucson"),
            _page(FRIDGE_URL, "Refrigerator Repair in Tucson"),
            _page(MICROWAVE_URL, "Microwave Repair"),
            _page(DRYER_URL, "Dryer Repair in Tucson")]


def test_ro02_freezer_page_flagged():
    c = _ctx(_site_pages())
    onpage_run(c)
    assert "wrong-service-page" in _keys(c)
    issue = _issue(c, "wrong-service-page")
    assert issue["pages"] == [FREEZER_URL]
    assert issue["key"] == "wrong-service-page"  # stable key, never embeds a URL
    ev = issue["evidence"][FREEZER_URL]
    assert '"freezer"' in ev and '"refrigerator"' in ev
    assert "Refrigerator Repair in Tucson" in ev


def test_agreeing_service_pages_quiet():
    c = _ctx([_page(MICROWAVE_URL, "Microwave Repair"),
              _page(DRYER_URL, "Dryer Repair in Tucson"),
              _page(FRIDGE_URL, "Refrigerator Repair in Tucson")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)


def test_slug_with_no_service_word_quiet():
    c = _ctx([_page("https://rightonappliance.com/contact-us/", "Contact Us"),
              _page("https://rightonappliance.com/about/", "About Right On Appliance"),
              _page("https://rightonappliance.com/", "Right On Appliance Repair")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)


def test_other_service_mentioned_later_in_h1_quiet():
    # The H1's MAIN phrase is the freezer service; the refrigerator mention
    # comes after the job noun, so it is a passing mention, not the topic.
    c = _ctx([_page(FREEZER_URL, "Freezer Repair in Tucson - We Also Fix Refrigerators"),
              _page(FRIDGE_URL, "Refrigerator Repair in Tucson")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)


def test_fridge_slug_with_refrigerator_h1_quiet():
    # fridge / refrigerator are the same service, not a mismatch.
    c = _ctx([_page("https://rightonappliance.com/fridge-repair/", "Refrigerator Repair in Tucson"),
              _page(FREEZER_URL, "Freezer Repair in Tucson")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)


def test_h1_service_not_offered_on_site_quiet():
    # The vocabulary is the site's own slugs: an H1 naming a service no
    # page of the site offers is out of scope for this check.
    c = _ctx([_page(FREEZER_URL, "Oven Repair in Tucson")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)


def test_two_word_service_agrees():
    c = _ctx([_page("https://rightonappliance.com/washing-machine-repair/", "Washing Machine Repair in Tucson"),
              _page("https://rightonappliance.com/dish-washer-repair/", "Dishwasher Repair in Tucson")])
    onpage_run(c)
    assert "wrong-service-page" not in _keys(c)
