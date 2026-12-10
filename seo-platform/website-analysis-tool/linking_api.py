"""Standalone API for the WAT local linking feature. New file; no
existing file is touched.

Run it (from this folder):
    uvicorn linking_api:app --host 127.0.0.1 --port 8012

Port 8012 is the default: 8000, 8010, 8011, 8020-8023, 8080, 8090,
3000 and 3010 are already taken by the Paperform / WAT / security
stacks. Override with env LINKING_PORT.

Config (env only, no keys in files):
    DATABASE_URL      same value the WAT stack uses (falls back to
                      config.settings.database_url when unset)
    LINKING_PORT      default 8012
    LINKING_OUTPUT_DIR default ./linking-output
    WAT_API_TOKEN     optional. When set, every route except /health
                      requires header ``Authorization: Bearer <token>``
                      (missing/wrong token -> 401). When unset, the
                      API allows local requests without a token. The
                      API docs (/docs, /redoc, /openapi.json) follow
                      the same rule: open when no token is set, 401
                      without a valid Bearer token when one is set.

What it does: it reads a FINISHED crawl read-only and runs the local
linking analysis (checks/linking.analyze_crawl, the same code the
``run_linking.py`` CLI uses). It never crawls, never calls any AI API,
and never auto-applies redirects. Results are served from the four
linking tables when they hold rows for the crawl, and from the
generated CSV files otherwise (e.g. files-only mode, even when the
tables exist but are empty); clusters live only in the CSV/HTML output, so
they are always served from the clusters.csv file.

If an analysis has not been run yet for a crawl, list endpoints return
404 telling the caller to POST analyze first. They never return an
empty success and never trigger a silent re-crawl.
"""
import csv
import json
import os
import re
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from checks.linking.store import (  # noqa: E402
    TABLES,
    cannibalization_groups,
    link_recommendations,
    redirect_recommendations,
    tables_exist,
    url_classifications,
)
from db.models import Crawl  # noqa: E402
import run_linking  # noqa: E402

LINKING_MIGRATION = "b7c4e2a91f05"
EXPORT_NAMES = ("classifications", "recommendations", "redirects", "cannibalization", "clusters")

app = FastAPI(title="WAT Linking API",
              description="Local reasoning + internal linking for a finished WAT crawl. "
                          "No AI key, no re-crawl, no auto-applied redirects.")

_engine_cache = {}


def _linking_head():
    """Revision id of the linking migration, read from the file itself."""
    path = Path(__file__).resolve().parent / "db" / "migrations" / "versions" / \
        f"{LINKING_MIGRATION}_linking_tables.py"
    try:
        match = re.search(r"^revision: str = '([0-9a-f]+)'", path.read_text(), re.M)
        return match.group(1) if match else "unknown"
    except OSError:
        return "unknown"


def get_engine():
    """Engine for the configured database. Tests override via app.state.engine."""
    engine = getattr(app.state, "engine", None)
    if engine is not None:
        return engine
    from config import settings  # noqa: E402 - lazy so importing this module never needs a live DB
    url = os.environ.get("DATABASE_URL") or settings.database_url
    if _engine_cache.get("url") != url:
        _engine_cache.clear()
        _engine_cache["url"] = url
        _engine_cache["engine"] = create_engine(url, future=True)
    return _engine_cache["engine"]


def get_session_factory():
    """Session factory. Tests override via app.state.session_factory."""
    factory = getattr(app.state, "session_factory", None)
    if factory is not None:
        return factory
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_outdir_base():
    base = getattr(app.state, "outdir_base", None)
    if base is not None:
        return Path(base)
    return Path(os.environ.get("LINKING_OUTPUT_DIR", "linking-output"))


def _outdir(crawl_id):
    return get_outdir_base() / f"crawl-{crawl_id}"


@app.middleware("http")
async def _auth_middleware(request: Request, call_next):
    """Bearer auth mirroring the WAT auth patch, as middleware so it
    runs before any route (and any DB work). If WAT_API_TOKEN is not
    set, local requests are allowed without a token; when it is set,
    a missing or wrong token gets 401. /health is public. The API
    docs (/docs, /redoc, /openapi.json) are also closed when a token
    is set, same rule, because they describe the protected API."""
    path = request.url.path
    needs_auth = path.startswith("/api/linking/") or path in ("/docs", "/redoc", "/openapi.json")
    if needs_auth:
        token = os.environ.get("WAT_API_TOKEN", "")
        if token and request.headers.get("Authorization", "") != f"Bearer {token}":
            return JSONResponse(
                status_code=401,
                content={"detail": "missing or invalid Bearer token "
                                   "(header: Authorization: Bearer <WAT_API_TOKEN>)"})
    return await call_next(request)


# Auth is enforced by the _auth_middleware above (it must run before
# any route or DB work; appending to route.dependencies after the
# routes are built has no effect, because FastAPI builds each route's
# dependant at construction time).


def _crawl_or_404(factory, crawl_id):
    session = factory()
    try:
        crawl = session.get(Crawl, crawl_id)
    finally:
        session.close()
    if crawl is None:
        raise HTTPException(status_code=404, detail=f"no crawl with id {crawl_id}")
    return crawl


def _not_analyzed(crawl_id):
    raise HTTPException(
        status_code=404,
        detail=f"no linking analysis stored for crawl {crawl_id}; "
               f"run POST /api/linking/crawls/{crawl_id}/analyze first")


def _paginate(rows, limit, offset):
    total = len(rows)
    return {"total": total, "limit": limit, "offset": offset,
            "items": rows[offset:offset + limit]}


def _db_rows(factory, engine, crawl_id, table):
    """Rows for one linking table, or None when the tables are absent."""
    if not tables_exist(engine):
        return None
    session = factory()
    try:
        rows = session.execute(
            select(table).where(table.c.crawl_id == crawl_id).order_by(table.c.id)).all()
        return [dict(r._mapping) for r in rows]
    finally:
        session.close()


def _csv_rows(crawl_id, name):
    """Rows from the generated CSV file, or None when the file is absent."""
    path = _outdir(crawl_id) / f"{name}.csv"
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _db_has_any(factory, engine, crawl_id):
    """True when any linking table holds rows for this crawl."""
    if not tables_exist(engine):
        return False
    session = factory()
    try:
        for table in TABLES:
            if session.execute(
                    select(table.c.id).where(table.c.crawl_id == crawl_id).limit(1)).first():
                return True
        return False
    finally:
        session.close()


def _any_stored(factory, engine, crawl_id):
    """True when any linking result is stored for this crawl (DB or files)."""
    if _db_has_any(factory, engine, crawl_id):
        return True
    return (_outdir(crawl_id) / "classifications.csv").exists()


def _stored_or_404(factory, engine, crawl_id, table, csv_name, coerce=None):
    """List source: DB tables first, CSV file fallback (files-only mode).
    404 when the analysis has not been run for this crawl. An analysis
    that ran but produced zero rows for one list is a real empty list,
    not a 404, so the gate is _any_stored, not this list's row count.
    The DB wins only when it actually holds rows for this crawl: with
    empty tables present (e.g. analyze ran with files_only=true) the
    CSV fallback must serve, not an empty list."""
    if not _any_stored(factory, engine, crawl_id):
        _not_analyzed(crawl_id)
    if _db_has_any(factory, engine, crawl_id):
        rows = _db_rows(factory, engine, crawl_id, table)
        return rows if rows is not None else []
    rows = _csv_rows(crawl_id, csv_name)
    if rows is not None:
        if coerce:
            rows = [coerce(r) for r in rows]
        return rows
    _not_analyzed(crawl_id)


def _num(value, kind):
    try:
        return kind(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return value


def _json_or_raw(value):
    """Parse a JSON-encoded CSV cell back to its value; keep the raw
    string when it is not JSON. CSV mode stores dicts/lists as JSON
    text, DB mode stores them natively, so without this the same
    endpoint returns a different shape per mode."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _coerce_classification(row):
    row = dict(row)
    row["evidence"] = _json_or_raw(row.get("evidence"))
    return row


def _coerce_recommendation(row):
    row = dict(row)
    row["score"] = _num(row.get("score"), float)
    row["similarity"] = _num(row.get("similarity"), float)
    row["target_inlinks"] = _num(row.get("target_inlinks"), int)
    if isinstance(row.get("shared_terms"), str):
        row["shared_terms"] = [t for t in row["shared_terms"].split("; ") if t]
    row["components"] = _json_or_raw(row.get("components"))
    return row


def _coerce_redirect(row):
    row = dict(row)
    row["code"] = _num(row.get("code"), int)
    row["evidence"] = _json_or_raw(row.get("evidence"))
    return row


def _coerce_cannibalization(row):
    row = dict(row)
    if isinstance(row.get("urls"), str):
        row["urls"] = [u for u in row["urls"].split("; ") if u]
    row["evidence"] = _json_or_raw(row.get("evidence"))
    # In files-only mode "losers" is the CSV's human-readable string
    # ("url (action); ...") because the CSV flattens the loser objects;
    # in DB mode it is the full list of loser objects. Documented in
    # LINKING_API.md; the CSV cannot round-trip the redirect flags.
    return row


@app.get("/health")
def health():
    return {"status": "ok", "service": "wat-linking-api",
            "linking_migration_head": _linking_head(),
            "note": "local analysis only: no AI key, no re-crawl, redirects never auto-applied",
            "auth": "WAT_API_TOKEN set (Bearer required except /health)"
                    if os.environ.get("WAT_API_TOKEN") else "no WAT_API_TOKEN set (localhost use)"}


@app.post("/api/linking/crawls/{crawl_id}/analyze")
def analyze_crawl_endpoint(crawl_id: int, files_only: bool = False,
                           factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    try:
        outcome = run_linking.run(crawl_id, _outdir(crawl_id), factory,
                                  engine=engine, write_db=not files_only)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    result = outcome["result"]
    return {"crawl_id": crawl_id, "summary": result["summary"],
            "db_written": outcome["db_written"], "db_counts": outcome["db_counts"],
            "output_dir": str(_outdir(crawl_id)),
            "files": {k: str(v) for k, v in outcome["files"].items()},
            "html": str(outcome["html"]),
            "server_rules_note": "generated Apache/nginx rules are in the HTML report; "
                                 "review before applying, never auto-applied"}


@app.get("/api/linking/crawls/{crawl_id}/classifications")
def list_classifications(crawl_id: int,
                         classification: str = Query(None, pattern="^(valid|invalid|spam)$"),
                         limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                         factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    rows = _stored_or_404(factory, engine, crawl_id, url_classifications, "classifications",
                          coerce=_coerce_classification)
    if classification:
        rows = [r for r in rows if r["classification"] == classification]
    page = _paginate(rows, limit, offset)
    page["crawl_id"] = crawl_id
    return page


@app.get("/api/linking/crawls/{crawl_id}/recommendations")
def list_recommendations(crawl_id: int, source_url: str = Query(None),
                         limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                         factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    rows = _stored_or_404(factory, engine, crawl_id, link_recommendations,
                          "recommendations", coerce=_coerce_recommendation)
    if source_url:
        rows = [r for r in rows if r["source_url"] == source_url]
    page = _paginate(rows, limit, offset)
    page["crawl_id"] = crawl_id
    return page


@app.get("/api/linking/crawls/{crawl_id}/redirects")
def list_redirects(crawl_id: int, limit: int = Query(100, ge=1, le=500),
                   offset: int = Query(0, ge=0),
                   factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    rows = _stored_or_404(factory, engine, crawl_id, redirect_recommendations,
                          "redirects", coerce=_coerce_redirect)
    page = _paginate(rows, limit, offset)
    page["crawl_id"] = crawl_id
    return page


@app.get("/api/linking/crawls/{crawl_id}/cannibalization")
def list_cannibalization(crawl_id: int, limit: int = Query(100, ge=1, le=500),
                         offset: int = Query(0, ge=0),
                         factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    rows = _stored_or_404(factory, engine, crawl_id, cannibalization_groups, "cannibalization",
                          coerce=_coerce_cannibalization)
    page = _paginate(rows, limit, offset)
    page["crawl_id"] = crawl_id
    return page


@app.get("/api/linking/crawls/{crawl_id}/clusters")
def list_clusters(crawl_id: int, limit: int = Query(100, ge=1, le=500),
                  offset: int = Query(0, ge=0),
                  factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    rows = _csv_rows(crawl_id, "clusters")
    if rows is None:
        _not_analyzed(crawl_id)
    for row in rows:
        row["urls"] = [u for u in (row.get("urls") or "").split("; ") if u]
        row["top_terms"] = [t for t in (row.get("top_terms") or "").split("; ") if t]
    page = _paginate(rows, limit, offset)
    page["crawl_id"] = crawl_id
    return page


@app.get("/api/linking/crawls/{crawl_id}/export/{name}.csv")
def export_csv(crawl_id: int, name: str,
               factory=Depends(get_session_factory), engine=Depends(get_engine)):
    if name not in EXPORT_NAMES:
        raise HTTPException(status_code=404,
                            detail=f"unknown export {name}; one of {', '.join(EXPORT_NAMES)}")
    _crawl_or_404(factory, crawl_id)
    path = _outdir(crawl_id) / f"{name}.csv"
    if not path.exists():
        _not_analyzed(crawl_id)
    return FileResponse(path, media_type="text/csv; charset=utf-8",
                        filename=f"linking-crawl-{crawl_id}-{name}.csv")


@app.get("/api/linking/crawls/{crawl_id}/report.html")
def report_html(crawl_id: int, factory=Depends(get_session_factory), engine=Depends(get_engine)):
    _crawl_or_404(factory, crawl_id)
    path = _outdir(crawl_id) / "linking-report.html"
    if not path.exists():
        _not_analyzed(crawl_id)
    return FileResponse(path, media_type="text/html; charset=utf-8",
                        filename=f"linking-report-crawl-{crawl_id}.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("LINKING_PORT", "8012")))
