"""Root-cause mapping for P2-33 (round 21). Run: pytest -q

stale-last-modified (B-N29) and no-recent-posts (B-N50, both round 20)
group under content-stale. Mocks only: every issue is a hand-built
dict, no crawl and no API.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scoring.root_cause import Engine  # noqa: E402

HOME = "https://packboxes.co.uk/"
ABOUT = "https://packboxes.co.uk/about/"
SERVICE = "https://packboxes.co.uk/services/junk-removal/"
BLOG = "https://packboxes.co.uk/blog/moving-tips/"


def _engine(issues):
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[],
                          indexable=[], sitemap=set(), site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def _page(url, depth=1):
    return {"url": url, "template_id": None, "status": 200, "source": "crawl",
            "images": [], "meta_robots": "", "x_robots": "", "response_ms": None,
            "depth": depth}


# ---------- P2-33: stale-last-modified + no-recent-posts ----------
def _stale_issue():
    return {"key": "stale-last-modified", "impact": 2, "pages": [SERVICE, ABOUT],
            "title": "2 pages not updated in 6+ months",
            "evidence": {"checked_with_last_modified": 12, "stale": 2,
                         "pages": [{"url": SERVICE, "last_modified": "2026-04-15", "months_stale": 7},
                                   {"url": ABOUT, "last_modified": "2026-05-01", "months_stale": 6}]}}


def _no_recent_issue():
    return {"key": "no-recent-posts", "impact": 2, "pages": [],
            "title": "No new posts in 5+ months",
            "evidence": {"newest_post": BLOG, "published": "2026-06-17",
                         "months_ago": 5, "dated_posts": 3}}


def test_stale_last_modified_groups_under_content_stale():
    e = _engine([_stale_issue()])
    e.content_freshness()
    assert [c["key"] for c in e.causes] == ["content-stale"]
    assert set(e.causes[0]["issue_keys"]) == {"stale-last-modified"}
    assert e.causes[0]["pages_affected"] == 2
    assert e.causes[0]["evidence"][0]["Page"] == SERVICE
    assert e.causes[0]["evidence"][0]["Months stale"] == 7
    assert "2026-04-15" in str(e.causes[0]["evidence"][0]["Last updated"])
    assert "refresh" in " ".join(e.causes[0]["fix_steps"]).lower()


def test_no_recent_posts_groups_under_content_stale():
    e = _engine([_no_recent_issue()])
    e.content_freshness()
    assert [c["key"] for c in e.causes] == ["content-stale"]
    assert set(e.causes[0]["issue_keys"]) == {"no-recent-posts"}
    # Site level: no pages on the issue, so the affected count falls
    # back to the dated posts the check counted.
    assert e.causes[0]["pages_affected"] == 3
    assert e.causes[0]["evidence"][0]["Page"] == BLOG
    assert e.causes[0]["evidence"][0]["Months stale"] == 5
    assert "cadence" in " ".join(e.causes[0]["fix_steps"])


def test_both_freshness_keys_group_together():
    e = _engine([_stale_issue(), _no_recent_issue()])
    e.content_freshness()
    assert [c["key"] for c in e.causes] == ["content-stale"]
    assert set(e.causes[0]["issue_keys"]) == {"stale-last-modified", "no-recent-posts"}
    assert e.causes[0]["pages_affected"] == 2
    assert len(e.causes[0]["evidence"]) == 3
    assert "2 pages not updated in 6+ months" in e.causes[0]["summary"]
    assert "No new posts in 5+ months" in e.causes[0]["summary"]


def test_content_freshness_stays_quiet_without_either_key():
    e = _engine([{"key": "img-broken", "impact": 3, "pages": [HOME], "evidence": {}}])
    e.content_freshness()
    assert e.causes == []


# ---------- full run(): both keys land under one cause ----------
def test_full_run_both_freshness_keys_group_under_content_stale():
    pages = [_page(HOME, depth=0), _page(SERVICE), _page(BLOG)]
    ctx = SimpleNamespace(html=pages, links=[], pages=pages, templates=[],
                          indexable=pages, sitemap=set(),
                          by_url={p["url"]: p for p in pages},
                          site=SimpleNamespace(cms="WordPress"))
    causes = Engine(ctx, [_stale_issue(), _no_recent_issue()]).run()
    assert {c["key"] for c in causes} == {"content-stale"}
    assert set(causes[0]["issue_keys"]) == {"stale-last-modified", "no-recent-posts"}


def test_full_run_stale_alone_groups_under_content_stale():
    pages = [_page(HOME, depth=0), _page(SERVICE)]
    ctx = SimpleNamespace(html=pages, links=[], pages=pages, templates=[],
                          indexable=pages, sitemap=set(),
                          by_url={p["url"]: p for p in pages},
                          site=SimpleNamespace(cms="WordPress"))
    causes = Engine(ctx, [_stale_issue()]).run()
    assert {c["key"] for c in causes} == {"content-stale"}
    assert set(causes[0]["issue_keys"]) == {"stale-last-modified"}
