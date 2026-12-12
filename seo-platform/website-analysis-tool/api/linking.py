"""Internal-linking triggers: dashboard button + Ask AI chat.

New file; no existing file is touched by the logic here (api/main.py
only gains one include_router line, api/chat.py only gains the
intercept in the chat endpoint).

The linking engine itself (checks/linking.analyze_crawl) runs IN
PROCESS inside wat-api: the wat-api image already contains the whole
website-analysis-tool tree, so there is no separate linking service to
keep alive and no new port. The dashboard reaches these endpoints
through the existing same-origin proxy (/api/wat), and Ask AI calls the
same functions in-process. Auth is not done here: api/main.py mounts
this router with the require_api_token dependency, exactly like the
spider / chat / AI-review routers.

On-demand only: nothing here runs automatically on crawl finish. The
analysis runs when the user presses the dashboard button, asks in chat,
or downloads the workbook. Results are stored in the four linking
tables, so a second view is a fast read, never a re-run.

The API writes no files at runtime (read-only container): the CSV/HTML
outputs of run_linking.py are skipped. The workbook is built in memory.

One deliberate trade-off (no migration was added): clusters live only
in the analysis result, not in a table, so the stored summary has no
clusters count and the workbook endpoint re-runs the analysis
in-process to build all 5 sheets. The analysis is deterministic over
the stored crawl data (a finished crawl never changes), so the re-run
always matches what was stored. On Johna's 174-page site it takes
seconds; on a very large crawl the download button shows Preparing
while it runs. A link_clusters table + migration would remove the
re-run, if that ever matters.
"""
from __future__ import annotations

import io
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from checks.linking import analyze_crawl
from checks.linking.store import (
    TABLES,
    cannibalization_groups,
    link_recommendations,
    redirect_recommendations,
    tables_exist,
    url_classifications,
    write_results,
)
from db.models import Crawl
from db.session import SessionLocal

router = APIRouter(tags=["Internal linking"])

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Sheets of the linking workbook, in order. Columns mirror
# checks/linking/report.write_csvs exactly, so every sheet matches the
# CLI CSV output cell for cell.
SHEETS = (
    ("classifications", "Classifications",
     ["url", "classification", "reason_code", "evidence"]),
    ("recommendations", "Recommendations",
     ["source_url", "target_url", "score", "similarity", "shared_terms",
      "suggested_anchor", "anchor_source", "reason", "target_inlinks", "components"]),
    ("redirects", "Redirects",
     ["source_url", "target_url", "code", "reason", "evidence"]),
    ("cannibalization", "Cannibalization",
     ["group_id", "source", "confidence", "shared_keyword", "winner_url",
      "winner_reason", "urls", "losers", "recommendation"]),
    ("clusters", "Clusters",
     ["cluster_id", "label", "urls", "top_terms"]),
)

_NUMERIC_HEADERS = {"score", "similarity", "target_inlinks", "code"}
_NUMBER_RE = re.compile(r"^-?\d+(\.\d+)?$")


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


# ---------------------------------------------------------------- storage
def _crawl_or_404(session: Session, crawl_id: int) -> Crawl:
    crawl = session.get(Crawl, crawl_id)
    if crawl is None:
        raise HTTPException(404, f"no crawl with id {crawl_id}")
    return crawl


def _require_tables(engine) -> None:
    """Fail with the fix when the linking migration has not been applied."""
    if not tables_exist(engine):
        raise HTTPException(
            500,
            "Linking tables are missing. Run `alembic upgrade head` inside the "
            "wat-api container, then try again.")


def _any_stored(session: Session, crawl_id: int) -> bool:
    """True when any linking table holds rows for this crawl."""
    for table in TABLES:
        if session.execute(
                select(table.c.id).where(table.c.crawl_id == crawl_id).limit(1)).first():
            return True
    return False


def _analyze_and_store(crawl_id: int, factory, engine) -> dict:
    """Run the analysis and store it. Returns the full result dict.

    Reads the finished crawl read-only, then replaces this crawl's
    linking rows (write_results deletes first, so a re-run never
    duplicates). No files are written: the CSV/HTML outputs of
    run_linking.py are skipped because the API container is read-only.
    """
    _require_tables(engine)
    session = factory()
    try:
        crawl = session.get(Crawl, crawl_id)
        if crawl is None:
            raise HTTPException(404, f"no crawl with id {crawl_id}")
        if crawl.status != "done":
            raise HTTPException(
                409, f"crawl {crawl_id} is {crawl.status}; run the analysis when it finishes")
        result = analyze_crawl(session, crawl_id)
    finally:
        session.close()
    session = factory()
    try:
        db_counts = write_results(session, crawl_id, result)
        session.commit()
    finally:
        session.close()
    return {"result": result, "db_counts": db_counts}


def _stored_summary(crawl_id: int, factory, engine) -> dict | None:
    """Summary counts from the stored tables, or None when no analysis
    has been stored for this crawl. Clusters have no table (see the
    module docstring), so the stored summary carries no clusters count;
    the fresh analyze response does."""
    if not tables_exist(engine):
        return None
    session = factory()
    try:
        if not _any_stored(session, crawl_id):
            return None
        by_class = dict(session.execute(
            select(url_classifications.c.classification, func.count())
            .where(url_classifications.c.crawl_id == crawl_id)
            .group_by(url_classifications.c.classification)).all())
        total_recs = session.scalar(select(func.count()).select_from(link_recommendations)
                                    .where(link_recommendations.c.crawl_id == crawl_id)) or 0
        redir_total = session.scalar(select(func.count()).select_from(redirect_recommendations)
                                     .where(redirect_recommendations.c.crawl_id == crawl_id)) or 0
        redir_301 = session.scalar(select(func.count()).select_from(redirect_recommendations)
                                   .where(redirect_recommendations.c.crawl_id == crawl_id,
                                          redirect_recommendations.c.code == 301)) or 0
        redir_302 = session.scalar(select(func.count()).select_from(redirect_recommendations)
                                   .where(redirect_recommendations.c.crawl_id == crawl_id,
                                          redirect_recommendations.c.code == 302)) or 0
        can_total = session.scalar(select(func.count()).select_from(cannibalization_groups)
                                   .where(cannibalization_groups.c.crawl_id == crawl_id)) or 0
        total_pages = sum(by_class.values())
        return {
            "crawl_id": crawl_id,
            "total_pages": total_pages,
            "valid_pages": by_class.get("valid", 0),
            "classifications": {k: by_class.get(k, 0) for k in ("valid", "invalid", "spam")},
            "total_recommendations": total_recs,
            "redirects_total": redir_total,
            "redirects_301": redir_301,
            "redirects_302": redir_302,
            "cannibalization_groups": can_total,
            "cannibalization_top": [
                {"group_id": g.group_id, "source": g.source, "confidence": g.confidence,
                 "shared_keyword": g.shared_keyword, "winner_url": g.winner_url}
                # execute(), not scalars(): scalars() returns only the first
                # column (the int id), so g.group_id raised AttributeError.
                for g in session.execute(select(cannibalization_groups)
                                         .where(cannibalization_groups.c.crawl_id == crawl_id)
                                         .order_by(cannibalization_groups.c.id).limit(3)).all()],
        }
    finally:
        session.close()


def _top_recommendations(crawl_id: int, factory, limit: int = 5) -> list[dict]:
    """Highest-scored recommendations for this crawl, from the stored rows."""
    session = factory()
    try:
        rows = session.execute(
            select(link_recommendations)
            .where(link_recommendations.c.crawl_id == crawl_id)
            .order_by(link_recommendations.c.score.desc(), link_recommendations.c.id)
            .limit(limit)).all()
        return [dict(r._mapping) for r in rows]
    finally:
        session.close()


# ---------------------------------------------------------------- workbook
def _xlsx_cell(header, value):
    """Convert one cell to an xlsx value (mirrors the spider workbook
    builder). Numbers stay numeric. A cell starting with =, +, - or @
    is prefixed with a single quote so Excel never treats crawled
    content as a formula. Empty stays an empty string, not None:
    openpyxl drops a row whose cells are all None when saving."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        return value
    value = str(value)
    if value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    if header and header.strip().lower() in _NUMERIC_HEADERS and _NUMBER_RE.match(value.strip()):
        try:
            return int(value) if "." not in value else float(value)
        except ValueError:
            return value
    return value


def _sheet_rows(result: dict) -> list[tuple[str, list[str], list[list]]]:
    """(label, headers, rows) per sheet, from a fresh analysis result.
    Row shaping mirrors checks/linking/report.write_csvs exactly."""
    out = []
    out.append(("Classifications",
                ["url", "classification", "reason_code", "evidence"],
                [[c["url"], c["classification"], c["reason_code"],
                  json.dumps(c["evidence"], ensure_ascii=False)]
                 for c in result["classifications"]]))
    out.append(("Recommendations",
                ["source_url", "target_url", "score", "similarity", "shared_terms",
                 "suggested_anchor", "anchor_source", "reason", "target_inlinks", "components"],
                [[r["source_url"], r["target_url"], r["score"], r["similarity"],
                  "; ".join(r["shared_terms"]), r["suggested_anchor"], r["anchor_source"],
                  r["reason"], r["target_inlinks"],
                  json.dumps(r["components"], ensure_ascii=False)]
                 for r in result["recommendations"]]))
    out.append(("Redirects",
                ["source_url", "target_url", "code", "reason", "evidence"],
                [[r["source_url"], r["target_url"], r["code"], r["reason"],
                  json.dumps(r["evidence"], ensure_ascii=False)]
                 for r in result["redirects"]]))
    out.append(("Cannibalization",
                ["group_id", "source", "confidence", "shared_keyword", "winner_url",
                 "winner_reason", "urls", "losers", "recommendation"],
                [[g["group_id"], g["source"], g["confidence"], g["shared_keyword"],
                  g["winner_url"], g["winner_reason"], "; ".join(g["urls"]),
                  "; ".join(f"{loser['url']} ({loser['action']})" for loser in g["losers"]),
                  g["recommendation"]]
                 for g in result["cannibalization"]["groups"]]))
    out.append(("Clusters",
                ["cluster_id", "label", "urls", "top_terms"],
                [[c["cluster_id"], c["label"], "; ".join(c["urls"]), "; ".join(c["top_terms"])]
                 for c in result["clusters"]]))
    return out


def _build_workbook_bytes(result: dict) -> bytes:
    """One xlsx workbook in memory: one sheet per linking list, in
    SHEETS order. Raises RuntimeError when openpyxl is not installed."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        raise RuntimeError(
            "openpyxl is not installed. Add openpyxl to requirements.txt "
            "and rebuild the wat-api image.")
    wb = Workbook()
    wb.remove(wb.active)
    for label, headers, rows in _sheet_rows(result):
        ws = wb.create_sheet(label)
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
        for row in rows:
            ws.append([_xlsx_cell(headers[i] if i < len(headers) else "", value)
                       for i, value in enumerate(row)])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col, header in enumerate(headers, start=1):
            width = len(header)
            for (value,) in ws.iter_rows(min_col=col, max_col=col, values_only=True):
                if value is not None:
                    width = max(width, len(str(value)))
            ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = min(width + 2, 60)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- chat trigger
LINKING_PATTERNS = [
    r"internal\s+link",                    # internal link(s), internal linking
    r"\blinking\b",                        # linking check / recommendations / analysis
    r"link\s+(recommendations?|suggestions?)",
    r"(which|what)\s+pages?\s+should\s+link",
    r"kon\s+s[ae]\s+page.{0,40}link",      # kon sa/se page kis ko link kare
    r"kis\s+page\s+ko\s+link",             # kis page ko link kare / karna chahiye
    r"kis\s+ko\s+link\s+kar",              # kis ko link karo / kare
    r"pages?\s+with\s+no\s+internal\s+links?",
    r"no\s+internal\s+links?",
]


def is_linking_request(question: str) -> bool:
    """True when the user asks to check internal links, in English or
    Roman Urdu. Deliberately narrow: "broken links", "dead links",
    "external links", "inlinks" and "orphan pages" (the sitemap intent)
    do NOT match, so unrelated questions never trigger an analysis."""
    q = (question or "").lower()
    return any(re.search(rx, q) for rx in LINKING_PATTERNS)


def _path(url: str) -> str:
    """Short path form of a URL for chat replies."""
    try:
        from urllib.parse import urlsplit
        sp = urlsplit(url)
        return (sp.path or "/") + (f"?{sp.query}" if sp.query else "")
    except Exception:  # noqa: BLE001 - a weird URL still shows as-is
        return url


def linking_chat_answer(crawl_id: int, session: Session, domain: str) -> dict:
    """Answer a linking question in chat. Runs the analysis when no
    stored results exist for this crawl, otherwise reads the stored
    rows (fast). Returns the chat response payload: short summary, top
    recommendations, cannibalization warnings, and the workbook action.
    Never runs automatically: the chat endpoint only calls this when
    is_linking_request matched the user's question."""
    factory = factory_for(session)
    engine = session.get_bind()
    if not tables_exist(engine):
        return {"answer": ("Internal linking needs the linking tables. Run `alembic upgrade head` "
                           "inside the wat-api container, then ask again."),
                "mode": "rules", "model": None, "sources": [], "actions": []}
    summary = _stored_summary(crawl_id, factory, engine)
    fresh = None
    if summary is None:
        fresh = _analyze_and_store(crawl_id, factory, engine)
        summary = fresh["result"]["summary"]
    if fresh is not None:
        top = sorted(fresh["result"]["recommendations"],
                     key=lambda r: -r["score"])[:5]
        groups = fresh["result"]["cannibalization"]["groups"][:2]
    else:
        top = _top_recommendations(crawl_id, factory, limit=5)
        groups = []
        session2 = factory()
        try:
            groups = [dict(r._mapping) for r in session2.execute(
                select(cannibalization_groups)
                .where(cannibalization_groups.c.crawl_id == crawl_id)
                .order_by(cannibalization_groups.c.id).limit(2)).all()]
        finally:
            session2.close()
    cls = summary.get("classifications") or {}
    lines = [f"Internal linking analysis for crawl #{crawl_id} ({domain}):", "",
             f"- {summary.get('total_pages', 0)} pages checked, "
             f"{cls.get('valid', 0)} valid, {cls.get('invalid', 0)} invalid, "
             f"{cls.get('spam', 0)} spam.",
             f"- {summary.get('total_recommendations', 0)} link recommendations, "
             f"{summary.get('redirects_total', 0)} redirects "
             f"({summary.get('redirects_301', 0)} x 301, {summary.get('redirects_302', 0)} x 302), "
             f"{summary.get('cannibalization_groups', 0)} cannibalization groups"
             + (f", {summary.get('clusters')} clusters." if summary.get("clusters") is not None
                else ".")]
    if top:
        lines += ["", "Top recommendations:"]
        for n, r in enumerate(top, 1):
            anchor = r.get("suggested_anchor") or ""
            lines.append(f"{n}. `{_path(r['source_url'])}` → `{_path(r['target_url'])}` "
                         f"(score {r['score']:.2f}" + (f", anchor \"{anchor}\"" if anchor else "") + ")")
    if groups:
        lines += ["", "Cannibalization, needs a decision:"]
        for g in groups:
            lines.append(f"- Winner `{_path(g['winner_url'])}` vs "
                         f"{max(len(g['urls']) - 1, 1)} other page(s) sharing "
                         f"\"{g.get('shared_keyword') or ''}\" "
                         f"({g['source']}, {g['confidence']}). Pick one winner; "
                         "the others should link to it, not compete.")
    lines += ["", "Download the full workbook (5 sheets) from the button below."]
    return {"answer": "\n".join(lines), "mode": "rules", "model": None, "sources": [],
            "actions": [{"label": "Download linking xlsx",
                         "href": f"/api/crawls/{crawl_id}/linking/export.xlsx"}]}


# ---------------------------------------------------------------- endpoints
@router.post("/api/crawls/{crawl_id}/linking/analyze")
def analyze(crawl_id: int, s: Session = Depends(db)):
    """Run the internal linking analysis for a finished crawl, on user
    ask only. Stores the results so the dashboard and chat read them
    without re-running. 404 unknown crawl, 409 crawl not done, 500
    linking tables missing (run `alembic upgrade head`)."""
    factory = factory_for(s)
    outcome = _analyze_and_store(crawl_id, factory, s.get_bind())
    return {"crawl_id": crawl_id, "summary": outcome["result"]["summary"],
            "db_counts": outcome["db_counts"]}


@router.get("/api/crawls/{crawl_id}/linking")
def status(crawl_id: int, s: Session = Depends(db)):
    """Whether an analysis is stored for this crawl, with its summary
    counts. Never runs an analysis: the dashboard button and the chat
    question are the only triggers."""
    _crawl_or_404(s, crawl_id)
    summary = _stored_summary(crawl_id, factory_for(s), s.get_bind())
    return {"crawl_id": crawl_id, "analyzed": summary is not None, "summary": summary}


@router.get("/api/crawls/{crawl_id}/linking/recommendations")
def recommendations(crawl_id: int, limit: int = Query(100, ge=1, le=500),
                    offset: int = Query(0, ge=0), s: Session = Depends(db)):
    """Stored recommendations, highest score first. 404 when no
    analysis has been stored for this crawl."""
    _crawl_or_404(s, crawl_id)
    if not _any_stored(s, crawl_id):
        raise HTTPException(
            404, f"no linking analysis stored for crawl {crawl_id}; "
                 f"run POST /api/crawls/{crawl_id}/linking/analyze first")
    total = s.scalar(select(func.count()).select_from(link_recommendations)
                     .where(link_recommendations.c.crawl_id == crawl_id)) or 0
    rows = s.execute(select(link_recommendations)
                     .where(link_recommendations.c.crawl_id == crawl_id)
                     .order_by(link_recommendations.c.score.desc(),
                               link_recommendations.c.id)
                     .limit(limit).offset(offset)).all()
    return {"crawl_id": crawl_id, "total": total, "limit": limit, "offset": offset,
            "items": [dict(r._mapping) for r in rows]}


@router.get("/api/crawls/{crawl_id}/linking/export.xlsx")
def export_xlsx(crawl_id: int, s: Session = Depends(db)):
    """Download the linking results as one xlsx workbook (5 tabs).

    Runs the analysis in-process first, so the workbook always has all
    5 sheets including clusters (which have no table). The analysis is
    deterministic over the stored crawl data, so the workbook always
    matches what the dashboard shows. 404 unknown crawl, 409 crawl not
    done, 500 openpyxl missing or linking tables missing.
    """
    factory = factory_for(s)
    outcome = _analyze_and_store(crawl_id, factory, s.get_bind())
    try:
        content = _build_workbook_bytes(outcome["result"])
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="linking-crawl-{crawl_id}.xlsx"'},
    )
