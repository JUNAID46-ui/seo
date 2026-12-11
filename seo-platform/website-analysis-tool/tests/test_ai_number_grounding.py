"""AI replies may only state numbers that are in the crawl data they were given.

The chat and the AI review prompts already say "never invent numbers", but
the review validator only checked URLs, so a finding such as "37 of 94
images are broken" on a crawl with 1 broken image went straight into the
report. These tests pin the number check. No key and no network needed."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review, chat  # noqa: E402
from api.grounding import data_numbers, numbers_in, ungrounded  # noqa: E402

PACKED = json.dumps({"counts": {"urls_crawled": 30, "indexable": 25, "errors_4xx": 4},
                     "health_score": 20, "issues": [{"title": "1 image returns an error", "pages": 5}],
                     "ratio": 0.43})


def test_numbers_from_data_are_grounded():
    nums = data_numbers(PACKED)
    assert ungrounded("4 broken URLs and 25 of 30 pages indexable", nums) == []


def test_invented_numbers_are_caught():
    nums = data_numbers(PACKED)
    assert ungrounded("37 broken pages cost you 12,000 visits", nums) == ["37", "12,000"]


def test_percent_from_same_sentence_or_ratio_is_grounded():
    nums = data_numbers(PACKED)
    assert ungrounded("25 of 30 URLs are indexable (83%)", nums) == []
    assert ungrounded("43% of pages", nums) == []
    assert ungrounded("91% of pages", nums) == ["91%"]


def test_urls_paths_and_codes_are_not_figures():
    nums = data_numbers(PACKED)
    assert ungrounded("Fix /blog/post-37/ and https://e.com/p-99/ first, see h1 and 4xx", nums) == []
    assert numbers_in("score 20/100") == [("20", 20.0, False), ("100", 100.0, False)]
    assert ungrounded("score 20/100 in 2026", nums) == []


def _url_ok(monkeypatch):
    monkeypatch.setattr(ai_review, "_url_checker", lambda d: (lambda u: True))


def _finding(title, fact, impact="Lost enquiries."):
    return {"title": title, "evidence_url": "https://e.com/", "evidence_fact": fact,
            "business_impact": impact, "why_it_matters": "Google shows about 60 characters.",
            "fix": "Write 120 to 155 characters.", "priority": "high"}


def test_review_drops_finding_with_invented_number(monkeypatch):
    _url_ok(monkeypatch)
    raw = {"summary": "4 URLs return 404.",
           "findings": [_finding("Broken URLs", "4 internal URLs return 4xx"),
                        _finding("Broken images", "37 of 94 images return 404")],
           "roadmap": [{"action": "Fix the 4 broken URLs", "why_first": "They lose visitors"},
                       {"action": "Fix 640 slow pages", "why_first": "Speed"}]}
    cleaned, dropped = ai_review.validate_review(raw, SimpleNamespace(), PACKED)
    assert [f["title"] for f in cleaned["findings"]] == ["Broken URLs"]
    assert dropped == 1
    assert cleaned["dropped_numbers"] == [{"title": "Broken images", "numbers": ["37", "94"]}]
    assert [s["action"] for s in cleaned["roadmap"]] == ["Fix the 4 broken URLs"]
    assert cleaned["summary"] == "4 URLs return 404."


def test_review_advice_numbers_in_fix_are_allowed(monkeypatch):
    _url_ok(monkeypatch)
    cleaned, dropped = ai_review.validate_review(
        {"summary": "", "findings": [_finding("Short titles", "25 of 30 pages")]}, SimpleNamespace(), PACKED)
    assert dropped == 0 and len(cleaned["findings"]) == 1


def test_review_summary_with_invented_number_is_rebuilt(monkeypatch):
    _url_ok(monkeypatch)
    raw = {"summary": "Your site loses 12,000 visitors a month.",
           "findings": [_finding("Broken URLs", "4 internal URLs return 4xx")]}
    cleaned, _ = ai_review.validate_review(raw, SimpleNamespace(), PACKED)
    assert "12,000" not in cleaned["summary"]
    assert cleaned["summary"].startswith("The biggest problem is Broken URLs: 4 internal URLs return 4xx")


def test_chat_ai_answer_with_invented_number_gets_a_note(monkeypatch):
    class D:
        crawl = SimpleNamespace(status="done")
        domain = "e.com"
        id = 1

    monkeypatch.setattr(chat, "CrawlData", lambda s, cid: D())
    monkeypatch.setattr(chat, "ai_answer", lambda d, m: (setattr(chat._ai_state, "packed", PACKED),
                                                          "You have 37 broken pages and 4 errors.")[1])
    monkeypatch.setattr(chat, "is_statement_request", lambda q: False)
    monkeypatch.setattr(chat, "actions_for", lambda d, q: [])
    monkeypatch.setattr(chat, "ai_model", lambda: "m")
    out = chat.chat(1, chat.ChatIn(messages=[chat.Msg(role="user", content="how many broken pages?")]), s=None)
    assert out["mode"] == "ai" and out["unverified_numbers"] == ["37"]
    assert "37" in out["note"]

    monkeypatch.setattr(chat, "ai_answer", lambda d, m: (setattr(chat._ai_state, "packed", PACKED),
                                                          "You have 4 errors.")[1])
    out = chat.chat(1, chat.ChatIn(messages=[chat.Msg(role="user", content="how many broken pages?")]), s=None)
    assert "note" not in out and "unverified_numbers" not in out
