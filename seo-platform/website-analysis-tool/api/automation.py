"""Per-site automation and connections: crawl schedule, WordPress and GA4.

Stored in Site.settings (JSON) under "schedule", "wordpress" and "ga4".
The WordPress application password is write-only through the API, like
the secrets on the Settings page.

Scheduled crawls: the Celery beat task ``run_due_schedules`` (every 15
minutes, worker/tasks.py) queues a crawl for each site whose schedule is
due, with the chosen preset, and moves next_run_at forward. When the
crawl finishes, api/alerts.after_crawl sends the alert if one is due.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from api import alerts
from db.models import AlertLog, Crawl, Site
from db.session import SessionLocal

# Same presets as the New audit page (dashboard/lib/presets.js).
PRESETS = {
    "quick": {"max_pages": 50, "render_count": 0, "psi_pages": 1, "gsc_inspect": 0, "concurrency": 4, "delay_ms": 150, "mobile_count": 3},
    "normal": {"max_pages": 500, "render_count": 10, "psi_pages": 3, "gsc_inspect": 30, "concurrency": 4, "delay_ms": 150, "mobile_count": 5},
    "full": {"max_pages": 5000, "render_count": 25, "psi_pages": 5, "gsc_inspect": 200, "concurrency": 4, "delay_ms": 150, "mobile_count": 10},
}
EVERY_DAYS = (1, 7, 14, 30)

router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _site(s: Session, site_id: int) -> Site:
    site = s.get(Site, site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    return site


def public_automation(site: Site) -> dict:
    st = site.settings or {}
    wp = dict(st.get("wordpress") or {})
    pw = wp.pop("app_password", "")
    wp["app_password"] = {"set": bool(pw), "hint": ("..." + pw[-4:]) if len(pw) >= 8 else ""}
    return {"site_id": site.id, "domain": site.domain,
            "schedule": st.get("schedule") or {"enabled": False, "every_days": 7, "preset": "normal", "next_run_at": None},
            "wordpress": wp, "ga4": st.get("ga4") or {"property_id": ""}}


class ScheduleIn(BaseModel):
    enabled: bool = False
    every_days: int = 7
    preset: str = "normal"


class WordPressIn(BaseModel):
    url: str = ""
    user: str = ""
    app_password: str = ""  # empty = keep the saved one


class Ga4In(BaseModel):
    property_id: str = ""


class AutomationIn(BaseModel):
    schedule: ScheduleIn | None = None
    wordpress: WordPressIn | None = None
    ga4: Ga4In | None = None


@router.get("/api/sites/{site_id}/automation")
def get_automation(site_id: int, s: Session = Depends(db)):
    return public_automation(_site(s, site_id))


@router.put("/api/sites/{site_id}/automation")
def put_automation(site_id: int, body: AutomationIn, s: Session = Depends(db)):
    site = _site(s, site_id)
    st = dict(site.settings or {})
    if body.schedule is not None:
        sc = body.schedule
        if sc.every_days not in EVERY_DAYS:
            raise HTTPException(400, f"every_days must be one of {EVERY_DAYS}")
        if sc.preset not in PRESETS:
            raise HTTPException(400, f"preset must be one of {', '.join(PRESETS)}")
        old = st.get("schedule") or {}
        nxt = old.get("next_run_at")
        if sc.enabled and (not old.get("enabled") or old.get("every_days") != sc.every_days or not nxt):
            nxt = (_now() + timedelta(days=sc.every_days)).isoformat()
        st["schedule"] = {"enabled": sc.enabled, "every_days": sc.every_days, "preset": sc.preset,
                          "next_run_at": nxt if sc.enabled else None}
    if body.wordpress is not None:
        wp = body.wordpress
        old = st.get("wordpress") or {}
        url = wp.url.strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            raise HTTPException(400, "WordPress URL must start with https://")
        st["wordpress"] = {"url": url, "user": wp.user.strip(),
                           "app_password": wp.app_password.strip() or old.get("app_password", "")}
    if body.ga4 is not None:
        pid = body.ga4.property_id.strip().removeprefix("properties/")
        if pid and not pid.isdigit():
            raise HTTPException(400, "The GA4 property ID is a number, like 123456789")
        st["ga4"] = {"property_id": pid}
    site.settings = st
    flag_modified(site, "settings")
    s.commit()
    return public_automation(site)


@router.get("/api/sites/{site_id}/alerts")
def alert_log(site_id: int, s: Session = Depends(db)):
    _site(s, site_id)
    rows = s.scalars(select(AlertLog).where(AlertLog.site_id == site_id).order_by(AlertLog.id.desc()).limit(50))
    return {"rows": [{"id": r.id, "crawl_id": r.crawl_id, "channel": r.channel, "ok": r.ok, "error": r.error,
                      "message": r.message, "created_at": r.created_at} for r in rows]}


@router.post("/api/alerts/test")
def test_alert(s: Session = Depends(db)):
    results = alerts.send_all(s, "SEO alert test", "This is a test alert from the Crawl workbench. If you can read it, alerts work.")
    if not any(r["configured"] for r in results):
        raise HTTPException(400, "No alert channel is set up yet. Add SMTP details or WhatsApp details in Settings.")
    return {"results": results}


# ---------------------------------------------------------------- runner

def due_sites(s: Session, now: datetime | None = None) -> list[Site]:
    now = now or _now()
    out = []
    for site in s.scalars(select(Site)):
        sc = (site.settings or {}).get("schedule") or {}
        if not sc.get("enabled") or not sc.get("next_run_at"):
            continue
        try:
            due = datetime.fromisoformat(sc["next_run_at"])
        except ValueError:
            continue
        if due <= now:
            out.append(site)
    return out


def run_due(s: Session, now: datetime | None = None, create=None) -> list[int]:
    """Queue a crawl for every due site. Returns the new crawl ids.

    A site that already has a queued or running crawl is skipped this time
    (its schedule is not moved, so it runs once that crawl is done)."""
    from api.main import CrawlIn, create_crawl  # lazy: main imports this module's router

    create = create or create_crawl
    now = now or _now()
    queued = []
    for site in due_sites(s, now):
        busy = s.scalar(select(Crawl.id).where(Crawl.site_id == site.id, Crawl.status.in_(("queued", "running"))).limit(1))
        if busy:
            continue
        sc = dict(site.settings["schedule"])
        opts = PRESETS.get(sc.get("preset"), PRESETS["normal"])
        body = CrawlIn(url=site.start_url, client_name=site.client_name, confirm_permission=True, rendering="auto", **opts)
        try:
            res = create(body, s)
            queued.append(res["id"] if isinstance(res, dict) else res.id)
        finally:
            st = dict(site.settings or {})
            sc["next_run_at"] = (now + timedelta(days=int(sc.get("every_days") or 7))).isoformat()
            sc["last_run_at"] = now.isoformat()
            st["schedule"] = sc
            site.settings = st
            flag_modified(site, "settings")
            s.commit()
    return queued
