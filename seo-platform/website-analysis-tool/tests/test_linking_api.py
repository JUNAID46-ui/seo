"""Tests for the standalone linking API (new file only). TestClient +
temp SQLite DB, no live crawl, no live Postgres, no network, no AI key.
Run: pytest tests/test_linking_api.py -q
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import linking_api  # noqa: E402
from checks.linking.store import LINKING_METADATA  # noqa: E402
from db.models import Base  # noqa: E402
from test_linking import _seed_crawl, _sqlite_engine  # noqa: E402

app = linking_api.app


@pytest.fixture()
def client(tmp_path):
    """TestClient wired to a temp SQLite DB + temp output dir."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    LINKING_METADATA.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    with TestClient(app) as c:
        yield c, crawl_id, tmp_path
    for attr in ("engine", "session_factory", "outdir_base"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)
    os.environ.pop("WAT_API_TOKEN", None)


@pytest.fixture()
def unanalyzed_client(tmp_path):
    """Same as client, but the analysis has NOT been run for the crawl."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    LINKING_METADATA.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    with TestClient(app) as c:
        yield c, crawl_id
    for attr in ("engine", "session_factory", "outdir_base"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)
    os.environ.pop("WAT_API_TOKEN", None)


def _analyze(c):
    resp = c[0].post(f"/api/linking/crawls/{c[1]}/analyze")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_health_is_public():
    with TestClient(app) as c:
        resp = c.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "wat-linking-api"
    assert body["linking_migration_head"] == "b7c4e2a91f05"


def test_analyze_returns_summary_and_writes_tables(client):
    body = _analyze(client)
    s = body["summary"]
    assert s["total_pages"] == 6
    assert s["valid_pages"] == 5  # 3 ceramic + /blog/ + /blog/page/2/; /gone/ is invalid
    assert body["db_written"] is True
    assert body["db_counts"]["url_classifications"] == 6
    assert body["db_counts"]["link_recommendations"] == s["total_recommendations"]
    assert (Path(body["output_dir"]) / "classifications.csv").exists()


def test_analyze_unknown_crawl_is_404(client):
    resp = client[0].post("/api/linking/crawls/99999/analyze")
    assert resp.status_code == 404


def test_list_endpoints_404_before_analyze(unanalyzed_client):
    c, crawl_id = unanalyzed_client
    for path in ("classifications", "recommendations", "redirects", "cannibalization", "clusters"):
        resp = c.get(f"/api/linking/crawls/{crawl_id}/{path}")
        assert resp.status_code == 404, path
        assert "analyze" in resp.json()["detail"]
    assert c.get(f"/api/linking/crawls/{crawl_id}/export/classifications.csv").status_code == 404
    assert c.get(f"/api/linking/crawls/{crawl_id}/report.html").status_code == 404


def test_classifications_list_and_filter(client):
    body = _analyze(client)
    c, crawl_id, _ = client
    resp = c.get(f"/api/linking/crawls/{crawl_id}/classifications")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 6
    assert data["crawl_id"] == crawl_id
    assert {r["classification"] for r in data["items"]} <= {"valid", "invalid", "spam"}
    invalid = c.get(f"/api/linking/crawls/{crawl_id}/classifications",
                    params={"classification": "invalid"}).json()
    assert invalid["total"] == 1
    assert invalid["items"][0]["url"].endswith("/gone/")
    assert invalid["items"][0]["reason_code"]
    paged = c.get(f"/api/linking/crawls/{crawl_id}/classifications",
                  params={"limit": 2, "offset": 2}).json()
    assert paged["total"] == 6 and len(paged["items"]) == 2 and paged["offset"] == 2


def test_recommendations_list_and_source_filter(client):
    _analyze(client)
    c, crawl_id, _ = client
    data = c.get(f"/api/linking/crawls/{crawl_id}/recommendations").json()
    assert data["total"] > 0
    first = data["items"][0]
    assert first["source_url"] and first["target_url"]
    assert isinstance(first["score"], float) and isinstance(first["similarity"], float)
    assert first["suggested_anchor"] and first["anchor_source"] in ("in-source-text", "target-title")
    assert isinstance(first["shared_terms"], list)
    src = first["source_url"]
    filtered = c.get(f"/api/linking/crawls/{crawl_id}/recommendations",
                     params={"source_url": src}).json()
    assert filtered["total"] >= 1
    assert all(r["source_url"] == src for r in filtered["items"])
    assert filtered["total"] <= 5  # max 5 recommendations per source page


def test_redirects_list(client):
    _analyze(client)
    c, crawl_id, _ = client
    data = c.get(f"/api/linking/crawls/{crawl_id}/redirects").json()
    assert data["total"] >= 1
    assert any(r["source_url"].endswith("/blog/page/2/") and r["code"] == 301
               for r in data["items"])
    assert all(r["code"] in (301, 302) for r in data["items"])


def test_cannibalization_list_matches_summary(client):
    body = _analyze(client)
    c, crawl_id, _ = client
    data = c.get(f"/api/linking/crawls/{crawl_id}/cannibalization").json()
    assert data["total"] == body["summary"]["cannibalization_groups"]
    for g in data["items"]:
        assert g["winner_url"] and g["group_id"]
        assert g["confidence"] in ("Confirmed", "Likely")
        assert isinstance(g["urls"], list) and isinstance(g["losers"], list)


def test_clusters_list_matches_summary(client):
    body = _analyze(client)
    c, crawl_id, _ = client
    data = c.get(f"/api/linking/crawls/{crawl_id}/clusters").json()
    assert data["total"] == body["summary"]["clusters"]
    for cl in data["items"]:
        assert cl["cluster_id"] and cl["label"]
        assert isinstance(cl["urls"], list) and len(cl["urls"]) >= 2
        assert isinstance(cl["top_terms"], list)


def test_csv_exports(client):
    _analyze(client)
    c, crawl_id, _ = client
    resp = c.get(f"/api/linking/crawls/{crawl_id}/export/classifications.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert resp.text.splitlines()[0].startswith("url,classification,reason_code,evidence")
    assert "/gone/" in resp.text
    for name in ("recommendations", "redirects", "cannibalization", "clusters"):
        r = c.get(f"/api/linking/crawls/{crawl_id}/export/{name}.csv")
        assert r.status_code == 200, name
        assert len(r.text.splitlines()) >= 1
    bad = c.get(f"/api/linking/crawls/{crawl_id}/export/nope.csv")
    assert bad.status_code == 404


def test_report_html(client):
    _analyze(client)
    c, crawl_id, _ = client
    resp = c.get(f"/api/linking/crawls/{crawl_id}/report.html")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "Linking report" in resp.text
    assert "ceramic-coating" in resp.text


def test_files_only_mode_still_serves_lists_from_csv(tmp_path):
    """Without the linking tables, POST analyze with files_only=true
    writes files only, and the list endpoints fall back to the CSVs."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)  # linking tables NOT created
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    try:
        with TestClient(app) as c:
            resp = c.post(f"/api/linking/crawls/{crawl_id}/analyze",
                          params={"files_only": "true"})
            assert resp.status_code == 200
            assert resp.json()["db_written"] is False
            data = c.get(f"/api/linking/crawls/{crawl_id}/classifications").json()
            assert data["total"] == 6
            recs = c.get(f"/api/linking/crawls/{crawl_id}/recommendations").json()
            assert recs["total"] > 0
    finally:
        for attr in ("engine", "session_factory", "outdir_base"):
            if hasattr(app.state, attr):
                delattr(app.state, attr)


def test_auth_401_when_token_set(client, monkeypatch):
    _analyze(client)
    c, crawl_id, _ = client
    monkeypatch.setenv("WAT_API_TOKEN", "secret-token")
    try:
        assert c.get(f"/api/linking/crawls/{crawl_id}/classifications").status_code == 401
        assert c.get(f"/api/linking/crawls/{crawl_id}/classifications",
                     headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.post(f"/api/linking/crawls/{crawl_id}/analyze").status_code == 401
        ok = c.get(f"/api/linking/crawls/{crawl_id}/classifications",
                   headers={"Authorization": "Bearer secret-token"})
        assert ok.status_code == 200
        # /health stays public even with a token set
        assert c.get("/health").status_code == 200
    finally:
        monkeypatch.delenv("WAT_API_TOKEN", raising=False)


def test_docs_open_without_token(client):
    c, _, _ = client
    assert c.get("/docs").status_code == 200
    assert c.get("/openapi.json").status_code == 200


def test_docs_closed_when_token_set(client, monkeypatch):
    c, _, _ = client
    monkeypatch.setenv("WAT_API_TOKEN", "secret-token")
    try:
        assert c.get("/docs").status_code == 401
        assert c.get("/redoc").status_code == 401
        assert c.get("/openapi.json").status_code == 401
        headers = {"Authorization": "Bearer secret-token"}
        assert c.get("/docs", headers=headers).status_code == 200
        assert c.get("/openapi.json", headers=headers).status_code == 200
    finally:
        monkeypatch.delenv("WAT_API_TOKEN", raising=False)


def test_files_only_mode_returns_same_shapes_as_db_mode(tmp_path):
    """CSV fallback must return the same JSON shapes as DB mode:
    classifications evidence is a dict, cannibalization urls a list,
    redirect evidence a dict (not JSON text)."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)  # linking tables NOT created
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    try:
        with TestClient(app) as c:
            resp = c.post(f"/api/linking/crawls/{crawl_id}/analyze",
                          params={"files_only": "true"})
            assert resp.status_code == 200
            cls = c.get(f"/api/linking/crawls/{crawl_id}/classifications").json()
            assert cls["total"] == 6
            assert isinstance(cls["items"][0]["evidence"], dict)
            assert isinstance(cls["items"][0]["url"], str)
            reds = c.get(f"/api/linking/crawls/{crawl_id}/redirects").json()
            assert reds["total"] >= 1
            assert isinstance(reds["items"][0]["code"], int)
            assert isinstance(reds["items"][0]["evidence"], dict)
            can = c.get(f"/api/linking/crawls/{crawl_id}/cannibalization").json()
            if can["total"]:
                assert isinstance(can["items"][0]["urls"], list)
    finally:
        for attr in ("engine", "session_factory", "outdir_base"):
            if hasattr(app.state, attr):
                delattr(app.state, attr)


def test_files_only_mode_with_empty_tables_serves_csv_not_empty_lists(tmp_path):
    """Tables exist (migration applied) but hold no rows because the
    analysis ran with files_only=true: list endpoints must fall back
    to the CSVs, not return empty lists."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    LINKING_METADATA.create_all(engine)  # tables exist, empty
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.outdir_base = tmp_path / "out"
    try:
        with TestClient(app) as c:
            resp = c.post(f"/api/linking/crawls/{crawl_id}/analyze",
                          params={"files_only": "true"})
            assert resp.status_code == 200
            assert resp.json()["db_written"] is False
            data = c.get(f"/api/linking/crawls/{crawl_id}/classifications").json()
            assert data["total"] == 6, data
            recs = c.get(f"/api/linking/crawls/{crawl_id}/recommendations").json()
            assert recs["total"] > 0, recs
            reds = c.get(f"/api/linking/crawls/{crawl_id}/redirects").json()
            assert reds["total"] >= 1, reds
    finally:
        for attr in ("engine", "session_factory", "outdir_base"):
            if hasattr(app.state, attr):
                delattr(app.state, attr)
