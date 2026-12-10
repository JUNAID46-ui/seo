"""PDF audit report: an HTML template rendered with Jinja2 and printed by headless Chromium."""
import asyncio
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import func, or_, select

from config import settings
from db.models import AiReview, Crawl, GscData, Issue, Page, PsiResult, RootCause, Site, SitemapUrl, Template, INTERNAL_PAGE_SOURCES, AI_REVIEW_STATUS_READY

HERE = Path(__file__).resolve().parent
env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]))
CAT_ORDER = {"Critical": 0, "Quick win": 1, "Strategic": 2, "Nice to have": 3}
IMPACT_WORD = {5: "Critical", 4: "High", 3: "Medium", 2: "Low", 1: "Low"}
EFFORT_WORD = {1: "Under an hour", 2: "A few hours", 3: "One to two days", 4: "Several days", 5: "Project"}


def _short(u: str) -> str:
    p = urlsplit(u)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def _plain(v) -> str:
    """Stored review text as plain text for the PDF: markdown bold markers
    would print literally in the Chromium template, so drop them."""
    return ("" if v is None else str(v)).replace("**", "").strip()


def get_ai_review(s, crawl_id: int) -> dict | None:
    """The stored AI review for one crawl, or None when there is none to show.

    Only a ``ready`` review is ever shown, and only when it actually carries
    a summary, findings or roadmap. An "unavailable" review (no key, model
    down) and a crawl with no stored review both render exactly as before.
    The model is never re-run here and nothing is fetched live. A failure
    reading the (optional) ai_reviews table must not break the report, so
    any error also yields None."""
    try:
        row = s.scalar(select(AiReview).where(AiReview.crawl_id == crawl_id))
    except Exception:  # noqa: BLE001  review is an optional enhancement
        return None
    if row is None or row.status != AI_REVIEW_STATUS_READY:
        return None
    stored = row.review or {}
    summary = _plain(row.summary) or _plain(stored.get("summary"))
    findings = []
    for f in stored.get("findings") or []:
        if not isinstance(f, dict) or not _plain(f.get("title")):
            continue
        findings.append({"title": _plain(f.get("title")), "evidence_url": _plain(f.get("evidence_url")),
                         "evidence_fact": _plain(f.get("evidence_fact")),
                         "business_impact": _plain(f.get("business_impact")),
                         "why_it_matters": _plain(f.get("why_it_matters")), "fix": _plain(f.get("fix")),
                         "priority": (_plain(f.get("priority")) or "medium").lower()})
    roadmap = []
    for step in stored.get("roadmap") or []:
        if not isinstance(step, dict) or not _plain(step.get("action")):
            continue
        roadmap.append({"action": _plain(step.get("action")), "why_first": _plain(step.get("why_first"))})
    if not summary and not findings and not roadmap:
        return None
    return {"summary": summary, "findings": findings, "roadmap": roadmap, "model": row.model,
            "created_at": row.created_at.isoformat() if row.created_at else None}


def report_data(s, crawl_id: int) -> dict:
    c = s.get(Crawl, crawl_id)
    if not c:
        raise ValueError("Crawl not found")
    site = s.get(Site, c.site_id)
    cnt = lambda *w: s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id, *w))
    issues = sorted(s.scalars(select(Issue).where(Issue.crawl_id == crawl_id)), key=lambda i: (CAT_ORDER.get(i.category, 9), -i.priority))
    causes = list(s.scalars(select(RootCause).where(RootCause.crawl_id == crawl_id).order_by(RootCause.rank.desc())))
    by_key = {i.key: i for i in issues}
    top = causes[:5]
    explained = {k for rc in causes for k in rc.issue_keys}
    totals = {
        # "pages" is every internal URL fetched (found by links or only in the
        # sitemap); headline numbers use it so "X of them can appear in Google"
        # and the error/redirect rows all describe the same set of URLs.
        # "crawled" stays the link-found subset.
        "crawled": cnt(Page.source == "crawl"), "pages": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES)),
        "indexable": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), Page.indexable.is_(True)),
        "errors": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), or_(Page.status >= 400, Page.status == 0)),
        "redirects": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), Page.status.between(300, 399)),
        "sitemap": s.scalar(select(func.count(func.distinct(SitemapUrl.url))).where(SitemapUrl.crawl_id == crawl_id)),
    }
    stats = c.stats or {}
    prev = s.scalar(select(Crawl).where(Crawl.site_id == c.site_id, Crawl.id < c.id, Crawl.status == "done").order_by(Crawl.id.desc()).limit(1))
    diff = None
    if prev:
        old = {i.key: i.title for i in s.scalars(select(Issue).where(Issue.crawl_id == prev.id))}
        cur = {i.key: i.title for i in issues}
        diff = {"previous": prev.id, "previous_date": prev.started_at, "previous_health": (prev.stats or {}).get("health"),
                "fixed": [old[k] for k in old if k not in cur], "new": [cur[k] for k in cur if k not in old]}
    gsc = s.scalar(select(GscData).where(GscData.crawl_id == crawl_id, GscData.kind == "summary"))
    return {
        "crawl": c, "site": site, "stats": stats, "totals": totals, "issues": issues, "causes": causes, "top": top, "by_key": by_key,
        "unexplained": [i for i in issues if i.key not in explained and (i.module or "").strip().lower() != "opportunity"],
        "top_solves": len({k for rc in top for k in rc.issue_keys if k in by_key}),
        "counts": stats.get("counts", {}), "health": stats.get("health"),
        "templates": list(s.scalars(select(Template).where(Template.crawl_id == crawl_id).order_by(Template.page_count.desc()))),
        "psi": [r.data for r in s.scalars(select(PsiResult).where(PsiResult.crawl_id == crawl_id))],
        "gsc": gsc.data if gsc else None, "diff": diff, "ai_review": get_ai_review(s, crawl_id),
        "generated": datetime.now().strftime("%d %B %Y"), "crawl_date": (c.started_at or datetime.now()).strftime("%d %B %Y"),
        "IMPACT_WORD": IMPACT_WORD, "EFFORT_WORD": EFFORT_WORD, "short": _short, "fonts": (HERE / "fonts").as_uri(),
    }


def render_html(s, crawl_id: int) -> str:
    return env.get_template("report.html").render(**report_data(s, crawl_id))


# Whole-render wall-clock budget for the PDF report (seconds). A large audit
# report can legitimately take a while to lay out and print, so this is
# generous, but a hung render must not pin the API worker forever. 120 s
# matches the PageSpeed integration timeout in this tree; the designed-PDF
# call in reports/paperform.py allows 180 s.
# Playwright 1.49 gives Page.pdf() no timeout parameter (it is a raw
# Page.printToPDF CDP call, and neither does evaluate()), so the bound is
# enforced with asyncio.wait_for around the whole render; the per-call
# timeouts below fail fast inside it. Playwright timeouts are milliseconds.
PDF_RENDER_TIMEOUT_S = 120
PDF_RENDER_TIMEOUT_MS = PDF_RENDER_TIMEOUT_S * 1000


async def _render_pdf(html: str, domain: str) -> bytes:
    from playwright.async_api import async_playwright
    footer = (f'<div style="width:100%;font-size:8px;color:#6b7079;padding:0 16mm;display:flex;justify-content:space-between;'
              f'font-family:Helvetica,Arial,sans-serif"><span>{domain} · Technical SEO audit</span>'
              f'<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=settings.chrome_path or None, args=["--no-sandbox", "--disable-dev-shm-usage"],
                                          timeout=PDF_RENDER_TIMEOUT_MS)
        try:
            page = await browser.new_page()
            page.set_default_timeout(PDF_RENDER_TIMEOUT_MS)
            await page.set_content(html, wait_until="load", timeout=PDF_RENDER_TIMEOUT_MS)
            await page.evaluate("document.fonts.ready")
            return await page.pdf(format="A4", print_background=True, display_header_footer=True, header_template="<span></span>",
                                  footer_template=footer, margin={"top": "16mm", "bottom": "18mm", "left": "16mm", "right": "16mm"})
        finally:
            # Best-effort close: on a timeout the render is already failing,
            # and a close error must not replace that error (or mask the
            # timeout the caller has to see).
            try:
                await browser.close()
            except Exception:  # noqa: BLE001  cleanup must never mask the render error
                pass


def render_pdf(html: str, domain: str) -> bytes:
    """Render the report HTML to PDF bytes.

    The whole render (launch + content + print) is bounded by
    PDF_RENDER_TIMEOUT_S. A timeout raises TimeoutError naming the domain
    and the budget; it never yields a partial PDF, and the browser is
    closed by _render_pdf's finally before the error propagates."""
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    try:
        return asyncio.run(asyncio.wait_for(_render_pdf(html, domain), timeout=PDF_RENDER_TIMEOUT_S))
    except (TimeoutError, PlaywrightTimeoutError) as e:
        raise TimeoutError(f"PDF report for {domain} timed out after {PDF_RENDER_TIMEOUT_S}s") from e
