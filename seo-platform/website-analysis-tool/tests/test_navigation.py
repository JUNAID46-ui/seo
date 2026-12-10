"""Tests for the navigation checks (B-N40, B-N52). Run: pytest -q

B-N40 (Belle Femme BF-05): a page linked from the main menu errors
or is blocked while still linked. The broken-link verification
already re-checks error URLs — these tests prove the NEW work, the
menu-link framing: a dead menu link is flagged with its menu position
and label, while a dead link that is NOT in the menu, a live menu
link, a recovered error, a never-crawled target and a robots-blocked
target all stay quiet.

B-N52 (Shelby SD-17): /services/ vs /our-services/ and /projects/
vs /projects both appear in navigation for the same section. The new
angle vs the same-topic clusters (B-N2) is the nav duplication
itself: both paths are flagged with both URLs. Genuinely different
sections, a parent and its child, and the same URL listed twice in
the menu all stay quiet.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import navigation  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, status=200, title="Page", index_reason=None, content_type="text/html"):
    html = (f"<html><head><title>{title}</title></head>"
            f"<body><h1>{title}</h1><p>Body text about this page and nothing else.</p></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 0 if url.endswith("e.com/") else 1, "status": status,
              "content_type": content_type, "indexable": status == 200,
              "index_reason": index_reason or ("" if status == 200 else f"HTTP {status}"),
              "headers": {}, "inlinks": 2, "source": "crawl"})
    return p


def _link(from_url, to_url, zone="main", anchor="link"):
    return {"from_url": from_url, "to_url": to_url, "anchor": anchor,
            "internal": True, "nofollow": False, "zone": zone}


def _ctx(pages, links, verification=None, domain="e.com"):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=links,
               verification=verification or {})


def _run(pages, links, verification=None):
    c = _ctx(pages, links, verification)
    navigation.run(c)
    return c


def _issue(c, key):
    found = [i for i in c.issues if i["key"] == key]
    return found[0] if found else None


HOME = "https://e.com/"
SERVICES = "https://e.com/services/"
OUR_SERVICES = "https://e.com/our-services/"
PROJECTS_SLASH = "https://e.com/projects/"
PROJECTS = "https://e.com/projects"
ABOUT = "https://e.com/about/"
CONTACT = "https://e.com/contact/"


def _menu(pages, links, verification=None):
    """Home page with a menu, plus the given pages and links."""
    home = _page(HOME, title="Home")
    return _run([home] + pages, links, verification)


# ---------- B-N40: dead menu links ----------
def test_bf05_dead_menu_link_flagged_with_position_and_label():
    # The BF-05 shape: /services/ is a main-menu item and returns 404,
    # re-checked and persistent.
    pages = [_page(SERVICES, status=404, title="Services")]
    links = [_link(HOME, HOME, zone="nav", anchor="Home"),
             _link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, ABOUT, zone="nav", anchor="About")]
    c = _menu(pages, links, {SERVICES: {"statuses": [404, 404], "persistent": True, "checked": True}})
    issue = _issue(c, "menu-broken-link")
    assert issue is not None
    assert issue["module"] == "Navigation"
    assert issue["confidence"] == "Confirmed"
    assert issue["title"] == "1 menu links point to pages that error or are blocked"
    assert issue["pages"] == [SERVICES]
    assert set(issue["evidence"]) == {"targets"}  # stable keys: no URL is ever a key
    t = issue["evidence"]["targets"][0]
    assert t["url"] == SERVICES
    assert t["label"] == "Services"
    assert t["position"] == 2  # Home is menu item 1, Services is item 2
    assert t["state"] == "HTTP 404"
    assert t["recheck"] == [404, 404]
    assert t["pages_with_link"] == 1


def test_dead_link_not_in_menu_stays_quiet():
    # The same 404, linked only from page content: broken-internal's
    # job, not the menu check's.
    pages = [_page(SERVICES, status=404, title="Services")]
    links = [_link(HOME, HOME, zone="nav", anchor="Home"),
             _link(HOME, SERVICES, zone="main", anchor="our services page")]
    c = _menu(pages, links, {SERVICES: {"statuses": [404, 404], "persistent": True, "checked": True}})
    assert _issue(c, "menu-broken-link") is None


def test_dead_footer_link_stays_quiet():
    # A dead footer link is not a dead menu link.
    pages = [_page(SERVICES, status=404, title="Services")]
    links = [_link(HOME, SERVICES, zone="footer", anchor="Services")]
    c = _menu(pages, links, {SERVICES: {"statuses": [404, 404], "persistent": True, "checked": True}})
    assert _issue(c, "menu-broken-link") is None


def test_live_menu_link_stays_quiet():
    pages = [_page(SERVICES, title="Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links)
    assert _issue(c, "menu-broken-link") is None


def test_recovered_menu_error_stays_quiet():
    # A 500 that recovered on re-check is intermittent-errors' job.
    pages = [_page(SERVICES, status=500, title="Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links, {SERVICES: {"statuses": [500, 200], "persistent": False, "recovered": True, "checked": True}})
    assert _issue(c, "menu-broken-link") is None


def test_unchecked_menu_error_flagged_as_likely():
    # A 500 that was never re-checked (verification cap): flagged,
    # but only as Likely, and the detail says so.
    pages = [_page(SERVICES, status=500, title="Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links, {SERVICES: {"statuses": [500], "persistent": None, "checked": False}})
    issue = _issue(c, "menu-broken-link")
    assert issue is not None
    assert issue["confidence"] == "Likely"
    assert "never re-checked" in issue["detail"]
    assert issue["evidence"]["targets"][0]["state"] == "HTTP 500"


def test_blocked_menu_page_flagged():
    # BF-05 says "errors or is blocked": a bot-protection page in
    # the menu counts, with the vendor named.
    pages = [_page(SERVICES, title="Services", index_reason="Bot protection: Cloudflare",
                   content_type="blocked")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links)
    issue = _issue(c, "menu-broken-link")
    assert issue is not None
    assert issue["confidence"] == "Confirmed"
    assert issue["evidence"]["targets"][0]["state"] == "Blocked: Bot protection: Cloudflare"


def test_menu_link_to_never_crawled_url_stays_quiet():
    # No Page row: robots-blocked or beyond the crawl limit. Not
    # provably dead, so the menu check stays quiet.
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu([], links)
    assert _issue(c, "menu-broken-link") is None


def test_menu_link_to_robots_blocked_page_stays_quiet():
    pages = [_page(SERVICES, status=None, title="Services",
                   index_reason="Blocked by robots.txt", content_type="")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links)
    assert _issue(c, "menu-broken-link") is None


def test_timeout_menu_link_flagged():
    pages = [_page(SERVICES, status=0, title="Services", index_reason="Fetch failed: ConnectTimeout")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links, {SERVICES: {"statuses": [0, 0], "persistent": True, "checked": True}})
    issue = _issue(c, "menu-broken-link")
    assert issue is not None
    assert issue["evidence"]["targets"][0]["state"] == "Timed out / unreachable"


# ---------- nav_entries: the shared data source ----------
def test_nav_entries_order_label_and_page_count():
    # The menu order is first-appearance order; the label is the most
    # common anchor; pages counts distinct linking pages (sources
    # names at most 3 of them).
    pages = [_page(SERVICES, title="Services"), _page(ABOUT, title="About")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(ABOUT, SERVICES, zone="nav", anchor="Services"),
             _link(SERVICES, SERVICES, zone="nav", anchor="Our services"),
             _link(CONTACT, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, ABOUT, zone="nav", anchor="About"),
             _link(HOME, CONTACT, zone="footer", anchor="Contact")]  # footer: not a menu entry
    c = _run(pages, links)
    entries = navigation.nav_entries(c)
    assert [e["url"] for e in entries] == [SERVICES, ABOUT]
    assert [e["position"] for e in entries] == [1, 2]
    assert entries[0]["label"] == "Services"  # 3 of 4 nav links say so
    assert entries[0]["pages"] == 4
    assert len(entries[0]["sources"]) == 3
    assert entries[1]["pages"] == 1


def test_nav_entries_ignores_external_and_body_links():
    pages = [_page(SERVICES, title="Services")]
    links = [_link(HOME, SERVICES, zone="main", anchor="Services"),
             {"from_url": HOME, "to_url": "https://other.com/x/", "anchor": "Other",
              "internal": False, "nofollow": False, "zone": "nav"}]
    c = _run(pages, links)
    assert navigation.nav_entries(c) == []
    assert c.issues == []


# ---------- B-N52: duplicate nav paths ----------
def test_sd17_duplicate_nav_paths_flagged_with_both_urls():
    # The SD-17 shape: /services/ vs /our-services/ and /projects/
    # vs /projects, all four in the navigation.
    pages = [_page(SERVICES, title="Services"), _page(OUR_SERVICES, title="Our Services"),
             _page(PROJECTS_SLASH, title="Projects"), _page(PROJECTS, title="Projects")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, OUR_SERVICES, zone="nav", anchor="Our Services"),
             _link(HOME, PROJECTS_SLASH, zone="nav", anchor="Projects"),
             _link(HOME, PROJECTS, zone="nav", anchor="Projects")]
    c = _menu(pages, links)
    issue = _issue(c, "duplicate-nav-paths")
    assert issue is not None
    assert issue["module"] == "Navigation"
    assert issue["title"] == "2 navigation link pairs point at the same section under different paths"
    assert set(issue["evidence"]) == {"pairs"}
    pairs = issue["evidence"]["pairs"]
    assert {p["section"] for p in pairs} == {"services", "projects"}
    by_section = {p["section"]: p for p in pairs}
    assert {by_section["services"]["a"]["url"], by_section["services"]["b"]["url"]} == {SERVICES, OUR_SERVICES}
    assert {by_section["projects"]["a"]["url"], by_section["projects"]["b"]["url"]} == {PROJECTS_SLASH, PROJECTS}
    assert by_section["services"]["a"]["status"] == 200
    assert set(issue["pages"]) == {SERVICES, OUR_SERVICES, PROJECTS_SLASH, PROJECTS}


def test_different_sections_stay_quiet():
    pages = [_page(SERVICES, title="Services"), _page("https://e.com/products/", title="Products")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, "https://e.com/products/", zone="nav", anchor="Products")]
    c = _menu(pages, links)
    assert _issue(c, "duplicate-nav-paths") is None


def test_parent_and_child_stay_quiet():
    child = "https://e.com/services/web-design/"
    pages = [_page(SERVICES, title="Services"), _page(child, title="Web Design")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, child, zone="nav", anchor="Web Design")]
    c = _menu(pages, links)
    assert _issue(c, "duplicate-nav-paths") is None


def test_same_url_twice_in_menu_stays_quiet():
    # The same href listed twice is one nav entry, not a pair.
    pages = [_page(SERVICES, title="Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, SERVICES, zone="nav", anchor="Services")]
    c = _menu(pages, links)
    assert _issue(c, "duplicate-nav-paths") is None


def test_duplicate_nav_paths_from_body_links_only_stay_quiet():
    # The new angle is NAV duplication: the same two paths linked
    # only from page content belong to the cluster checks, not this one.
    pages = [_page(SERVICES, title="Services"), _page(OUR_SERVICES, title="Our Services")]
    links = [_link(HOME, SERVICES, zone="main", anchor="Services"),
             _link(HOME, OUR_SERVICES, zone="main", anchor="Our Services")]
    c = _menu(pages, links)
    assert _issue(c, "duplicate-nav-paths") is None


def test_duplicate_nav_paths_uncrawled_side_still_flags():
    # The check is about the navigation: a side the crawl never
    # reached does not silence the pair, and the evidence says so.
    pages = [_page(SERVICES, title="Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, OUR_SERVICES, zone="nav", anchor="Our Services")]
    c = _menu(pages, links)
    issue = _issue(c, "duplicate-nav-paths")
    assert issue is not None
    pair = issue["evidence"]["pairs"][0]
    assert {pair["a"]["status"], pair["b"]["status"]} == {200, "not crawled"}


def test_generic_prefix_and_case_variants_pair_up():
    # /the-services/ is the same section as /services/, and the
    # comparison is case-insensitive.
    pages = [_page(SERVICES, title="Services"),
             _page("https://e.com/The-Services/", title="The Services")]
    links = [_link(HOME, SERVICES, zone="nav", anchor="Services"),
             _link(HOME, "https://e.com/The-Services/", zone="nav", anchor="The Services")]
    c = _menu(pages, links)
    issue = _issue(c, "duplicate-nav-paths")
    assert issue is not None
    assert issue["evidence"]["pairs"][0]["section"] == "services"


def test_no_menu_no_issues():
    # A crawl with no nav-zone links at all: both checks stay quiet.
    pages = [_page(SERVICES, title="Services")]
    links = [_link(HOME, SERVICES, zone="main", anchor="Services")]
    c = _menu(pages, links)
    assert c.issues == []
