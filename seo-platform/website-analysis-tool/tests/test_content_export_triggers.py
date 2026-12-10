"""Content-export triggers: dashboard button endpoints, Ask AI chat
trigger, and the zip download.

Covers the three on-demand paths Johna approved (button, chat,
download). The export engine itself is already covered by
tests/test_content_export.py; these tests cover the triggers around
it.

- Chat intent: a content-export ask (English or Roman Urdu) triggers
  the export; an unrelated question (thin content, duplicate content,
  spider export, "what should I fix first") does not.
- The button's endpoints: run 200 + counts, status before/after,
  pages rows with statuses and reasons, download 200 + a real zip
  with one .md per exported page + index.csv, 404 unknown crawl,
  409 crawl not done, 401 without a token, 503 when WAT_API_TOKEN is
  not set (same auth as the other routers).
- Cache: a second status/download reads the cached export, it does
  not re-run (the zip bytes are identical).

Tests use TestClient(api_main.app) with an in-memory SQLite session
(same pattern as tests/test_linking_triggers.py) and a tmp cache dir
via CONTENT_EXPORT_DIR. No live Postgres, Celery or crawl. No
migration was added by this feature, so no alembic step is tested
here.
"""
import hashlib
import io
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_linking import _seed_crawl  # noqa: E402
from api import chat as chat_mod  # noqa: E402
from api import content_export as ce_mod  # noqa: E402
from api import main as api_main  # noqa: E402
from db.models import Base, Crawl  # noqa: E402

TOKEN = "test-token-content-export-triggers"


def _engine():
    """In-memory SQLite, one shared connection (StaticPool, so the
    TestClient thread sees the same database), with Postgres md5()
    registered for the expression indexes in db.models."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _register_md5(dbapi_connection, connection_record):
        dbapi_connection.create_function(
            "md5", 1, lambda v: hashlib.md5(v.encode()).hexdigest() if v is not None else None,
            deterministic=True)

    return engine


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("WAT_API_TOKEN", TOKEN)
    monkeypatch.setenv("CONTENT_EXPORT_DIR", str(tmp_path))
    monkeypatch.setattr(api_main, "_db_ok", lambda: True)
    monkeypatch.setattr(api_main, "_redis_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_tasks_status", lambda *a: "ok")
    engine = _engine()
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    crawl_id = _seed_crawl(s)
    c = TestClient(api_main.app)
    for mod in (api_main, chat_mod, ce_mod):
        c.app.dependency_overrides[mod.db] = lambda: s
    return SimpleNamespace(client=c, session=s, engine=engine,
                           crawl_id=crawl_id, tmp_path=tmp_path)


def _auth(token="test-token-content-export-triggers"):
    return {"Authorization": f"Bearer {token}"}


def _running_crawl(setup):
    from db.models import Site  # noqa: E402
    site = setup.session.query(Site).first()
    crawl = Crawl(site_id=site.id, status="running")
    setup.session.add(crawl)
    setup.session.commit()
    return crawl.id


# ---------------------------------------------------------------- chat intent
@pytest.mark.parametrize("q", [
    "content extract karo",
    "extract the content of all pages",
    "export content as md files",
    "download the content",
    "har page ka content nikal do",
    "pages ka content extract karo",
    "content nikal do wordpress se",
    "wordpress se custom par le jana hai, content export karo",
    "migration export karo",
    "one .md file per page",
])
def test_is_content_export_request_matches(q):
    assert ce_mod.is_content_export_request(q) is True


@pytest.mark.parametrize("q", [
    "what should I fix first",
    "how many pages have thin content",
    "duplicate content check karo",
    "export the spider report",
    "download the full spider report as xlsx",
    "internal links check karo",
    "content freshness check karo",
    "how many pages have content issues",
    "show me the content of the homepage",
])
def test_is_content_export_request_ignores_unrelated(q):
    assert ce_mod.is_content_export_request(q) is False


def test_chat_content_question_runs_export(setup):
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/chat",
                          json={"messages": [{"role": "user", "content": "content extract karo"}]},
                          headers=_auth())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "rules"
    assert "Content extraction" in body["answer"]
    assert "3 pages exported" in body["answer"]
    assert body["actions"] == [{"label": "Download content zip",
                                "href": f"/api/crawls/{setup.crawl_id}/content-export/download"}]
    # The export is now cached, so the dashboard reads it without re-running.
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export", headers=_auth())
    assert st.json()["exported"] is True
    assert st.json()["summary"] == {"exported": 3, "skipped": 3, "total": 6}


def test_chat_unrelated_question_does_not_run_export(setup):
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/chat",
                          json={"messages": [{"role": "user",
                                             "content": "how many pages have thin content"}]},
                          headers=_auth())
    assert r.status_code == 200, r.text
    assert "Content extraction" not in r.json()["answer"]
    assert r.json()["actions"] == []
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export", headers=_auth())
    assert st.json()["exported"] is False


# ---------------------------------------------------------------- endpoints
def test_run_then_status_then_pages(setup):
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export", headers=_auth())
    assert st.json() == {"crawl_id": setup.crawl_id, "exported": False, "summary": None}
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/content-export/run", headers=_auth())
    assert r.status_code == 200, r.text
    assert r.json() == {"crawl_id": setup.crawl_id, "exported": 3, "skipped": 3,
                        "total": 6, "zip": f"content-export-crawl-{setup.crawl_id}.zip"}
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export", headers=_auth())
    assert st.json()["exported"] is True
    assert st.json()["summary"] == {"exported": 3, "skipped": 3, "total": 6}
    p = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export/pages",
                         headers=_auth())
    assert p.status_code == 200, p.text
    assert p.json()["total"] == 6
    by_status = {}
    for row in p.json()["items"]:
        by_status.setdefault(row["status"], []).append(row)
    assert len(by_status["exported"]) == 3
    assert all(row["file"].endswith(".md") for row in by_status["exported"])
    assert all(row["word_count"] > 0 for row in by_status["exported"])
    skipped = {row["url"]: row["reason"] for row in by_status["skipped"]}
    assert skipped["https://example.com/gone/"] == "non_200"
    assert skipped["https://example.com/blog/"] == "no_stored_html"
    assert skipped["https://example.com/blog/page/2/"] == "no_stored_html"


def test_download_200_real_zip(setup):
    # No prior run: the download runs the export itself.
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export/download",
                         headers=_auth())
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert f'filename="content-export-crawl-{setup.crawl_id}.zip"' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "index.csv" in names
    assert len([n for n in names if n.endswith(".md")]) == 3
    first_md = z.read([n for n in names if n.endswith(".md")][0]).decode()
    assert first_md.startswith("---\n")
    assert "url:" in first_md
    # Second download reads the cache: identical bytes, no re-run.
    r2 = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export/download",
                          headers=_auth())
    assert r2.content == r.content


def test_pages_before_run_404(setup):
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export/pages",
                         headers=_auth())
    assert r.status_code == 404, r.text
    assert "run" in r.json()["detail"]


def test_unknown_crawl_404(setup):
    assert setup.client.post("/api/crawls/999999/content-export/run",
                             headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/content-export",
                            headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/content-export/pages",
                            headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/content-export/download",
                            headers=_auth()).status_code == 404


def test_running_crawl_409(setup):
    crawl_id = _running_crawl(setup)
    r = setup.client.post(f"/api/crawls/{crawl_id}/content-export/run", headers=_auth())
    assert r.status_code == 409, r.text
    r = setup.client.get(f"/api/crawls/{crawl_id}/content-export/download", headers=_auth())
    assert r.status_code == 409, r.text


def test_content_export_requires_token(setup):
    assert setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export").status_code == 401
    assert setup.client.post(f"/api/crawls/{setup.crawl_id}/content-export/run").status_code == 401
    assert setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export/download").status_code == 401


def test_content_export_unset_token_503(setup, monkeypatch):
    monkeypatch.delenv("WAT_API_TOKEN", raising=False)
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/content-export", headers=_auth())
    assert r.status_code == 503, r.text
    assert "WAT_API_TOKEN" in r.json()["detail"]
