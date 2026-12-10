"""Analysis chatbot tests, on synthetic in-memory SQLite rows (P2-18).

Before this fix the DB tests used the newest finished crawl in the local
Postgres and skipped when there was none (5 of 6 tests skipped here), so the
rules engine — the fallback path users actually hit when the model is down —
had no runnable unit tests in this environment. The fixture below seeds one
small crawl in SQLite, like test_ai_review_api.py does, and every test runs
against a fresh CrawlData on a live session, so rule_answer takes the real
lazy DB path (_rule_answer_db), not the in-memory fallback. The model is
always faked: no key and no network are needed. fastapi is present in the
loop venv, so no test needs isolating from it.
"""
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import chat  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, RootCause, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

HOME = "https://example.com/"
PRODUCTS = "https://example.com/products/"
OLD = "https://example.com/old-page/"
GONE = "https://example.com/gone/"
PRIVATE = "https://example.com/private/"


@pytest.fixture(scope="module")
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine, expire_on_commit=False)
    s = make()
    site = Site(domain="example.com", start_url=HOME)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={"health": 72})
    s.add(crawl)
    s.flush()
    # 2 of 5 indexable; one redirect, one 404, one noindex.
    s.add_all([
        Page(crawl_id=crawl.id, source="crawl", url=HOME, status=200,
             content_type="text/html", response_ms=120, inlinks=5, indexable=True,
             title="Example Home", meta_description="Example meta", h1=["Welcome"],
             word_count=200, depth=0, schema_types=["Organization"],
             images=[{"src": "https://example.com/a.jpg", "alt": None}]),
        Page(crawl_id=crawl.id, source="crawl", url=PRODUCTS, status=200,
             content_type="text/html", response_ms=2400, inlinks=8, indexable=True,
             title="Products", meta_description="Our products", h1=["Products"],
             word_count=150, depth=1, images=[]),
        Page(crawl_id=crawl.id, source="crawl", url=OLD, status=301,
             final_url=PRODUCTS, content_type="text/html", response_ms=90,
             inlinks=2, indexable=False, index_reason="Redirect",
             title="Old page", word_count=0, depth=1),
        Page(crawl_id=crawl.id, source="crawl", url=GONE, status=404,
             content_type="text/html", response_ms=300, inlinks=5, indexable=False,
             index_reason="Not found", title="Gone", word_count=0, depth=1),
        Page(crawl_id=crawl.id, source="crawl", url=PRIVATE, status=200,
             content_type="text/html", response_ms=110, inlinks=0, indexable=False,
             index_reason="noindex", title="Private", h1=["Private"],
             word_count=50, depth=1),
    ])
    s.add_all([
        Issue(crawl_id=crawl.id, key="img-broken", module="Images",
              title="2 images return an error or do not load (2 of 10 checked)",
              detail="2 of 10 unique images failed to load.",
              fix="Re-upload the missing files.",
              severity="high", impact=3, effort=2, confidence="Confirmed",
              source="check", pages=[HOME],
              evidence={"broken": 2, "checked": 10,
                        "images": [{"Image": "https://example.com/broken.jpg",
                                    "Problem": "HTTP 404", "Pages": 1}]},
              priority=90.0, category="Critical"),
        Issue(crawl_id=crawl.id, key="missing-title", module="On-page",
              title="1 HTML page has no title",
              detail="A page with no title shows the URL in search results.",
              fix="Write a unique title for the page.",
              severity="medium", impact=2, effort=1, confidence="Likely",
              source="check", pages=[OLD], evidence={},
              priority=20.0, category="Quick win"),
    ])
    s.add(RootCause(crawl_id=crawl.id, key="broken-media",
                    title="Broken images and missing titles",
                    summary="Media files deleted during a migration were never re-uploaded.",
                    mechanism="Missing files return 404.",
                    fix_steps=["Re-upload the missing images",
                               "Write titles for the untitled pages"],
                    evidence=[], issue_keys=["img-broken", "missing-title"],
                    pages_affected=2, impact=3, effort=2,
                    confidence="Likely", rank=1.0))
    s.commit()
    yield {"make": make, "crawl_id": crawl.id}


@pytest.fixture
def data(env):
    """A fresh session + CrawlData per test (the old tests closed the session)."""
    s = env["make"]()
    d = chat.CrawlData(s, env["crawl_id"])
    yield s, d
    s.close()


def test_rule_answers_use_real_rows(data):
    s, d = data
    ans, _ = chat.rule_answer(d, "which pages are not indexable and why")
    indexable = sum(1 for p in d.pages if p.indexable)
    assert f"{indexable} of {len(d.pages)} URLs are indexable" in ans
    ans, _ = chat.rule_answer(d, "kitne redirects hain")
    redirects = [p for p in d.pages if p.status and 300 <= p.status < 400]
    assert (f"{len(redirects)} redirecting URLs" in ans) if redirects else ("No redirects" in ans)


def test_url_question_returns_that_page(data):
    s, d = data
    page = next(p for p in d.pages if p.status == 200)
    ans, sources = chat.rule_answer(d, f"tell me about {d.path(page.url)}")
    assert sources == [page.url] and d.path(page.url) in ans


def test_unknown_question_does_not_invent(data):
    s, d = data
    ans, sources = chat.rule_answer(d, "what is the weather in Lahore")
    assert "could not match" in ans and sources == []


def test_ai_path_sends_crawl_data_and_reads_message_content(data, monkeypatch):
    s, d = data
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")
    seen = {}

    def post(url, body):
        seen.update(url=url, body=body)
        return {"choices": [{"message": {"content": "Answer from data"}}]}

    out = chat.ai_answer(d, [chat.Msg(role="user", content="What should I fix first?")], post=post)
    assert out == "Answer from data"
    assert seen["url"].endswith("/chat/completions")
    system = seen["body"]["messages"][0]["content"]
    assert d.domain in system and "Never invent" in system


def test_ai_failure_returns_none_so_rules_take_over(data, monkeypatch):
    s, d = data
    monkeypatch.setattr(chat.settings, "ai_api_key", "k")

    def boom(url, body):
        raise RuntimeError("provider down")

    assert chat.ai_answer(d, [chat.Msg(role="user", content="x")], post=boom) is None
    monkeypatch.setattr(chat.settings, "ai_api_key", "")
    assert chat.ai_answer(d, [chat.Msg(role="user", content="x")], post=boom) is None


def test_broken_images_intent_lists_broken_urls(data):
    """P2-10 intent on the same fixture: the broken-image question must reach
    the img-broken issue (with its evidence rows), not the alt intent."""
    s, d = data
    ans, sources = chat.rule_answer(d, "which images are broken?")
    assert "https://example.com/broken.jpg" in ans
    assert "no alt attribute" not in ans
    assert sources == [HOME]


def test_pdf_question_offers_report_links():
    class D:  # actions only need the crawl id
        id = 7
    acts = chat.actions_for(D(), "PDF report chahiye")
    assert {a["href"] for a in acts} == {"/api/crawls/7/report.pdf", "/api/crawls/7/report-designed.pdf"}
