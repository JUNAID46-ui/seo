"""AI visibility: does the business show up when people ask AI assistants
about its services?

For each question (for example "best plumber in Leeds") every engine that
has a key is asked the question the way a customer would ask it, and the
answer is checked for the business name or the website domain.

Engines:
* "ai": the AI provider on the Settings page (Gemini by default).
* "chatgpt": OpenAI, when an OpenAI key is set.
* "perplexity": Perplexity (searches the web live), when a key is set.
* "google": Google AI Overview and the organic position, through SerpApi,
  when a SerpApi key is set (Google has no official API for this).

Plain chat models answer from what they learned in training, not from a
live search, so their answer can lag behind the web. Perplexity and the
Google AI Overview reflect the live web. The dashboard says so.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.appsettings import effective
from db.models import Page, Site, VisibilityRun, Crawl, INTERNAL_PAGE_SOURCES
from db.session import SessionLocal

TIMEOUT = 45
MAX_QUERIES = 10
PROMPT = ("A customer asks: \"{q}\"\nRecommend specific businesses or websites for this. "
          "List up to 10, each with the business name and its website. Only list businesses you are confident exist.")

router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


_DOMAIN = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:com|co\.uk|uk|org|net|io|co|biz|info|pk|ae|us|ca|au|de|fr|in))\b", re.I)


def find_mention(answer: str, brand: str, domain: str) -> dict:
    """Where (if anywhere) the brand or domain appears in an answer."""
    text = answer or ""
    low = text.lower()
    dom = (domain or "").lower().removeprefix("www.").split(":")[0]
    b = _norm(brand)
    hit_at = -1
    if dom and dom in low:
        hit_at = low.index(dom)
    elif b and len(b) >= 4:
        m = re.search(r"\b" + re.escape(b).replace(r"\ ", r"[\s\W]+") + r"\b", low)
        if m:
            hit_at = m.start()
    rank = None
    if hit_at >= 0:
        # Rank = which numbered/bulleted item the mention sits in.
        before = text[:hit_at]
        items = re.findall(r"(?m)^\s*(?:\d+[.)]|[-*•])\s+", before)
        rank = len(items) or 1
    others = sorted({d.lower().removeprefix("www.") for d in _DOMAIN.findall(text)} - {dom})[:10]
    snippet = ""
    if hit_at >= 0:
        start = max(0, hit_at - 80)
        snippet = re.sub(r"\s+", " ", text[start:hit_at + 160]).strip()
    return {"mentioned": hit_at >= 0, "rank": rank, "snippet": snippet, "others": others}


def _chat(url: str, key: str, model: str, q: str, post) -> str:
    r = post(url, json={"model": model, "temperature": 0.2, "messages": [{"role": "user", "content": PROMPT.format(q=q)}]},
             headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}")
    content = r.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content or ""


def engines() -> list[str]:
    out = []
    if effective("ai_api_key"):
        out.append("ai")
    if effective("openai_api_key"):
        out.append("chatgpt")
    if effective("perplexity_api_key"):
        out.append("perplexity")
    if effective("serpapi_key"):
        out.append("google")
    return out


def ask(engine: str, q: str, post=None, get=None) -> dict:
    """{"answer": text} or {"error": reason}; for google also positions."""
    post = post or httpx.post
    get = get or httpx.get
    try:
        if engine == "ai":
            from api.chat import ai_model
            url = str(effective("ai_api_url")).rstrip("/")
            url = url if url.endswith("/chat/completions") else url + "/chat/completions"
            return {"answer": _chat(url, effective("ai_api_key"), ai_model(), q, post), "model": ai_model()}
        if engine == "chatgpt":
            model = effective("openai_model") or "gpt-4o-mini"
            return {"answer": _chat("https://api.openai.com/v1/chat/completions", effective("openai_api_key"), model, q, post), "model": model}
        if engine == "perplexity":
            return {"answer": _chat("https://api.perplexity.ai/chat/completions", effective("perplexity_api_key"), "sonar", q, post), "model": "sonar"}
        if engine == "google":
            key = effective("serpapi_key")
            r = get("https://serpapi.com/search.json", params={"engine": "google", "q": q, "api_key": key, "hl": "en"}, timeout=TIMEOUT)
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}")
            d = r.json()
            ov = d.get("ai_overview") or {}
            if ov.get("page_token") and not ov.get("text_blocks"):
                r2 = get("https://serpapi.com/search.json", params={"engine": "google_ai_overview", "page_token": ov["page_token"], "api_key": key}, timeout=TIMEOUT)
                ov = (r2.json() or {}).get("ai_overview") or ov if r2.status_code < 400 else ov
            parts = []
            for block in ov.get("text_blocks") or []:
                parts.append(block.get("snippet") or "")
                for item in block.get("list") or []:
                    parts.append("- " + (item.get("title") or "") + " " + (item.get("snippet") or ""))
            refs = [ref.get("link", "") for ref in ov.get("references") or []]
            organic = [(res.get("position"), res.get("link", "")) for res in d.get("organic_results") or []]
            return {"answer": "\n".join(parts + refs), "has_overview": bool(ov), "organic": organic}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{engine}: {str(e)[:150] or type(e).__name__}"}
    return {"error": f"unknown engine {engine}"}


def run(s: Session, site: Site, queries: list[str], brand: str, post=None, get=None) -> VisibilityRun:
    eng = engines()
    if not eng:
        raise HTTPException(400, "No AI engine is set up. Add an AI key (or OpenAI, Perplexity or SerpApi keys) in Settings.")
    domain = site.domain
    results = []
    for q in queries:
        for e in eng:
            res = ask(e, q, post=post, get=get)
            row = {"query": q, "engine": e, "model": res.get("model")}
            if "error" in res:
                row.update(mentioned=None, error=res["error"])
            else:
                row.update(find_mention(res["answer"], brand, domain))
                if e == "google":
                    row["has_overview"] = res.get("has_overview")
                    dom = domain.split(":")[0].removeprefix("www.")
                    row["organic_position"] = next((p for p, link in res.get("organic", []) if dom and dom in link.lower()), None)
                    if not res.get("has_overview"):
                        row["mentioned"] = None
                        row["note"] = "Google showed no AI Overview for this search."
            results.append(row)
    vr = VisibilityRun(site_id=site.id, brand=brand, queries=queries, results=results)
    s.add(vr)
    s.commit()
    return vr


def _out(vr: VisibilityRun) -> dict:
    rows = vr.results or []
    asked = [r for r in rows if r.get("mentioned") is not None]
    return {"id": vr.id, "brand": vr.brand, "queries": vr.queries, "results": rows, "created_at": vr.created_at,
            "score": {"mentioned": sum(1 for r in asked if r["mentioned"]), "asked": len(asked)}}


def suggest(s: Session, site: Site) -> dict:
    """Starter questions from the site itself: service page headings + city."""
    from checks.context import load as load_ctx
    from checks.nap_consistency import _site_nap

    last = s.scalar(select(Crawl).where(Crawl.site_id == site.id, Crawl.status == "done").order_by(Crawl.id.desc()).limit(1))
    if not last:
        return {"brand": site.client_name or "", "queries": []}
    brand, city = site.client_name or "", ""
    try:
        nap = _site_nap(load_ctx(s, last.id))
        brand = nap.get("name") or brand
        addr = nap.get("address") or ""
        m = re.search(r",\s*([A-Z][a-zA-Z]+)(?:\s+[A-Z]{1,2}\d|\s*$)", addr)
        city = m.group(1) if m else ""
    except Exception:  # noqa: BLE001
        pass
    heads = []
    for p in s.scalars(select(Page).where(Page.crawl_id == last.id, Page.source.in_(INTERNAL_PAGE_SOURCES), Page.status == 200)):
        path = urlsplit(p.url).path.strip("/")
        if path.startswith(("services/", "service/")) and p.h1:
            heads.append(re.sub(r"\s+", " ", p.h1[0]).strip())
    qs = [f"{h.lower()} in {city}" if city else h.lower() for h in heads[:5]]
    if city and brand:
        qs.insert(0, f"best {brand.split()[-1].lower()} in {city}")
    return {"brand": brand, "queries": list(dict.fromkeys(qs))[:MAX_QUERIES]}


class RunIn(BaseModel):
    queries: list[str] = Field(default_factory=list)
    brand: str = ""


@router.get("/api/sites/{site_id}/visibility")
def get_visibility(site_id: int, s: Session = Depends(db)):
    site = s.get(Site, site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    runs = s.scalars(select(VisibilityRun).where(VisibilityRun.site_id == site_id).order_by(VisibilityRun.id.desc()).limit(10)).all()
    return {"engines": engines(), "runs": [_out(r) for r in runs], "suggested": suggest(s, site)}


@router.post("/api/sites/{site_id}/visibility")
def post_visibility(site_id: int, body: RunIn, s: Session = Depends(db)):
    site = s.get(Site, site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    queries = [q.strip() for q in body.queries if q.strip()][:MAX_QUERIES]
    if not queries:
        raise HTTPException(400, "Add at least one question to check.")
    brand = body.brand.strip() or site.client_name or site.domain
    return _out(run(s, site, queries, brand))
