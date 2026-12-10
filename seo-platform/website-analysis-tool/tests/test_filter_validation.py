"""Tests for round 47: dashboard API filter validation.

The flagged question: when a caller passes an UNKNOWN filter value to a
list endpoint, does the API silently return an empty list — which looks
like "no results" and hides a typo or a stale dashboard option — instead
of a clear error? Verified before the fix with a throwaway probe:

- GET /issues?category=Critcal -> 200, [] (typo hidden)
- GET /issues?module=On-pag -> 200, [] (typo hidden)
- GET /issues?module=Security -> 200, [] (real module, just none in this crawl)
- GET /pages?sort=bogus -> 200, default order (silently ignored)
- GET /pages?sort=title&dir=sideways -> 200, treated as asc (silently ignored)
- GET /pages?q=bogusfield:x -> 400 already (safe; pinned in test_pages_search)

Now unknown values are a 400 naming the parameter and the allowed
values. Matching is case-insensitive and ignores surrounding
whitespace, so "critical" still filters as "Critical".

- category: closed set of four, the only values score() ever assigns
  (scoring/priority.py CATEGORY_ORDER).
- module: open set (each check names its own), so the allowed values
  are the modules this crawl actually has; a module with no issues in
  this crawl is a 400 naming what exists. A crawl with no issues at
  all has no modules, so the filter is left alone and returns [].
- sort: the 21 grid column keys in api.main.PAGE_SORT_KEYS; dir: asc/desc.

The dashboard needs no change: it calls /issues with no query params
and passes only COLSETS keys with dir asc/desc (CrawlView.js).

Endpoint tests use TestClient + in-memory SQLite (same pattern as
test_site_crawls_list.py). No live Postgres, Celery or crawl.
"""
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402
from scoring.priority import CATEGORY_ORDER  # noqa: E402

# SQLite has no md5() function: drop the md5 expression indexes before
# create_all, same guard as test_crawl_delete.py.
for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

ALL_CATEGORIES = tuple(CATEGORY_ORDER)
MODULES_IN_CRAWL = ("On-page", "Opportunity", "Schema")


def _issue(crawl_id, key, module, category, priority=1.0):
    return Issue(crawl_id=crawl_id, key=key, module=module, title=f"Issue {key}",
                 detail="d", fix="f", severity="low", impact=1, effort=1,
                 confidence="Confirmed", source="Crawler", pages=[],
                 templates={}, evidence={}, priority=priority, category=category)


@pytest.fixture
def api_client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    site = Site(domain="example.com", start_url="https://example.com/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={}, progress=[])
    empty = Crawl(site_id=site.id, status="done", stats={}, progress=[])
    s.add_all([crawl, empty])
    s.flush()
    # One issue per category; On-page appears twice, the others once.
    s.add_all([
        _issue(crawl.id, "k-critical", "On-page", "Critical", priority=90.0),
        _issue(crawl.id, "k-quick", "Schema", "Quick win", priority=50.0),
        _issue(crawl.id, "k-strategic", "On-page", "Strategic", priority=20.0),
        _issue(crawl.id, "k-nice", "Opportunity", "Nice to have", priority=1.0),
    ])
    # Three pages with distinct values on every sortable column.
    s.add_all([
        Page(crawl_id=crawl.id, url="https://example.com/a", status=200, source="crawl",
             depth=2, inlinks=1, outlinks=0, word_count=10, title="Apple",
             meta_description="m", h1=["H1"], schema_types=[], indexable=True,
             index_reason="ok", response_ms=50, bytes=100, found_from="",
             final_url=None, canonical="https://example.com/a"),
        Page(crawl_id=crawl.id, url="https://example.com/b", status=404, source="crawl",
             depth=0, inlinks=3, outlinks=1, word_count=30, title="Banana",
             meta_description="mm", h1=[], schema_types=["Article"], indexable=False,
             index_reason="HTTP 404", response_ms=10, bytes=300, found_from="",
             final_url=None, canonical=None),
        Page(crawl_id=crawl.id, url="https://example.com/c", status=500, source="crawl",
             depth=1, inlinks=2, outlinks=2, word_count=20, title="Cherry",
             meta_description="mmm", h1=["H1", "H2"], schema_types=[], indexable=False,
             index_reason="HTTP 500", response_ms=30, bytes=200, found_from="",
             final_url=None, canonical="https://example.com/other"),
    ])
    s.commit()
    app = FastAPI()
    app.add_api_route("/api/crawls/{crawl_id}/issues", api_main.issues, methods=["GET"])
    app.add_api_route("/api/crawls/{crawl_id}/pages", api_main.pages, methods=["GET"])
    app.dependency_overrides[api_main.db] = lambda: s
    return TestClient(app), s, {"crawl": crawl.id, "empty": empty.id}


def _issues(client, crawl_id, **params):
    return client.get(f"/api/crawls/{crawl_id}/issues", params=params)


def _pages(client, crawl_id, **params):
    return client.get(f"/api/crawls/{crawl_id}/pages", params=params)


# ---------------- issues: category ----------------

def test_unknown_category_is_400_naming_allowed_values(api_client):
    client, _s, ids = api_client
    for bad in ("Critcal", "bogus", "criticality"):
        r = _issues(client, ids["crawl"], category=bad)
        assert r.status_code == 400, (bad, r.text)
        detail = r.json()["detail"]
        assert bad in detail
        for allowed in ALL_CATEGORIES:
            assert allowed in detail, detail


@pytest.mark.parametrize("category,key", [
    ("Critical", "k-critical"), ("Quick win", "k-quick"),
    ("Strategic", "k-strategic"), ("Nice to have", "k-nice"),
])
def test_every_valid_category_accepted(api_client, category, key):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"], category=category)
    assert r.status_code == 200, r.text
    assert [i["key"] for i in r.json()] == [key]


def test_category_matching_is_case_insensitive_and_trims(api_client):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"], category="critical")
    assert r.status_code == 200 and [i["key"] for i in r.json()] == ["k-critical"]
    r = _issues(client, ids["crawl"], category="  Quick win ")
    assert r.status_code == 200 and [i["key"] for i in r.json()] == ["k-quick"]


# ---------------- issues: module ----------------

def test_unknown_module_is_400_naming_modules_in_this_crawl(api_client):
    client, _s, ids = api_client
    # A typo, and a real module that simply has no issues in this crawl:
    # both used to return 200 with an empty list.
    for bad in ("On-pag", "Security"):
        r = _issues(client, ids["crawl"], module=bad)
        assert r.status_code == 400, (bad, r.text)
        detail = r.json()["detail"]
        assert bad in detail
        for present in MODULES_IN_CRAWL:
            assert present in detail, detail


@pytest.mark.parametrize("module,keys", [
    ("On-page", ["k-critical", "k-strategic"]),
    ("Schema", ["k-quick"]),
    ("Opportunity", ["k-nice"]),
])
def test_every_module_in_this_crawl_accepted(api_client, module, keys):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"], module=module)
    assert r.status_code == 200, r.text
    assert [i["key"] for i in r.json()] == keys


def test_module_matching_is_case_insensitive(api_client):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"], module="on-page")
    assert r.status_code == 200 and [i["key"] for i in r.json()] == ["k-critical", "k-strategic"]


def test_module_filter_on_empty_crawl_returns_empty_not_400(api_client):
    # A crawl with no issues has no modules to validate against; the
    # filter is left alone and returns [] as before.
    client, _s, ids = api_client
    r = _issues(client, ids["empty"], module="On-page")
    assert r.status_code == 200 and r.json() == []


def test_category_and_module_combine(api_client):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"], category="Critical", module="On-page")
    assert r.status_code == 200 and [i["key"] for i in r.json()] == ["k-critical"]
    r = _issues(client, ids["crawl"], category="Critical", module="Schema")
    assert r.status_code == 200 and r.json() == []


def test_no_filters_returns_all_issues(api_client):
    client, _s, ids = api_client
    r = _issues(client, ids["crawl"])
    assert r.status_code == 200
    assert [i["key"] for i in r.json()] == ["k-critical", "k-quick", "k-strategic", "k-nice"]


# ---------------- pages: sort / dir ----------------

def test_unknown_sort_is_400_naming_allowed_keys(api_client):
    client, _s, ids = api_client
    r = _pages(client, ids["crawl"], sort="nonsense")
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "nonsense" in detail
    for key in ("url", "status", "title_len", "response_ms"):
        assert key in detail, detail


@pytest.mark.parametrize("key", sorted(api_main.PAGE_SORT_KEYS))
def test_every_valid_sort_key_accepted(api_client, key):
    client, _s, ids = api_client
    r = _pages(client, ids["crawl"], sort=key, limit=1)
    assert r.status_code == 200, (key, r.text)
    assert r.json()["total"] == 3


def test_sort_keys_stay_in_sync_with_sort_expr(api_client):
    # PAGE_SORT_KEYS is a literal beside _sort_expr; if a column is added
    # to one and not the other, this pins the drift.
    _client, s, _ids = api_client
    for key in api_main.PAGE_SORT_KEYS:
        assert api_main._sort_expr(key, s) is not None, key
    assert api_main._sort_expr("bogus", s) is None


def test_sort_still_orders_and_dir_still_works(api_client):
    client, _s, ids = api_client
    r = _pages(client, ids["crawl"], sort="title", dir="asc")
    assert [row["url"] for row in r.json()["rows"]] == [
        "https://example.com/a", "https://example.com/b", "https://example.com/c"]
    r = _pages(client, ids["crawl"], sort="status", dir="desc")
    assert [row["status"] for row in r.json()["rows"]] == [500, 404, 200]
    # sort keys are case-insensitive and ignore surrounding whitespace.
    r = _pages(client, ids["crawl"], sort=" TITLE ", dir="asc")
    assert r.status_code == 200
    assert [row["url"] for row in r.json()["rows"]][0] == "https://example.com/a"


def test_unknown_dir_is_400(api_client):
    client, _s, ids = api_client
    for bad in ("sideways", "ascending", "1"):
        r = _pages(client, ids["crawl"], sort="title", dir=bad)
        assert r.status_code == 400, (bad, r.text)
        assert bad in r.json()["detail"] and "asc" in r.json()["detail"] and "desc" in r.json()["detail"]


def test_dir_matching_is_case_insensitive(api_client):
    client, _s, ids = api_client
    r = _pages(client, ids["crawl"], sort="title", dir="DESC")
    assert r.status_code == 200
    assert [row["url"] for row in r.json()["rows"]] == [
        "https://example.com/c", "https://example.com/b", "https://example.com/a"]
