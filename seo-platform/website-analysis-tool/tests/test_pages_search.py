"""Main /pages endpoint: server-side search + pagination (P2-07).

The dashboard used to fetch every page of a crawl (`limit=5000`) and filter
client-side. The endpoint now speaks the dashboard's URL-grid filter
language (dashboard/components/query.js `compile`) in SQL, and returns the
{"rows", "total", "limit", "offset"} envelope already used by the spider
/pages endpoint (P2-05), so the Urls view can page one screen at a time.
Row shape is unchanged. Tests use TestClient + in-memory SQLite (same
pattern as tests/test_spider_pagination.py); no live Postgres or crawl.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site, Template  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

N = 250  # loop pages; plus 2 special pages below, so 252 rows in total


def _status(i):
    if i % 25 == 0:
        return 500
    if i % 10 == 0:
        return 404
    return 200


def _title(i):
    return {3: "Alpha", 4: "Alpha Beta", 5: "Beta Gamma", 6: None}.get(i, f"Page {i}")


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.flush()
    t_blog = Template(crawl_id=crawl.id, name="Blog post", pattern="/blog/*",
                      page_count=84, sample_url="https://example.com/p0/")
    t_prod = Template(crawl_id=crawl.id, name="Product", pattern="/product/*",
                      page_count=83, sample_url="https://example.com/p1/")
    s.add_all([t_blog, t_prod])
    s.flush()
    rows = []
    for i in range(N):
        st = _status(i)
        indexable = st == 200 and i % 7 != 0
        rows.append(Page(
            crawl_id=crawl.id, url=f"https://example.com/p{i}/", status=st,
            content_type="text/html", response_ms=100 + i, bytes=i * 1000,
            depth=i % 6, title=_title(i), meta_description="m" * (i % 50),
            h1=["H1"] if i % 2 == 0 else ["H1", "H2"],
            canonical=None if i % 11 == 0 else (f"https://example.com/p{i}/" if i % 2 == 0
                                                 else "https://example.com/other/"),
            meta_robots="noindex" if (st == 200 and i % 7 == 0) else None,
            indexable=indexable,
            index_reason=None if indexable else ("noindex" if st == 200 else f"HTTP {st}"),
            word_count=100 + i, schema_types=["FAQPage"] if i % 4 == 0 else (["Article"] if i % 4 == 1 else []),
            rendered={"words": 1000 + i} if i % 5 == 0 else None,
            source="sitemap" if i % 9 == 0 else "crawl",
            template_id=t_blog.id if i % 3 == 0 else (t_prod.id if i % 3 == 1 else None),
            inlinks=i, outlinks=i % 3, found_from="https://example.com/"))
    # Two near-identical URLs that differ only in LIKE wildcards: a search
    # for the literal "%_sale" must match only the first.
    rows.append(Page(crawl_id=crawl.id, url="https://example.com/100%_sale/", status=200,
                     title="Sale", depth=0, inlinks=0, indexable=True, word_count=1,
                     response_ms=1, source="crawl", rendered=None, h1=[]))
    rows.append(Page(crawl_id=crawl.id, url="https://example.com/100Xsale/", status=200,
                     title="Sale X", depth=0, inlinks=0, indexable=True, word_count=1,
                     response_ms=1, source="crawl", rendered=None, h1=[]))
    s.add_all(rows)
    issue = Issue(crawl_id=crawl.id, key="test-issue", module="On-page", title="Test issue",
                  detail="d", fix="f", severity="low", impact=1, effort=1, confidence="Likely",
                  source="rules", priority=1.0, category="Nice to have",
                  pages=["https://example.com/p1/", "https://example.com/p2/",
                         "https://example.com/not-crawled/"])
    s.add(issue)
    s.flush()
    other = Crawl(site_id=site.id, status="done", stats={})
    s.add(other)
    s.flush()
    foreign = Issue(crawl_id=other.id, key="foreign", module="On-page", title="Foreign",
                    detail="d", fix="f", severity="low", impact=1, effort=1, confidence="Likely",
                    source="rules", priority=1.0, category="Nice to have", pages=[])
    s.add(foreign)
    s.commit()
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s
    # Auth is covered by tests/test_api_auth.py; these endpoint tests
    # bypass the token dependency so they keep testing the endpoint.
    c.app.dependency_overrides[api_main.require_api_token] = lambda: None
    yield c, crawl.id, issue.id, foreign.id
    # The token bypass is scoped to this test only: the app object is
    # shared, so a leaked override would disable auth for every later
    # test in the process (it broke test_linking_triggers.py).
    c.app.dependency_overrides.pop(api_main.require_api_token, None)


def _get(c, crawl_id, **params):
    r = c.get(f"/api/crawls/{crawl_id}/pages", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _urls(body):
    return [row["url"] for row in body["rows"]]


def test_default_limit_and_total(client):
    c, crawl_id, _, _ = client
    body = _get(c, crawl_id)
    assert body["limit"] == 200 and body["offset"] == 0
    assert body["total"] == N + 2  # 252 rows, not all of them shipped
    assert len(body["rows"]) == 200


def test_limit_offset_slice_correctly(client):
    c, crawl_id, _, _ = client
    first = _get(c, crawl_id, limit=100, offset=0)
    mid = _get(c, crawl_id, limit=100, offset=100)
    last = _get(c, crawl_id, limit=100, offset=200)
    assert len(last["rows"]) == 52
    assert {r["url"] for r in first["rows"]} & {r["url"] for r in mid["rows"]} == set()
    assert {r["url"] for r in first["rows"]} | {r["url"] for r in mid["rows"]} | {r["url"] for r in last["rows"]} == \
        {f"https://example.com/p{i}/" for i in range(N)} | {"https://example.com/100%_sale/", "https://example.com/100Xsale/"}


def test_offset_beyond_total_returns_empty(client):
    c, crawl_id, _, _ = client
    body = _get(c, crawl_id, limit=100, offset=300)
    assert body["total"] == N + 2 and body["rows"] == []


def test_row_shape_unchanged(client):
    c, crawl_id, _, _ = client
    row = _get(c, crawl_id, limit=1)["rows"][0]
    # Default order is depth, then inlinks desc: p246 (depth 0, 246 inlinks).
    assert row["url"] == "https://example.com/p246/"
    assert row["status"] == 200 and row["title"] == "Page 246"
    assert row["title_len"] == 8 and row["indexable"] is True
    assert row["canonical"] == "self" and row["template"] == "Blog post"


def test_bare_word_searches_url_or_title(client):
    c, crawl_id, _, _ = client
    assert _urls(_get(c, crawl_id, q="/p42/")) == ["https://example.com/p42/"]
    assert _urls(_get(c, crawl_id, q="Alpha")) == ["https://example.com/p3/", "https://example.com/p4/"]
    assert _get(c, crawl_id, q="nosuchword")["total"] == 0


def test_status_classes_and_comparisons(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, q="status:4xx")["total"] == 20
    assert _get(c, crawl_id, q="status:5xx")["total"] == 10
    assert _get(c, crawl_id, q="status:200")["total"] == 222
    assert _get(c, crawl_id, q="status:>=400")["total"] == 30
    assert _get(c, crawl_id, q="status:404 depth:>3")["total"] == 7
    assert _get(c, crawl_id, q="status:error")["total"] == 0


def test_indexable_and_reason(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, q="indexable:no")["total"] == 61
    assert _get(c, crawl_id, q="status:200 indexable:no")["total"] == 31
    assert _get(c, crawl_id, q="indexable:yes")["total"] == 191
    assert _get(c, crawl_id, q="reason:noindex")["total"] == 31
    assert _get(c, crawl_id, q='reason:"HTTP 404"')["total"] == 20
    assert _get(c, crawl_id, q="robots:noindex")["total"] == 31


def test_numeric_fields(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, q="depth:>3")["total"] == 82
    assert _get(c, crawl_id, q="depth:0")["total"] == 44
    assert _get(c, crawl_id, q="inlinks:>=240")["total"] == 10
    assert _get(c, crawl_id, q="inlinks:100..110")["total"] == 11
    assert _get(c, crawl_id, q="words:100..200")["total"] == 101
    assert _get(c, crawl_id, q="ms:>=300")["total"] == 50
    assert _get(c, crawl_id, q="bytes:>=100000")["total"] == 150
    assert _get(c, crawl_id, q="outlinks:2")["total"] == 83
    assert _get(c, crawl_id, q="titlelen:6")["total"] == 7
    assert _get(c, crawl_id, q="titlelen:0")["total"] == 1
    assert _get(c, crawl_id, q="metalen:0")["total"] == 7
    assert _get(c, crawl_id, q="h1:2")["total"] == 125
    assert _get(c, crawl_id, q="h1:1")["total"] == 125
    assert _get(c, crawl_id, q="jswords:>1000")["total"] == 49
    assert _get(c, crawl_id, q="jswords:1000")["total"] == 1


def test_text_fields_and_wildcards(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, q="template:Blog")["total"] == 84
    assert _get(c, crawl_id, q='template:"Blog post"')["total"] == 84
    assert _get(c, crawl_id, q="source:sitemap")["total"] == 28
    assert _get(c, crawl_id, q="schema:FAQPage")["total"] == 63
    assert _get(c, crawl_id, q="schema:Article")["total"] == 63
    assert _get(c, crawl_id, q="canonical:self")["total"] == 113
    assert _get(c, crawl_id, q="canonical:none")["total"] == 25
    assert _get(c, crawl_id, q="canonical:other")["total"] == 114
    # Wildcards anchor like the dashboard: title:Alpha* starts with Alpha,
    # title:*Beta ends with Beta, title:Beta is a substring match.
    assert _get(c, crawl_id, q="title:Alpha*")["total"] == 2
    assert _get(c, crawl_id, q="title:*Beta")["total"] == 1
    assert _get(c, crawl_id, q="title:Beta*")["total"] == 1
    assert _get(c, crawl_id, q="title:Beta")["total"] == 2


def test_negation_includes_rows_with_no_value(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, q="-source:sitemap")["total"] == 224
    assert _get(c, crawl_id, q="-status:200")["total"] == 30
    # The NULL-title row has no title to match, so -title:Page keeps it:
    # Alpha, Alpha Beta, Beta Gamma, the untitled page, Sale, Sale X.
    assert _get(c, crawl_id, q="-title:Page")["total"] == 6


def test_like_wildcards_in_search_are_literal(client):
    c, crawl_id, _, _ = client
    assert _urls(_get(c, crawl_id, q="100%_sale")) == ["https://example.com/100%_sale/"]


def test_invalid_queries_are_400(client):
    c, crawl_id, _, _ = client
    for bad in ("bogus:1", "depth:abc", "indexable:maybe", "status:banana"):
        r = c.get(f"/api/crawls/{crawl_id}/pages", params={"q": bad})
        assert r.status_code == 400, (bad, r.text)


def test_sorting(client):
    c, crawl_id, _, _ = client
    assert _get(c, crawl_id, limit=1, sort="status", dir="desc")["rows"][0]["status"] == 500
    assert _urls(_get(c, crawl_id, limit=3, sort="url", dir="asc")) == [
        "https://example.com/100%_sale/", "https://example.com/100Xsale/", "https://example.com/p0/"]
    assert _get(c, crawl_id, limit=1, sort="depth", dir="desc")["rows"][0]["depth"] == 5
    assert _get(c, crawl_id, limit=1, sort="title_len", dir="asc")["rows"][0]["title_len"] == 0
    # Round 47: an unknown sort key is a 400 naming the allowed keys, not
    # a silent fall back to the default depth/inlinks order.
    r = c.get(f"/api/crawls/{crawl_id}/pages", params={"sort": "nonsense"})
    assert r.status_code == 400, r.text
    assert "nonsense" in r.json()["detail"] and "title_len" in r.json()["detail"]


def test_issue_id_limits_to_issue_pages(client):
    c, crawl_id, issue_id, foreign_id = client
    body = _get(c, crawl_id, issue_id=issue_id, limit=5000)
    assert body["total"] == 2
    assert _urls(body) == ["https://example.com/p1/", "https://example.com/p2/"]
    assert c.get(f"/api/crawls/{crawl_id}/pages", params={"issue_id": 9999}).status_code == 404
    assert c.get(f"/api/crawls/{crawl_id}/pages", params={"issue_id": foreign_id}).status_code == 404


def test_missing_crawl_404(client):
    c, _, _, _ = client
    assert c.get("/api/crawls/9999/pages").status_code == 404


def test_summary_overview_aggregates(client):
    c, crawl_id, _, _ = client
    r = c.get(f"/api/crawls/{crawl_id}")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["totals"]["pages"] == N + 2
    assert s["totals"]["crawled"] == 224
    assert s["overview"]["status_classes"] == {"2": 222, "3": 0, "4": 20, "5": 10}
    assert s["overview"]["max_depth"] == 5
    assert s["overview"]["depth_hist"] == [44, 42, 42, 42, 41, 41]
    assert s["overview"]["median_ms"] == 224
    assert [list(x) for x in s["overview"]["non_indexable"]] == [["noindex", 31], ["Error status", 30]]
