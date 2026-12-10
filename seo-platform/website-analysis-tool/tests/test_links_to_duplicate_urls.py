"""Tests for links-to-duplicate-urls (B-N39). Run: pytest -q

Belle Femme (BF-04): the main menu links to /belle-femme-home-2/, a
second copy of the home page whose canonical points to the main URL,
and an old www home version sits in the index. Detection of the -2
set itself is B-N1's job (duplicate-slug-set) — these tests prove the
NEW work: internal links that point at a non-canonical member of a
set are flagged with the canonical named, links to the canonical
member stay quiet, and www vs non-www home duplication is flagged
with the canonical named from the canonical tags when they say so.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import run as cannibalisation_run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, canonical=None, title="Page"):
    canon = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    html = (f"<html><head><title>{title}</title>{canon}</head>"
            f"<body><h1>{title}</h1><p>Body text about this page and nothing else.</p></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 0 if url.endswith("e.com/") else 1, "status": 200,
              "content_type": "text/html", "indexable": True, "headers": {},
              "inlinks": 2, "source": "crawl"})
    return p


def _link(from_url, to_url, zone="main", anchor="link"):
    return {"from_url": from_url, "to_url": to_url, "anchor": anchor,
            "internal": True, "nofollow": False, "zone": zone}


def _ctx(pages, links, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=links)


def _issue(pages, links):
    c = _ctx(pages, links)
    cannibalisation_run(c)
    found = [i for i in c.issues if i["key"] == "links-to-duplicate-urls"]
    return c, found[0] if found else None


HOME = "https://e.com/"
BASE_HOME = "https://e.com/belle-femme-home/"
COPY_HOME = "https://e.com/belle-femme-home-2/"


def _bf04_pages():
    """The BF-04 shape: home, the main home page, and its -2 copy
    canonicalising to the main URL."""
    return [
        _page(HOME, canonical=HOME, title="Home"),
        _page(BASE_HOME, canonical=BASE_HOME, title="Belle Femme"),
        _page(COPY_HOME, canonical=BASE_HOME, title="Belle Femme"),
    ]


# ---------- menu link to the -2 home copy ----------
def test_menu_link_to_minus_two_home_copy_flagged_with_canonical():
    pages = _bf04_pages()
    links = [
        _link(HOME, COPY_HOME, zone="nav", anchor="Home"),  # the menu link from BF-04
        _link(HOME, BASE_HOME, zone="footer", anchor="Belle Femme"),  # a good link: not flagged
    ]
    _, issue = _issue(pages, links)
    assert issue is not None
    assert issue["title"] == "1 internal links point at duplicate URLs instead of the canonical"
    assert set(issue["evidence"]) == {"link_targets"}  # stable keys: no URL is ever a key
    targets = issue["evidence"]["link_targets"]
    assert len(targets) == 1
    t = targets[0]
    assert t["duplicate_url"] == COPY_HOME
    assert t["canonical_url"] == BASE_HOME
    assert t["set"] == "/belle-femme-home/"
    assert t["linking_pages"] == [{"from_url": HOME, "zone": "nav", "anchor": "Home"}]
    assert issue["pages"] == [COPY_HOME]


def test_minus_two_copy_canonicalising_to_site_home_names_home():
    # The -2 copy canonicalises outside its set, to the site home /.
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page(BASE_HOME, canonical=BASE_HOME, title="Belle Femme"),
        _page(COPY_HOME, canonical=HOME, title="Belle Femme"),
    ]
    _, issue = _issue(pages, [_link(HOME, COPY_HOME, zone="nav", anchor="Home")])
    assert issue is not None
    t = issue["evidence"]["link_targets"][0]
    assert t["duplicate_url"] == COPY_HOME
    assert t["canonical_url"] == HOME


def test_links_only_to_canonical_home_quiet():
    pages = _bf04_pages()
    links = [_link(HOME, BASE_HOME, zone="nav", anchor="Home"),
             _link(BASE_HOME, HOME, zone="footer", anchor="Home")]
    _, issue = _issue(pages, links)
    assert issue is None  # the -2 set still exists (B-N1's issue), but no link points at it


# ---------- www vs non-www home ----------
def test_www_and_non_www_home_both_present_flagged():
    pages = [
        _page("https://e.com/", canonical="https://e.com/", title="Home"),
        _page("https://www.e.com/", canonical="https://e.com/", title="Home"),
        _page("https://e.com/about/", title="About"),
    ]
    _, issue = _issue(pages, [])
    assert issue is not None
    assert issue["title"] == "home page exists on both www and non-www"
    assert set(issue["evidence"]) == {"www_home"}
    pair = issue["evidence"]["www_home"][0]
    assert pair["www"] == "https://www.e.com/"
    assert pair["non_www"] == "https://e.com/"
    assert pair["canonical"] == "https://e.com/"  # named by the www page's canonical tag
    assert set(issue["pages"]) == {"https://e.com/", "https://www.e.com/"}


def test_www_home_canonical_unknown_when_both_self_canonical():
    pages = [
        _page("https://e.com/", canonical="https://e.com/", title="Home"),
        _page("https://www.e.com/", canonical="https://www.e.com/", title="Home"),
    ]
    _, issue = _issue(pages, [])
    assert issue is not None
    assert issue["evidence"]["www_home"][0]["canonical"] is None


def test_single_home_version_quiet():
    pages = [
        _page("https://e.com/", canonical="https://e.com/", title="Home"),
        _page("https://e.com/about/", title="About"),
    ]
    _, issue = _issue(pages, [])
    assert issue is None


# ---------- non-home -2 copy ----------
def test_link_to_minus_two_copy_of_non_home_page_flagged():
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/services/", title="Services"),
        _page("https://e.com/services-2/", title="Services"),
    ]
    _, issue = _issue(pages, [_link(HOME, "https://e.com/services-2/", zone="nav", anchor="Services")])
    assert issue is not None
    t = issue["evidence"]["link_targets"][0]
    assert t["duplicate_url"] == "https://e.com/services-2/"
    assert t["canonical_url"] == "https://e.com/services/"  # no canonical tags: the base member is canonical
    assert t["linking_pages"] == [{"from_url": HOME, "zone": "nav", "anchor": "Services"}]


# ---------- canonical-is-the-duplicate and unknown-canonical ----------
def test_link_to_duplicate_that_is_the_canonical_quiet():
    # The -2 copy is the indexed one: the base page canonicalises to
    # it and it is self-canonical, so links to it are correct.
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/slug/", canonical="https://e.com/slug-2/", title="Slug"),
        _page("https://e.com/slug-2/", canonical="https://e.com/slug-2/", title="Slug"),
    ]
    _, issue = _issue(pages, [_link(HOME, "https://e.com/slug-2/", zone="main", anchor="Slug")])
    assert issue is None


def test_link_to_base_when_base_canonicalises_to_copy_flagged():
    # Same setup as above, but the link points at the base page — the
    # base is the non-canonical member here, so it IS flagged.
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/slug/", canonical="https://e.com/slug-2/", title="Slug"),
        _page("https://e.com/slug-2/", canonical="https://e.com/slug-2/", title="Slug"),
    ]
    _, issue = _issue(pages, [_link(HOME, "https://e.com/slug/", zone="main", anchor="Slug")])
    assert issue is not None
    t = issue["evidence"]["link_targets"][0]
    assert t["duplicate_url"] == "https://e.com/slug/"
    assert t["canonical_url"] == "https://e.com/slug-2/"


def test_no_canonical_and_no_base_member_stays_quiet():
    # Only -2/-3 copies, no canonical tags anywhere: there is no
    # canonical to name, so the link is not flagged on a guess.
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/slug-2/", title="Slug"),
        _page("https://e.com/slug-3/", title="Slug"),
    ]
    _, issue = _issue(pages, [_link(HOME, "https://e.com/slug-2/", zone="main", anchor="Slug")])
    assert issue is None


def test_no_duplicate_sets_and_no_www_pair_quiet():
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/about/", title="About"),
    ]
    _, issue = _issue(pages, [_link(HOME, "https://e.com/about/", zone="nav", anchor="About")])
    assert issue is None


def test_external_links_ignored():
    pages = [
        _page(HOME, canonical=HOME, title="Home"),
        _page("https://e.com/services/", title="Services"),
        _page("https://e.com/services-2/", title="Services"),
    ]
    external = {"from_url": HOME, "to_url": "https://e.com/services-2/",
                "anchor": "Services", "internal": False, "nofollow": False, "zone": "main"}
    _, issue = _issue(pages, [external])
    assert issue is None
