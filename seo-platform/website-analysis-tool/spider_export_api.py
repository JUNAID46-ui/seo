"""Standalone API for the full SEO Spider report export. New file; no
existing file is touched.

Run it (from this folder):
    uvicorn spider_export_api:app --host 127.0.0.1 --port 8013

Port 8013 is the default: 8000, 8010, 8011, 8012, 8020-8023, 8080,
8090, 3000 and 3010 are already taken by the Paperform / WAT /
security / linking stacks. Override with env SPIDER_EXPORT_PORT.

Config (env only, no keys in files):
    DATABASE_URL            same value the WAT stack uses (falls back to
                            config.settings.database_url when unset)
    SPIDER_EXPORT_PORT      default 8013
    SPIDER_EXPORT_OUTPUT_DIR default ./spider-export-output
    WAT_API_TOKEN           optional. When set, every route except
                            /health requires header
                            ``Authorization: Bearer <token>`` (missing
                            or wrong token -> 401). When unset, local
                            requests are allowed without a token. The
                            API docs (/docs, /redoc, /openapi.json)
                            follow the same rule: open when no token is
                            set, 401 without a valid Bearer token when
                            one is set. /health stays public.

What it does: it reads a FINISHED crawl read-only and builds the full
Spider report, all 21 tabs plus summary and issues, as CSVs
(checks/spider_export.py, the same code the run_spider_export.py
CLI uses). It never crawls and never writes to the crawl tables;
generated files go only to the output directory. A GET export builds
the files for that crawl on first use and reuses them afterwards;
POST /export rebuilds them.
"""
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from checks.spider_export import (  # noqa: E402
    EXPORT_NAMES, TAB_KEYS, TAB_LABELS, build_tables, write_spider_export)
from db.models import Crawl  # noqa: E402

app = FastAPI(title="WAT Spider Export API",
              description="Full SEO Spider report export for a finished "
                          "WAT crawl: all 21 tabs plus summary and issues, "
                          "as CSVs or one zip. Read-only, no re-crawl.")

_engine_cache = {}


def get_engine():
    """Engine for the configured database. Tests override via app.state.engine."""
    engine = getattr(app.state, "engine", None)
    if engine is not None:
        return engine
    from config import settings  # noqa: E402 - lazy so importing never needs a live DB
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
    return Path(os.environ.get("SPIDER_EXPORT_OUTPUT_DIR", "spider-export-output"))


def _outdir(crawl_id):
    return get_outdir_base() / f"crawl-{crawl_id}"


@app.middleware("http")
async def _auth_middleware(request: Request, call_next):
    """Bearer auth mirroring the WAT auth patch and the linking API.
    /health is public; /docs, /redoc and /openapi.json are closed
    when a token is set, same rule as the linking API."""
    path = request.url.path
    needs_auth = path.startswith("/api/spider-export/") or path in (
        "/docs", "/redoc", "/openapi.json")
    if needs_auth:
        token = os.environ.get("WAT_API_TOKEN", "")
        if token and request.headers.get("Authorization", "") != f"Bearer {token}":
            return JSONResponse(
                status_code=401,
                content={"detail": "missing or invalid Bearer token "
                                   "(header: Authorization: Bearer <WAT_API_TOKEN>)"})
    return await call_next(request)


def _crawl_or_404(factory, crawl_id):
    session = factory()
    try:
        crawl = session.get(Crawl, crawl_id)
    finally:
        session.close()
    if crawl is None:
        raise HTTPException(status_code=404, detail=f"no crawl with id {crawl_id}")
    return crawl


def _ensure_export(factory, crawl_id, force=False):
    outdir = _outdir(crawl_id)
    zip_path = outdir / f"spider-export-crawl-{crawl_id}.zip"
    if not force and zip_path.exists():
        return zip_path
    session = factory()
    try:
        outcome = write_spider_export(session, crawl_id, outdir)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        session.close()
    return outcome["files"]["zip"]


@app.get("/health")
def health():
    return {"status": "ok", "service": "wat-spider-export-api",
            "tabs": len(TAB_KEYS),
            "note": "full Spider report export: 21 tabs + summary + issues; "
                    "read-only, no re-crawl",
            "auth": "WAT_API_TOKEN set (Bearer required except /health)"
                    if os.environ.get("WAT_API_TOKEN") else "no WAT_API_TOKEN set (localhost use)"}


@app.get("/api/spider-export/crawls/{crawl_id}/tabs")
def list_tabs(crawl_id: int, factory=Depends(get_session_factory)):
    _crawl_or_404(factory, crawl_id)
    session = factory()
    try:
        tables = build_tables(session, crawl_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        session.close()
    return {"crawl_id": crawl_id,
            "tabs": [{"key": k, "label": TAB_LABELS[k],
                      "columns": tables[k]["columns"],
                      "rows": len(tables[k]["rows"])} for k in TAB_KEYS],
            "extra": [{"key": "summary", "label": "Summary",
                       "rows": len(tables["summary"]["rows"])},
                      {"key": "issues", "label": "Issues",
                       "rows": len(tables["issues"]["rows"])}]}


@app.post("/api/spider-export/crawls/{crawl_id}/export")
def build_export(crawl_id: int, factory=Depends(get_session_factory)):
    _crawl_or_404(factory, crawl_id)
    zip_path = _ensure_export(factory, crawl_id, force=True)
    session = factory()
    try:
        tables = build_tables(session, crawl_id)
    finally:
        session.close()
    return {"crawl_id": crawl_id,
            "files": {name: f"{name}.csv" for name in EXPORT_NAMES},
            "zip": zip_path.name,
            "rows": {name: len(tables[name]["rows"]) for name in EXPORT_NAMES}}


@app.get("/api/spider-export/crawls/{crawl_id}/export/{name}.csv")
def export_csv(crawl_id: int, name: str, factory=Depends(get_session_factory)):
    if name not in EXPORT_NAMES:
        raise HTTPException(status_code=404,
                            detail=f"unknown export {name}; one of {', '.join(EXPORT_NAMES)}")
    _crawl_or_404(factory, crawl_id)
    _ensure_export(factory, crawl_id)
    path = _outdir(crawl_id) / f"{name}.csv"
    return FileResponse(path, media_type="text/csv; charset=utf-8",
                        filename=f"spider-crawl-{crawl_id}-{name}.csv")


@app.get("/api/spider-export/crawls/{crawl_id}/export-all.zip")
def export_all(crawl_id: int, factory=Depends(get_session_factory)):
    _crawl_or_404(factory, crawl_id)
    zip_path = _ensure_export(factory, crawl_id)
    return FileResponse(zip_path, media_type="application/zip",
                        filename=f"spider-export-crawl-{crawl_id}.zip")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1",
                port=int(os.environ.get("SPIDER_EXPORT_PORT", "8013")))
