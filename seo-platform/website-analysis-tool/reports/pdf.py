"""PDF audit report: an HTML template rendered with Jinja2 and printed by headless Chromium."""
import re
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


def _t_filter(ctx, text):
    fn = ctx.get("t")
    return fn(text) if callable(fn) else text


from jinja2 import pass_context  # noqa: E402

env.filters["t"] = pass_context(_t_filter)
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


# Report language. Headings, labels and the fixed notes are translated;
# problem titles, details and fixes come from the checks and stay English.
REPORT_UR = {
    "Technical SEO audit": "Technical SEO audit report",
    "Crawled": "Crawl ki tareekh",
    "Prepared for": "Kis ke liye",
    "Prepared by": "Tayyar kiya",
    "Report generated": "Report bani",
    "Health score": "Health score",
    "URLs crawled": "Check kiye gaye URLs",
    "Problems found": "Masle mile",
    "Root causes": "Asal wajah",
    "HEALTH_NOTE": ("Health score 100 se shuru hota hai aur har masle par number kat'te hain, is hisaab se ke masla kitna "
                    "sangeen hai aur site ke kitne hisse par asar karta hai. Ye audits ke darmiyan taraqqi dekhne ka tareeqa "
                    "hai, Google ka koi metric nahi."),
    "Summary": "Khulasa",
    "Site at a glance": "Site ek nazar mein",
    "Problems by priority": "Masle ahmiyat ke hisaab se",
    "QUICK_NOTE": "Quick win ka asar zyada aur mehnat kam hoti hai. Strategic kaam mein developer ka zyada waqt lagta hai.",
    "FIX_FIRST": "Pehle ye {n} cheezein theek karein",
    "AI review": "AI review",
    "Fix-first roadmap": "Kaam ki tarteeb",
    "Action plan": "Kaam ka plan",
    "ACTION_NOTE": ("Har masla, us tarteeb mein jis mein kaam karna hai. Priority = asar x mutasir pages x page ki "
                    "ahmiyat, taqseem mehnat."),
    "Score": "Score", "Task": "Kaam", "Impact": "Asar", "Effort": "Mehnat", "Pages": "Pages", "Where to fix": "Kahan theek karein",
    "Page speed": "Page ki speed",
    "Appendix: affected URLs": "Zameema: mutasir URLs",
    "APPENDIX_NOTE": "Har masle ke 40 URLs tak. Poori list dashboard aur CSV export mein hai.",
}
REPORT_EN = {
    "HEALTH_NOTE": ("The health score starts at 100 and loses points for every problem, weighted by how serious it is and "
                    "how much of the site it affects. It is a way to track progress between audits, not a Google metric."),
    "QUICK_NOTE": "Quick wins are high impact and low effort. Strategic items need more development time.",
    "FIX_FIRST": "The {n} things to fix first",
    "ACTION_NOTE": ("Every problem found, in the order to work on them. Priority = impact x pages affected x page "
                    "importance, divided by effort."),
    "APPENDIX_NOTE": "Up to 40 URLs per problem. The full lists are in the dashboard and the CSV export.",
}


def branding(lang: str | None = None) -> dict:
    """White-label values from Settings (agency name, colour, logo) and the
    report language: ?lang= wins, then the saved default."""
    from api.appsettings import effective

    lang = lang if lang in ("en", "ur") else (effective("report_language") or "en")
    color = str(effective("brand_color") or "#1f4fd1")
    if not re.match(r"^#[0-9a-fA-F]{6}$", color):
        color = "#1f4fd1"
    logo = str(effective("logo_data_url") or "")
    if not re.match(r"^data:image/(png|jpeg|svg\+xml|webp);base64,", logo):
        logo = ""
    return {"agency": str(effective("agency_name") or "").strip(), "color": color, "logo": logo, "lang": lang}


def render_html(s, crawl_id: int, lang: str | None = None) -> str:
    brand = branding(lang)
    table = REPORT_UR if brand["lang"] == "ur" else REPORT_EN
    tmpl = env.get_template("report.html")
    return tmpl.render(**report_data(s, crawl_id), brand=brand, lang=brand["lang"],
                       t=lambda text: table.get(text, text))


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


async def _render_pdf(html: str, domain: str, agency: str = "") -> bytes:
    from html import escape

    from playwright.async_api import async_playwright
    label = f"{escape(agency)} · " if agency else ""
    footer = (f'<div style="width:100%;font-size:8px;color:#6b7079;padding:0 16mm;display:flex;justify-content:space-between;'
              f'font-family:Helvetica,Arial,sans-serif"><span>{label}{escape(domain)} · Technical SEO audit</span>'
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


def render_pdf(html: str, domain: str, agency: str = "") -> bytes:
    """Render the report HTML to PDF bytes.

    The whole render (launch + content + print) is bounded by
    PDF_RENDER_TIMEOUT_S. A timeout raises TimeoutError naming the domain
    and the budget; it never yields a partial PDF, and the browser is
    closed by _render_pdf's finally before the error propagates."""
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    try:
        return asyncio.run(asyncio.wait_for(_render_pdf(html, domain, agency), timeout=PDF_RENDER_TIMEOUT_S))
    except (TimeoutError, PlaywrightTimeoutError) as e:
        raise TimeoutError(f"PDF report for {domain} timed out after {PDF_RENDER_TIMEOUT_S}s") from e
