"""Main /pages endpoint: LIKE wildcards in `q` are literal (P3-02).

The `q` filter language (P2-07) routes every text match through
`_text_cond` / `_like_escape` in api/main.py, so `%`, `_` and the escape
character itself must match literally: searching for `%` must find only
rows that contain a literal `%`, never every row. These tests cover the
cases the P2-07 suite did not: a bare `%` / `_` search, wildcards in a
page *title* (not just the URL), a field-qualified search, `%` / `_`
combined with the `*` wildcard, a literal backslash, negation, and the
`schema` substring path. Tests use TestClient + in-memory SQLite (same
pattern as tests/test_pages_search.py); no live Postgres or crawl.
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
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

SALE_URL = "https://example.com/100%_sale/"
XSALE_URL = "https://example.com/100Xsale/"
DEAL_URL = "https://example.com/deal/"
PLAIN_URL = "https://example.com/plain/"
BS_URL = "https://example.com/bs/"
LOOKALIKE_URL = "https://example.com/lookalike/"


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
    s.add_all([
        # URL carries a literal % and _; the lookalike below has neither.
        Page(crawl_id=crawl.id, url=SALE_URL, status=200, title="Sale",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[]),
        Page(crawl_id=crawl.id, url=XSALE_URL, status=200, title="Sale X",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[]),
        # Title carries a literal % and _.
        Page(crawl_id=crawl.id, url=DEAL_URL, status=200, title="100%_off deal",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[]),
        Page(crawl_id=crawl.id, url=PLAIN_URL, status=200, title="Plain page",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[], schema_types=["FAQPage"]),
        # Title carries a literal backslash (the LIKE escape character).
        Page(crawl_id=crawl.id, url=BS_URL, status=200, title="back\\slash",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[]),
        # Lookalike title: unescaped, "100%_off" would match this too
        # ("100" + wildcard + any-char + "off"), so it proves the title
        # field path escapes rather than just the bare-word path.
        Page(crawl_id=crawl.id, url=LOOKALIKE_URL, status=200, title="100X off deal",
             depth=0, inlinks=0, indexable=True, word_count=1, response_ms=1,
             source="crawl", rendered=None, h1=[]),
    ])
    s.commit()
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s
    # Auth is covered by tests/test_api_auth.py; these endpoint tests
    # bypass the token dependency so they keep testing the endpoint.
    c.app.dependency_overrides[api_main.require_api_token] = lambda: None
    yield c, crawl.id
    # The token bypass is scoped to this test only: the app object is
    # shared, so a leaked override would disable auth for every later
    # test in the process (it broke test_linking_triggers.py).
    c.app.dependency_overrides.pop(api_main.require_api_token, None)


def _get(c, crawl_id, **params):
    r = c.get(f"/api/crawls/{crawl_id}/pages", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _urls(body):
    return sorted(row["url"] for row in body["rows"])


def test_bare_percent_matches_only_literal_percent(client):
    c, crawl_id = client
    body = _get(c, crawl_id, q="%")
    assert body["total"] == 2  # not all 6 rows
    assert _urls(body) == sorted([SALE_URL, DEAL_URL])


def test_bare_underscore_matches_only_literal_underscore(client):
    c, crawl_id = client
    body = _get(c, crawl_id, q="_")
    assert body["total"] == 2  # not all 6 rows
    assert _urls(body) == sorted([SALE_URL, DEAL_URL])


def test_bare_word_with_literal_wildcards(client):
    c, crawl_id = client
    assert _urls(_get(c, crawl_id, q="100%")) == sorted([SALE_URL, DEAL_URL])
    assert _urls(_get(c, crawl_id, q="100%_sale")) == [SALE_URL]
    assert _urls(_get(c, crawl_id, q="100%_off")) == [DEAL_URL]
    # The lookalike URL has no % or _: "100X" must not match "100%".
    assert _get(c, crawl_id, q="100%X")["total"] == 0


def test_field_searches_treat_wildcards_literally(client):
    c, crawl_id = client
    assert _urls(_get(c, crawl_id, q="title:100%_off")) == [DEAL_URL]
    assert _urls(_get(c, crawl_id, q="url:100%_sale")) == [SALE_URL]
    assert _urls(_get(c, crawl_id, q="url:100%")) == [SALE_URL]
    # Plain substring search still works alongside the escaping.
    assert _urls(_get(c, crawl_id, q="title:Sale")) == sorted([SALE_URL, XSALE_URL])


def test_star_wildcard_with_literal_percent_underscore(client):
    c, crawl_id = client
    # "*" stays a wildcard; the % / _ next to it stay literal.
    assert _urls(_get(c, crawl_id, q="title:100%*")) == [DEAL_URL]
    assert _urls(_get(c, crawl_id, q="title:*_off*")) == [DEAL_URL]
    assert _urls(_get(c, crawl_id, q="url:*100%*")) == [SALE_URL]
    # The lookalike title starts with "100X", so the * wildcard matches it;
    # the % in "100%*" above is what keeps that query to the literal row.
    assert _urls(_get(c, crawl_id, q="title:100X*")) == [LOOKALIKE_URL]


def test_backslash_escape_character_is_literal(client):
    c, crawl_id = client
    assert _urls(_get(c, crawl_id, q="back\\slash")) == [BS_URL]
    # Without the backslash the title does not contain "backslash".
    assert _get(c, crawl_id, q="backslash")["total"] == 0


def test_negated_percent_excludes_only_literal_percent_rows(client):
    c, crawl_id = client
    body = _get(c, crawl_id, q="-%")
    assert body["total"] == 4
    assert _urls(body) == sorted([XSALE_URL, PLAIN_URL, BS_URL, LOOKALIKE_URL])


def test_schema_substring_path_treats_percent_literally(client):
    c, crawl_id = client
    assert _urls(_get(c, crawl_id, q="schema:FAQPage")) == [PLAIN_URL]
    # Unescaped, "FAQ%" would match the FAQPage row too.
    assert _get(c, crawl_id, q="schema:FAQ%")["total"] == 0
