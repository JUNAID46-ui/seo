"""Tests for the full SEO Spider report export (new files only).
TestClient + temp SQLite DB, no live crawl, no live Postgres, no
network, no AI key. Run: pytest tests/test_spider_export.py -q

DATABASE_URL must point at SQLite before checks.spider_export is
imported: api.spider pulls in db.session, which builds its engine
from that URL at import time.
"""
import os
import sys
import zipfile
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import run_spider_export  # noqa: E402
import spider_export_api  # noqa: E402
from checks.spider_export import (  # noqa: E402
    EXPORT_NAMES, TAB_KEYS, build_tables, write_spider_export)
from db.models import Base, Issue, Link, Page, SitemapUrl  # noqa: E402
from test_linking import BASE, _seed_crawl, _sqlite_engine  # noqa: E402

app = spider_export_api.app


def _seed_rich(session, crawl_id):
    """Pages the plain linking seed does not have: a full HTML page
    with images / hreflang / security headers, a formula-title page,
    one external link, one sitemap URL and two issues."""
    session.add(Page(
        crawl_id=crawl_id, url=BASE + "/services/", status=200,
        content_type="text/html; charset=utf-8", indexable=True,
        title="Services", meta_description="Our services",
        h1=["Services"], heads=[{"l": 1, "t": "Services", "z": "main"},
                                {"l": 2, "t": "Coating", "z": "main"}],
        word_count=400, inlinks=2, outlinks=3, depth=1,
        canonical=BASE + "/services/",
        images=[{"src": BASE + "/img.jpg", "alt": "Car",
                 "w": 100, "h": 100}],
        hreflang=[{"lang": "en"}], lang="en",
        og={"og:title": "Services", "og:image": BASE + "/img.jpg",
            "og:type": "website", "og:site_name": "Example"},
        headers={"strict-transport-security": "max-age=31536000",
                 "x-content-type-options": "nosniff", "server": "nginx"},
        res={"scripts": 2, "third_party": [], "heavy": [],
             "forms": 1, "versions": {"WordPress": "6.0"}},
        nap={"phones": ["+1 555 0100"], "addresses": [], "hours": []},
        schema_types=["LocalBusiness"], content_hash="svc-hash"))
    session.add(Page(
        crawl_id=crawl_id, url=BASE + "/formula/", status=200,
        content_type="text/html", indexable=True,
        title="=2+2", meta_description="Formula title", h1=["Formula"],
        heads=[{"l": 1, "t": "Formula", "z": "main"}], word_count=100,
        inlinks=0, outlinks=0, depth=2))
    session.add(Page(crawl_id=crawl_id, url="https://external.example/x",
                     source="external", status=200))
    session.add(Link(crawl_id=crawl_id, from_url=BASE + "/services/",
                     to_url="https://external.example/x",
                     anchor="External", internal=False, nofollow=False))
    session.add(SitemapUrl(crawl_id=crawl_id, url=BASE + "/services/",
                           sitemap=BASE + "/sitemap.xml"))
    session.add(Issue(crawl_id=crawl_id, key="duplicate-near",
                      module="spider", title="Near duplicate pages",
                      detail="Two pages look alike", fix="Merge them",
                      severity="medium", impact=3, effort=2,
                      confidence="Likely", source="crawl",
                      pages=[BASE + "/blog/", BASE + "/blog/page/2/"],
                      templates={}, evidence={}, priority=3.0,
                      category="content"))
    session.add(Issue(crawl_id=crawl_id, key="formula-title",
                      module="spider", title="=HYPERLINK(\"x\",\"y\")",
                      detail="Title starts with a formula", fix="Rename",
                      severity="low", impact=1, effort=1,
                      confidence="Confirmed", source="crawl", pages=[],
                      templates={}, evidence={}, priority=1.0,
                      category="content"))
    session.commit()


@pytest.fixture()
def seeded(tmp_path):
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    _seed_rich(session, crawl_id)
    session.close()
    return engine, factory, crawl_id, tmp_path


@pytest.fixture()
def client(seeded):
    engine, factory, crawl_id, tmp_path = seeded
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    with TestClient(app) as c:
        yield c, crawl_id, tmp_path
    for attr in ("engine", "session_factory", "outdir_base"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)
    os.environ.pop("WAT_API_TOKEN", None)


def test_all_21_tabs_plus_summary_and_issues(seeded):
    _, factory, crawl_id, _ = seeded
    session = factory()
    tables = build_tables(session, crawl_id)
    session.close()
    assert set(tables) == set(EXPORT_NAMES)
    assert len(TAB_KEYS) == 21
    # pages() excludes external, so internal = 6 seeded + 2 rich pages
    assert len(tables["internal"]["rows"]) == 8
    # only the two rich pages are HTML pages in the seed
    assert len(tables["titles"]["rows"]) == 2
    assert len(tables["content"]["rows"]) == 2
    assert len(tables["images"]["rows"]) == 1
    assert tables["images"]["rows"][0]["Image"] == BASE + "/img.jpg"
    assert tables["images"]["rows"][0]["Alt text"] == "Car"
    assert len(tables["external"]["rows"]) == 1
    assert tables["external"]["rows"][0]["Anchor"] == "External"
    assert len(tables["sitemaps"]["rows"]) == 1
    assert tables["sitemaps"]["rows"][0]["Linked internally"] == "Yes"
    assert len(tables["issues"]["rows"]) == 2
    assert tables["summary"]["rows"][0] == {"metric": "crawl_id",
                                            "value": crawl_id}
    counts = {r["metric"]: r["value"] for r in tables["summary"]["rows"]}
    assert counts["tab_internal_rows"] == 8
    assert counts["issues_total"] == 2
    # security headers from the rich page
    sec = next(r for r in tables["security"]["rows"]
               if r["Address"] == BASE + "/services/")
    assert sec["HSTS"] == "Yes" and sec["Server"] == "nginx"


def test_cli_writes_23_csvs_and_zip(seeded):
    _, factory, crawl_id, tmp_path = seeded
    outdir = tmp_path / "export"
    outcome = run_spider_export.run(crawl_id, outdir, factory)
    assert set(outcome["files"]) == set(EXPORT_NAMES) | {"zip"}
    for name in EXPORT_NAMES:
        assert outcome["files"][name].exists()
    with zipfile.ZipFile(outcome["files"]["zip"]) as z:
        assert sorted(z.namelist()) == sorted(f"{n}.csv" for n in EXPORT_NAMES)
    issues_csv = (outdir / "issues.csv").read_text(encoding="utf-8")
    # formula-injection neutralised: title cell gets a leading quote
    assert "'=HYPERLINK" in issues_csv
    titles_csv = (outdir / "titles.csv").read_text(encoding="utf-8")
    assert "'=2+2" in titles_csv


def test_build_tables_unknown_crawl_404(seeded):
    _, factory, _, _ = seeded
    session = factory()
    with pytest.raises(ValueError, match="no crawl with id 999999"):
        build_tables(session, 999999)
    session.close()


def test_api_health_is_public():
    with TestClient(app) as c:
        resp = c.get("/health")
    assert resp.status_code == 200
    assert resp.json()["service"] == "wat-spider-export-api"
    assert resp.json()["tabs"] == 21


def test_api_tabs_and_csv_and_zip(client):
    c, crawl_id, _ = client
    resp = c.get(f"/api/spider-export/crawls/{crawl_id}/tabs")
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["tabs"]) == 21
    assert [t["key"] for t in resp.json()["tabs"]] == list(TAB_KEYS)
    resp = c.get(f"/api/spider-export/crawls/{crawl_id}/export/internal.csv")
    assert resp.status_code == 200, resp.text
    assert "Address,Content type,Status" in resp.text
    assert BASE + "/services/" in resp.text
    resp = c.get(f"/api/spider-export/crawls/{crawl_id}/export-all.zip")
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(__import__("io").BytesIO(resp.content)) as z:
        assert len(z.namelist()) == 23
    resp = c.get(f"/api/spider-export/crawls/{crawl_id}/export/nope.csv")
    assert resp.status_code == 404
    resp = c.get("/api/spider-export/crawls/999999/tabs")
    assert resp.status_code == 404


def test_api_token_auth(client, monkeypatch):
    c, crawl_id, _ = client
    monkeypatch.setenv("WAT_API_TOKEN", "secret-token")
    assert c.get(f"/api/spider-export/crawls/{crawl_id}/tabs").status_code == 401
    assert c.get("/docs").status_code == 401
    assert c.get("/health").status_code == 200
    ok = c.get(f"/api/spider-export/crawls/{crawl_id}/tabs",
               headers={"Authorization": "Bearer secret-token"})
    assert ok.status_code == 200, ok.text
