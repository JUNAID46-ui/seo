"""Chat digest packing tests (P2-28). Mocks only: no DB, no key, no network.

The digest sent to the model used to be cut with a raw ``json.dumps(...)[:60000]``
slice, which can split a string mid-word or mid-URL and produce unparseable
JSON. ``packed_chat_json`` drops whole list entries instead (lowest-priority
problems first, same rule as ``api.ai_review.packed_json`` in P2-17) and names
what was omitted in a ``truncation`` note inside the digest.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import chat  # noqa: E402


def _page(url, status=200, indexable=True):
    return SimpleNamespace(url=url, status=status, content_type="text/html",
                           indexable=indexable, index_reason=None, inlinks=0)


def _issue(n, category="Nice to have", priority=1, pad=0):
    return SimpleNamespace(key=f"k{n}", title=f"issue-{n:03d} " + "word " * pad,
                           category=category, pages=[f"https://example.com/p{n}/"],
                           confidence="Likely", fix="Fix it. " + "word " * pad,
                           priority=priority)


def _cause(n):
    return SimpleNamespace(title=f"cause-{n}", summary="summary " * 20,
                           pages_affected=n, confidence="Likely",
                           fix_steps=["step one", "step two"])


def _data(issues, causes=(), pages=(), psi=()):
    """A CrawlData built without a DB session: only the attributes digest(),
    find_page() and packed_chat_json() read are set, sorted the way __init__
    sorts them (category, then priority)."""
    d = chat.CrawlData.__new__(chat.CrawlData)
    d.site = SimpleNamespace(domain="example.com")
    d.id = 1
    d.crawl = SimpleNamespace(stats={"health": 70}, status="done")
    d.pages = list(pages)
    d.html = [p for p in d.pages if p.status == 200]
    d.issues = sorted(issues, key=lambda i: (chat.CATEGORY_ORDER.get(i.category, 9), -(i.priority or 0)))
    d.causes = list(causes)
    d.psi = list(psi)
    d.sitemap = set()
    d.by_url = {p.url: p for p in d.pages}
    return d


def test_small_digest_is_untouched():
    d = _data([_issue(1, "Critical", 9)], pages=[_page("https://example.com/")])
    packed = chat.packed_chat_json(d)
    assert packed == json.dumps(d.digest(), default=str)
    assert "truncation" not in json.loads(packed)


def test_over_budget_digest_parses_and_fits_budget():
    issues = [_issue(n, pad=30) for n in range(40)]
    d = _data(issues, causes=[_cause(n) for n in range(4)],
              pages=[_page("https://example.com/")])
    packed = chat.packed_chat_json(d, budget=2000)
    parsed = json.loads(packed)  # must parse: no mid-string slice
    assert len(packed) <= 2000
    assert parsed["urls_crawled"] == 1
    assert parsed["health_score"] == 70


def test_dropped_entries_are_named():
    issues = [_issue(n, pad=30) for n in range(40)]
    d = _data(issues, pages=[_page("https://example.com/")])
    parsed = json.loads(chat.packed_chat_json(d, budget=2000))
    note = parsed["truncation"]
    assert note["dropped_problems"] == len(issues) - len(parsed["problems"])
    assert note["dropped_problems"] > 0
    assert f"{note['dropped_problems']} of 40 problems" in note["note"]
    assert "Lowest-priority items were dropped first" in note["note"]


def test_priority_ordering_is_respected():
    critical = [_issue(n, "Critical", 9) for n in range(3)]
    low = [_issue(100 + n, "Nice to have", 1, pad=30) for n in range(30)]
    d = _data(critical + low, pages=[_page("https://example.com/")])
    parsed = json.loads(chat.packed_chat_json(d, budget=3000))
    kept = [p["title"] for p in parsed["problems"]]
    # Every critical problem survives, and the kept list is a prefix of the
    # priority-sorted issues: no low-priority entry jumps a dropped
    # higher-priority one.
    assert all(i.title in kept for i in critical)
    assert kept == [i.title for i in d.issues][:len(kept)]
    assert parsed["truncation"]["dropped_problems"] > 0


def test_ai_answer_sends_packed_digest(monkeypatch):
    issues = [_issue(n, pad=30) for n in range(40)]
    d = _data(issues, pages=[_page("https://example.com/")])
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    monkeypatch.setattr(chat, "CHAT_DIGEST_BUDGET", 2000)
    seen = {}

    def post(url, body):
        seen.update(body=body)
        return {"choices": [{"message": {"content": "Answer from data"}}]}

    out = chat.ai_answer(d, [chat.Msg(role="user", content="What should I fix first?")], post=post)
    assert out == "Answer from data"
    system = seen["body"]["messages"][0]["content"]
    assert "example.com" in system
    data_text = system.split("DATA (JSON):\n", 1)[1]
    parsed = json.loads(data_text)  # the packed digest the model actually got
    assert len(data_text) <= 2000
    assert parsed["truncation"]["dropped_problems"] > 0


def test_no_raw_slice_left_in_chat_digest():
    src = Path(chat.__file__).read_text()
    assert "[:60000]" not in src
    assert "packed_chat_json" in src
