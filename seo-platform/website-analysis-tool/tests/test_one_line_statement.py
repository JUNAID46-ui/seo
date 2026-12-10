"""One-line statement tests. The model is always faked: no key and no network are needed.

Covers the user complaint: asking for a one-line statement used to return a chunk of raw
data instead of a sentence the model thought up from the data. Statement mode must
return exactly one sentence — a data dump or a multi-sentence reply is retried once,
then reduced to the first sentence (or a deterministic one-liner when even that fails).
Normal questions must be unaffected.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review, chat  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


# ---------- fake chat crawl data ----------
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


def _fake_post(replies, calls):
    """Fake model transport: returns the next canned reply on each call."""
    def post(url, body):
        calls.append(body)
        content = replies[min(len(calls) - 1, len(replies) - 1)]
        return {"choices": [{"message": {"content": content}}]}
    return post


def _ask(monkeypatch, question, replies):
    d = _FakeChatData()
    calls = []
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    out = chat.ai_answer(d, [chat.Msg(role="user", content=question)],
                         post=_fake_post(replies, calls))
    return out, calls


# ---------- detection ----------
def test_statement_detection_english_and_roman_urdu():
    for q in ("Give me a one line statement of the audit",
              "one-line statement please",
              "aik line mein statement do",
              "ik line main batao",
              "ek line mein batao",
              "single line summary",
              "in one sentence, what is wrong with the site"):
        assert chat.is_statement_request(q), q
    for q in ("What should I fix first?",
              "give me a summary",
              "tell me about the statement page",
              "what is the health score"):
        assert not chat.is_statement_request(q), q


# ---------- chat: statement mode ----------
def test_statement_mode_data_dump_is_retried_then_one_sentence(monkeypatch):
    dump = '{"health_score": 72, "urls_crawled": 25, "issues": [{"key": "img-broken"}]}'
    good = "40 of the 94 images on packboxes.co.uk are broken, so product pages look unfinished."
    out, calls = _ask(monkeypatch, "Give me a one line statement", [dump, good])
    assert out == good
    assert len(calls) == 2  # the dump triggered one retry
    assert chat.classify_statement(out)[0] == "ok"
    assert "40" in out and "images" in out


def test_statement_mode_two_sentences_retried_then_first_sentence_only(monkeypatch):
    first = "The site has 40 broken images. Most of them are product photos."
    second = "The audit found 40 broken images across the site. Fixing them is the top priority."
    out, calls = _ask(monkeypatch, "one line statement please", [first, second])
    assert out == "The audit found 40 broken images across the site."
    assert len(calls) == 2
    assert chat.classify_statement(out)[0] == "ok"


def test_statement_mode_dump_twice_falls_back_to_deterministic_line(monkeypatch):
    dump = '{"health_score": 72, "urls_crawled": 25}'
    out, calls = _ask(monkeypatch, "aik line mein statement do", [dump, dump])
    assert len(calls) == 2
    assert out == chat.rule_one_line(_FakeChatData())
    assert "packboxes.co.uk" in out
    assert chat.classify_statement(out)[0] == "ok"


def test_normal_question_is_unaffected(monkeypatch):
    two = "Fix the broken images first. Then replace the foreign emails."
    out, calls = _ask(monkeypatch, "What should I fix first?", [two])
    assert out == two  # both sentences, no retry, no truncation
    assert len(calls) == 1


def test_rule_one_line_is_one_sentence():
    d = _FakeChatData()
    line = chat.rule_one_line(d)
    assert chat.classify_statement(line)[0] == "ok"
    assert "packboxes.co.uk" in line and "72/100" in line
    healthy = chat.rule_one_line(_FakeChatData(issues=0, causes=0))
    assert chat.classify_statement(healthy)[0] == "ok"
    assert "no problems were found" in healthy


def test_data_dump_detector():
    assert chat.looks_like_data_dump('{"health_score": 72, "urls_crawled": 25}')
    assert chat.looks_like_data_dump("health_score: 72\nurls_crawled: 25\nissues: 3")
    assert chat.looks_like_data_dump("| URL | Status |\n| /a/ | 404 |")
    assert not chat.looks_like_data_dump("40 of the 94 images are broken.")
    assert chat.enforce_one_sentence("First sentence. Second sentence.") == "First sentence."
    assert chat.enforce_one_sentence('{"a": 1}') is None


# ---------- chat endpoint: AI failure falls back to the one-liner ----------
@pytest.fixture
def chat_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="packboxes.co.uk", start_url="https://packboxes.co.uk/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={"health": 72})
    s.add(crawl)
    s.flush()
    s.add(Page(crawl_id=crawl.id, url="https://packboxes.co.uk/", status=200,
               content_type="text/html", response_ms=900, inlinks=12, indexable=True,
               title="PackBoxes"))
    s.add(Issue(crawl_id=crawl.id, key="img-broken", module="Images",
                title="40 images return an error or do not load (40 of 94 checked)",
                detail="40 of 94 unique images failed to load.", fix="Re-upload the missing files.",
                severity="high", impact=3, effort=2, confidence="Confirmed", source="check",
                pages=["https://packboxes.co.uk/"], priority=1.0, category="Critical"))
    s.commit()
    app = FastAPI()
    app.include_router(chat.router)
    app.dependency_overrides[chat.db] = lambda: s
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    return TestClient(app), crawl.id


def test_statement_endpoint_ai_failure_returns_one_line_rules_answer(chat_client, monkeypatch):
    c, crawl_id = chat_client

    def boom(url, **kw):
        raise RuntimeError("503 overloaded")

    monkeypatch.setattr(chat.httpx, "post", boom)
    r = c.post(f"/api/crawls/{crawl_id}/chat",
               json={"messages": [{"role": "user", "content": "Give me a one line statement"}]})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "rules"
    assert chat.classify_statement(body["answer"])[0] == "ok"
    assert "packboxes.co.uk" in body["answer"]


# ---------- review: summary and roadmap synthesis ----------
def _page(url, status=200, ms=500, inlinks=1, title="Page", images=None, nap=None):
    return SimpleNamespace(url=url, final_url=None, source="crawl", status=status,
                           content_type="text/html", response_ms=ms, inlinks=inlinks,
                           indexable=status == 200, index_reason=None, title=title,
                           images=images or [], nap=nap or {}, depth=0)


def _issue(key, title, pages, fix="Fix it.", detail="Detail.", evidence=None, category="Critical"):
    return SimpleNamespace(key=key, title=title, category=category, pages=pages,
                           confidence="Confirmed", fix=fix, detail=detail, evidence=evidence or {})


def _review_data():
    pages = [
        _page("https://packboxes.co.uk/", ms=900, inlinks=12, title="PackBoxes",
              images=[{"src": "https://packboxes.co.uk/a.jpg", "alt": None}]),
        _page("https://packboxes.co.uk/products/", ms=2400, inlinks=8, title="Products"),
        _page("https://packboxes.co.uk/gone/", status=404, ms=300, inlinks=5, title="Gone"),
    ]
    issues = [
        _issue("img-broken", "40 images return an error or do not load (40 of 94 checked)",
               ["https://packboxes.co.uk/"], fix="Re-upload the missing files.",
               detail="40 of 94 unique images failed to load.",
               evidence={"broken": 40, "checked": 94, "images": [{"Image": "https://packboxes.co.uk/a.jpg", "Problem": "HTTP 404", "Pages": 1}]}),
    ]
    d = SimpleNamespace(crawl=SimpleNamespace(status="done", stats={"health": 72}),
                        id=1, pages=pages, issues=issues, causes=[], psi=[])
    d.domain = "packboxes.co.uk"
    d.path = lambda url: urlsplit(url).path or "/"
    return d


_GOOD_FINDING = {
    "title": "Broken product images", "evidence_url": "https://packboxes.co.uk/",
    "evidence_fact": "40 of 94 images return 404",
    "business_impact": "Visitors see broken image icons and leave without enquiring.",
    "why_it_matters": "Product photos are how buyers judge a box supplier.",
    "fix": "Re-upload the 40 missing files to the same paths in the media library.",
    "priority": "critical",
}


def test_review_summary_json_fragment_is_regenerated_from_findings():
    d = _review_data()
    packed = ai_review.packed_json(d)
    raw = {"summary": '{"health_score": 72, "urls_crawled": 3, "issues": [{"key": "img-broken"}]}',
           "findings": [_GOOD_FINDING], "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, d, packed)
    assert "{" not in cleaned["summary"] and "}" not in cleaned["summary"]
    assert "Broken product images" in cleaned["summary"]
    assert "40 of 94 images return 404" in cleaned["summary"]
    assert len(cleaned["findings"]) == 1


def test_review_summary_verbatim_digest_chunk_is_regenerated():
    d = _review_data()
    packed = ai_review.packed_json(d)
    chunk = packed[100:220]  # a long verbatim slice of the digest JSON
    raw = {"summary": chunk, "findings": [_GOOD_FINDING], "roadmap": []}
    cleaned, _ = ai_review.validate_review(raw, d, packed)
    assert cleaned["summary"] != chunk
    assert "Broken product images" in cleaned["summary"]


def test_review_summary_prose_is_kept():
    d = _review_data()
    packed = ai_review.packed_json(d)
    prose = "The site is in decent shape, but **40 of 94 images are broken**, which hurts product pages most."
    raw = {"summary": prose, "findings": [_GOOD_FINDING], "roadmap": []}
    cleaned, _ = ai_review.validate_review(raw, d, packed)
    assert cleaned["summary"] == prose


def test_review_roadmap_fragment_step_is_dropped():
    d = _review_data()
    packed = ai_review.packed_json(d)
    raw = {"summary": "Fine summary.",
           "findings": [_GOOD_FINDING],
           "roadmap": [{"action": '{"key": "img-broken", "pages": 1}', "why_first": "x"},
                       {"action": "Re-upload the missing images", "why_first": "Visible on every product page"}]}
    cleaned, _ = ai_review.validate_review(raw, d, packed)
    assert [s["action"] for s in cleaned["roadmap"]] == ["Re-upload the missing images"]


def test_review_summary_regenerated_when_no_findings():
    d = _review_data()
    packed = ai_review.packed_json(d)
    raw = {"summary": '{"health_score": 72}', "findings": [], "roadmap": []}
    cleaned, _ = ai_review.validate_review(raw, d, packed)
    assert "{" not in cleaned["summary"]
    assert "nothing" in cleaned["summary"].lower()
