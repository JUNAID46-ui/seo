"""Tests for the B-N42 conversion-leak check: external links from conversion
pages (Belle Femme BF-13: the membership page linked twice to
pines.thashreef.com). Run: pytest -q"""
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import _conversion_external_links, _is_conversion_page, run as onpage_run  # noqa: E402
from crawler.parse import bare_host, parse_page  # noqa: E402

DOMAIN = "bellefemmeme.com"


def _html(body: str) -> str:
    return f"<html><head><title>t</title></head><body>{body}</body></html>"


# BF-13, almost verbatim: the membership page links twice to a different
# website, in its own content.
MEMBERSHIP_LEAK = _html("""
<main><h1>Membership</h1><p>Join our membership for exclusive offers.
<a href="https://pines.thashreef.com/offers">See offers</a> and
<a href="https://pines.thashreef.com/join">join there</a>.</p></main>
<footer><p>Belle Femme. <a href="https://www.facebook.com/bellefemme">Facebook</a></p></footer>
""")

MEMBERSHIP_CLEAN = _html("""
<main><h1>Membership</h1><p>Join our membership for exclusive offers.
<a href="/membership/terms/">Terms</a> and <a href="/contact/">Contact us</a>.</p></main>
""")

BLOG_LEAK = _html("""
<main><h1>Salon news</h1><p>Read about
<a href="https://pines.thashreef.com/offers">offers elsewhere</a>.</p></main>
""")

MEMBERSHIP_SOCIAL = _html("""
<main><h1>Membership</h1><p>Join us. Follow us on
<a href="https://www.instagram.com/bellefemmedubai">Instagram</a> and
<a href="https://www.facebook.com/bellefemme">Facebook</a>.</p></main>
""")

MEMBERSHIP_WHATSAPP = _html("""
<main><h1>Membership</h1><p>Questions? Message us on
<a href="https://wa.me/971562394782">WhatsApp</a>.</p></main>
""")

CHECKOUT_PAYPAL = _html("""
<main><h1>Checkout</h1><p>Pay securely with
<a href="https://www.paypal.com/checkout">PayPal</a>.</p></main>
""")

MEMBERSHIP_PAYPAL = _html("""
<main><h1>Membership</h1><p>Pay your membership with
<a href="https://www.paypal.com/pay">PayPal</a>.</p></main>
""")

MEMBERSHIP_FOOTER_CREDIT = _html("""
<main><h1>Membership</h1><p>Join our membership for exclusive offers.</p></main>
<footer><p>Site by <a href="https://webdesigner.example/">Web Designer</a>.</p></footer>
""")

MEMBERSHIP_NOFOLLOW = _html("""
<main><h1>Membership</h1><p>See our partner
<a href="https://pines.thashreef.com/" rel="nofollow">Pines</a>.</p></main>
""")

BOOKING_FRESHA = _html("""
<main><h1>Book appointment</h1><p>Book your slot on
<a href="https://www.fresha.com/book-now">Fresha</a>.</p></main>
""")

MEMBERSHIP_SUBDOMAIN = _html("""
<main><h1>Membership</h1><p>Manage it on
<a href="https://members.bellefemmeme.com/portal">our members portal</a>.</p></main>
""")


def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}, "inlinks": 5, "source": "crawl"})
    return p


def _ctx(pages, domain=DOMAIN):
    links = []
    for p in pages:
        for l in p.get("links") or []:
            links.append({"from_url": p["url"], "to_url": l["to"], "anchor": l["anchor"],
                          "internal": bare_host(urlsplit(l["to"]).hostname or "") == bare_host(domain),
                          "nofollow": l["nofollow"], "zone": l["zone"]})
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links)


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- classifier ----------
def test_conversion_slugs_recognised():
    for slug in ("/membership/", "/members/", "/join-us/", "/sign-up/", "/signup/",
                 "/register/", "/get-a-quote/", "/quote/", "/book/", "/book-now/",
                 "/booking/", "/reserve/", "/appointments/", "/checkout/",
                 "/payment/", "/pay-now/", "/subscribe/", "/free-trial/",
                 "/book-a-demo/", "/order-now/", "/cart/", "/donate/"):
        assert _is_conversion_page(f"https://{DOMAIN}{slug}"), slug


def test_content_slugs_are_not_conversion_pages():
    for slug in ("/", "/about/", "/blog/", "/blog/how-to-book-a-flight/",
                 "/ebook/", "/paper-craft/", "/services/", "/contact/",
                 "/gallery/", "/pricing/"):
        assert not _is_conversion_page(f"https://{DOMAIN}{slug}"), slug


# ---------- check ----------
def test_membership_page_linking_out_flags_with_target_domain():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_LEAK)])
    onpage_run(c)
    assert "conversion-external-link" in _keys(c)
    issue = _issue(c, "conversion-external-link")
    assert issue["pages"] == [f"https://{DOMAIN}/membership/"]
    assert issue["evidence"][f"https://{DOMAIN}/membership/"] == "pines.thashreef.com x2"
    assert issue["module"] == "On-page"


def test_same_link_on_blog_page_stays_quiet():
    c = _ctx([_page(f"https://{DOMAIN}/blog/salon-news/", BLOG_LEAK)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_same_domain_links_stay_quiet():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_CLEAN)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_social_links_stay_quiet_even_in_content():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_SOCIAL)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_whatsapp_booking_channel_stays_quiet():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_WHATSAPP)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_payment_link_quiet_on_checkout_but_flags_on_membership():
    c = _ctx([_page(f"https://{DOMAIN}/checkout/", CHECKOUT_PAYPAL)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)
    c2 = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_PAYPAL)])
    onpage_run(c2)
    assert "conversion-external-link" in _keys(c2)
    assert "paypal.com" in _issue(c2, "conversion-external-link")["evidence"][f"https://{DOMAIN}/membership/"]


def test_footer_chrome_link_stays_quiet():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_FOOTER_CREDIT)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_nofollow_external_link_still_flags():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_NOFOLLOW)])
    onpage_run(c)
    assert "conversion-external-link" in _keys(c)


def test_booking_platform_link_flags():
    c = _ctx([_page(f"https://{DOMAIN}/book-appointment/", BOOKING_FRESHA)])
    onpage_run(c)
    assert "conversion-external-link" in _keys(c)
    assert "fresha.com" in _issue(c, "conversion-external-link")["evidence"][f"https://{DOMAIN}/book-appointment/"]


def test_own_subdomain_stays_quiet():
    c = _ctx([_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_SUBDOMAIN)])
    onpage_run(c)
    assert "conversion-external-link" not in _keys(c)


def test_multiple_leaky_pages_grouped_in_one_issue():
    pages = [_page(f"https://{DOMAIN}/membership/", MEMBERSHIP_LEAK),
             _page(f"https://{DOMAIN}/book-appointment/", BOOKING_FRESHA),
             _page(f"https://{DOMAIN}/blog/salon-news/", BLOG_LEAK)]
    c = _ctx(pages)
    onpage_run(c)
    assert len([i for i in c.issues if i["key"] == "conversion-external-link"]) == 1
    issue = _issue(c, "conversion-external-link")
    assert len(issue["pages"]) == 2  # blog page stays out
    assert "2 conversion pages" in issue["title"]


def test_check_survives_missing_data():
    c = _ctx([{"url": f"https://{DOMAIN}/membership/", "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    assert _conversion_external_links(c) == []  # no links at all: must not raise
