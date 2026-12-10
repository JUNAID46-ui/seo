"""Designed PDF report through PDF Studio (the bundled Paperform Laravel service).

The crawl is turned into Paperform's content markup (KPI cards, charts, tables, callouts) and posted to
its /api/generate-pdf endpoint, which renders it with the chosen template and cover design.

Dompdf (inside PDF Studio) slows down sharply on long tables, so tables are capped and long URL lists
are written as plain lists. A normal audit renders in 2 to 4 seconds.
"""
import httpx
from sqlalchemy import func, select

from config import settings
from db.models import Page, INTERNAL_PAGE_SOURCES
from reports.pdf import EFFORT_WORD, IMPACT_WORD, report_data

CAT_ORDER = ["Critical", "Quick win", "Strategic", "Nice to have"]
MAX_ROWS = 12


def _cell(v) -> str:
    s = "" if v is None else str(v)
    return s.replace("|", "/").replace("\n", " ").strip()[:140]


def _short(u: str) -> str:
    from urllib.parse import urlsplit
    p = urlsplit(u or "")
    return (p.path or "/") + (f"?{p.query}" if p.query else "") if p.scheme else (u or "")


def _table(rows: list[dict], max_rows: int = MAX_ROWS, max_cols: int = 5) -> str:
    if not rows:
        return ""
    cols = list(rows[0].keys())[:max_cols]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows[:max_rows]:
        lines.append("| " + " | ".join(_cell(_short(r.get(c)) if isinstance(r.get(c), str) and str(r.get(c)).startswith("http") else r.get(c)) for c in cols) + " |")
    more = f"\n\n*{len(rows) - max_rows} more rows in the dashboard.*" if len(rows) > max_rows else ""
    return "\n".join(lines) + more


def build_sections(s, crawl_id: int) -> tuple[dict, list[dict]]:
    d = report_data(s, crawl_id)
    site, t, issues, causes = d["site"], d["totals"], d["issues"], d["causes"]
    by_key = d["by_key"]
    counts = d["counts"]
    sections = []

    # 1. Summary
    cov = by_key.get("crawl-coverage")
    body = [f"We crawled **{t['crawled']} URLs** on {site.domain}. {t['indexable']} of them can appear in Google. "
            f"We found **{len(issues)} problems**, and they trace back to **{len(causes)} underlying causes**. "
            f"The {min(5, len(causes))} causes at the top of this report account for {d['top_solves']} of the problems, and most of them are fixed in one place.",
            "", "::: kpis",
            f"{d['health'] if d['health'] is not None else 'n/a'} | Health score | out of 100",
            f"{t['crawled']} | URLs crawled | {t['indexable']} indexable",
            f"{len(issues)} | Problems | {counts.get('Critical', 0)} critical",
            f"{len(causes)} | Root causes | fix these first", ":::"]
    if cov:
        body += ["", "::: warning Partial crawl", _cell(cov.detail), ":::"]
    if d["stats"].get("mode") == "js":
        body += ["", "::: callout Browser crawl", "This site builds its content with JavaScript, so every page was rendered in Chromium before analysis.", ":::"]
    if d["diff"]:
        df = d["diff"]
        body += ["", f"Since the previous audit (#{df['previous']}): **{len(df['fixed'])}** problems fixed, **{len(df['new'])}** new."]
    sections.append({"heading": "Summary", "body": "\n".join(body)})

    # 2. AI review (stored review only; a crawl with none renders as before)
    review = d.get("ai_review")
    if review:
        rb = []
        if review.get("summary"):
            rb += [str(review["summary"]).replace("\n", " ").strip(), ""]
        if review.get("findings"):
            rb.append("## What the AI review found")
            for n, f in enumerate(review["findings"], 1):
                rb.append(f"{n}. **{_cell(f.get('title'))}**")
                if f.get("evidence_fact"):
                    rb.append(f"Evidence: {_cell(f.get('evidence_fact'))}" + (f" ({_short(f['evidence_url'])})" if f.get("evidence_url") else ""))
                if f.get("why_it_matters"):
                    rb.append(_cell(f.get("why_it_matters")))
                if f.get("business_impact"):
                    rb.append(f"What this costs: {_cell(f.get('business_impact'))}")
                if f.get("fix"):
                    rb.append(f"What to do: {_cell(f.get('fix'))}")
                rb.append("")
        if review.get("roadmap"):
            rb.append("## Fix-first roadmap")
            for n, step in enumerate(review["roadmap"], 1):
                rb.append(f"{n}. **{_cell(step.get('action'))}**" + (f" {_cell(step.get('why_first'))}" if step.get("why_first") else ""))
        sections.append({"heading": "AI review", "body": "\n".join(rb)[:19000]})

    # 3. Charts
    q = lambda *w: s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES), *w))
    codes = [("2xx", q(Page.status.between(200, 299))), ("3xx", q(Page.status.between(300, 399))),
             ("4xx", q(Page.status.between(400, 499))), ("5xx / errors", q((Page.status >= 500) | (Page.status == 0)))]
    depth = s.execute(select(Page.depth, func.count()).where(Page.crawl_id == crawl_id, Page.source == "crawl", Page.depth.is_not(None)).group_by(Page.depth).order_by(Page.depth)).all()
    charts = ["::: donut Response codes"] + [f"{k} | {v}" for k, v in codes if v] + [":::", "", "::: column URLs per crawl depth"]
    charts += [f"Depth {dp} | {n}" for dp, n in depth[:10]] + [":::", "", "::: bar Problems by priority"]
    charts += [f"{c} | {counts.get(c, 0)}" for c in CAT_ORDER] + [":::"]
    sections.append({"heading": "Site health at a glance", "body": "\n".join(charts)})

    # 4. Top five
    top = ["Each item is one underlying cause. Fixing it clears every problem listed under it.", ""]
    for i, rc in enumerate(causes[:5], 1):
        top.append(f"{i}. **{_cell(rc.title)}** {_cell(rc.summary)} What to do: {_cell(rc.fix_steps[0] if rc.fix_steps else '')}")
    sections.append({"heading": "The things to fix first", "body": "\n".join(top)})

    # 5. Root causes (one section each for the top 12, the rest summarised)
    for rc in causes[:12]:
        b = [f"**{IMPACT_WORD[rc.impact]} impact. Effort: {EFFORT_WORD[rc.effort]}. {rc.pages_affected} pages affected. Confidence: {rc.confidence}.**", "",
             rc.summary, "", "## Why this happens", rc.mechanism]
        if rc.evidence:
            b += ["", "## Evidence", _table(rc.evidence, max_rows=10)]
        b += ["", "## How to fix it"] + [f"{n}. {_cell(x)}" for n, x in enumerate(rc.fix_steps, 1)]
        solved = [by_key[k].title for k in rc.issue_keys if k in by_key]
        if solved:
            b += ["", "::: success Resolves", "; ".join(_cell(x) for x in solved), ":::"]
        sections.append({"heading": rc.title[:180], "body": "\n".join(b)[:19000]})
    if len(causes) > 12:
        sections.append({"heading": "Other root causes", "body": "\n".join(f"- **{_cell(rc.title)}** {_cell(rc.summary)}" for rc in causes[12:40])})

    # 6. Action plan
    plan = ["Priority = impact x pages affected x page importance, divided by effort.", ""]
    for cat in CAT_ORDER:
        rows = [i for i in issues if i.category == cat]
        if not rows:
            continue
        plan += [f"## {cat} ({len(rows)})", _table([{"Score": i.priority, "Task": i.title, "Impact": IMPACT_WORD[i.impact], "Effort": EFFORT_WORD[i.effort],
                                                      "Where": ("Template " + ", ".join(t['pattern'] for t in i.templates.get('fix', []))) if (i.templates or {}).get("fix") else (f"{len(i.pages)} URLs" if i.pages else "Site wide")}
                                                     for i in rows], max_rows=20), ""]
    sections.append({"heading": "Action plan", "body": "\n".join(plan)[:19000]})

    # 7. Speed and Search Console
    psi_rows = []
    for r in d["psi"]:
        f = (r.get("field") or r.get("origin_field") or {}) if not r.get("error") else {}
        for m in f.get("metrics", []):
            psi_rows.append({"URL": r["url"], "Metric": m["metric"], "Real users p75": f"{m['p75']}{m['unit']}", "Good under": f"{m['good']}{m['unit']}",
                             "Rating": {"FAST": "Good", "AVERAGE": "Needs improvement", "SLOW": "Poor"}.get(m["category"], m["category"])})
    if psi_rows:
        sections.append({"heading": "Page speed (Chrome UX Report)", "body": "Field data from real Chrome users over 28 days. This is what Google uses for ranking.\n\n" + _table(psi_rows, max_rows=20)})
    if d["gsc"]:
        g = d["gsc"]
        sections.append({"heading": "Google Search Console", "body": f"Property {g['property']}, {g['start']} to {g['end']}.\n\n" +
                         _table([{"URL": i["url"], "Google says": i.get("coverage_state") or i.get("verdict"), "Google canonical": i.get("google_canonical") or ""} for i in g["inspections"]], max_rows=20)})

    # 8. Appendix
    app = ["Up to 15 URLs per problem. Full lists are in the dashboard and the CSV export.", ""]
    for i in [x for x in issues if x.pages][:18]:
        app += [f"## {_cell(i.title)}"] + [f"- {_short(u)}" for u in i.pages[:15]] + ([f"- and {len(i.pages) - 15} more"] if len(i.pages) > 15 else []) + [""]
    sections.append({"heading": "Appendix: affected URLs", "body": "\n".join(app)[:19000]})
    return d, sections[:30]


def generate(s, crawl_id: int, opts: dict) -> bytes:
    d, sections = build_sections(s, crawl_id)
    site, crawl = d["site"], d["crawl"]
    form = {
        "category": "seo", "title": f"Technical SEO audit: {site.domain}"[:150], "subtitle": f"Crawl of {d['totals']['crawled']} URLs with root cause analysis",
        "template_id": opts.get("template_id") or "northstar", "accent": opts.get("accent") or "#1F4BD8", "cover_style": opts.get("cover_style") or "template",
        "chart_palette": opts.get("chart_palette") or "brand", "typography": opts.get("typography") or "Modern Sans",
        "orientation": "portrait", "paper": opts.get("paper") or "A4", "status": opts.get("status") or "none",
        "include_cover": "1", "include_toc": "1", "page_numbers": "1", "include_signoff": "0",
        "company_name": (opts.get("company") or "")[:150], "client_name": (site.client_name or site.domain)[:150], "author": (opts.get("author") or "")[:150],
        "document_date": (crawl.started_at.date().isoformat() if crawl.started_at else ""), "reference": f"Crawl #{crawl.id}", "footer_note": f"{site.domain} technical SEO audit"[:120],
    }
    for n, sec in enumerate(sections):
        form[f"sections[{n}][heading]"] = sec["heading"]
        form[f"sections[{n}][body]"] = sec["body"]
    r = httpx.post(settings.paperform_url.rstrip("/") + "/api/generate-pdf", data=form, headers={"Accept": "application/pdf, application/json"}, timeout=180)
    if r.status_code == 429:
        raise RuntimeError("PDF Studio rate limit reached (12 PDFs per minute). Wait a minute and try again.")
    if r.status_code != 200 or "application/pdf" not in r.headers.get("content-type", ""):
        try:
            payload = r.json()
            msg = (list((payload.get("errors") or {}).values()) or [[payload.get("message")]])[0][0]
        except Exception:  # noqa: BLE001
            msg = r.text[:300]
        raise RuntimeError(f"PDF Studio returned {r.status_code}: {msg}")
    return r.content


def options() -> dict:
    r = httpx.get(settings.paperform_url.rstrip("/") + "/api/options", timeout=15)
    r.raise_for_status()
    return r.json()
