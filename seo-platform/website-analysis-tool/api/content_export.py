"""Content-export triggers: dashboard button + Ask AI chat.

New file; no existing file is touched by the logic here (api/main.py
only gains one include_router line, api/chat.py only gains the
intercept in the chat endpoint, dashboard CrawlView.js only gains one
tab and one view line).

The export engine itself (checks.content_extract.write_content_export)
runs IN PROCESS inside wat-api: the wat-api image already contains the
whole website-analysis-tool tree, so there is no separate service to
keep alive and no new port. The dashboard reaches these endpoints
through the existing same-origin proxy (/api/wat), and Ask AI calls the
same functions in-process. Auth is not done here: api/main.py mounts
this router with the require_api_token dependency, exactly like the
spider / chat / AI-review / linking routers.

On-demand only: nothing here runs automatically on crawl finish. The
export runs when the user presses the dashboard button, asks in chat,
or downloads the zip. Results are cached on disk under
/tmp/content-export-output/crawl-<id>/ (the only writable path in the
read-only wat-api container), so a second view or download is a fast
read, never a re-run. The export is deterministic over the stored
crawl data (a finished crawl never changes), so a cached result always
matches a fresh run. CONTENT_EXPORT_DIR overrides the cache base, for
tests. One .md file per page, plus index.csv, plus one zip of all of
it, exactly as the CLI (run_content_export.py) produces.

One deliberate trade-off (no migration was added, no table stores the
result): if the wat-api container is recreated, /tmp is empty and the
next view re-runs the export. On Johna's 174-page site that takes
seconds; on a very large crawl the button shows Extracting while it
runs. The chat call has the same 70-second limit as the linking
answer: if it times out, the zip is still cached and a repeat ask
returns the summary immediately.
"""
from __future__ import annotations

import csv
import os
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session, sessionmaker

from checks.content_extract import INDEX_COLUMNS, write_content_export
from db.models import Crawl
from db.session import SessionLocal

router = APIRouter(tags=["Content export"])

ZIP_MEDIA_TYPE = "application/zip"

DEFAULT_CACHE_BASE = "/tmp/content-export-output"


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def factory_for(session: Session):
    """Session factory bound to the same engine as ``session``.

    The router and chat endpoints build the factory from their own
    request session, so tests that override the db dependency get a
    factory on the test database with no module-level engine.
    """
    return sessionmaker(bind=session.get_bind(), expire_on_commit=False)


def _outdir(crawl_id: int) -> Path:
    """Cache directory for this crawl's export. Read at call time so
    tests can point it at a tmp dir with CONTENT_EXPORT_DIR."""
    base = os.environ.get("CONTENT_EXPORT_DIR", DEFAULT_CACHE_BASE)
    return Path(base) / f"crawl-{crawl_id}"


def _zip_name(crawl_id: int) -> str:
    return f"content-export-crawl-{crawl_id}.zip"


def _read_index(outdir: Path) -> list[dict] | None:
    """Rows of the cached index.csv, or None when there is no export
    cached for this crawl. word_count comes back as an int."""
    index_path = outdir / "index.csv"
    if not index_path.is_file():
        return None
    with index_path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        try:
            row["word_count"] = int(row.get("word_count") or 0)
        except ValueError:
            row["word_count"] = 0
    return rows


def _cached(crawl_id: int) -> dict | None:
    """The cached export for this crawl, or None. Both the zip and
    index.csv must exist; a half-written export does not count."""
    outdir = _outdir(crawl_id)
    zip_path = outdir / _zip_name(crawl_id)
    if not zip_path.is_file():
        return None
    rows = _read_index(outdir)
    if rows is None:
        return None
    return {"outdir": outdir, "zip": zip_path, "rows": rows}


def _summary(rows: list[dict]) -> dict:
    exported = sum(1 for r in rows if r.get("status") == "exported")
    return {"exported": exported, "skipped": len(rows) - exported,
            "total": len(rows)}


def _run_export(crawl_id: int, factory) -> dict:
    """Run the export for a finished crawl and return the cached
    result. Reads the crawl read-only; writes only the cache dir.
    404 unknown crawl, 409 crawl not done."""
    session = factory()
    try:
        crawl = session.get(Crawl, crawl_id)
        if crawl is None:
            raise HTTPException(404, f"no crawl with id {crawl_id}")
        if crawl.status != "done":
            raise HTTPException(
                409, f"crawl {crawl_id} is {crawl.status}; run the export when it finishes")
        write_content_export(session, crawl_id, _outdir(crawl_id))
    finally:
        session.close()
    cached = _cached(crawl_id)
    if cached is None:  # pragma: no cover - write_content_export always writes both
        raise HTTPException(500, f"content export for crawl {crawl_id} produced no files")
    return cached


def _crawl_or_404(session: Session, crawl_id: int) -> Crawl:
    crawl = session.get(Crawl, crawl_id)
    if crawl is None:
        raise HTTPException(404, f"no crawl with id {crawl_id}")
    return crawl


# ---------------------------------------------------------------- chat trigger
CONTENT_PATTERNS = [
    r"content\s+(extract\w*|export\w*|download\w*|extraction)",
    # extract/export/download the (page) content
    r"(extract\w*|export\w*|download\w*)\s+(the\s+)?(page\s+)?content\b",
    r"har\s+page\s+ka\s+content",          # har page ka content nikal do
    r"pages?\s+ka\s+content",              # pages ka content extract karo
    r"content\s+nikal\w*",                # content nikal do / nikalna hai
    r"wordpress.{0,40}\bcontent\b",        # wordpress se content nikalna
    r"\bcontent\b.{0,40}wordpress",
    r"migration\s+export",                # migration export (WordPress to custom)
    r"\.md\s+file\s+per\s+page",           # one .md file per page
    r"content.{0,30}\.md\b",              # content ... .md file
]

# Questions about other features that also mention content. These must
# never trigger a content export.
CONTENT_GUARDS = ("spider", "thin content", "duplicate content",
                  "freshness", "integrity", "content issues")


def is_content_export_request(question: str) -> bool:
    """True when the user asks to extract/export the crawled pages'
    content, in English or Roman Urdu. Deliberately narrow: "thin
    content", "duplicate content", "content issues", "content
    freshness" and the spider export do NOT match, so unrelated
    questions never trigger an export."""
    q = (question or "").lower()
    if any(guard in q for guard in CONTENT_GUARDS):
        return False
    return any(re.search(rx, q) for rx in CONTENT_PATTERNS)


def _path(url: str) -> str:
    """Short path form of a URL for chat replies."""
    try:
        from urllib.parse import urlsplit
        sp = urlsplit(url)
        return (sp.path or "/") + (f"?{sp.query}" if sp.query else "")
    except Exception:  # noqa: BLE001 - a weird URL still shows as-is
        return url


def content_export_chat_answer(crawl_id: int, session: Session, domain: str) -> dict:
    """Answer a content-export question in chat. Runs the export when
    no cached result exists for this crawl, otherwise reads the cache
    (fast). Returns the chat response payload: short summary, skipped
    reasons, sample files, and the zip download action. Never runs
    automatically: the chat endpoint only calls this when
    is_content_export_request matched the user's question."""
    factory = factory_for(session)
    crawl = session.get(Crawl, crawl_id)
    if crawl is None:
        return {"answer": f"No crawl with id {crawl_id}.",
                "mode": "rules", "model": None, "sources": [], "actions": []}
    cached = _cached(crawl_id)
    if cached is None:
        cached = _run_export(crawl_id, factory)
    rows = cached["rows"]
    summary = _summary(rows)
    reasons: dict[str, int] = {}
    for row in rows:
        if row.get("status") != "exported":
            reason = row.get("reason") or "skipped"
            reasons[reason] = reasons.get(reason, 0) + 1
    exported_files = [r["file"] for r in rows if r.get("status") == "exported"][:3]
    lines = [f"Content extraction for crawl #{crawl_id} ({domain}):", "",
             f"- {summary['exported']} pages exported as .md, "
             f"{summary['skipped']} skipped, {summary['total']} total."]
    if reasons:
        lines.append("- Skipped: " + ", ".join(
            f"{count} x {reason}" for reason, count in sorted(reasons.items())) + ".")
    if exported_files:
        lines += ["", "First files:"]
        for name in exported_files:
            lines.append(f"- `{name}`")
    lines += ["", "Each .md file has the page metadata (URL, title, description, "
              "H1, canonical) plus the page content, with nav, footer, sidebar "
              "and ads removed. No AI key, it reads the stored crawl HTML.",
              "", "Download the zip (one .md per page + index.csv) from the button below."]
    return {"answer": "\n".join(lines), "mode": "rules", "model": None, "sources": [],
            "actions": [{"label": "Download content zip",
                         "href": f"/api/crawls/{crawl_id}/content-export/download"}]}


# ---------------------------------------------------------------- endpoints
@router.post("/api/crawls/{crawl_id}/content-export/run")
def run(crawl_id: int, s: Session = Depends(db)):
    """Run the content extraction for a finished crawl, on user ask
    only. Caches the .md files, index.csv and zip under /tmp so the
    dashboard and chat read them without re-running. 404 unknown
    crawl, 409 crawl not done."""
    _crawl_or_404(s, crawl_id)
    cached = _run_export(crawl_id, factory_for(s))
    summary = _summary(cached["rows"])
    return {"crawl_id": crawl_id, "exported": summary["exported"],
            "skipped": summary["skipped"], "total": summary["total"],
            "zip": _zip_name(crawl_id)}


@router.get("/api/crawls/{crawl_id}/content-export")
def status(crawl_id: int, s: Session = Depends(db)):
    """Whether an export is cached for this crawl, with its summary
    counts. Never runs an export: the dashboard button and the chat
    question are the only triggers."""
    _crawl_or_404(s, crawl_id)
    cached = _cached(crawl_id)
    if cached is None:
        return {"crawl_id": crawl_id, "exported": False, "summary": None}
    return {"crawl_id": crawl_id, "exported": True,
            "summary": _summary(cached["rows"])}


@router.get("/api/crawls/{crawl_id}/content-export/pages")
def pages(crawl_id: int, limit: int = Query(100, ge=1, le=500),
          offset: int = Query(0, ge=0), s: Session = Depends(db)):
    """Cached index rows, URL order. 404 when no export has been run
    for this crawl yet."""
    _crawl_or_404(s, crawl_id)
    cached = _cached(crawl_id)
    if cached is None:
        raise HTTPException(
            404, f"no content export cached for crawl {crawl_id}; "
                 f"run POST /api/crawls/{crawl_id}/content-export/run first")
    rows = cached["rows"]
    return {"crawl_id": crawl_id, "total": len(rows), "limit": limit,
            "offset": offset, "items": rows[offset:offset + limit]}


@router.get("/api/crawls/{crawl_id}/content-export/download")
def download(crawl_id: int, s: Session = Depends(db)):
    """Download the content export as one zip (one .md per page +
    index.csv). Runs the export first when nothing is cached, so the
    zip always exists. 404 unknown crawl, 409 crawl not done."""
    _crawl_or_404(s, crawl_id)
    cached = _cached(crawl_id)
    if cached is None:
        cached = _run_export(crawl_id, factory_for(s))
    return Response(
        content=cached["zip"].read_bytes(),
        media_type=ZIP_MEDIA_TYPE,
        headers={"Content-Disposition":
                 f'attachment; filename="{_zip_name(crawl_id)}"'},
    )
