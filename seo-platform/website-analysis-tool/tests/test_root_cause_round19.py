"""Root-cause mappings for P2-29 + P2-30 (round 19). Run: pytest -q

review-badge-wrong-business groups under entity-inconsistent; the
three round-16 keys group under navigation-wrong (menu-broken-link
for the 5xx / bot-blocked targets broken-internal never sees, plus
duplicate-nav-paths) and sitemap-non-content (sitemap-template-user).
Mocks only: every issue is a hand-built dict, no crawl and no API.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scoring.root_cause import Engine  # noqa: E402

HOME = "https://packboxes.co.uk/"
ABOUT = "https://packboxes.co.uk/about/"
DEAD = "https://packboxes.co.uk/services/old/"


def _engine(issues):
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[],
                          indexable=[], sitemap=set(), site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def _page(url, depth=1):
    return {"url": url, "template_id": None, "status": 200, "source": "crawl",
            "images": [], "meta_robots": "", "x_robots": "", "response_ms": None,
            "depth": depth}


# ---------- P2-29: review-badge-wrong-business ----------
def _badge_issue():
    return {"key": "review-badge-wrong-business", "impact": 2, "pages": [HOME, ABOUT],
            "title": "Review badges link to a different business on Google Maps",
            "evidence": {"Site business": "PackBoxes", "Linked business": "BoxMasters (2 pages)",
                         "Badge links": "2 badge links on 2 pages"}}


def test_review_badge_groups_under_entity_inconsistent():
    e = _engine([_badge_issue()])
    e.entity_confusion()
    assert [c["key"] for c in e.causes] == ["entity-inconsistent"]
    assert set(e.causes[0]["issue_keys"]) == {"review-badge-wrong-business"}
    assert "BoxMasters" in e.causes[0]["evidence"][0]["Variants on the site"]
    assert "Point every review badge" in " ".join(e.causes[0]["fix_steps"])


def test_review_badge_groups_with_entity_confusion():
    issues = [{"key": "entity-confusion", "impact": 3, "pages": [HOME],
               "title": "The site uses two business names",
               "evidence": {"Business name": "PackBoxes / BoxMasters"}},
              _badge_issue()]
    e = _engine(issues)
    e.entity_confusion()
    assert [c["key"] for c in e.causes] == ["entity-inconsistent"]
    assert set(e.causes[0]["issue_keys"]) == {"entity-confusion", "review-badge-wrong-business"}
    assert e.causes[0]["pages_affected"] == 2


def test_entity_confusion_alone_keeps_its_old_fix():
    # The P2-26 behaviour is unchanged: no badge step, and no Google
    # Business Profile mention when no badge issue is present.
    issues = [{"key": "entity-confusion", "impact": 3, "pages": [HOME],
               "title": "The site uses two business names",
               "evidence": {"Business name": "PackBoxes / BoxMasters"}}]
    e = _engine(issues)
    e.entity_confusion()
    assert [c["key"] for c in e.causes] == ["entity-inconsistent"]
    assert "Google Business Profile" not in " ".join(e.causes[0]["fix_steps"])


def test_entity_confusion_stays_quiet_without_either_key():
    e = _engine([{"key": "nap-name-mismatch", "impact": 3, "pages": [HOME], "evidence": {}}])
    e.entity_confusion()
    assert e.causes == []


# ---------- P2-30: menu-broken-link + duplicate-nav-paths ----------
def _menu_issue(state):
    return {"key": "menu-broken-link", "impact": 4, "pages": [DEAD],
            "title": "1 menu link points to a page that errors or is blocked",
            "evidence": {"targets": [{"url": DEAD, "label": "Services", "position": 2,
                                      "state": state, "pages_with_link": 2,
                                      "linked_from": [HOME], "recheck": None}]}}


def test_menu_broken_link_5xx_groups_under_navigation():
    e = _engine([_menu_issue("HTTP 500")])
    e.navigation()
    assert [c["key"] for c in e.causes] == ["navigation-wrong"]
    assert set(e.causes[0]["issue_keys"]) == {"menu-broken-link"}
    assert "HTTP 500" in e.causes[0]["evidence"][0]["State"]


def test_menu_broken_link_bot_blocked_groups_under_navigation():
    e = _engine([_menu_issue("Blocked: Bot protection (Cloudflare)")])
    e.navigation()
    assert [c["key"] for c in e.causes] == ["navigation-wrong"]
    assert set(e.causes[0]["issue_keys"]) == {"menu-broken-link"}


def test_menu_broken_link_4xx_only_stays_quiet():
    # A dead 4xx menu target already lands under broken-sitewide-link
    # via broken-internal, so the navigation cause must not claim it
    # a second time.
    e = _engine([_menu_issue("HTTP 404")])
    e.navigation()
    assert e.causes == []


def test_duplicate_nav_paths_groups_under_navigation():
    issues = [{"key": "duplicate-nav-paths", "impact": 2,
               "pages": ["https://packboxes.co.uk/services/", "https://packboxes.co.uk/our-services/"],
               "title": "1 navigation link pair points at the same section under different paths",
               "evidence": {"pairs": [{"section": "services",
                                        "a": {"url": "https://packboxes.co.uk/services/", "label": "Services", "status": 200},
                                        "b": {"url": "https://packboxes.co.uk/our-services/", "label": "Our Services", "status": 200}}]}}]
    e = _engine(issues)
    e.navigation()
    assert [c["key"] for c in e.causes] == ["navigation-wrong"]
    assert set(e.causes[0]["issue_keys"]) == {"duplicate-nav-paths"}
    assert e.causes[0]["evidence"][0]["Section"] == "services"


def test_navigation_groups_both_keys_together():
    issues = [_menu_issue("Timed out / unreachable"),
              {"key": "duplicate-nav-paths", "impact": 2,
               "pages": ["https://packboxes.co.uk/services/", "https://packboxes.co.uk/our-services/"],
               "title": "1 navigation link pair points at the same section under different paths",
               "evidence": {"pairs": [{"section": "services",
                                        "a": {"url": "https://packboxes.co.uk/services/", "label": "Services", "status": 200},
                                        "b": {"url": "https://packboxes.co.uk/our-services/", "label": "Our Services", "status": 200}}]}}]
    e = _engine(issues)
    e.navigation()
    assert [c["key"] for c in e.causes] == ["navigation-wrong"]
    assert set(e.causes[0]["issue_keys"]) == {"menu-broken-link", "duplicate-nav-paths"}


# ---------- P2-30: sitemap-template-user ----------
def test_sitemap_template_user_groups_under_sitemap_non_content():
    issues = [{"key": "sitemap-template-user", "impact": 3,
               "pages": ["https://packboxes.co.uk/wp-sitemap-posts-template-1.xml",
                         "https://packboxes.co.uk/wp-sitemap-users-1.xml"],
               "title": "2 sitemap entries are template, layout or user sitemaps, not content",
               "evidence": {"https://packboxes.co.uk/wp-sitemap-posts-template-1.xml": "template sitemap",
                            "https://packboxes.co.uk/wp-sitemap-users-1.xml": "user sitemap"}}]
    e = _engine(issues)
    e.sitemap_non_content()
    assert [c["key"] for c in e.causes] == ["sitemap-non-content"]
    assert set(e.causes[0]["issue_keys"]) == {"sitemap-template-user"}
    assert len(e.causes[0]["evidence"]) == 2
    assert "user sitemap" in e.causes[0]["summary"]


def test_sitemap_non_content_stays_quiet_without_the_key():
    e = _engine([{"key": "sitemap-conflict", "impact": 3, "pages": [HOME], "evidence": {"files": []}}])
    e.sitemap_non_content()
    assert e.causes == []


# ---------- full run(): the 4xx overlap ----------
def _full_engine(issues):
    pages = [_page(HOME, depth=0), _page(ABOUT)]
    links = [{"from_url": HOME, "to_url": DEAD, "internal": True, "zone": "nav", "anchor": "Services"},
             {"from_url": ABOUT, "to_url": DEAD, "internal": True, "zone": "nav", "anchor": "Services"}]
    ctx = SimpleNamespace(html=pages, links=links, pages=pages, templates=[],
                          indexable=pages, sitemap=set(),
                          by_url={p["url"]: p for p in pages} | {DEAD: {"status": 404}},
                          site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def test_full_run_4xx_menu_target_lands_only_under_broken_sitewide_link():
    issues = [{"key": "broken-internal", "impact": 4, "pages": [DEAD], "evidence": {}},
              _menu_issue("HTTP 404")]
    causes = _full_engine(issues).run()
    assert {c["key"] for c in causes} == {"broken-sitewide-link"}
    assert "menu-broken-link" not in {k for c in causes for k in c["issue_keys"]}


def test_full_run_5xx_menu_target_groups_under_navigation():
    causes = _full_engine([_menu_issue("HTTP 500")]).run()
    assert {c["key"] for c in causes} == {"navigation-wrong"}
    assert set(causes[0]["issue_keys"]) == {"menu-broken-link"}
