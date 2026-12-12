"""Traffic data per crawl: Search Console clicks (fetched during the crawl)
and GA4 page views (fetched here, on demand). api/insights.py uses both
to put problems on busy pages first."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from api.appsettings import effective
from api.insights import page_traffic, ranked_issues
from db.models import Crawl, GscData, Site
from db.session import SessionLocal

router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _crawl_site(s: Session, crawl_id: int) -> tuple[Crawl, Site]:
    c = s.get(Crawl, crawl_id)
    if not c:
        raise HTTPException(404, "Crawl not found")
    return c, s.get(Site, c.site_id)


@router.get("/api/crawls/{crawl_id}/traffic")
def traffic(crawl_id: int, s: Session = Depends(db)):
    c, site = _crawl_site(s, crawl_id)
    kinds = set(s.scalars(select(GscData.kind).where(GscData.crawl_id == crawl_id)))
    t = page_traffic(s, crawl_id)
    top = sorted(({"url": u, **v} for u, v in t.items()), key=lambda r: -(r["clicks"] + r["views"]))[:20]
    issues = [{"id": i.id, "title": i.title, "category": i.category, "traffic": tr, "score": round(sc, 2)}
              for i, sc, tr in ranked_issues(s, crawl_id) if tr][:20]
    return {"gsc": "rows" in kinds, "ga4": "ga4_pages" in kinds,
            "ga4_property": ((site.settings or {}).get("ga4") or {}).get("property_id") or "",
            "service_account": bool(effective("google_service_account")),
            "top_pages": top, "issues_on_busy_pages": issues}


@router.post("/api/crawls/{crawl_id}/traffic/ga4")
def fetch_ga4(crawl_id: int, s: Session = Depends(db)):
    from integrations import ga4, gsc

    c, site = _crawl_site(s, crawl_id)
    prop = ((site.settings or {}).get("ga4") or {}).get("property_id")
    if not prop:
        raise HTTPException(400, "Add the GA4 property ID on the Automation view first.")
    try:
        sa = gsc.load_service_account(effective("google_service_account"))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"The Google service account in Settings is not valid JSON: {type(e).__name__}") from e
    if not sa:
        raise HTTPException(400, "Add the Google service account JSON in Settings first.")
    origin = f"{urlsplit(site.start_url).scheme}://{urlsplit(site.start_url).netloc}"
    try:
        rows = ga4.page_views(sa, prop, origin)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e)[:300]) from e
    s.execute(delete(GscData).where(GscData.crawl_id == crawl_id, GscData.kind == "ga4_pages"))
    s.add(GscData(crawl_id=crawl_id, kind="ga4_pages", data=rows))
    s.commit()
    return {"pages": len(rows), **traffic(crawl_id, s)}
