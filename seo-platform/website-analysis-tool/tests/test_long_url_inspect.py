"""Edge case 3: very long URLs (>2,704 bytes) — inspect_url + inlink counts.

Postgres btree cannot index values over ~2,704 bytes, so pages/links are
indexed on md5(url) (db/models.py, migration f3a8b2c7d1e5) and the queries
that filter on an exact URL also filter on md5(url): api/main.py
inspect_url and the inlink/outlink UPDATE in crawler/engine.py. This test
proves that application logic still works for a URL well over the limit
(a 3,031-byte search URL with a long query string), with links pointing
to it.

What this proves — and what it does not: the test DB is in-memory SQLite
(SKIP_DB_TESTS=1). SQLite has no md5() function and no md5 expression
index, so a Python md5() shim is registered on the SQLite connection and
the md5 expression indexes are dropped from the metadata before the
tables are created (same pattern as the other API tests). The test
therefore proves the application logic — the md5 filter plus the
exact-URL predicate, and the count SQL that uses both — not the Postgres
index itself. On Postgres the same queries use the md5 indexes; on
SQLite they scan, which is slower but returns the same rows.

Mocks / synthetic data only, never live crawls. No API keys.
"""
import hashlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

HOME = "https://example.com/"
ABOUT = "https://example.com/about/"
# 3,031 bytes — well over the ~2,704-byte Postgres btree limit.
LONG = "https://example.com/search/?q=" + "a" * 3000
# Same length, same 3,030-char prefix, differs only in the final char:
# the md5 filter alone would separate them, the exact-URL predicate is
# the collision safety net, and together they must never mix the two up.
LONG_NEAR_MISS = "https://example.com/search/?q=" + "a" * 2999 + "b"
UNKNOWN_LONG = "https://example.com/search/?q=" + "a" * 2999 + "c"

assert len(LONG.encode("utf-8")) > 2704
assert len(LONG_NEAR_MISS.encode("utf-8")) > 2704
assert len(LONG) == len(LONG_NEAR_MISS) == len(UNKNOWN_LONG)


def _md5(value):
    # SQLite shim for Postgres md5(text): hex digest of the UTF-8 bytes.
    if value is None:
        return None
    if isinstance(value, bytes):
        return hashlib.md5(value).hexdigest()
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def _make_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _funcs(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")
        dbapi_conn.create_function("md5", 1, _md5)

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _seed(s, inlinks_outlinks):
    """Pages + links for the long-URL crawl.

    inlinks_outlinks maps url -> (inlinks, outlinks) stored on the Page
    row, i.e. what the engine's count UPDATE would have written.
    """
    site = Site(domain="example.com", start_url=HOME)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.flush()
    pages = {
        HOME: Page(crawl_id=crawl.id, url=HOME, status=200, content_type="text/html",
                   title="Home", indexable=True, depth=0,
                   inlinks=inlinks_outlinks[HOME][0], outlinks=inlinks_outlinks[HOME][1],
                   found_from=None),
        ABOUT: Page(crawl_id=crawl.id, url=ABOUT, status=200, content_type="text/html",
                    title="About", indexable=True, depth=1,
                    inlinks=inlinks_outlinks[ABOUT][0], outlinks=inlinks_outlinks[ABOUT][1],
                    found_from=HOME),
        LONG: Page(crawl_id=crawl.id, url=LONG, status=200, content_type="text/html",
                   title="Search results", indexable=True, depth=1,
                   inlinks=inlinks_outlinks[LONG][0], outlinks=inlinks_outlinks[LONG][1],
                   found_from=HOME),
        LONG_NEAR_MISS: Page(crawl_id=crawl.id, url=LONG_NEAR_MISS, status=200,
                             content_type="text/html", title="Other search",
                             indexable=True, depth=1,
                             inlinks=inlinks_outlinks[LONG_NEAR_MISS][0],
                             outlinks=inlinks_outlinks[LONG_NEAR_MISS][1],
                             found_from=HOME),
    }
    s.add_all(pages.values())
    s.add_all([
        Link(crawl_id=crawl.id, from_url=HOME, to_url=LONG,
             anchor="long search", internal=True, nofollow=False, zone="main"),
        Link(crawl_id=crawl.id, from_url=ABOUT, to_url=LONG,
             anchor="see results", internal=True, nofollow=False, zone="main"),
        Link(crawl_id=crawl.id, from_url=LONG, to_url=HOME,
             anchor="home", internal=True, nofollow=False, zone="main"),
        Link(crawl_id=crawl.id, from_url=HOME, to_url=LONG_NEAR_MISS,
             anchor="other search", internal=True, nofollow=False, zone="main"),
        Link(crawl_id=crawl.id, from_url=HOME, to_url=ABOUT,
             anchor="about", internal=True, nofollow=False, zone="main"),
    ])
    s.commit()
    return crawl.id


@pytest.fixture
def client():
    s = _make_session()
    # Stored counts as the engine's UPDATE would have computed them.
    crawl_id = _seed(s, {HOME: (1, 3), ABOUT: (1, 1), LONG: (2, 1),
                         LONG_NEAR_MISS: (1, 0)})
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s
    # Auth is covered by tests/test_api_auth.py; these endpoint tests
    # bypass the token dependency so they keep testing the endpoint.
    # (This file used to rely on the same bypass leaking in from an
    # earlier suite; it now sets its own and cleans it up.)
    c.app.dependency_overrides[api_main.require_api_token] = lambda: None
    yield c, crawl_id
    # Scoped to this test only: the app object is shared, so a leaked
    # override would disable auth for every later test in the process.
    c.app.dependency_overrides.pop(api_main.require_api_token, None)


def test_inspect_url_long_url_returns_page_inlinks_outlinks(client):
    c, crawl_id = client
    r = c.get(f"/api/crawls/{crawl_id}/url", params={"u": LONG})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["page"]["url"] == LONG
    assert body["page"]["status"] == 200
    assert body["page"]["inlinks"] == 2
    assert body["page"]["outlinks"] == 1
    assert {l["from"] for l in body["inlinks"]} == {HOME, ABOUT}
    assert {l["anchor"] for l in body["inlinks"]} == {"long search", "see results"}
    assert [l["to"] for l in body["outlinks"]] == [HOME]
    assert body["outlinks"][0]["status"] == 200
    assert body["click_path"] == [HOME, LONG]


def test_inspect_url_near_miss_long_url_not_confused(client):
    # Two long URLs sharing a 3,030-char prefix must not leak each
    # other's links: the md5 filter + exact-URL predicate keep them apart.
    c, crawl_id = client
    r = c.get(f"/api/crawls/{crawl_id}/url", params={"u": LONG_NEAR_MISS})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["page"]["url"] == LONG_NEAR_MISS
    assert body["page"]["inlinks"] == 1
    assert [l["from"] for l in body["inlinks"]] == [HOME]
    assert body["outlinks"] == []


def test_inspect_url_unknown_long_url_404_not_500(client):
    c, crawl_id = client
    r = c.get(f"/api/crawls/{crawl_id}/url", params={"u": UNKNOWN_LONG})
    assert r.status_code == 404


def test_inlink_count_update_long_url():
    """The engine's count UPDATE derives the right counts for a
    >2,704-byte URL: DISTINCT from_url, self-links excluded from
    inlinks. Seeded with zero counts, duplicate + self links included
    so the DISTINCT / self-exclusion clauses are actually exercised.
    (SQLite rejects the Postgres "UPDATE pages p" alias, so the alias
    is dropped; predicates are unchanged — see below.)
    """
    s = _make_session()
    crawl_id = _seed(s, {HOME: (0, 0), ABOUT: (0, 0), LONG: (0, 0),
                         LONG_NEAR_MISS: (0, 0)})
    # A second, duplicate HOME -> LONG link (different anchor) and a
    # LONG -> LONG self-link: inlinks must still count 2 distinct
    # linkers (HOME, ABOUT), not 3 rows and not the self-link.
    s.add_all([
        Link(crawl_id=crawl_id, from_url=HOME, to_url=LONG,
             anchor="long search again", internal=True, nofollow=False, zone="footer"),
        Link(crawl_id=crawl_id, from_url=LONG, to_url=LONG,
             anchor="self", internal=True, nofollow=False, zone="main"),
    ])
    s.commit()
    # The engine's UPDATE from crawler/engine.py (save step), with one
    # dialect-only change: SQLite does not allow a table alias in UPDATE
    # ("UPDATE pages p SET" is Postgres-only), so the alias is dropped
    # and the outer table is referenced as pages. Every predicate is
    # unchanged: md5() on both sides so the Postgres md5 indexes are
    # used, exact-URL predicate alongside for md5-collision safety,
    # COUNT(DISTINCT from_url) and the self-link exclusion for inlinks.
    s.execute(text("""
            UPDATE pages SET
              inlinks = COALESCE((SELECT COUNT(DISTINCT l.from_url) FROM links l WHERE l.crawl_id = pages.crawl_id AND md5(l.to_url) = md5(pages.url) AND l.to_url = pages.url AND l.from_url <> pages.url), 0),
              outlinks = COALESCE((SELECT COUNT(*) FROM links l WHERE l.crawl_id = pages.crawl_id AND md5(l.from_url) = md5(pages.url) AND l.from_url = pages.url), 0)
            WHERE pages.crawl_id = :cid"""), {"cid": crawl_id})
    s.commit()
    s.expire_all()
    counts = {p.url: (p.inlinks, p.outlinks)
              for p in s.query(Page).filter(Page.crawl_id == crawl_id)}
    assert counts[LONG] == (2, 2)  # inlinks: HOME + ABOUT; outlinks: HOME + self
    assert counts[LONG_NEAR_MISS] == (1, 0)
    assert counts[HOME] == (1, 4)  # inlink from LONG; outlinks incl. duplicate
    assert counts[ABOUT] == (1, 1)
