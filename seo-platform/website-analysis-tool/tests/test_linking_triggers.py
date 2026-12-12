"""Linking triggers: dashboard button endpoints, Ask AI chat trigger,
and the linking xlsx workbook builder.

Covers the three on-demand paths Johna approved (button, chat,
workbook download). The analysis itself is already covered by
tests/test_linking.py; these tests cover the triggers around it.

- The xlsx builder: 5 sheets in the right order, headers and rows
  matching the CLI CSV outputs cell for cell.
- Chat intent: a linking ask (English or Roman Urdu) triggers the
  analysis; an unrelated question does not.
- The button's endpoints: 200 + xlsx, 404 unknown crawl, 401 without
  a token, 503 when WAT_API_TOKEN is not set (same auth as the other
  routers).

Tests use TestClient(api_main.app) with an in-memory SQLite session
(same pattern as tests/test_api_auth.py). No live Postgres, Celery or
crawl. No migration was added by this feature, so no alembic step is
tested here.
"""
import csv
import hashlib
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_linking import _seed_crawl  # noqa: E402
from api import chat as chat_mod  # noqa: E402
from api import linking as linking_mod  # noqa: E402
from api import main as api_main  # noqa: E402
from checks.linking import analyze_crawl  # noqa: E402
from checks.linking.report import write_csvs  # noqa: E402
from checks.linking.store import LINKING_METADATA, TABLES, link_recommendations  # noqa: E402
from db.models import Base  # noqa: E402

TOKEN = "linking-test-token"
SHEETS = ["Classifications", "Recommendations", "Redirects", "Cannibalization", "Clusters"]
CSV_FILES = {"Classifications": "classifications.csv",
             "Recommendations": "recommendations.csv",
             "Redirects": "redirects.csv",
             "Cannibalization": "cannibalization.csv",
             "Clusters": "clusters.csv"}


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
def setup(monkeypatch):
    monkeypatch.setenv("WAT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api_main, "_db_ok", lambda: True)
    monkeypatch.setattr(api_main, "_redis_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_status", lambda: "ok")
    monkeypatch.setattr(api_main, "_worker_tasks_status", lambda *a: "ok")
    engine = _engine()
    Base.metadata.create_all(engine)
    LINKING_METADATA.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    crawl_id = _seed_crawl(s)
    c = TestClient(api_main.app)
    for mod in (api_main, chat_mod, linking_mod):
        c.app.dependency_overrides[mod.db] = lambda: s
    return SimpleNamespace(client=c, session=s, engine=engine, crawl_id=crawl_id)


def _auth(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


def _rows_in(table, setup):
    return setup.session.scalar(
        select(func.count()).select_from(table)
        .where(table.c.crawl_id == setup.crawl_id)) or 0


# ---------------------------------------------------------------- xlsx builder
def test_xlsx_cell_formula_guard_and_numbers():
    assert linking_mod._xlsx_cell("url", "=2+2") == "'=2+2"
    assert linking_mod._xlsx_cell("url", "+cmd") == "'+cmd"
    assert linking_mod._xlsx_cell("score", "0.87") == 0.87
    assert linking_mod._xlsx_cell("code", "301") == 301
    assert linking_mod._xlsx_cell("target_inlinks", 12) == 12
    assert linking_mod._xlsx_cell("url", None) == ""
    assert linking_mod._xlsx_cell("url", "") == ""


def test_xlsx_builder_five_sheets_match_csvs(setup, tmp_path):
    result = analyze_crawl(setup.session, setup.crawl_id)
    content = linking_mod._build_workbook_bytes(result)
    assert content[:2] == b"PK"  # a zip container, i.e. a real xlsx
    csv_paths = write_csvs(result, tmp_path)
    assert set(csv_paths) == {"classifications", "recommendations", "redirects",
                              "cannibalization", "clusters"}
    wb = load_workbook(io.BytesIO(content))
    assert wb.sheetnames == SHEETS

    def _norm(value):
        if value is None:
            return ""
        if isinstance(value, float):
            return repr(value)
        return str(value)

    for sheet in SHEETS:
        rows = list(wb[sheet].iter_rows(values_only=True))
        with open(tmp_path / CSV_FILES[sheet], newline="", encoding="utf-8") as f:
            csv_rows = [tuple(r) for r in csv.reader(f)]
        assert rows, f"{sheet}: workbook sheet is empty, the header row is missing"
        assert tuple(rows[0]) == csv_rows[0], f"{sheet}: headers differ from the CSV"
        assert len(rows) - 1 == len(csv_rows) - 1, f"{sheet}: row count differs from the CSV"
        xlsx_data = [tuple(_norm(v) for v in row) for row in rows[1:]]
        assert xlsx_data == csv_rows[1:], f"{sheet}: rows differ from the CSV"
    # The seeded crawl is known: 6 classified pages, 2 clusters, 1 redirect.
    assert wb["Classifications"].max_row - 1 == 6
    assert wb["Clusters"].max_row - 1 == 2
    assert wb["Redirects"].max_row - 1 == 1
    assert wb["Recommendations"].max_row - 1 >= 1


# ---------------------------------------------------------------- chat intent
LINKING_ASKS = [
    "internal links check karo",
    "kon sa page kis ko link kare",
    "kis page ko link karna chahiye",
    "which page should link to which",
    "what pages should link to the pricing page",
    "internal linking recommendations",
    "link suggestions for this site",
    "which pages have no internal links",
    "internal links check",
    "linking analysis chahiye",
]
UNRELATED = [
    "which pages are not indexable",
    "broken links",
    "dead links",
    "how many inlinks does /contact/ have",
    "what should I fix first",
    "kitne redirects hain",
    "tell me about /contact-us/",
    "duplicate titles",
    "slowest pages",
    "orphan pages",
    "external links",
    "outlinks",
]


@pytest.mark.parametrize("q", LINKING_ASKS)
def test_is_linking_request_matches(q):
    assert linking_mod.is_linking_request(q) is True


@pytest.mark.parametrize("q", UNRELATED)
def test_is_linking_request_ignores_unrelated(q):
    assert linking_mod.is_linking_request(q) is False


def test_chat_linking_question_runs_analysis(setup):
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/chat",
                          json={"messages": [{"role": "user", "content": "internal links check karo"}]},
                          headers=_auth())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "rules"
    assert "Internal linking analysis" in body["answer"]
    assert "Top recommendations" in body["answer"]
    assert body["actions"] == [{"label": "Download linking xlsx",
                                "href": f"/api/crawls/{setup.crawl_id}/linking/export.xlsx"}]
    # The analysis is now stored, so the dashboard reads it without re-running.
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking", headers=_auth())
    assert st.json()["analyzed"] is True
    assert _rows_in(link_recommendations, setup) >= 1  # recommendations stored


def test_chat_unrelated_question_does_not_run_linking(setup):
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/chat",
                          json={"messages": [{"role": "user", "content": "what should I fix first"}]},
                          headers=_auth())
    assert r.status_code == 200, r.text
    assert "Internal linking analysis" not in r.json()["answer"]
    st = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking", headers=_auth())
    assert st.json()["analyzed"] is False
    assert all(_rows_in(t, setup) == 0 for t in TABLES)


# ---------------------------------------------------------------- endpoints
def test_analyze_then_status_then_recommendations(setup):
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/linking/analyze", headers=_auth())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["total_pages"] == 6
    assert body["summary"]["classifications"]["valid"] == 5
    assert body["summary"]["classifications"]["invalid"] == 1
    assert body["summary"]["classifications"].get("spam", 0) == 0
    assert body["summary"]["clusters"] == 2
    assert body["db_counts"]["url_classifications"] == 6
    assert body["db_counts"]["link_recommendations"] >= 1

    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking", headers=_auth())
    assert r.status_code == 200, r.text
    assert r.json()["analyzed"] is True
    assert r.json()["summary"]["total_recommendations"] == body["summary"]["total_recommendations"]

    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking/recommendations",
                         headers=_auth())
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == r.json()["total"] >= 1
    scores = [it["score"] for it in items]
    assert scores == sorted(scores, reverse=True)  # highest score first

    # Re-running replaces, never duplicates.
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/linking/analyze", headers=_auth())
    assert r.status_code == 200, r.text
    assert r.json()["db_counts"]["url_classifications"] == 6


def test_status_with_cannibalization_groups(setup):
    """Regression: the status summary listed cannibalization groups with
    session.scalars(), which returns only the int id, so a crawl with
    any cannibalization group made GET /linking answer 500 and the
    dashboard's Internal links page (and its exports) broke."""
    from checks.linking.store import cannibalization_groups
    r = setup.client.post(f"/api/crawls/{setup.crawl_id}/linking/analyze", headers=_auth())
    assert r.status_code == 200, r.text
    setup.session.execute(cannibalization_groups.insert().values(
        crawl_id=setup.crawl_id, group_id="crawl-1", source="crawl-only",
        confidence="Likely", shared_keyword="blog", winner_url="https://example.com/blog"))
    setup.session.commit()
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking", headers=_auth())
    assert r.status_code == 200, r.text
    top = r.json()["summary"]["cannibalization_top"]
    assert {"group_id": "crawl-1", "source": "crawl-only", "confidence": "Likely",
            "shared_keyword": "blog", "winner_url": "https://example.com/blog"} in top


def test_export_xlsx_200_five_sheets(setup):
    # No prior analyze: the download runs the analysis itself.
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking/export.xlsx", headers=_auth())
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert 'filename="linking-crawl-' in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == SHEETS
    assert wb["Clusters"].max_row - 1 == 2
    assert wb["Classifications"].max_row - 1 == 6


def test_unknown_crawl_404(setup):
    assert setup.client.post("/api/crawls/999999/linking/analyze", headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/linking", headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/linking/export.xlsx", headers=_auth()).status_code == 404
    assert setup.client.get("/api/crawls/999999/linking/recommendations",
                            headers=_auth()).status_code == 404


def test_recommendations_before_analysis_404(setup):
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking/recommendations",
                         headers=_auth())
    assert r.status_code == 404, r.text
    assert "analyze" in r.json()["detail"]


def test_linking_requires_token(setup):
    assert setup.client.get(f"/api/crawls/{setup.crawl_id}/linking").status_code == 401
    assert setup.client.post(f"/api/crawls/{setup.crawl_id}/linking/analyze").status_code == 401
    assert setup.client.get(f"/api/crawls/{setup.crawl_id}/linking/export.xlsx").status_code == 401


def test_linking_unset_token_503(setup, monkeypatch):
    monkeypatch.delenv("WAT_API_TOKEN", raising=False)
    r = setup.client.get(f"/api/crawls/{setup.crawl_id}/linking", headers=_auth())
    assert r.status_code == 503, r.text
    assert "WAT_API_TOKEN" in r.json()["detail"]
