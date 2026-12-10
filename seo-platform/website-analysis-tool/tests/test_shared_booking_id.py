"""Tests for the shared-booking-ID check (B-N45) and the parse-time
extractor behind it.

Evidence: Belle Femme (BF-03) -- Top Roots, Roots Colour and Long Roots
share one Fresha booking ID, so a visitor booking from any of those
pages lands in the same Fresha flow.

Run: SKIP_DB_TESTS=1 pytest tests/test_shared_booking_id.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the booking IDs the check reads are the ones a real
crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as onpage_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "bellefemme.ae"
TOP_ROOTS_URL = f"https://{DOMAIN}/top-roots/"
ROOTS_COLOUR_URL = f"https://{DOMAIN}/roots-colour/"
LONG_ROOTS_URL = f"https://{DOMAIN}/long-roots/"
FRIDGE_URL = f"https://{DOMAIN}/fridge-repair/"
REFRIGERATOR_URL = f"https://{DOMAIN}/refrigerator-repair/"

# Real Fresha link shape, seen live: book-now/<venue-code>/all-offer
# with the service/offer ID in ?id= and the venue ID in ?pId=.
FRESHA_ID = "816254"
FRESHA_LINK = ("https://www.fresha.com/book-now/belle-femme-abc12345/"
               f"all-offer?id={FRESHA_ID}&pId=763166")
FRESHA_LINK_OTHER = ("https://www.fresha.com/book-now/belle-femme-abc12345/"
                     "all-offer?id=999999&pId=763166")
# Same menu, no service ID: every service page may legitimately share it.
FRESHA_GENERIC = ("https://www.fresha.com/book-now/belle-femme-abc12345/"
                  "all-offer?share=true&pId=763166")


def _page(url, h1, booking_html=""):
    html = (f"<html><head><title>{h1}</title></head><body><main><h1>{h1}</h1>"
            "<p>Enough real content to read here for this service page, "
            "with prices, duration and what is included in the treatment.</p>"
            f"{booking_html}</main></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _fresha_button(link=FRESHA_LINK):
    return f'<a class="book-btn" href="{link}">Book Now</a>'


def _ctx(pages, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _bf03_pages():
    return [_page(TOP_ROOTS_URL, "Top Roots", _fresha_button()),
            _page(ROOTS_COLOUR_URL, "Roots Colour", _fresha_button()),
            _page(LONG_ROOTS_URL, "Long Roots", _fresha_button())]


def test_bf03_shared_fresha_id_flagged():
    c = _ctx(_bf03_pages())
    onpage_run(c)
    assert "shared-booking-id" in _keys(c)
    issue = _issue(c, "shared-booking-id")
    assert issue["key"] == "shared-booking-id"  # stable key, never embeds a URL
    assert issue["module"] == "On-page"
    assert issue["impact"] == 4 and issue["effort"] == 2
    assert "1 booking ID" in issue["title"]
    assert issue["pages"] == sorted([TOP_ROOTS_URL, ROOTS_COLOUR_URL, LONG_ROOTS_URL])
    ev = issue["evidence"][f"fresha:{FRESHA_ID}"]
    assert '"roots"' in ev and '"rootscolour"' in ev and '"longroots"' in ev
    assert TOP_ROOTS_URL in ev and ROOTS_COLOUR_URL in ev and LONG_ROOTS_URL in ev


def test_same_id_same_service_quiet():
    # Fridge / refrigerator are the same service (B-N32 alias), offered
    # under two URLs: sharing one booking flow is legitimate, not a bug.
    c = _ctx([_page(FRIDGE_URL, "Fridge Repair", _fresha_button()),
              _page(REFRIGERATOR_URL, "Refrigerator Repair", _fresha_button())])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_different_ids_quiet():
    c = _ctx([_page(TOP_ROOTS_URL, "Top Roots", _fresha_button(FRESHA_LINK)),
              _page(ROOTS_COLOUR_URL, "Roots Colour", _fresha_button(FRESHA_LINK_OTHER))])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_no_booking_id_quiet():
    c = _ctx([_page(TOP_ROOTS_URL, "Top Roots"),
              _page(ROOTS_COLOUR_URL, "Roots Colour"),
              _page(LONG_ROOTS_URL, "Long Roots")])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_generic_fresha_link_quiet():
    # The all-offer menu link carries no ?id=: it is the whole menu,
    # which every service page may share.
    c = _ctx([_page(TOP_ROOTS_URL, "Top Roots", _fresha_button(FRESHA_GENERIC)),
              _page(ROOTS_COLOUR_URL, "Roots Colour", _fresha_button(FRESHA_GENERIC))])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_single_page_with_id_quiet():
    c = _ctx([_page(TOP_ROOTS_URL, "Top Roots", _fresha_button()),
              _page(ROOTS_COLOUR_URL, "Roots Colour")])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_fresha_extraction_forms():
    # Book-now link, venue (/a/) link with ?id=, data-url attribute and
    # script src all yield the same ID, deduped to one entry; a link
    # with only pId= (the venue ID, same on every page) yields none.
    html = ("<html><head><title>Top Roots</title></head><body><main>"
            "<h1>Top Roots</h1>"
            f'<a href="{FRESHA_LINK}">Book Now</a>'
            '<a href="https://www.fresha.com/a/belle-femme-dubai-xyz/all-offer?id=816254">Book</a>'
            '<div data-fresha="https://www.fresha.com/book-now/belle-femme-abc12345/all-offer?id=816254"></div>'
            '<script src="https://www.fresha.com/book-now/belle-femme-abc12345/all-offer?id=816254"></script>'
            f'<a href="{FRESHA_GENERIC}">Menu</a>'
            "</main></body></html>")
    p = parse_page(html, TOP_ROOTS_URL)
    assert p["res"]["booking_ids"] == [{"provider": "fresha", "id": FRESHA_ID}]


def test_fresha_pid_only_is_not_an_id():
    html = ("<html><head><title>Top Roots</title></head><body><main>"
            "<h1>Top Roots</h1>"
            f'<a href="{FRESHA_GENERIC}">Book Now</a>'
            "</main></body></html>")
    assert parse_page(html, TOP_ROOTS_URL)["res"]["booking_ids"] == []


def test_calendly_shared_event_flagged():
    widget = ('<div class="calendly-inline-widget" '
              'data-url="https://calendly.com/acme/consult-30min" '
              'style="min-width:320px;height:700px;"></div>'
              '<script src="https://assets.calendly.com/assets/external/widget.js" async></script>')
    c = _ctx([_page(f"https://{DOMAIN}/consultation/", "Consultation", widget),
              _page(f"https://{DOMAIN}/strategy-session/", "Strategy Session", widget)])
    onpage_run(c)
    assert "shared-booking-id" in _keys(c)
    issue = _issue(c, "shared-booking-id")
    assert "calendly:acme/consult-30min" in issue["evidence"]
    assert '"consultation"' in issue["evidence"]["calendly:acme/consult-30min"]
    assert '"strategysession"' in issue["evidence"]["calendly:acme/consult-30min"]


def test_calendly_profile_link_quiet():
    # A bare profile link is the whole calendar, not one event type.
    widget = ('<a href="https://calendly.com/acme">Book a meeting</a>')
    c = _ctx([_page(f"https://{DOMAIN}/consultation/", "Consultation", widget),
              _page(f"https://{DOMAIN}/strategy-session/", "Strategy Session", widget)])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_calendly_inline_script_extracted():
    html = ("<html><head><title>Consultation</title></head><body><main>"
            "<h1>Consultation</h1>"
            "<div id=\"calendly-embed\"></div>"
            "<script>Calendly.initInlineWidget({url: "
            "'https://calendly.com/acme/intro-call', "
            "parentElement: document.getElementById('calendly-embed')});</script>"
            "</main></body></html>")
    p = parse_page(html, f"https://{DOMAIN}/consultation/")
    assert p["res"]["booking_ids"] == [{"provider": "calendly", "id": "acme/intro-call"}]


def test_header_booking_link_ignored():
    # A service-specific link in the header is site chrome on every
    # page, not a button belonging to the service the page is about.
    html = ("<html><head><title>{h1}</title></head><body>"
            "<header>"
            f'<a href="{FRESHA_LINK}">Book Now</a>'
            "</header><main><h1>{h1}</h1>"
            "<p>Enough real content to read here for this service page.</p>"
            "</main></body></html>")
    p1 = parse_page(html.format(h1="Top Roots"), TOP_ROOTS_URL)
    p2 = parse_page(html.format(h1="Roots Colour"), ROOTS_COLOUR_URL)
    assert p1["res"]["booking_ids"] == []
    assert p2["res"]["booking_ids"] == []
    for p, url in ((p1, TOP_ROOTS_URL), (p2, ROOTS_COLOUR_URL)):
        p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
                  "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    c = _ctx([p1, p2])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)


def test_page_with_no_service_slug_quiet():
    # /book/ names no service, so its booking ID cannot be attributed
    # to a service and stays out of scope.
    c = _ctx([_page(TOP_ROOTS_URL, "Top Roots", _fresha_button()),
              _page(f"https://{DOMAIN}/book/", "Book Now", _fresha_button())])
    onpage_run(c)
    assert "shared-booking-id" not in _keys(c)
