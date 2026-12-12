"""Fix drafts for titles, meta descriptions and schema, and pushing the
approved ones to WordPress.

Which pages get a draft: indexable HTML pages whose title is missing,
shorter than 30 or longer than 65 characters or shared with another page;
whose meta description is missing, shorter than 70 characters or shared;
and (schema) the homepage when it has no Organization/LocalBusiness
schema, blog posts with no Article schema, service pages with no Service
schema.

How drafts are written:

* title / meta description: by the AI when a key is set, from the page's
  own text only. A draft that states a number not in the page text, or is
  the wrong length, is thrown away and the rule-based draft is used
  instead (H1 + brand, first sentences of the page).
* schema: never by the AI. JSON-LD is built from what the crawl found
  (business name, address, phone, page title), so it cannot invent facts.

Nothing reaches the live site until a person approves the draft and
presses Push.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.appsettings import eff
from api.grounding import data_numbers, ungrounded
from checks.content_extract import decompress_html, extract_page_markdown
from db.models import INTERNAL_PAGE_SOURCES, AiFix, Crawl, Page, PageHtml, Site
from db.session import SessionLocal

KINDS = ("title", "meta_description", "schema")
TITLE_MIN, TITLE_MAX = 30, 60
META_MIN, META_MAX = 120, 155

router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "")).strip()


def _cut(text: str, n: int) -> str:
    text = _clean(text)
    if len(text) <= n:
        return text
    cut = text[: n + 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut


def _sentences(markdown: str) -> str:
    lines = [l for l in markdown.splitlines() if l.strip() and not l.lstrip().startswith(("#", "!", "|", "-", "*", ">"))]
    return _clean(" ".join(lines))


def rule_title(page: Page, brand: str) -> str:
    h1 = _clean((page.h1 or [""])[0]) or _clean(page.title)
    if not h1:
        return ""
    if brand and brand.lower() not in h1.lower() and len(h1) + 3 + len(brand) <= TITLE_MAX:
        return f"{h1} | {brand}"
    return _cut(h1, TITLE_MAX)


def rule_meta(text: str) -> str:
    body = _sentences(text)
    if not body:
        return ""
    out = ""
    for sent in re.split(r"(?<=[.!?])\s+", body):
        if len(out) + len(sent) + 1 > META_MAX:
            break
        out = (out + " " + sent).strip()
    return out or _cut(body, META_MAX - 1) + "."


def _schema_kind(url: str) -> str | None:
    path = urlsplit(url).path.strip("/").lower()
    if not path:
        return "LocalBusiness"
    first = path.split("/")[0]
    if first in ("blog", "news", "articles", "posts") and "/" in path and "/page/" not in f"/{path}/":
        return "Article"
    if first in ("services", "service") and "/" in path:
        return "Service"
    return None


def build_schema(kind: str, page: Page, nap: dict, site: Site) -> str:
    origin = f"{urlsplit(page.url).scheme}://{urlsplit(page.url).netloc}"
    name = nap.get("name") or site.client_name or site.domain
    if kind == "LocalBusiness":
        data = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": name, "url": origin + "/"}
        if nap.get("phone_display") or nap.get("phone"):
            data["telephone"] = nap.get("phone_display") or nap.get("phone")
        if nap.get("address"):
            data["address"] = nap["address"]
    elif kind == "Article":
        data = {"@context": "https://schema.org", "@type": "Article", "headline": _cut(_clean((page.h1 or [page.title or ""])[0]), 110),
                "mainEntityOfPage": page.url, "publisher": {"@type": "Organization", "name": name}}
    else:
        data = {"@context": "https://schema.org", "@type": "Service", "name": _clean((page.h1 or [page.title or ""])[0]),
                "url": page.url, "provider": {"@type": "LocalBusiness", "name": name}}
        if nap.get("address"):
            data["areaServed"] = nap["address"].split(",")[-1].strip().split(" ")[0] or None
            if not data["areaServed"]:
                data.pop("areaServed")
    return json.dumps(data, indent=2, ensure_ascii=False)


def candidates(s: Session, crawl_id: int, kinds=KINDS) -> list[tuple[Page, str, str]]:
    """(page, kind, why) for every fix worth drafting."""
    pages = list(s.scalars(select(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES),
                                              Page.status == 200, Page.indexable.is_(True))))
    titles = Counter(_clean(p.title).lower() for p in pages if _clean(p.title))
    metas = Counter(_clean(p.meta_description).lower() for p in pages if _clean(p.meta_description))
    out = []
    for p in pages:
        t, m = _clean(p.title), _clean(p.meta_description)
        if "title" in kinds:
            if not t:
                out.append((p, "title", "No title"))
            elif titles[t.lower()] > 1:
                out.append((p, "title", f"Same title as {titles[t.lower()] - 1} other page(s)"))
            elif len(t) < TITLE_MIN:
                out.append((p, "title", f"Title is short ({len(t)} characters)"))
            elif len(t) > 65:
                out.append((p, "title", f"Title is long ({len(t)} characters)"))
        if "meta_description" in kinds:
            if not m:
                out.append((p, "meta_description", "No meta description"))
            elif metas[m.lower()] > 1:
                out.append((p, "meta_description", "Same meta description as another page"))
            elif len(m) < 70:
                out.append((p, "meta_description", f"Meta description is short ({len(m)} characters)"))
        if "schema" in kinds:
            want = _schema_kind(p.url)
            have = {str(x).lower() for x in (p.schema_types or [])}
            ok = {"LocalBusiness": {"localbusiness", "organization"}, "Article": {"article", "blogposting", "newsarticle"},
                  "Service": {"service"}}
            if want and not (have & ok[want]) and not any(h.endswith("business") for h in have if want == "LocalBusiness"):
                out.append((p, "schema", f"No {want} schema"))
    return out


AI_SYSTEM = (
    "You write SEO titles and meta descriptions for ONE web page. Use ONLY facts from the PAGE TEXT. "
    "Never invent prices, numbers, years, awards, locations or claims that are not in the text. "
    f"Title: {TITLE_MIN} to {TITLE_MAX} characters, main topic first, brand last after ' | ' if it fits. "
    f"Meta description: {META_MIN} to {META_MAX} characters, plain sentence(s), a reason to click, no quotes. "
    "Write in the same language as the page. Do not use em dashes or en dashes. "
    'Reply with JSON only: {"title": "...", "meta_description": "..."}'
)


def ai_draft(page: Page, text: str, brand: str, post=None) -> dict | None:
    from api import chat

    if not chat.ai_configured():
        return None
    url = str(eff.ai_api_url or "").rstrip("/")
    url = url if url.endswith("/chat/completions") else url + "/chat/completions"
    user = (f"URL: {page.url}\nBRAND: {brand}\nCURRENT TITLE: {page.title or ''}\n"
            f"CURRENT META DESCRIPTION: {page.meta_description or ''}\nH1: {(page.h1 or [''])[0]}\n\nPAGE TEXT:\n{text[:3500]}")
    reply = chat._call_model(url, {"model": chat.ai_model(), "temperature": 0.3, "messages": [
        {"role": "system", "content": AI_SYSTEM}, {"role": "user", "content": user}]}, post=post)
    if not reply:
        return None
    m = re.search(r"\{.*\}", reply, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _valid(kind: str, value: str, source_text: str) -> bool:
    value = _clean(value)
    if not value or "—" in value or "–" in value:
        return False
    lo, hi = (TITLE_MIN - 5, TITLE_MAX + 5) if kind == "title" else (META_MIN - 30, META_MAX + 5)
    if not lo <= len(value) <= hi:
        return False
    return not ungrounded(value, data_numbers(source_text))


def generate(s: Session, crawl_id: int, kinds=KINDS, limit: int = 20, post=None) -> dict:
    from checks.context import load as load_ctx
    from checks.contact import _main_phone_display
    from checks.nap_consistency import _site_nap

    c = s.get(Crawl, crawl_id)
    if not c or c.status != "done":
        raise HTTPException(409, "Run this on a finished crawl")
    site = s.get(Site, c.site_id)
    try:
        ctx = load_ctx(s, crawl_id)
        nap = _site_nap(ctx)
        nap["phone_display"] = _main_phone_display(ctx)
    except Exception:  # noqa: BLE001  schema then uses only what the site row has
        nap = {}
    brand = nap.get("name") or site.client_name or ""
    cands = candidates(s, crawl_id, kinds)
    # Replace earlier drafts for this crawl; approved/pushed ones are kept.
    for old in s.scalars(select(AiFix).where(AiFix.crawl_id == crawl_id, AiFix.status == "draft")):
        s.delete(old)
    keep = {(f.url, f.kind) for f in s.scalars(select(AiFix).where(AiFix.crawl_id == crawl_id))}
    made, ai_used, ai_rejected = 0, 0, 0
    by_page: dict[str, list] = {}
    for p, kind, why in cands:
        if (p.url, kind) in keep:
            continue
        by_page.setdefault(p.url, []).append((p, kind, why))
    for url, items in list(by_page.items())[:limit]:
        page = items[0][0]
        html_row = s.scalar(select(PageHtml).where(PageHtml.crawl_id == crawl_id, PageHtml.url == url).limit(1))
        text = extract_page_markdown(decompress_html(html_row.html), url)["markdown"] if html_row else ""
        ai = None
        if any(k in ("title", "meta_description") for _, k, _ in items):
            ai = ai_draft(page, text, brand, post=post)
        for _, kind, why in items:
            source = "rules"
            if kind == "schema":
                proposed = build_schema(_schema_kind(url), page, nap, site)
            else:
                proposed = ""
                if ai and _valid(kind, ai.get(kind, ""), f"{text} {page.title or ''} {brand}"):
                    proposed, source = _clean(ai[kind]), "ai"
                    ai_used += 1
                elif ai:
                    ai_rejected += 1
                if not proposed:
                    proposed = rule_title(page, brand) if kind == "title" else rule_meta(text)
            if not proposed:
                continue
            current = page.title if kind == "title" else page.meta_description if kind == "meta_description" else ", ".join(page.schema_types or [])
            s.add(AiFix(crawl_id=crawl_id, url=url, kind=kind, current=current or "", proposed=proposed,
                        source=source, status="draft", result=why))
            made += 1
    s.commit()
    return {"created": made, "ai_used": ai_used, "ai_rejected": ai_rejected, "pages_with_problems": len(by_page)}


def _out(f: AiFix) -> dict:
    return {"id": f.id, "url": f.url, "kind": f.kind, "current": f.current, "proposed": f.proposed,
            "source": f.source, "status": f.status, "result": f.result}


@router.get("/api/crawls/{crawl_id}/ai-fixes")
def list_fixes(crawl_id: int, s: Session = Depends(db)):
    rows = s.scalars(select(AiFix).where(AiFix.crawl_id == crawl_id).order_by(AiFix.url, AiFix.kind))
    c = s.get(Crawl, crawl_id)
    wp = ((s.get(Site, c.site_id).settings or {}).get("wordpress") or {}) if c else {}
    return {"rows": [_out(f) for f in rows], "wordpress": bool(wp.get("url") and wp.get("app_password"))}


class GenerateIn(BaseModel):
    kinds: list[str] = list(KINDS)
    limit: int = 20


@router.post("/api/crawls/{crawl_id}/ai-fixes/generate")
def generate_fixes(crawl_id: int, body: GenerateIn, s: Session = Depends(db)):
    kinds = [k for k in body.kinds if k in KINDS] or list(KINDS)
    res = generate(s, crawl_id, kinds, max(1, min(body.limit, 100)))
    return {**res, **list_fixes(crawl_id, s)}


class FixPatch(BaseModel):
    proposed: str | None = None
    status: str | None = None  # draft | approved | rejected


@router.patch("/api/ai-fixes/{fix_id}")
def patch_fix(fix_id: int, body: FixPatch, s: Session = Depends(db)):
    f = s.get(AiFix, fix_id)
    if not f:
        raise HTTPException(404, "Fix not found")
    if f.status == "pushed":
        raise HTTPException(409, "This fix is already on the live site")
    if body.proposed is not None:
        if not _clean(body.proposed):
            raise HTTPException(400, "The text cannot be empty")
        if f.kind == "schema":
            try:
                json.loads(body.proposed)
            except json.JSONDecodeError as e:
                raise HTTPException(400, f"The schema is not valid JSON: {e.msg}") from e
        f.proposed = body.proposed.strip()
    if body.status is not None:
        if body.status not in ("draft", "approved", "rejected"):
            raise HTTPException(400, "status must be draft, approved or rejected")
        f.status = body.status
    s.commit()
    return _out(f)


class PushIn(BaseModel):
    ids: list[int] = []


def wordpress_for(site: Site, client=None):
    from integrations.wordpress import WordPress

    wp = (site.settings or {}).get("wordpress") or {}
    if not (wp.get("url") and wp.get("user") and wp.get("app_password")):
        raise HTTPException(400, "Connect WordPress first (Automation view: WordPress URL, user and application password).")
    return WordPress(wp["url"], wp["user"], wp["app_password"], client=client)


@router.post("/api/crawls/{crawl_id}/wordpress/check")
def check_wordpress(crawl_id: int, s: Session = Depends(db)):
    c = s.get(Crawl, crawl_id)
    if not c:
        raise HTTPException(404, "Crawl not found")
    ok, msg = wordpress_for(s.get(Site, c.site_id)).check()
    return {"ok": ok, "message": msg}


@router.post("/api/crawls/{crawl_id}/ai-fixes/push")
def push_fixes(crawl_id: int, body: PushIn, s: Session = Depends(db)):
    c = s.get(Crawl, crawl_id)
    if not c:
        raise HTTPException(404, "Crawl not found")
    wp = wordpress_for(s.get(Site, c.site_id))
    q = select(AiFix).where(AiFix.crawl_id == crawl_id, AiFix.status == "approved")
    if body.ids:
        q = q.where(AiFix.id.in_(body.ids))
    results = []
    for f in s.scalars(q).all():
        ok, msg = wp.apply(f.url, f.kind, f.proposed)
        f.status = "pushed" if ok else ("approved" if f.kind == "schema" else "failed")
        f.result = msg
        results.append({"id": f.id, "ok": ok, "message": msg})
    s.commit()
    if not results:
        raise HTTPException(400, "Nothing approved to push. Approve some drafts first.")
    return {"results": results, **list_fixes(crawl_id, s)}
