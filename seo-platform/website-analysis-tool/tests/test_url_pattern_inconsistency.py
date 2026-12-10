"""Tests for service-URL pattern inconsistency (B-N38). Run: pytest -q

A family of service pages — same parent section, same final slug
word, e.g. every /...-repair/ page under / — should follow one URL
pattern. It flags when (a) some members carry a trailing -in-<city>
suffix and others do not, or (b) one service word appears in two
hyphenations (dish-washer vs dishwasher). Real example
(rightonappliance.com, RO-10, 2026-12-03): six service URLs end in
-in-tucson but /cooktop-repair/ and /washing-machine-repair/ do not,
and the dishwasher URL uses dish-washer. These tests prove the RO-10
case flags, consistent families (all with, or all without the
suffix) stay quiet, a single page stays quiet, hyphenation variants
flag even when the suffix is consistent, and the fix never says to
rename a live URL without a 301.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.cannibalisation import (  # noqa: E402
    _base_form,
    _location_suffix,
    _normalised_form,
    run as cannibalisation_run,
)
from checks.context import Ctx  # noqa: E402


def _tpage(url, title=""):
    return {"url": url, "status": 200, "content_type": "text/html",
            "indexable": True, "title": title, "word_count": 500}


def _ctx(pages, domain="e.com"):
    html = [p for p in pages if p["status"] == 200]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html,
               indexable=[p for p in html if p["indexable"]],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _issue(pages):
    c = _ctx(pages)
    cannibalisation_run(c)
    found = [i for i in c.issues if i["key"] == "url-pattern-inconsistency"]
    return c, found[0] if found else None


# ---------- helpers ----------
def test_location_suffix_detection():
    assert _location_suffix("dish-washer-repair-in-tucson") == "in-tucson"
    assert _location_suffix("repair-in-new-york") == "in-new-york"
    assert _location_suffix("washing-machine-repair") is None
    assert _location_suffix("built-in") is None  # bare "-in", no city after it
    assert _location_suffix("cooktop-repair") is None


def test_base_form_strips_location_suffix():
    assert _base_form("dish-washer-repair-in-tucson") == ("dish-washer-repair", "in-tucson")
    assert _base_form("washing-machine-repair") == ("washing-machine-repair", None)


def test_normalised_form_collapses_hyphenation():
    assert _normalised_form("dish-washer-repair") == _normalised_form("dishwasher-repair")
    assert _normalised_form("dish-washers-repair") == _normalised_form("dishwasher-repair")
    assert _normalised_form("air-conditioner-repair") == _normalised_form("airconditioner-repair")
    assert _normalised_form("washing-machine-repair") != _normalised_form("cooktop-repair")


# ---------- RO-10 real example ----------
def test_ro10_mixed_in_tucson_group_flags():
    pages = [
        _tpage("https://e.com/washing-machine-repair-in-tucson/"),
        _tpage("https://e.com/stove-repair-in-tucson/"),
        _tpage("https://e.com/microwave-repair-in-tucson/"),
        _tpage("https://e.com/freezer-repair-in-tucson/"),
        _tpage("https://e.com/dryer-repair-in-tucson/"),
        _tpage("https://e.com/dish-washer-repair-in-tucson/"),
        _tpage("https://e.com/cooktop-repair/"),
        _tpage("https://e.com/washing-machine-repair/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "8 pages in 1 service URL groups use inconsistent URL patterns"
    assert issue["module"] == "Cannibalisation"
    assert issue["impact"] == 2
    groups = issue["evidence"]["groups"]
    assert len(groups) == 1
    g = groups[0]
    assert g["parent"] == "/"
    assert g["service_word"] == "repair"
    assert len(g["with_location"]) == 6
    assert len(g["without_location"]) == 2
    assert g["locations"] == ["in-tucson"]
    assert g["spelling_variants"] == []
    # Evidence keys are stable: no URL is ever a key
    assert set(issue["evidence"]) == {"groups"}
    assert set(g) == {"parent", "service_word", "with_location",
                      "without_location", "locations", "spelling_variants"}
    # Detail names the group and the pages that break the pattern
    assert "'repair'" in issue["detail"]
    assert "cooktop-repair" in issue["detail"]
    assert "washing-machine-repair" in issue["detail"]
    assert "6 carry" in issue["detail"]


def test_ro10_fix_never_renames_without_301():
    pages = [
        _tpage("https://e.com/cooktop-repair-in-tucson/"),
        _tpage("https://e.com/washing-machine-repair/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert "Do NOT rename live URLs" in issue["fix"]
    assert "301 redirect" in issue["fix"]
    assert "breaks rankings" in issue["fix"]


# ---------- hyphenation variants ----------
def test_dish_washer_vs_dishwasher_flags():
    pages = [
        _tpage("https://e.com/dish-washer-repair/"),
        _tpage("https://e.com/dishwasher-repair/"),
        _tpage("https://e.com/cooktop-repair/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    g = issue["evidence"]["groups"][0]
    assert len(g["spelling_variants"]) == 1
    v = g["spelling_variants"][0]
    assert v["normalised"] == "dishwasherrepair"
    assert [x["form"] for x in v["variants"]] == ["dish-washer-repair", "dishwasher-repair"]
    assert v["variants"][0]["urls"] == ["https://e.com/dish-washer-repair/"]
    assert v["variants"][1]["urls"] == ["https://e.com/dishwasher-repair/"]
    # No location split here, so the location lists stay empty
    assert g["with_location"] == [] and g["without_location"] == [
        "https://e.com/cooktop-repair/",
        "https://e.com/dish-washer-repair/",
        "https://e.com/dishwasher-repair/",
    ]
    assert "dish-washer-repair" in issue["detail"]
    assert "dishwasher-repair" in issue["detail"]


def test_variant_flags_even_when_suffix_consistent():
    # Every member carries -in-tucson, so (a) is quiet — but the
    # hyphenation variant alone must still flag.
    pages = [
        _tpage("https://e.com/dish-washer-repair-in-tucson/"),
        _tpage("https://e.com/dishwasher-repair-in-tucson/"),
        _tpage("https://e.com/cooktop-repair-in-tucson/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    g = issue["evidence"]["groups"][0]
    assert len(g["with_location"]) == 3
    assert g["without_location"] == []
    assert len(g["spelling_variants"]) == 1


def test_variant_spanning_location_divide_flags():
    # One spelling carries the suffix, the other does not: both (a)
    # and (b) fire in the same group.
    pages = [
        _tpage("https://e.com/dish-washer-repair-in-tucson/"),
        _tpage("https://e.com/dishwasher-repair/"),
        _tpage("https://e.com/cooktop-repair-in-tucson/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    g = issue["evidence"]["groups"][0]
    assert len(g["with_location"]) == 2
    assert len(g["without_location"]) == 1
    assert len(g["spelling_variants"]) == 1


# ---------- quiet cases ----------
def test_all_with_location_quiet():
    pages = [
        _tpage("https://e.com/washing-machine-repair-in-tucson/"),
        _tpage("https://e.com/cooktop-repair-in-tucson/"),
        _tpage("https://e.com/dryer-repair-in-tucson/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_none_with_location_quiet():
    pages = [
        _tpage("https://e.com/washing-machine-repair/"),
        _tpage("https://e.com/cooktop-repair/"),
        _tpage("https://e.com/dryer-repair/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_single_page_quiet():
    _, issue = _issue([_tpage("https://e.com/dish-washer-repair-in-tucson/")])
    assert issue is None


def test_different_parents_do_not_group():
    # Same final word, different parent sections: no family, no flag.
    pages = [
        _tpage("https://e.com/services/ac-repair-in-tucson/"),
        _tpage("https://e.com/blog/ac-repair/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_different_service_words_do_not_group():
    pages = [
        _tpage("https://e.com/ac-repair-in-tucson/"),
        _tpage("https://e.com/ac-installation/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_hub_page_alone_quiet():
    # /repair/ is a one-word hub page: it never joins a family.
    pages = [
        _tpage("https://e.com/repair/"),
        _tpage("https://e.com/ac-repair-in-tucson/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


def test_unrelated_pages_quiet():
    pages = [
        _tpage("https://e.com/desert-gardening-tips/"),
        _tpage("https://e.com/plumbing-rebates/"),
    ]
    _, issue = _issue(pages)
    assert issue is None


# ---------- no double-flagging ----------
def test_duplicate_slug_set_pages_not_double_flagged():
    # /ac-repair/ + /ac-repair-2/ are a duplicate-slug set; once they
    # are excluded, only one repair page is left, so no family forms.
    pages = [
        _tpage("https://e.com/ac-repair/"),
        _tpage("https://e.com/ac-repair-2/"),
        _tpage("https://e.com/heater-repair-in-tucson/"),
    ]
    c, issue = _issue(pages)
    assert issue is None
    slug_issues = [i for i in c.issues if i["key"] == "duplicate-slug-set"]
    assert len(slug_issues) == 1


def test_multiple_groups_reported_together():
    pages = [
        _tpage("https://e.com/ac-repair-in-tucson/"),
        _tpage("https://e.com/heater-repair/"),
        _tpage("https://e.com/ac-installation-in-tucson/"),
        _tpage("https://e.com/heater-installation/"),
        _tpage("https://e.com/about-us/"),
    ]
    _, issue = _issue(pages)
    assert issue is not None
    assert issue["title"] == "4 pages in 2 service URL groups use inconsistent URL patterns"
    assert [g["service_word"] for g in issue["evidence"]["groups"]] == [
        "installation", "repair"]
    assert len(issue["pages"]) == 4
    assert "https://e.com/about-us/" not in issue["pages"]
