"""P3-06: model-call timeouts are enforced, and the chat retry is bounded.

The timeouts were already configured (45 s chat, 90 s review) and passed to
httpx, but as scalars: httpx applies one scalar to every phase, so a slow
connect could eat the whole budget before the model started answering, and
the statement-mode retry doubled the chat worst case to 90 s with no total
budget. The model is always faked here: no key and no network are needed.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review, chat  # noqa: E402


# ---------- fake chat crawl data (same shape as test_one_line_statement) ----------
class _FakeChatData:
    def __init__(self, issues=1, causes=1):
        self.domain = "packboxes.co.uk"
        self.issues = [SimpleNamespace(title="40 images return an error or do not load")] * issues
        self.causes = [SimpleNamespace(title="Contact details are wrong")] * causes

    def digest(self):
        return {"health_score": 72, "urls_crawled": 25, "indexable": 24,
                "issues": len(self.issues)}

    def find_page(self, q):
        return None


def _fake_http(monkeypatch, module, content, seen):
    """Stand in for httpx.post: capture the timeout, return canned content."""
    def fake_post(url, json, headers, timeout):
        seen["timeout"] = timeout
        seen.setdefault("calls", []).append(url)
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                               json=lambda: {"choices": [{"message": {"content": content}}]})
    monkeypatch.setattr(module.httpx, "post", fake_post)


def test_call_model_passes_bounded_timeout_to_httpx(monkeypatch):
    seen = {}
    _fake_http(monkeypatch, chat, "ok", seen)
    assert chat._call_model("http://x/chat/completions", {"model": "m"}) == "ok"
    t = seen["timeout"]
    assert isinstance(t, httpx.Timeout)
    assert t.read == 45  # the model-generating read keeps the 45 s budget
    assert t.connect == 10  # a slow connect cannot eat the whole budget
    assert t.write == 45 and t.pool == 45


def test_call_model_timeout_parameter_is_honoured(monkeypatch):
    seen = {}
    _fake_http(monkeypatch, chat, "ok", seen)
    assert chat._call_model("http://x/chat/completions", {"model": "m"}, timeout=12) == "ok"
    assert seen["timeout"].read == 12
    assert seen["timeout"].connect == 10


def test_call_review_model_passes_bounded_timeout_to_httpx(monkeypatch):
    seen = {}
    _fake_http(monkeypatch, ai_review, '{"summary": "s", "findings": [], "roadmap": []}', seen)
    out = ai_review.call_review_model("{}", "packboxes.co.uk", 1)
    assert out == {"summary": "s", "findings": [], "roadmap": []}
    t = seen["timeout"]
    assert isinstance(t, httpx.Timeout)
    assert t.read == 90  # the review's 90 s budget, unchanged
    assert t.connect == 10


# ---------- retry budget ----------
def test_retry_timeout_is_the_remainder_of_the_total_budget():
    assert chat._retry_timeout(0) == 45  # full budget left: a full call
    assert chat._retry_timeout(20) == 40  # 40 s left of the 60 s total
    assert chat._retry_timeout(55) == 5  # the minimum worth calling with
    assert chat._retry_timeout(56) is None  # under 5 s left: skip the retry
    assert chat._retry_timeout(100) is None


def _ask(monkeypatch, replies, clock):
    """One statement-mode question with a canned model and a canned clock."""
    calls = []

    def post(url, body):
        calls.append(body)
        return {"choices": [{"message": {"content": replies[min(len(calls) - 1, len(replies) - 1)]}}]}

    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    monkeypatch.setattr(chat, "monotonic", lambda: clock.pop(0))
    out = chat.ai_answer(_FakeChatData(), [chat.Msg(role="user", content="Give me a one line statement")],
                         post=post)
    return out, calls


def test_statement_retry_skipped_when_budget_spent(monkeypatch):
    dump = '{"health_score": 72, "urls_crawled": 25}'
    out, calls = _ask(monkeypatch, [dump, dump], clock=[0.0, 56.0])
    assert len(calls) == 1  # the first call ate 56 s of the 60 s budget: under 5 s left, no retry
    assert out == chat.rule_one_line(_FakeChatData())  # deterministic fallback, not a dump


def test_statement_retry_runs_when_budget_remains(monkeypatch):
    dump = '{"health_score": 72, "urls_crawled": 25}'
    good = "40 of the 94 images on packboxes.co.uk are broken, so product pages look unfinished."
    out, calls = _ask(monkeypatch, [dump, good], clock=[0.0, 5.0])
    assert len(calls) == 2  # 55 s of budget left: the retry runs as before
    assert out == good
