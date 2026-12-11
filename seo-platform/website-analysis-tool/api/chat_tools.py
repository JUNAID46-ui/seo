"""AI tool calling for the crawl chat.

Instead of packing the whole crawl into the prompt, the model gets a small
summary and five read-only tools that query this crawl in the database. Every
tool call is recorded, so the dashboard can show where each answer came from,
and every number the model writes is checked against what the tools returned.

The tools are read-only and scoped to one crawl id: the model can not touch
another crawl, another site or any write path.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import func, select

from db.models import Issue, Page

log = logging.getLogger("wat.chat_tools")

MAX_ROUNDS = 4
MAX_RESULT_CHARS = 12000

TOOLS = [
    {"type": "function", "function": {
        "name": "get_summary",
        "description": "Totals for this crawl: health score, URLs crawled, indexable pages, status code classes, "
                       "reasons pages are not indexable, and problem counts per category.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_issues",
        "description": "Problems found in this crawl, most important first. Returns key, title, category, "
                       "number of pages and confidence. Use get_issue for the detail of one.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string", "enum": ["Critical", "Quick win", "Strategic", "Nice to have"]},
            "search": {"type": "string", "description": "Words to match in the problem title"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 40}}}}},
    {"type": "function", "function": {
        "name": "get_issue",
        "description": "Full detail of one problem: what was found, how to fix it, and the affected URLs.",
        "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}}},
    {"type": "function", "function": {
        "name": "list_pages",
        "description": "Pages of this crawl that match a filter. Filters: errors (4xx/5xx), redirects, "
                       "not_indexable, missing_title, missing_meta, missing_h1, slow (slowest first), "
                       "thin (fewest words first), deep (highest click depth first), orphan (no inlinks).",
        "parameters": {"type": "object", "properties": {
            "filter": {"type": "string", "enum": ["errors", "redirects", "not_indexable", "missing_title", "missing_meta",
                                                  "missing_h1", "slow", "thin", "deep", "orphan"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50}}, "required": ["filter"]}}},
    {"type": "function", "function": {
        "name": "get_page",
        "description": "Every fact the crawl holds about one page: status, title, meta description, H1, canonical, "
                       "depth, inlinks, words, response time, schema, sitemap and its problems.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string", "description": "Full URL or path"}},
                       "required": ["url"]}}},
]

TOOL_SYSTEM = """You are the analysis assistant inside a website audit tool. You answer questions about ONE crawl of {site} (crawl #{crawl_id}).
You have tools that read this crawl from the database. Call them to get facts before you answer; do not guess.
Rules:
- Use ONLY facts returned by the tools or shown in SUMMARY. If the data does not hold the answer, say it is not in this crawl.
- Never invent numbers, URLs, rankings, traffic or causes. Quote figures exactly as the tools return them.
- Name example URLs as paths so the reader can check them.
- Keep confidence labels (Confirmed, Likely, Possible) as given.
- Be direct and practical. Short paragraphs or lists. Markdown is fine.
- Reply in the user's language. If they write Roman Urdu, reply in Roman Urdu.
- Do not use em dashes or en dashes.

SUMMARY (JSON):
{summary}"""


def _page_row(p: Page) -> dict:
    return {"url": p.url, "status": p.status, "indexable": p.indexable, "title": p.title, "words": p.word_count,
            "response_ms": p.response_ms, "depth": p.depth, "inlinks": p.inlinks}


def summary(d) -> dict:
    counts = d.aggregate_counts(reasons_limit=8)
    by_cat = dict(d._s.execute(select(Issue.category, func.count(Issue.id))
                               .where(Issue.crawl_id == d.id).group_by(Issue.category)).all())
    return {"site": d.domain, "crawl_id": d.id, "health_score": (d.crawl.stats or {}).get("health"),
            **counts, "problems_total": sum(by_cat.values()), "problems_by_category": by_cat}


def _list_issues(d, category=None, search=None, limit=20) -> dict:
    rows = d._top_issues(400)
    if category:
        rows = [i for i in rows if i.category == category]
    if search:
        words = [w for w in str(search).lower().split() if w]
        rows = [i for i in rows if all(w in (i.title or "").lower() for w in words)]
    limit = max(1, min(int(limit or 20), 40))
    return {"total": len(rows), "issues": [
        {"key": i.key, "title": i.title, "category": i.category, "pages": len(i.pages or []),
         "confidence": i.confidence} for i in rows[:limit]]}


def _get_issue(d, key: str) -> dict:
    i = d._issue_by_key(str(key or ""))
    if not i:
        return {"error": f"No problem with key {key!r} in this crawl. Call list_issues to see the keys."}
    return {"key": i.key, "title": i.title, "category": i.category, "confidence": i.confidence,
            "detail": i.detail, "fix": i.fix, "pages_total": len(i.pages or []), "pages": (i.pages or [])[:25]}


_FILTERS = {
    "errors": (lambda: [Page.status >= 400], [Page.status.desc()]),
    "redirects": (lambda: [Page.status >= 300, Page.status < 400], [Page.id]),
    "not_indexable": (lambda: [Page.indexable.is_(False)], [Page.id]),
    "missing_title": (lambda: [Page.status == 200, func.coalesce(func.trim(Page.title), "") == ""], [Page.id]),
    "missing_meta": (lambda: [Page.status == 200, func.coalesce(func.trim(Page.meta_description), "") == ""], [Page.id]),
    "missing_h1": (lambda: [Page.status == 200], [Page.id]),
    "slow": (lambda: [Page.response_ms.is_not(None)], [Page.response_ms.desc()]),
    "thin": (lambda: [Page.status == 200, Page.indexable.is_(True), Page.word_count.is_not(None)], [Page.word_count.asc()]),
    "deep": (lambda: [Page.depth.is_not(None)], [Page.depth.desc()]),
    "orphan": (lambda: [Page.status == 200, func.coalesce(Page.inlinks, 0) == 0, Page.depth > 0], [Page.id]),
}


def _list_pages(d, filter: str, limit=20) -> dict:  # noqa: A002  name matches the tool schema
    if filter not in _FILTERS:
        return {"error": f"Unknown filter {filter!r}. Use one of: {', '.join(_FILTERS)}"}
    limit = max(1, min(int(limit or 20), 50))
    where, order = _FILTERS[filter]
    q = select(Page).where(*d._page_where(), *where()).order_by(*order)
    if filter == "missing_h1":
        rows = [p for p in d._s.scalars(q.limit(5000)) if not [h for h in (p.h1 or []) if str(h).strip()]]
        return {"filter": filter, "total": len(rows), "pages": [_page_row(p) for p in rows[:limit]]}
    total = d._s.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
    return {"filter": filter, "total": total, "pages": [_page_row(p) for p in d._s.scalars(q.limit(limit))]}


def _get_page(d, url: str) -> dict:
    p = d.find_page(str(url or ""))
    if not p:
        return {"error": f"{url!r} is not a page of this crawl."}
    return d.page_facts(p)


def run_tool(d, name: str, args: dict) -> dict:
    try:
        if name == "get_summary":
            return summary(d)
        if name == "list_issues":
            return _list_issues(d, args.get("category"), args.get("search"), args.get("limit") or 20)
        if name == "get_issue":
            return _get_issue(d, args.get("key"))
        if name == "list_pages":
            return _list_pages(d, args.get("filter"), args.get("limit") or 20)
        if name == "get_page":
            return _get_page(d, args.get("url"))
    except Exception as exc:  # noqa: BLE001  a bad argument must not end the chat
        log.warning("chat tool %s failed: %s", name, exc)
        return {"error": f"{name} failed: {type(exc).__name__}"}
    return {"error": f"Unknown tool {name!r}"}


def _source(d, name: str, args: dict, result: dict) -> dict:
    label = {"get_summary": "Crawl summary", "list_issues": "Problem list", "get_issue": "Problem detail",
             "list_pages": "Page list", "get_page": "Page facts"}.get(name, name)
    ref = ""
    if name == "get_issue" and "title" in result:
        label, ref = f"Problem: {result['title']}", f"issue:{result['key']}"
    elif name == "get_page" and "url" in result:
        label, ref = f"Page: {d.path(result['url'])}", result["url"]
    elif name == "list_pages":
        label = f"Pages: {args.get('filter')} ({result.get('total', 0)})"
    elif name == "list_issues" and args.get("category"):
        label = f"Problems: {args['category']}"
    return {"tool": name, "args": args, "label": label, "ref": ref}


def tool_answer(d, history: list[dict], url: str, model: str, call_raw) -> dict | None:
    """Run the tool loop. ``call_raw(url, body)`` returns the provider's
    assistant message dict, or None on failure (the reason is kept by the
    caller). Returns {"text", "sources", "evidence"} or None when the model
    could not answer, including when the provider refused the tools."""
    base = summary(d)
    system = TOOL_SYSTEM.format(site=d.domain, crawl_id=d.id, summary=json.dumps(base, default=str))
    messages = [{"role": "system", "content": system}] + history
    sources: list[dict] = []
    evidence = [json.dumps(base, default=str)]
    for round_no in range(MAX_ROUNDS + 1):
        body = {"model": model, "temperature": 0.2, "messages": messages}
        if round_no < MAX_ROUNDS:
            body["tools"] = TOOLS
            body["tool_choice"] = "auto"
        msg = call_raw(url, body)
        if not msg:
            return None
        calls = msg.get("tool_calls") or []
        if not calls:
            text = msg.get("content")
            if isinstance(text, list):
                text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
            text = (text or "").strip()
            return {"text": text, "sources": sources, "evidence": "\n".join(evidence)} if text else None
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls[:6]:
            fn = c.get("function") or {}
            name = fn.get("name") or ""
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except (TypeError, json.JSONDecodeError):
                args = {}
            args = args if isinstance(args, dict) else {}
            result = run_tool(d, name, args)
            text = json.dumps(result, default=str)[:MAX_RESULT_CHARS]
            evidence.append(text)
            if "error" not in result:
                sources.append(_source(d, name, args, result))
            messages.append({"role": "tool", "tool_call_id": c.get("id") or name, "content": text})
    return None
