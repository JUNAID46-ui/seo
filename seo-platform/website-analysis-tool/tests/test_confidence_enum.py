"""Closed confidence enum at Ctx.add (round 41). Run: pytest -q

Confidence is a closed set of three values: "Confirmed", "Likely",
"Needs manual check". Ctx.add normalises any spelling to the canonical
one (case-insensitive, whitespace stripped); anything outside the set
falls back to "Confirmed" rather than raising or leaking through as an
unknown string. Mocks only: a hand-built Ctx, no crawl and no API.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import CONFIDENCES, Ctx, normalize_confidence  # noqa: E402
from scoring.priority import health  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402


def _ctx():
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="e.com", start_url="https://e.com/", cms=None),
               pages=[], by_url={}, html=[], indexable=[],
               sitemap=set(), sitemap_files={}, templates=[], links=[])


_OMITTED = object()


def _add(confidence, **extra):
    c = _ctx()
    kw = {"key": "test-issue", "module": "On-page", "title": "Test issue", "impact": 4, "pages": ["a"]}
    kw.update(extra)
    if confidence is not _OMITTED:
        kw["confidence"] = confidence
    c.add(**kw)
    return c.issues[0]


def test_closed_set_is_exactly_three_values():
    assert CONFIDENCES == ("Confirmed", "Likely", "Needs manual check")


def test_canonical_values_pass_through_unchanged():
    for value in ("Confirmed", "Likely", "Needs manual check"):
        assert _add(value)["confidence"] == value


def test_case_and_whitespace_variants_normalise_to_canonical():
    assert _add("confirmed")["confidence"] == "Confirmed"
    assert _add("  Likely ")["confidence"] == "Likely"
    assert _add("NEEDS MANUAL CHECK")["confidence"] == "Needs manual check"
    assert _add("needs manual check")["confidence"] == "Needs manual check"
    assert _add("  Needs Manual Check ")["confidence"] == "Needs manual check"


def test_unknown_empty_and_none_fall_back_to_confirmed():
    # A single misspelled label must never break an audit run (no raise)
    # and must never leak through as an unknown string (that defeats the
    # enum), so the fallback is the default, "Confirmed".
    for value in ("Very likely", "Possible", "", "Manual check needed", None, 123):
        assert _add(value)["confidence"] == "Confirmed"


def test_omitted_confidence_defaults_to_confirmed():
    assert _add(_OMITTED)["confidence"] == "Confirmed"


def test_normalize_confidence_helper():
    assert normalize_confidence("Likely") == "Likely"
    assert normalize_confidence("  confirmed  ") == "Confirmed"
    assert normalize_confidence("Very likely") == "Confirmed"
    assert normalize_confidence(None) == "Confirmed"
    assert normalize_confidence("") == "Confirmed"


def test_health_discount_survives_lowercase_label_via_ctx_add():
    # Round 40 pins the scores on hand-built dicts (97 discounted vs 93
    # full for one impact-4 issue on 1 of 10 pages); this pins the same
    # behaviour end to end through Ctx.add, where the label is now
    # normalised before health() ever sees it.
    assert health([_add("needs manual check")], 10) == 97
    assert health([_add("Needs manual check")], 10) == 97
    assert health([_add("Confirmed")], 10) == 93
    assert health([_add("Likely")], 10) == 93
    # Unknown label falls back to Confirmed, so it takes full cost, the
    # same as the round-40 None -> 93 pin.
    assert health([_add("Very likely")], 10) == 93
    assert health([_add(None)], 10) == 93


def _engine():
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[],
                          indexable=[], sitemap=set(), site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, [{"key": "slow-ttfb", "impact": 3, "pages": ["https://e.com/"]}])


def _cause(confidence):
    e = _engine()
    kw = {"key": "test-cause", "title": "Test cause", "issue_keys": ["slow-ttfb"],
          "pages_affected": 1, "effort": 1}
    if confidence is not _OMITTED:
        kw["confidence"] = confidence
    e.add(**kw)
    return e.causes[0]


def test_root_cause_add_uses_the_same_closed_set():
    # RootCause.add builds cause dicts, not issue dicts, but its
    # confidence is the same label set, so it goes through the same
    # normaliser instead of keeping a second free-string writer.
    assert _cause("Likely")["confidence"] == "Likely"
    assert _cause("likely")["confidence"] == "Likely"
    assert _cause("NEEDS MANUAL CHECK")["confidence"] == "Needs manual check"
    assert _cause("Very likely")["confidence"] == "Confirmed"
    assert _cause(None)["confidence"] == "Confirmed"
    assert _cause(_OMITTED)["confidence"] == "Confirmed"
