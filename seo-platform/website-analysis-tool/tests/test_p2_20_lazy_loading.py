"""P2-20: chat and AI review must not load every page of the crawl per request.

Before this fix ``CrawlData.__init__`` loaded all Pages + Issues + RootCauses
for every chat question and every review, so a 5,000-page crawl loaded
~5,000 rows before answering. Now construction loads only the crawl row and
its site; digests come from SQL aggregates and each question fetches only
the capped rows it needs.

The tests below assert on the loading behaviour itself, not just the answer:
a mapper ``load`` listener counts Page objects materialised from the DB
while a question is answered or a digest is built, on a synthetic 600-page
crawl. They also assert the lazy path gives exactly the same answers,
digests and review packs as the old in-memory path (built from the same
rows), so no chat intent, digest field or truncation behaviour changed.
Mocks only: in-memory SQLite, no key, no network, no live crawl.
"""
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review, chat  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, PsiResult, RootCause, Site, SitemapUrl  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

N_PAGES = 600
HOME = "https://example.com/"


def _page_spec(n):
    """Deterministic page n of the synthetic crawl (n == 0 is the homepage)."""
    url = HOME if n == 0 else f"https://example.com/p{n}/"
    if n > 0 and n % 50 == 0:
        status, reason = 404, "Not found"
    elif n > 0 and n % 70 == 0:
        status, reason = 301, "Redirect"
    elif n > 0 and n % 90 == 0:
        status, reason = 500, "Server error"
    else:
        status, reason = 200, None
    if n == 5:
        reason = "noindex"
    return {
        "url": url, "status": status, "indexable": status == 200 and n != 5,
        "index_reason": reason if status != 200 or n == 5 else None,
        "title": "Example Home" if n == 0 else ("Same Title" if n in (10, 11, 12) else
                                                 (None if n in (30, 31) else f"Page {n} title")),
        "meta_description": ("Same meta" if n in (20, 21) else
                             (None if n in (40, 41) else f"Meta description {n}")),
        "h1": ["Welcome to Example"] if n == 0 else ([] if n in (62, 63) else
                                                      (["A", "B"] if n == 64 else [f"Heading {n}"])),
        "response_ms": 5000 if n == 60 else 100 + (n % 50),
        "schema_types": (["Organization"] if n == 0 else (["Article"] if n == 71 else
                                                          (["INVALID_JSON"] if n == 72 else []))),
        "images": ([{"src": "https://example.com/a.jpg", "alt": None},
                    {"src": "https://example.com/b.jpg", "alt": "x"}] if n == 0 else
                   ([{"src": "https://example.com/c.jpg", "alt": None},
                     {"src": "https://example.com/d.jpg", "alt": None}] if n == 80 else
                    ([{"src": "https://example.com/e.jpg", "alt": None}] if n == 81 else []))),
        "inlinks": 50 if n == 0 else n % 7,
        "nap": ({"phones": ["01234 567890"], "emails": ["info@example.com"],
                 "cities": ["London"], "hours": ["Mon-Fri 9:00-17:00"]}
                if n in (0, 91) else {}),
    }


@pytest.fixture(scope="module")
def crawl_env():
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
    for n in range(N_PAGES):
        spec = _page_spec(n)
        s.add(Page(crawl_id=crawl.id, source="crawl", content_type="text/html",
                   response_ms=spec["response_ms"], inlinks=spec["inlinks"],
                   indexable=spec["indexable"], index_reason=spec["index_reason"],
                   title=spec["title"], meta_description=spec["meta_description"],
                   h1=spec["h1"], schema_types=spec["schema_types"],
                   images=spec["images"], nap=spec["nap"], depth=0,
                   word_count=100 + n, status=spec["status"], url=spec["url"]))
    s.add_all([
        SitemapUrl(crawl_id=crawl.id, url=HOME, sitemap=HOME + "sitemap.xml"),
        SitemapUrl(crawl_id=crawl.id, url="https://example.com/p9999/", sitemap=HOME + "sitemap.xml"),
    ] + [SitemapUrl(crawl_id=crawl.id, url=f"https://example.com/p{n}/", sitemap=HOME + "sitemap.xml")
         for n in range(1, 100)])
    s.add_all([
        Issue(crawl_id=crawl.id, key="img-broken", module="Images",
              title="40 images return an error or do not load (40 of 94 checked)",
              detail="40 of 94 unique images failed to load.", fix="Re-upload the missing files.",
              severity="high", impact=3, effort=2, confidence="Confirmed", source="check",
              pages=[HOME], evidence={"broken": 40, "checked": 94,
                                      "images": [{"Image": "https://example.com/a.jpg", "Problem": "HTTP 404", "Pages": 1}]},
              priority=90.0, category="Critical"),
        Issue(crawl_id=crawl.id, key="foreign-emails", module="Contact",
              title="2 email addresses belong to another business",
              detail="Foreign emails.", fix="Replace them with your own domain.",
              severity="medium", impact=2, effort=1, confidence="Likely", source="check",
              pages=[HOME], evidence={}, priority=50.0, category="Quick win"),
        Issue(crawl_id=crawl.id, key="duplicate-footer", module="Site quality",
              title="2 pages have more than one footer",
              detail="Duplicate footer.", fix="Keep one footer.",
              severity="low", impact=1, effort=1, confidence="Likely", source="check",
              pages=[HOME], evidence={}, priority=1.0, category="Nice to have"),
    ])
    s.add_all([
        RootCause(crawl_id=crawl.id, key="contact-wrong", title="Contact details are wrong",
                  summary="Emails and phones belong to someone else.", mechanism="m",
                  fix_steps=["Replace the foreign emails"], pages_affected=3,
                  impact=3, effort=1, confidence="Likely", rank=2.0),
        RootCause(crawl_id=crawl.id, key="images-broken", title="Images are broken",
                  summary="Product images fail to load.", mechanism="m",
                  fix_steps=["Re-upload the images"], pages_affected=1,
                  impact=3, effort=2, confidence="Confirmed", rank=1.0),
    ])
    s.add(PsiResult(crawl_id=crawl.id, url=HOME, strategy="mobile",
                    data={"url": HOME, "strategy": "mobile", "lab": {"score": 0.8, "metrics": {"lcp": 1.2}},
                          "field": {"overall": "good"}}))
    s.commit()

    # The old in-memory path, built from the same rows: every lazy-path
    # answer below must equal this object's answer exactly.
    load = make()
    pages = load.query(Page).filter(Page.crawl_id == crawl.id, Page.source != "external").order_by(Page.id).all()
    issues = load.query(Issue).filter(Issue.crawl_id == crawl.id).all()
    issues.sort(key=lambda i: (chat.CATEGORY_ORDER.get(i.category, 9), -(i.priority or 0)))
    causes = load.query(RootCause).filter(RootCause.crawl_id == crawl.id).order_by(RootCause.rank.desc()).all()
    psi = [r.data for r in load.query(PsiResult).filter(PsiResult.crawl_id == crawl.id).order_by(PsiResult.id).all()]
    sitemap = {u for (u,) in load.query(SitemapUrl.url).filter(SitemapUrl.crawl_id == crawl.id).all()}
    local = chat.CrawlData.__new__(chat.CrawlData)
    local.site = SimpleNamespace(domain="example.com", start_url=HOME)
    local.id = crawl.id
    local.crawl = SimpleNamespace(stats={"health": 72}, status="done")
    local.pages = pages
    local.html = [p for p in pages if p.status == 200 and "html" in (p.content_type or "html")]
    local.issues = issues
    local.causes = causes
    local.psi = psi
    local.sitemap = sitemap
    local.by_url = {p.url: p for p in pages}
    yield {"engine": engine, "make": make, "crawl_id": crawl.id, "local": local}


@contextmanager
def _count_page_loads():
    """Count Page ORM objects materialised from the DB inside the block."""
    counts = {"n": 0}

    def _on_load(target, context):
        counts["n"] += 1

    event.listen(Page, "load", _on_load)
    try:
        yield counts
    finally:
        event.remove(Page, "load", _on_load)


def _fresh_data(crawl_env):
    """A CrawlData on a fresh session, so no Page row is pre-cached in the
    identity map and every materialised row is counted."""
    return chat.CrawlData(crawl_env["make"](), crawl_env["crawl_id"])


def test_constructor_loads_no_page_rows(crawl_env):
    with _count_page_loads() as counts:
        d = _fresh_data(crawl_env)
    assert counts["n"] == 0
    assert d.domain == "example.com" and d.crawl.status == "done"


def test_legacy_pages_attribute_still_loads_on_direct_access(crawl_env):
    d = _fresh_data(crawl_env)
    assert len(d.pages) == N_PAGES  # escape hatch only; no chat/review path uses it


def test_digest_loads_no_page_rows_and_matches_local(crawl_env):
    local = crawl_env["local"]
    with _count_page_loads() as counts:
        dg = _fresh_data(crawl_env).digest()
    assert counts["n"] == 0
    assert dg == local.digest()
    assert dg["urls_crawled"] == N_PAGES
    assert dg["html_pages_200"] == 577
    assert dg["indexable"] == 576
    assert dg["status_classes"] == {"2xx": 577, "3xx": 7, "4xx": 11, "5xx": 5}
    assert dg["not_indexable_reasons"] == {"Not found": 11, "Redirect": 7, "Server error": 5, "noindex": 1}
    assert dg["in_sitemap"] == 101


# question -> max Page rows the lazy path may materialise to answer it
QUESTIONS = [
    ("which pages return 404", 10),
    ("any 5xx errors", 10),
    ("kitne redirects hain", 10),
    ("pages with missing titles", 10),
    ("duplicate titles", 24),
    ("pages with missing meta descriptions", 10),
    ("duplicate meta descriptions", 6),
    ("h1 problems", 0),
    ("which pages are not indexable and why", 8),
    ("slowest pages", 8),
    ("schema problems", 0),
    ("images without alt", 0),
    ("sitemap orphans", 0),
    ("what are the root causes", 0),
    ("what should I fix first", 0),
    ("give me an overview", 0),
    ("help", 0),
    ("pdf report", 0),
    ("what is the weather in Lahore", 0),
    ("explain the broken images issue", 0),
    ("tell me about /p10/", 1),
    ("tell me about /p10", 1),
    ("tell me about https://example.com/p10/", 1),
]


def test_chat_questions_load_bounded_page_rows_and_match_local(crawl_env):
    local = crawl_env["local"]
    for question, bound in QUESTIONS:
        with _count_page_loads() as counts:
            got = chat.rule_answer(_fresh_data(crawl_env), question)
        assert counts["n"] <= bound, f"{question!r} loaded {counts['n']} Page rows (bound {bound})"
        assert got == chat.rule_answer(local, question), question


def test_review_digest_loads_no_page_rows_and_matches_local(crawl_env):
    local = crawl_env["local"]
    with _count_page_loads() as counts:
        data = ai_review.pack_review_data(_fresh_data(crawl_env))
        packed = ai_review.packed_json(_fresh_data(crawl_env))
    assert counts["n"] == 0
    assert data == ai_review.pack_review_data(local)
    assert json.loads(packed) == data  # under budget: no truncation note
    assert "truncation" not in data
    assert data["urls_crawled"] == N_PAGES and data["issue_count"] == 3
    assert data["images"] == {"broken": 40, "checked": 94, "examples": ["https://example.com/a.jpg"]}
    assert data["page_titles"][0] == {"url": HOME, "title": "Example Home"}
    assert len(data["page_titles"]) == 15
    assert data["slowest_pages"][0] == {"url": "https://example.com/p60/", "response_ms": 5000}
    assert data["broken_pages"][0]["url"] == "https://example.com/p300/"
    assert data["nap_sample"]["phones"] == ["01234 567890"]
    assert data["nap_sample"]["emails"] == ["info@example.com"]
    assert data["nap_sample"]["cities"] == ["London"]
    assert data["hours_claims"] == [{"hours": "Mon-Fri 9:00-17:00", "pages": [HOME, "https://example.com/p91/"]}]


def test_packed_chat_json_matches_local_and_loads_no_page_rows(crawl_env):
    local = crawl_env["local"]
    with _count_page_loads() as counts:
        packed = chat.packed_chat_json(_fresh_data(crawl_env))
        packed_small = chat.packed_chat_json(_fresh_data(crawl_env), budget=700)
    assert counts["n"] == 0
    assert json.loads(packed) == json.loads(chat.packed_chat_json(local))
    assert json.loads(packed_small) == json.loads(chat.packed_chat_json(local, budget=700))
    assert len(packed_small) <= 700
    assert "truncation" in json.loads(packed_small)


def test_validate_review_grounding_loads_no_page_rows(crawl_env):
    d = _fresh_data(crawl_env)
    packed = ai_review.packed_json(d)
    raw = {"summary": "Fine summary.",
           "findings": [
               {"title": "Broken product images", "evidence_url": HOME,
                "evidence_fact": "40 of 94 images return 404",
                "business_impact": "Visitors leave.", "why_it_matters": "Photos sell boxes.",
                "fix": "Re-upload the missing files.", "priority": "critical"},
               {"title": "Invented problem", "evidence_url": "https://not-a-real-site.example/secret/",
                "evidence_fact": "made up", "business_impact": "x",
                "why_it_matters": "x", "fix": "x", "priority": "high"},
           ],
           "roadmap": []}
    with _count_page_loads() as counts:
        cleaned, dropped = ai_review.validate_review(raw, d, packed)
    assert counts["n"] == 0
    assert dropped == 1
    assert [f["title"] for f in cleaned["findings"]] == ["Broken product images"]


def test_rule_one_line_matches_local_and_loads_no_page_rows(crawl_env):
    local = crawl_env["local"]
    with _count_page_loads() as counts:
        line = chat.rule_one_line(_fresh_data(crawl_env))
    assert counts["n"] == 0
    assert line == chat.rule_one_line(local)
    assert chat.classify_statement(line)[0] == "ok"
