"""Tests for 24-hour times in the NAP hours comparison (P2-15). Run: pytest -q

Bare hours with no am/pm are 24-hour ("17:00" is 5pm, not 5am), so the
old `% 12` in _to_minutes mangled them into a false hours mismatch.
Synthetic data only; no key and no network are needed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402


def test_24h_range_parses_as_540_to_1020():
    parsed = nap._parse_day_hours("Mon-Fri 9:00-17:00")
    assert parsed[0] == (540, 1020)
    assert parsed[4] == (540, 1020)


def test_12h_pm_still_parses_as_1020():
    assert nap._to_minutes("5", "00", "PM") == 1020
    assert nap._to_minutes("5", None, "pm") == 1020
    assert nap._to_minutes("9", None, "am") == 540


def test_bare_12_is_noon_not_midnight():
    assert nap._to_minutes("12", "00", None) == 720
    assert nap._to_minutes("12", None, "am") == 0
    assert nap._to_minutes("12", None, "pm") == 720


def test_24h_site_vs_24h_google_matches():
    diff = nap.hours_mismatch_days(["Mon-Fri 9:00-17:00"],
                                   ["Monday: 9:00 - 17:00", "Tuesday: 9:00 - 17:00",
                                    "Wednesday: 9:00 - 17:00", "Thursday: 9:00 - 17:00",
                                    "Friday: 9:00 - 17:00"])
    assert diff == []


def test_24h_site_vs_12h_google_matches():
    """Same hours in different notations must not mismatch either."""
    diff = nap.hours_mismatch_days(["Mon-Fri 9:00-17:00"],
                                   ["Monday: 9:00 AM - 5:00 PM", "Tuesday: 9:00 AM - 5:00 PM",
                                    "Wednesday: 9:00 AM - 5:00 PM", "Thursday: 9:00 AM - 5:00 PM",
                                    "Friday: 9:00 AM - 5:00 PM"])
    assert diff == []
