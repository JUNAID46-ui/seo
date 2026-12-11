""""This week" checklist, progress history, competitor comparison and
traffic-weighted priority.

Traffic weighting (B1): when a crawl has Search Console rows (clicks per
page) or GA4 rows (views per page), each problem's priority is multiplied
by 1 + log10(1 + traffic on its pages), so a problem on pages people
actually visit rises above the same problem on pages nobody sees. With no
traffic data the order is the normal one, unchanged.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import median

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.models import (INTERNAL_PAGE_SOURCES, Crawl, GscData, Issue, Page, Site, TaskStatus)
from db.session import SessionLocal

CAT_ORDER = {"Critical": 0, "Quick win": 1, "Strategic": 2, "Nice to have": 3}
CHECKLIST_SIZE = 5

router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _norm(u: str) -> str:
    return (u or "").split("#")[0].rstrip("/").lower()


# ---------------------------------------------------------------- traffic

def page_traffic(s: Session, crawl_id: int) -> dict[str, dict]:
    """{normalised url: {"clicks": GSC clicks, "views": GA4 views}} for one crawl."""
    out: dict[str, dict] = defaultdict(lambda: {"clicks": 0, "views": 0})
    for row in s.scalars(select(GscData).where(GscData.crawl_id == crawl_id, GscData.kind.in_(("rows", "ga4_pages")))):
        data = row.data if isinstance(row.data, list) else []
        for r in data:
            if not isinstance(r, dict):
                continue
            if row.kind == "rows":
                out[_norm(r.get("page"))]["clicks"] += int(r.get("clicks") or 0)
            else:
                out[_norm(r.get("url") or r.get("page"))]["views"] += int(r.get("views") or 0)
    return dict(out)


def issue_traffic(issue: Issue, traffic: dict) -> int:
    total = 0
    for u in issue.pages or []:
        t = traffic.get(_norm(u if isinstance(u, str) else (u or {}).get("url", "")))
        if t:
            total += t["clicks"] + t["views"]
    return total


def weighted(issue: Issue, traffic: dict) -> tuple[float, int]:
    t = issue_traffic(issue, traffic) if traffic else 0
    return (issue.priority or 0) * (1 + math.log10(1 + t)), t


def ranked_issues(s: Session, crawl_id: int) -> list[tuple[Issue, float, int]]:
    traffic = page_traffic(s, crawl_id)
    rows = []
    for i in s.scalars(select(Issue).where(Issue.crawl_id == crawl_id)):
        if (i.module or "").strip().lower() == "opportunity":
            continue
        score, t = weighted(i, traffic)
        rows.append((i, score, t))
    rows.sort(key=lambda r: (CAT_ORDER.get(r[0].category, 9), -r[1], r[0].id))
    return rows


# ---------------------------------------------------------------- checklist

def _latest_done(s: Session, site_id: int) -> Crawl | None:
    return s.scalar(select(Crawl).where(Crawl.site_id == site_id, Crawl.status == "done").order_by(Crawl.id.desc()).limit(1))


def _item(i: Issue, score: float, traffic: int) -> dict:
    return {"key": i.key, "title": i.title, "fix": i.fix, "detail": i.detail, "category": i.category,
            "impact": i.impact, "effort": i.effort, "pages": len(i.pages or []), "issue_id": i.id,
            "traffic": traffic, "score": round(score, 2)}


def checklist(s: Session, site_id: int) -> dict:
    site = s.get(Site, site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    latest = _latest_done(s, site_id)
    if not latest:
        return {"site_id": site_id, "crawl_id": None, "todo": [], "done": [], "traffic_weighted": False}
    ranked = ranked_issues(s, latest.id)
    present = {i.key for i, _, _ in ranked}
    marks = {t.issue_key: t for t in s.scalars(select(TaskStatus).where(TaskStatus.site_id == site_id))}
    done, todo = [], []
    for t in marks.values():
        if t.status != "done":
            continue
        if (t.marked_crawl_id or 0) >= latest.id:
            state = "waiting"      # marked after the latest crawl: the next crawl checks it
        elif t.issue_key in present:
            state = "still_there"  # a newer crawl still finds it
        else:
            state = "fixed"        # a newer crawl no longer finds it: verified
        done.append({"key": t.issue_key, "title": t.title, "state": state, "marked_at": t.marked_at,
                     "marked_by": t.marked_by, "marked_crawl_id": t.marked_crawl_id})
    hidden = {d["key"] for d in done if d["state"] in ("waiting", "fixed")}
    for i, score, traffic in ranked:
        if i.key in hidden:
            continue
        item = _item(i, score, traffic)
        if i.key in marks and marks[i.key].status == "done":
            item["reopened"] = True  # marked done, but the latest crawl still finds it
        todo.append(item)
        if len(todo) == CHECKLIST_SIZE:
            break
    done.sort(key=lambda d: {"still_there": 0, "waiting": 1, "fixed": 2}[d["state"]])
    return {"site_id": site_id, "crawl_id": latest.id, "todo": todo, "done": done,
            "remaining": max(0, len(ranked) - len(hidden)),
            "traffic_weighted": any(t for _, _, t in ranked)}


class MarkIn(BaseModel):
    status: str = "done"  # done | open


@router.get("/api/sites/{site_id}/checklist")
def get_checklist(site_id: int, s: Session = Depends(db)):
    return checklist(s, site_id)


@router.post("/api/sites/{site_id}/checklist/{issue_key}")
def mark_task(site_id: int, issue_key: str, body: MarkIn, request: Request, s: Session = Depends(db)):
    if body.status not in ("done", "open"):
        raise HTTPException(400, "status must be done or open")
    latest = _latest_done(s, site_id)
    if not latest:
        raise HTTPException(404, "This site has no finished crawl yet")
    issue = s.scalar(select(Issue).where(Issue.crawl_id == latest.id, Issue.key == issue_key))
    row = s.scalar(select(TaskStatus).where(TaskStatus.site_id == site_id, TaskStatus.issue_key == issue_key))
    if body.status == "open":
        if row:
            s.delete(row)
            s.commit()
        return checklist(s, site_id)
    if not issue and not row:
        raise HTTPException(404, "This problem is not in the latest crawl")
    user = getattr(request.state, "user", None)
    if row is None:
        row = TaskStatus(site_id=site_id, issue_key=issue_key)
        s.add(row)
    row.status = "done"
    row.title = issue.title if issue else row.title
    row.marked_crawl_id = latest.id
    row.marked_by = (user or {}).get("email")
    s.commit()
    return checklist(s, site_id)


# ---------------------------------------------------------------- progress history

def crawl_metrics(s: Session, c: Crawl) -> dict:
    stats = c.stats or {}
    cnt = lambda *w: s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == c.id, *w)) or 0
    internal = Page.source.in_(INTERNAL_PAGE_SOURCES)
    cats = Counter(dict(s.execute(select(Issue.category, func.count()).where(Issue.crawl_id == c.id).group_by(Issue.category)).all()))
    ms = [m for m in s.scalars(select(Page.response_ms).where(Page.crawl_id == c.id, internal, Page.response_ms.is_not(None)))]
    words = [w for w in s.scalars(select(Page.word_count).where(Page.crawl_id == c.id, internal, Page.status == 200, Page.word_count.is_not(None)))]
    return {
        "crawl_id": c.id, "date": c.finished_at or c.started_at, "health": stats.get("health"),
        "pages": cnt(internal), "indexable": cnt(internal, Page.indexable.is_(True)),
        "errors": cnt(internal, Page.status >= 400), "redirects": cnt(internal, Page.status.between(300, 399)),
        "problems": sum(cats.values()), "by_category": {k: cats.get(k, 0) for k in CAT_ORDER},
        "median_response_ms": int(median(ms)) if ms else None,
        "median_words": int(median(words)) if words else None,
    }


@router.get("/api/sites/{site_id}/history")
def history(site_id: int, limit: int = Query(30, ge=1, le=200), s: Session = Depends(db)):
    site = s.get(Site, site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    rows = s.scalars(select(Crawl).where(Crawl.site_id == site_id, Crawl.status == "done").order_by(Crawl.id.desc()).limit(limit)).all()
    points = [crawl_metrics(s, c) for c in reversed(rows)]
    return {"site_id": site_id, "domain": site.domain, "points": points}


# ---------------------------------------------------------------- comparison

def _issue_keys(s: Session, crawl_id: int) -> set[str]:
    return set(s.scalars(select(Issue.key).where(Issue.crawl_id == crawl_id)))


@router.get("/api/compare")
def compare(request: Request, site_ids: str = "", crawl_ids: str = "", s: Session = Depends(db)):
    """Side-by-side metrics for 2 to 5 sites (their latest finished crawl)
    or for explicit crawls."""
    picks: list[Crawl] = []
    try:
        cids = [int(x) for x in crawl_ids.split(",") if x.strip()]
        sids = [int(x) for x in site_ids.split(",") if x.strip()]
    except ValueError as e:
        raise HTTPException(400, "site_ids and crawl_ids are comma separated numbers") from e
    for cid in cids:
        c = s.get(Crawl, cid)
        if not c or c.status != "done":
            raise HTTPException(404, f"Crawl #{cid} not found or not finished")
        picks.append(c)
    for sid in sids:
        c = _latest_done(s, sid)
        if not c:
            raise HTTPException(404, f"Site #{sid} has no finished crawl")
        picks.append(c)
    allowed = getattr(request.state, "user", None)
    if allowed and allowed.get("role") == "client":
        ok = set(allowed.get("site_ids") or [])
        if any(c.site_id not in ok for c in picks):
            raise HTTPException(403, "This site is not shared with your account.")
    if not 2 <= len(picks) <= 5:
        raise HTTPException(400, "Pick 2 to 5 sites to compare")
    cols = []
    keysets = []
    for c in picks:
        site = s.get(Site, c.site_id)
        m = crawl_metrics(s, c)
        keys = _issue_keys(s, c.id)
        keysets.append(keys)
        m.update({"site_id": site.id, "domain": site.domain, "client_name": site.client_name})
        cols.append(m)
    # Problems only some of the sites have: where one site is ahead.
    titles = {}
    for c in picks:
        for key, title in s.execute(select(Issue.key, Issue.title).where(Issue.crawl_id == c.id)):
            titles.setdefault(key, title)
    all_keys = set().union(*keysets)
    diff = []
    for key in sorted(all_keys):
        has = [key in ks for ks in keysets]
        if all(has):
            continue
        diff.append({"key": key, "title": titles.get(key, key), "has": has})
    # Lower is better for these, higher for the rest.
    lower_better = {"errors", "redirects", "problems", "median_response_ms"}
    best = {}
    for metric in ("health", "pages", "indexable", "errors", "redirects", "problems", "median_response_ms", "median_words"):
        vals = [(i, col[metric]) for i, col in enumerate(cols) if col[metric] is not None]
        if len(vals) >= 2 and len({v for _, v in vals}) > 1:  # a tie across every site has no winner
            pick = min if metric in lower_better else max
            target = pick(v for _, v in vals)
            best[metric] = [i for i, v in vals if v == target]
    return {"columns": cols, "best": best, "only_some_have": diff[:80]}
