"""P2-23: root-cause `sitemap_systems` must name the actual sitemap generators
from the evidence instead of always claiming "WordPress core + SEO plugin".
Synthetic issues only, no live crawls. Run: pytest -q tests/test_sitemap_systems.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scoring.root_cause import Engine  # noqa: E402


def _ctx():
    return SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[],
                           site=SimpleNamespace(cms="Unknown"))


def _conflict(generators):
    files = [{"Sitemap": f"https://e.com/sitemap-{i}.xml", "Generator": g, "Type": "index",
              "URLs": 10, "Latest lastmod": None} for i, g in enumerate(generators)]
    return {"key": "sitemap-conflict", "impact": 4, "pages": [],
            "evidence": {"files": files}}


def _cause(issues):
    eng = Engine(_ctx(), issues)
    eng.sitemap_systems()
    assert len(eng.causes) == 1, eng.causes
    return eng.causes[0]


def _no_wordpress(cause):
    text = cause["summary"] + " " + cause["mechanism"] + " " + " ".join(cause["fix_steps"])
    assert "WordPress" not in text, text


def test_wordpress_core_plus_yoast_still_named_wordpress():
    cause = _cause([_conflict(["WordPress core", "Yoast SEO"])])
    assert cause["key"] == "sitemap-two-systems"
    assert "WordPress core" in cause["summary"] and "Yoast SEO" in cause["summary"]
    assert "SEO plugin" in cause["mechanism"]
    assert any("SEO plugin" in s for s in cause["fix_steps"])


def test_rank_math_plus_yoast_not_blamed_on_wordpress_core():
    # Backlog evidence: a Rank Math + Yoast conflict got a WordPress-core explanation.
    cause = _cause([_conflict(["Rank Math", "Yoast SEO"])])
    assert "Rank Math" in cause["summary"] and "Yoast SEO" in cause["summary"]
    _no_wordpress(cause)


def test_shopify_plus_unidentified_system_named_generically():
    cause = _cause([_conflict(["Shopify", "Unknown"])])
    assert "Shopify" in cause["summary"]
    assert "unidentified system" in cause["summary"]
    _no_wordpress(cause)
    assert any("Disable the sitemap in the system you are dropping" in s for s in cause["fix_steps"])


def test_two_unknown_systems_stay_generic():
    cause = _cause([_conflict(["Unknown", None])])
    assert cause["summary"].startswith("The site serves sitemaps from two different systems")
    _no_wordpress(cause)


def test_stale_files_suffix_kept():
    stale = {"key": "sitemap-stale-files", "impact": 3, "pages": ["https://e.com/old"],
             "evidence": {}}
    cause = _cause([_conflict(["WordPress core", "Rank Math"]), stale])
    assert cause["summary"].endswith("and one of them still lists old URLs that now redirect or fail.")
    assert cause["pages_affected"] == 1


def test_no_conflict_issue_means_no_cause():
    eng = Engine(_ctx(), [])
    eng.sitemap_systems()
    assert eng.causes == []
