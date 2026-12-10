"""P3-01: GET /api/crawls/{id} must not mutate the stored crawl stats.

crawl_summary used to do `stats = dict(c.stats)` (a shallow copy) and then
`stats.get("probes", {}).pop("robots_txt", None)`. The nested "probes" dict
in that shallow copy is the ORM object's own dict, so the pop deleted
robots_txt from the in-memory stored stats — a later write of stats in
the same session would have persisted the deletion, and any code reading
c.stats afterwards in that session would see it gone. The fix deep-copies
stats before popping.

The regression test calls crawl_summary directly with the test session
(same thread, same identity-map instance as the stored crawl), which is
what reproduces the aliasing: going through TestClient does not, because
the endpoint then runs in a worker thread and the mutation does not reach
the test thread's view of the ORM object. The test HOLDS a reference to
the Crawl object across the call: SQLAlchemy only weakly references
instances from the identity map, so dropping the object lets it be
garbage-collected and silently reloaded from the DB (where robots_txt
still sits, since the in-place pop is never flushed), which would mask
the bug and make the test pass spuriously. Verified: this test FAILS
with the shallow copy (KeyError: 'robots_txt') and passes with the deep
copy. A TestClient test is kept for the response shape. No live Postgres
or crawl; in-memory SQLite only.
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

ROBOTS_TXT = "User-agent: *\nDisallow: /private/"


def _make_session():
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
    crawl = Crawl(site_id=site.id, status="done", stats={
        "health": 80, "counts": {"pages": 1},
        "probes": {"preferred": "https://example.com/", "robots_txt": ROBOTS_TXT},
    })
    s.add(crawl)
    s.flush()
    no_probes = Crawl(site_id=site.id, status="done", stats={"health": 50})
    s.add(no_probes)
    s.commit()
    # Return the Crawl objects, not just their ids: the test must hold a
    # strong reference to them across the call (see module docstring).
    return s, crawl, no_probes


def test_summary_does_not_mutate_stored_stats():
    s, crawl, _no_probes = _make_session()
    crawl_id = crawl.id
    # Read the stored stats once first, so the ORM instance holds them
    # loaded (as in a request session that already fetched the crawl).
    assert crawl.stats["probes"]["robots_txt"] == ROBOTS_TXT
    # Direct call: same session / same ORM instance the crawl was stored
    # with, so a shallow copy would alias the stored nested dict.
    body = api_main.crawl_summary(crawl_id, s)
    # The response still strips the (large) robots.txt from the probes.
    assert "robots_txt" not in body["stats"].get("probes", {})
    assert body["stats"]["probes"]["preferred"] == "https://example.com/"
    assert body["stats"]["health"] == 80
    # But the stored stats are untouched in memory (with the shallow copy
    # this raised KeyError: the pop had already removed robots_txt here).
    # Assert on the held object itself, not just a re-fetch (a re-fetch
    # could silently reload the row from the DB and hide the mutation).
    assert crawl.stats["probes"]["robots_txt"] == ROBOTS_TXT
    assert s.get(Crawl, crawl_id).stats["probes"]["robots_txt"] == ROBOTS_TXT
    # ...and a later commit in the same session keeps it stored too.
    s.commit()
    s.expire(crawl)
    assert s.get(Crawl, crawl_id).stats["probes"]["robots_txt"] == ROBOTS_TXT


def test_summary_response_omits_robots_txt():
    s, crawl, _no_probes = _make_session()
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s
    # Auth is covered by tests/test_api_auth.py; these endpoint tests
    # bypass the token dependency so they keep testing the endpoint.
    c.app.dependency_overrides[api_main.require_api_token] = lambda: None
    try:
        r = c.get(f"/api/crawls/{crawl.id}")
        assert r.status_code == 200, r.text
        assert "robots_txt" not in r.json()["stats"].get("probes", {})
    finally:
        # The token bypass is scoped to this test only: the app object
        # is shared, so a leaked override would disable auth for every
        # later test in the process (it broke test_linking_triggers.py).
        c.app.dependency_overrides.pop(api_main.require_api_token, None)


def test_summary_without_probes_still_works():
    s, _crawl, no_probes = _make_session()
    body = api_main.crawl_summary(no_probes.id, s)
    assert body["stats"] == {"health": 50}
    assert no_probes.stats == {"health": 50}
