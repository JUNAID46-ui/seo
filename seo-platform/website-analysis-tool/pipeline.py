"""End to end audit pipeline (blueprint section 1, Phase 1 + 2).

crawl -> verification -> templates -> PageSpeed -> Search Console -> checks -> priority -> save
"""
import asyncio
import time
from datetime import datetime, timezone

from sqlalchemy import delete, func, select

from checks import accessibility, cannibalisation, contact, content_freshness, content_integrity, context, functionality, index_bloat, indexability, nap_consistency, navigation, onpage, performance, rendering, review_spam, schema, search_console, site_quality
from config import settings
from crawler.engine import CrawlBlocked, crawl_site, log_progress
from db.models import Crawl, GscData, Issue, Link, Page, PsiResult, RootCause, Site, INTERNAL_PAGE_SOURCES
from db.session import session_scope
from integrations import google_listings
from integrations import gsc as gsc_api
from integrations.pagespeed import pagespeed
from scoring.priority import health, score
from scoring.root_cause import find_root_causes
from scoring.templates import build_templates
from scoring.verification import verify

CHECK_MODULES = [indexability, onpage, schema, rendering, performance, search_console, index_bloat, site_quality, contact, nap_consistency, content_integrity, functionality, cannibalisation, review_spam, accessibility, navigation, content_freshness]

# Stats keys the crawl save (crawler/engine.py) writes for the current
# attempt. The success path below carries forward exactly these keys; any
# other key in the old dict is from an earlier attempt and is dropped
# (round 34, P3-13 follow-up).
_CRAWL_STATS_KEYS = ("fetched", "probes", "cms", "mode", "blocked_pages", "html_pages")

# Pause before giving up on the inspection batch when Google rate-limits us.
GSC_RATE_LIMIT_BACKOFF_S = 10


def _gsc_inspect(sa, prop, urls, log):
    """Inspect URLs one at a time; a flaky URL is skipped, not fatal.

    Only a rate-limit (429 / quota) error stops the batch, after a short
    backoff, because further calls would fail the same way. Returns
    (inspections, skipped).
    """
    inspections, skipped = [], 0
    for u in urls:
        log(f"GSC URL Inspection: {u}")
        try:
            inspections.append(gsc_api.inspect(sa, prop, u))
        except Exception as e:  # noqa: BLE001
            if any(x in str(e).lower() for x in ("429", "quota", "rate limit")):
                log(f"Inspection stopped: {e}")
                time.sleep(GSC_RATE_LIMIT_BACKOFF_S)
                break
            skipped += 1
            log(f"Inspection skipped: {e}")
    if skipped:
        log(f"GSC URL Inspection: {skipped} skipped")
    return inspections, skipped


def _extra_link_checks(ctx, s, crawl_id):
    ext = s.execute(select(Page.url, Page.status).where(Page.crawl_id == crawl_id, Page.source == "external", Page.status >= 400)).all()
    if ext:
        ctx.add(key="external-broken", module="On-page", title=f"{len(ext)} broken external links", impact=2, effort=1,
                detail="Links to other sites that now return errors.", fix="Update or remove them.", pages=[u for u, _ in ext],
                evidence={u: {"status": st, "linked_from": ctx.inlink_sources(u)} for u, st in ext[:20]})
    if (ctx.stats.get("probes", {}).get("preferred") or "").startswith("https"):
        http = list(dict.fromkeys(l["from_url"] for l in ctx.links if l["internal"] and l["to_url"].startswith("http://")))
        if http:
            ctx.add(key="internal-http", module="Internal links", title=f"Pages linking to http:// versions of your own URLs ({len(http)})", impact=2, effort=1,
                    detail="Each of these goes through an extra redirect.", fix="Search and replace http:// with https:// in content and menus.", pages=http)


def run_pipeline(crawl_id: int) -> dict:
    log = lambda m: log_progress(crawl_id, m)
    try:
        info = asyncio.run(crawl_site(crawl_id))
        # P2-12: the crawl was cancelled — partial results are already
        # saved and the status is "cancelled". Do not analyse them or
        # overwrite the status with "done".
        if info.get("cancelled"):
            log("Crawl cancelled: partial results kept.")
            return {"crawl_id": crawl_id, "cancelled": True}
        verification = verify(crawl_id, log)
        with session_scope() as s:
            build_templates(s, crawl_id)
            opts = s.get(Crawl, crawl_id).options or {}

        # PageSpeed Insights on the most important pages
        psi = []
        n = int(opts.get("psi_pages", 3))
        if n:
            with session_scope() as s:
                top = list(s.scalars(select(Page.url).where(Page.crawl_id == crawl_id, Page.indexable.is_(True)).order_by(Page.depth.asc().nulls_last(), Page.inlinks.desc()).limit(n)))
            for u in top:
                log(f"PageSpeed Insights (mobile): {u}")
                try:
                    r = pagespeed(u, "mobile")
                    psi.append(r)
                    with session_scope() as s:
                        s.add(PsiResult(crawl_id=crawl_id, url=u, strategy="mobile", data=r))
                except Exception as e:  # noqa: BLE001
                    psi.append({"url": u, "error": str(e)})
                    log(f"PageSpeed failed: {e}")
                    if any(x in str(e).lower() for x in ("quota", "api key", "429")):
                        break

        # Google Search Console
        gsc = None
        try:
            from api.appsettings import effective  # the Settings page value, else GSC_SERVICE_ACCOUNT
            sa = gsc_api.load_service_account(effective("google_service_account"))
        except Exception as e:  # noqa: BLE001
            sa = None
            log(f"GSC key could not be read: {e}")
        if sa:
            try:
                log("Connecting to Google Search Console")
                prop = gsc_api.match_property(sa, info["domain"])
                if not prop:
                    raise RuntimeError(f"No GSC property for {info['domain']} is shared with {sa['client_email']}")
                data = gsc_api.search_analytics(sa, prop)
                log(f"GSC: {len(data['rows'])} page/query rows ({data['start']} to {data['end']})")
                clicks: dict[str, float] = {}
                for r in data["rows"]:
                    clicks[r["page"]] = clicks.get(r["page"], 0) + r["clicks"]
                with session_scope() as s:
                    crawl_top = list(s.scalars(select(Page.url).where(Page.crawl_id == crawl_id, Page.indexable.is_(True)).order_by(Page.depth.asc().nulls_last(), Page.inlinks.desc()).limit(50)))
                important = list(dict.fromkeys([u for u, _ in sorted(clicks.items(), key=lambda x: -x[1])] + crawl_top))[: int(opts.get("gsc_inspect", 30))]
                inspections, skipped = _gsc_inspect(sa, prop, important, log)
                gsc = {"property": prop, **data, "inspections": inspections, "inspections_skipped": skipped}
                with session_scope() as s:
                    s.add(GscData(crawl_id=crawl_id, kind="summary", data={"property": prop, "start": data["start"], "end": data["end"], "rows": len(data["rows"]), "inspections": inspections, "inspections_skipped": skipped}))
                    s.add(GscData(crawl_id=crawl_id, kind="rows", data=data["rows"][:50000]))
            except Exception as e:  # noqa: BLE001
                log(f"GSC skipped: {e}")

        log("Analysing: indexability, on-page, links, schema, rendering, performance")
        with session_scope() as s:
            ctx = context.load(s, crawl_id, verification=verification, gsc=gsc, psi=psi)
            # NAP consistency: Google listings (Knowledge Graph + Places),
            # found listings cached per site for 30 days ("not_found" is
            # never cached). force_nap_refresh re-checks Google even when
            # a listing is cached — set from the New audit form.
            try:
                ctx.nap_listing = google_listings.get_listing(
                    s, ctx, log=log, force=bool(opts.get("force_nap_refresh", False)))
            except Exception as e:  # noqa: BLE001 - the listing fetch must never break the audit
                log(f"NAP listings skipped: {e}")
                ctx.nap_listing = {"status": "unavailable", "error": str(e)[:200]}
            for mod in CHECK_MODULES:
                mod.run(ctx)
            _extra_link_checks(ctx, s, crawl_id)
            issues = score(ctx.issues, ctx)
            s.execute(delete(Issue).where(Issue.crawl_id == crawl_id))
            s.add_all(Issue(crawl_id=crawl_id, **{k: i[k] for k in ("key", "module", "title", "detail", "fix", "severity", "impact", "effort",
                                                                      "confidence", "source", "pages", "templates", "evidence", "priority", "category")}) for i in issues)
            causes = find_root_causes(ctx, issues)
            s.execute(delete(RootCause).where(RootCause.crawl_id == crawl_id))
            s.add_all(RootCause(crawl_id=crawl_id, **{k: c[k] for k in ("key", "title", "summary", "mechanism", "fix_steps", "evidence", "issue_keys",
                                                                         "pages_affected", "impact", "effort", "confidence", "rank")}) for c in causes)
            total = s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES)))
            counts = {c: sum(1 for i in issues if i["category"] == c) for c in ("Critical", "Quick win", "Strategic", "Nice to have")}
            c = s.get(Crawl, crawl_id)
            # Round 34 (P3-13 follow-up): full replacement, not a merge.
            # crawl_site already replaced stats with this attempt's crawl
            # keys earlier in this same run_pipeline call — the success
            # path is unreachable otherwise (crawl_site raises, or
            # returns cancelled and the pipeline returns early) — so
            # carrying forward exactly those keys plus the four analysis
            # keys below writes a complete fresh dict: no key from an
            # earlier attempt (e.g. "blocked": True) can survive.
            kept = {k: v for k, v in (c.stats or {}).items() if k in _CRAWL_STATS_KEYS}
            c.stats = {**kept, "counts": counts, "health": health(issues, total), "root_causes": len(causes),
                       "gsc_inspections_skipped": (gsc or {}).get("inspections_skipped", 0)}
            c.status = "done"
            c.finished_at = datetime.now(timezone.utc)
        log(f"Done: {len(issues)} issues traced to {len(causes)} root causes (" + ", ".join(f"{v} {k}" for k, v in counts.items()) + ")")
        return {"crawl_id": crawl_id, "issues": len(issues)}
    except CrawlBlocked as e:
        log(str(e))
        with session_scope() as s:
            c = s.get(Crawl, crawl_id)
            c.status, c.error = "failed", str(e)[:2000]
            c.finished_at = datetime.now(timezone.utc)
            # Round 34 (P3-13 follow-up): full replacement, not a merge.
            # Every CrawlBlocked raise in the engine happens before the
            # crawl save, so this attempt contributes no other stats key
            # — and the handler can run with stale stats from a previous
            # attempt (no cleanup runs when no pages were saved), so
            # merging would preserve e.g. a previous attempt's fetched /
            # counts / health in a failed crawl's stats.
            c.stats = {"blocked": True}
        return {"crawl_id": crawl_id, "blocked": True}
    except Exception as e:
        with session_scope() as s:
            c = s.get(Crawl, crawl_id)
            c.status, c.error = "failed", str(e)[:2000]
            c.finished_at = datetime.now(timezone.utc)
        raise
