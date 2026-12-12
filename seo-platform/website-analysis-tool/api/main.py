"""REST API for the dashboard.  Run: uvicorn api.main:app --reload --port 8000"""
import copy
import hashlib
import re
import redis
import socket
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, and_, case, cast, delete, func, or_, select, text
from sqlalchemy.orm import Session

from api.auth import require_api_token
from config import settings
from crawler.parse import bare_host, normalize
from crawler.ssrf import SSRFBlockedError, validate_crawl_target
from db.models import AiReview, Link, NapListing, RootCause, Crawl, GscData, Issue, Page, PageHtml, ProgressLog, PsiResult, Site, SitemapUrl, Template, INTERNAL_PAGE_SOURCES
from db.session import SessionLocal
from reports.tasks import tasks_csv
from scoring.priority import CATEGORY_ORDER

# Round 39 (P3-12 follow-up): warm the worker.tasks import at startup.
# The first /api/health call after API start used to pay the one-off
# `worker.tasks` import inside the ping thread (see _worker_status):
# importing worker.tasks pulls in Celery/Kombu/SQLAlchemy, ~0.5s on
# this machine (measured cold), and that time came out of the ping's
# 2s join, so on a cold or loaded host a live worker could be
# reported as "worker": "error" on the very first call while the
# abandoned import thread finished in the background and later calls
# were fine. Warming it here, in a daemon thread at startup, takes
# the import off the request path: uvicorn runs the lifespan startup
# hook before serving, and the thread runs alongside the rest of
# startup, so by the time the first health call arrives the import
# is normally done and the ping thread only does a fast sys.modules
# lookup. The import stays lazy at module import time — importing
# api.main does not import worker.tasks (worker/tasks.py never
# imports api.main, so there is no cycle either way, but a top-level
# import would put the ~0.5s Celery import on every `import
# api.main`, including test collection; the background warm-up keeps
# that cost off the import path). If the warm-up thread is still
# running when the first health call arrives (a request in the first
# instant after startup), the ping falls back to the old behaviour —
# the import happens inside the bounded join, exactly as before — so
# the worst case is one possibly-wrong first reading, never a hang.
# A failed warm-up import is swallowed: health() keeps its lazy
# import and reports "error" as before, so a broken worker.tasks can
# never break API startup.
_worker_import_thread = None


def _warm_worker_import():
    """Start the one-off worker.tasks import in a background thread.

    Returns the thread (or the already-started one on a repeat call):
    starting it twice would import the module twice over, and the
    import lock makes the second thread wait for the first anyway.
    Never raises and never blocks: the import runs in the daemon
    thread, and the caller (the lifespan startup hook) returns at
    once. Tests reset api_main._worker_import_thread to None to
    re-run the warm-up.
    """
    global _worker_import_thread
    if _worker_import_thread is not None:
        return _worker_import_thread

    def _import():
        try:
            from worker.tasks import celery_app  # noqa: F401 - imported for its side effect (warms sys.modules)
        except Exception:  # noqa: BLE001 - a failed warm-up must never break startup; health() retries lazily
            pass

    t = threading.Thread(target=_import, daemon=True)
    _worker_import_thread = t
    t.start()
    return t


@asynccontextmanager
async def _lifespan(app):
    # Warm the worker import before serving (see _warm_worker_import):
    # the first /api/health call must not pay the one-off import.
    _warm_worker_import()
    yield


app = FastAPI(title="Website Analysis Tool", version="1.0", lifespan=_lifespan)
from fastapi.middleware.gzip import GZipMiddleware
from api.spider import router as spider_router
from api.chat import router as chat_router
from api.ai_review import router as ai_review_router
from api.linking import router as linking_router
from api.content_export import router as content_export_router
from api.appsettings import router as settings_router, require_admin
from api.users import router as users_router, UserAccessMiddleware, visible_site_ids
from api.features import router as features_router

app.add_middleware(GZipMiddleware, minimum_size=2000)
app.include_router(spider_router, dependencies=[Depends(require_api_token)])
app.include_router(chat_router, dependencies=[Depends(require_api_token)])
app.include_router(ai_review_router, dependencies=[Depends(require_api_token)])
app.include_router(linking_router, dependencies=[Depends(require_api_token)])
app.include_router(content_export_router, dependencies=[Depends(require_api_token)])
app.include_router(settings_router, dependencies=[Depends(require_api_token), Depends(require_admin)])
app.include_router(users_router, dependencies=[Depends(require_api_token)])
app.include_router(features_router, dependencies=[Depends(require_api_token)])
# Roles and per-client site access (api/users.py). A no-op until the first
# user account exists, so single-user installs behave exactly as before.
app.add_middleware(UserAccessMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")], allow_methods=["*"], allow_headers=["*"])


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class CrawlIn(BaseModel):
    url: str
    max_pages: int = Field(300, ge=1, le=50000)
    concurrency: int = Field(4, ge=1, le=10)
    delay_ms: int = Field(150, ge=0, le=5000)
    render_count: int = Field(10, ge=0, le=200)
    mobile_count: int = Field(5, ge=0, le=50)
    psi_pages: int = Field(3, ge=0, le=50)
    gsc_inspect: int = Field(30, ge=0, le=2000)
    force_nap_refresh: bool = Field(False, description="Re-check the Google Business Profile even when a listing is cached for this site (NAP comparison).")
    respect_robots: bool = True
    rendering: str = Field("auto", pattern="^(auto|raw|js)$", description="auto renders in a browser when the HTML is an empty shell")
    list_urls: list[str] | None = Field(None, max_length=50000, description="List mode: crawl exactly these URLs and do not follow links")
    sitemap_scope: str | None = Field(None, pattern="^posts_pages$", description="posts_pages: crawl only the post and page URLs from the sitemap (no tags, categories, authors or other archives) and do not follow links")
    client_name: str | None = None
    confirm_permission: bool = Field(False, description="The owner of this site has given permission to audit it.")


def issue_dict(i: Issue) -> dict:
    return {c.name: getattr(i, c.name) for c in Issue.__table__.columns}


# How long /api/health waits for the database before reporting it down
# (P3-12). The ping runs in a daemon thread: a hung connect (dead DB,
# blackholed network) cannot stall the endpoint past this bound, and the
# 503 lets a load balancer / Docker healthcheck tell the DB is down.
HEALTH_DB_TIMEOUT_S = 2.0


def _db_ok() -> bool:
    """True if `SELECT 1` succeeds within HEALTH_DB_TIMEOUT_S.

    The ping opens its own session inside the worker thread: a session
    must not be shared across threads, and the request thread only waits
    on the join. A thread still stuck after the timeout is abandoned
    (daemon) and counts as down, so the endpoint always answers in time.
    """
    outcome = {}

    def _ping():
        try:
            s = SessionLocal()
            try:
                s.execute(text("SELECT 1"))
            finally:
                s.close()
            outcome["ok"] = True
        except Exception:  # noqa: BLE001 - any DB failure means "down"
            outcome["ok"] = False

    t = threading.Thread(target=_ping, daemon=True)
    t.start()
    t.join(timeout=HEALTH_DB_TIMEOUT_S)
    return outcome.get("ok") is True


# How long /api/health waits for Redis (the Celery broker) before
# reporting it down. Same bounded-thread pattern as the DB ping (P3-12):
# a hung connect cannot stall the endpoint past this bound.
HEALTH_REDIS_TIMEOUT_S = 2.0


def _redis_status() -> str:
    """Redis (Celery broker) status: "ok", "error", or "not_configured".

    Pings the broker URL from settings.redis_url — the same URL the
    worker passes to Celery as broker and backend. An empty URL means
    the worker path was never configured, which is not an error.
    """
    url = (settings.redis_url or "").strip()
    if not url:
        return "not_configured"
    outcome = {}

    def _ping():
        try:
            client = redis.Redis.from_url(
                url,
                socket_connect_timeout=HEALTH_REDIS_TIMEOUT_S,
                socket_timeout=HEALTH_REDIS_TIMEOUT_S,
            )
            try:
                outcome["ok"] = bool(client.ping())
            finally:
                client.close()
        except Exception:  # noqa: BLE001 - any Redis failure means "down"
            outcome["ok"] = False

    t = threading.Thread(target=_ping, daemon=True)
    t.start()
    t.join(timeout=HEALTH_REDIS_TIMEOUT_S)
    return "ok" if outcome.get("ok") is True else "error"


# How long /api/health waits for a Celery worker to answer its ping
# before reporting it down. Same bounded-thread pattern as the DB and
# Redis pings (P3-12, round 35): the inspect ping itself gets this
# timeout, and the daemon thread + join below bound the call even if
# the ping hangs past it.
HEALTH_WORKER_TIMEOUT_S = 2.0


def _worker_status() -> str:
    """Celery worker status: "ok", "error", or "not_configured".

    Proves a worker *process* is alive, not just the broker: the
    round-32 Redis PING only showed Redis answers, while a dead worker
    (or one that stopped consuming) still left "redis": "ok".
    celery_app.control.ping broadcasts a ping and waits for replies; at
    least one reply means a worker is alive and consuming, while no
    replies means none answered. An empty broker URL means the worker
    path was never configured, which is not an error — the same rule as
    _redis_status.

    Reuses the one celery_app built in worker/tasks.py (broker/backend
    from settings.redis_url): the import is lazy, inside the ping
    thread, following the create_crawl precedent below. worker/tasks.py
    never imports api.main, so there is no circularity, but the lazy
    import keeps Celery out of the API module's import time — and no
    second Celery app (and no second broker connection pool) is ever
    created per health call. The one-off import itself is warmed at
    startup (round 39: the lifespan hook calls _warm_worker_import),
    so the first health call no longer pays it inside this 2s join;
    the lazy import here is only the fallback for a call that
    arrives before the warm-up thread finishes.
    """
    url = (settings.redis_url or "").strip()
    if not url:
        return "not_configured"
    outcome = {}

    def _ping():
        try:
            from worker.tasks import celery_app

            replies = celery_app.control.ping(timeout=HEALTH_WORKER_TIMEOUT_S)
            outcome["ok"] = bool(replies)
        except Exception:  # noqa: BLE001 - any ping failure means "down"
            outcome["ok"] = False

    t = threading.Thread(target=_ping, daemon=True)
    t.start()
    t.join(timeout=HEALTH_WORKER_TIMEOUT_S)
    return "ok" if outcome.get("ok") is True else "error"


# How long a health_probe result is reused before a fresh probe is
# dispatched (round 38). The probe is a tiny no-op task, but round 37
# dispatches one per /api/health call even when no worker answers the
# ping, so a frequent health monitor against a dead broker piles one
# task per call into the queue until the broker recovers or the queue
# is purged. Caching the probe result for 10s bounds that pile-up to
# at most one task per 10s per API process, whatever the monitor rate.
# 10s is short enough for a health endpoint: the DB, Redis and worker
# pings still run live on every call, only the probe dispatch is
# cached, so the endpoint's worst case stays ~2s.
HEALTH_PROBE_CACHE_TTL_S = 10

# Short TTL for a cached result whose probe round-tripped (round 49):
# one probe budget (HEALTH_WORKER_TIMEOUT_S). Which TTL an entry gets
# depends on whether its probe round-tripped, stored as "probe_ok" in
# the cache (see _probe_cache_ttl_s): a probe that round-tripped was
# consumed by the worker, so re-probing soon cannot pile tasks into a
# dead broker's queue — the pile-up only happens when probes do NOT
# round-trip, and those entries keep the full 10s above. Measured in
# round 49: against a dead worker, 5 polls 3s apart dispatch 1 probe
# at TTL 10 but 5 probes at TTL 2, so shortening the ERROR ttl
# (candidate (a)) would weaken the pile-up bound 5x — the error ttl
# is what stops the pile-up, not the ok ttl, because in the outage
# state the cached value IS "error". The free narrowing is the other
# direction, and that is what this constant is: a cached "ok" (its
# probe round-tripped by definition) re-probes after 2s, so a dead
# worker is noticed in worker_tasks within ~2s instead of ~10s, and
# a ping-gated "error" whose probe round-tripped re-probes after 2s
# too; only a genuinely failed probe keeps the 10s, so a recovery is
# still masked for up to 10s — that is the price of the bound, kept
# on purpose. The moment a re-probe fails its entry flips to the 10s
# TTL, so the bound holds in every state.
HEALTH_PROBE_CACHE_TTL_CONSUMED_S = 2

# Module-level cache for the worker_tasks probe result only (round
# 38): {"value": "ok" | "error" | "not_configured" | None, "at":
# monotonic seconds when it was stored, "probe_ok": whether the probe
# that produced this value round-tripped, or None when no probe was
# dispatched (round 49; decides which TTL applies, see
# _probe_cache_ttl_s)}. Per-process only — no shared state, no new
# dependency. The timestamp is absolute, not refreshed on a hit, so a
# monitor polling faster than the TTL cannot keep a stale value alive
# forever: the entry expires after its TTL, whenever the next call
# after expiry re-probes.
_worker_tasks_cache = {"value": None, "at": 0.0, "probe_ok": None}

# Lock + in-flight marker for the probe (round 40). The round-38
# cache above is per-process and unlocked: two concurrent health
# calls that both missed the cache at the same instant each
# dispatched one probe, so the one-task-per-10s bound was not strict
# under concurrency. A plain lock around the cache read + write
# alone would NOT fix that — both callers can check (miss) before
# either stores, so both would still dispatch. The lock therefore
# also guards a single in-flight marker: the first caller that
# misses records itself as the probe's leader, and a later caller
# that finds a probe in flight waits for the leader's probe outcome
# and reuses it instead of dispatching its own. (round 43) The
# entry also carries the leader's raw probe outcome ("probe_ok"):
# the follower re-applies the gate with its OWN ping outcome via
# the shared _gate_probe_result helper, instead of inheriting the
# leader's gated result — a leader whose ping failed no longer
# hands its follower "error" when the follower's own ping
# answered. The leader's gated result is still what gets cached.
# The lock is held only
# for the cheap check-and-store (cache lookup, leader election,
# cache store, marker clear) — never across the probe dispatch or
# the wait, so health calls never serialise on the probe: followers
# wait in parallel on the leader's event and all wake together when
# it publishes. _worker_tasks_in_flight is {"event":
# threading.Event, "result": "ok" | "error" | "not_configured" |
# None, "probe_ok": bool} while a probe is in flight, else None.
# Per-process only — no shared state, no new dependency.
_worker_tasks_lock = threading.Lock()
_worker_tasks_in_flight = None


def _probe_cache_ttl_s(probe_ok):
    """TTL for a cached probe result (round 49): the short one when
    the probe that produced the entry round-tripped, the long one
    otherwise. A round-tripped probe was consumed by the worker, so
    re-probing after 2s cannot pile tasks into a queue; a probe that
    did not round-trip may be sitting queued in a dead broker, so its
    entry keeps the full 10s — that is the pile-up bound, and the
    recovery-masking window it implies is kept on purpose.
    "not_configured" stores probe_ok None (no probe was dispatched),
    so it keeps the long TTL too."""
    if probe_ok is True:
        return HEALTH_PROBE_CACHE_TTL_CONSUMED_S
    return HEALTH_PROBE_CACHE_TTL_S


def _reset_worker_tasks_cache():
    """Clear the probe-result cache. Test helper only (round 38): the
    module-level cache would otherwise leak one test's worker_tasks
    value into the next, so every health test fixture calls this.
    (round 40) Also clears the in-flight marker, for the same
    reason: a test that plants or abandons one must not leak it
    into the next test. (round 49) Also clears the stored probe
    outcome, so no test inherits another test's TTL tier."""
    global _worker_tasks_in_flight
    with _worker_tasks_lock:
        _worker_tasks_cache["value"] = None
        _worker_tasks_cache["at"] = 0.0
        _worker_tasks_cache["probe_ok"] = None
        _worker_tasks_in_flight = None


def _wait_worker_status(worker_results, deadline):
    """Read this call's own worker-ping outcome, bounded by deadline.

    (round 43) The ping thread (health()'s _run_worker) writes
    results["worker"] when it answers; the probe side only reads it
    after the probe wait, so it polls here instead of blocking on
    the ping thread. Returns None if the ping still has not
    answered by the deadline — the caller treats that like a
    failed ping, the same as a hung ping. Shared by the leader and
    the follower so the poll loop exists once."""
    worker_status = None
    while time.monotonic() < deadline:
        worker_status = worker_results.get("worker")
        if worker_status is not None:
            break
        time.sleep(0.01)
    return worker_status


def _gate_probe_result(probe_ok, worker_status) -> str:
    """Apply the ping outcome to the raw probe outcome: the single
    gate rule for worker_tasks (round 43).

    Ping "not_configured" reports "not_configured"; any other
    non-"ok" ping (failed, hung past the deadline, or never
    answered) reports "error" regardless of the probe result — a
    probe "ok" proves nothing about a live worker when nobody
    answered the ping; only ping "ok" reports the probe result
    honestly. Shared by the leader and the follower, so the rule
    exists once: the follower re-applies it with its own ping
    outcome to the leader's published raw probe outcome instead
    of inheriting the leader's gated result (round 40's rejected
    option duplicated this logic in the follower)."""
    if worker_status == "not_configured":
        return "not_configured"
    if worker_status != "ok":
        return "error"
    return "ok" if probe_ok else "error"


def _worker_tasks_status(worker_results, deadline) -> str:
    """Probe-task round trip: "ok", "error", or "not_configured".

    (round 36, P3-12 follow-up) control.ping (round 35) only proves a
    worker *process* answers pings — a worker stuck inside a long
    task still answers, and the ping says nothing about the result
    backend. So health() also dispatches the tiny health_probe task
    (worker/tasks.py: no DB, no crawl, no side effects) and waits for
    its result: "ok" only when the result arrives, which proves a
    worker consumed the task and the backend stored the result.

    (round 37) The probe is dispatched immediately, in parallel with
    the ping — it no longer waits for the ping outcome first. Round
    36's sequential order had a shared-deadline trade-off: a ping
    that answers "ok" pathologically slowly (e.g. 1.9s of the 2s
    budget) left the probe almost no wait time, so it could report
    "error" even though the worker was alive. Dispatching up front
    gives the probe the whole budget, so a slow ping can no longer
    starve it. The cost is one tiny no-op task per health call even
    when no worker answers the ping — the probe is dispatched, its
    result is then ignored, and "worker_tasks" is "error". The ping
    outcome still decides how the probe result is reported: ping
    "ok" reports the probe result honestly; ping "error" / hung past
    the deadline reports "error" regardless of the probe result;
    ping "not_configured" reports "not_configured". An empty broker
    URL is "not_configured", the same rule as _redis_status /
    _worker_status, and nothing is dispatched in that case — there
    is no broker to send to.

    Shares the worker ping's deadline (health() passes it in, and
    worker_results is the same dict the ping thread writes into):
    the probe dispatch + wait runs in a daemon thread with a join
    bounded by that deadline, and the ping outcome is only read
    after the probe wait, again bounded by the same deadline, so
    the ping + probe pair can never cost more than one
    HEALTH_WORKER_TIMEOUT_S budget together and the endpoint's
    worst case stays ~2s. The dispatch + wait itself runs in a
    daemon thread with a join, the same bounded-thread pattern as
    the other pings.

    (round 39) The same startup warm-up as _worker_status covers
    this import too — both threads import the same module, so
    whichever runs first pays it once and the other only does a
    sys.modules lookup. (round 38) The probe result is cached for
    HEALTH_PROBE_CACHE_TTL_S (10s) in the module-level
    _worker_tasks_cache: a call inside the TTL returns the cached
    value without dispatching a new probe, so a frequent monitor
    queues at most one probe task per 10s per process instead of
    one per call. Only the probe dispatch is cached — the ping
    still runs live on every call, so "worker" stays fresh; the
    db/redis/worker fields are never cached. Staleness trade-off
    (round 49, superseding the round-38 "up to 10s" for both values):
    which TTL an entry gets depends on whether its probe round-tripped
    (_probe_cache_ttl_s). A cached "ok" — its probe round-tripped by
    definition — can mask a worker that died only up to
    HEALTH_PROBE_CACHE_TTL_CONSUMED_S (2s) ago, and a ping-gated
    "error" whose probe round-tripped re-probes after 2s too; only a
    genuinely failed probe keeps the full 10s, so a recovery is still
    hidden for up to 10s. That asymmetry is the point, not an
    oversight: the 10s on a failed probe is what bounds the pile-up
    (measured in round 49: 5 polls 3s apart against a dead worker
    dispatch 1 probe at TTL 10, 5 at TTL 2), while re-probing a
    consumed probe cannot pile anything up — the task was already
    consumed, and the moment a re-probe fails the entry flips to the
    10s TTL. 10s is short enough for a health endpoint that this is
    acceptable, and the cache is per-process with no shared
    state. "not_configured" is cached too, so a second call with no
    broker configured still dispatches nothing — but the blank
    broker check runs before the cache lookup, so a blank-broker
    call never returns a stale cached "ok"/"error" and never
    dispatches, cached or not.

    (round 49) Verify-first verdict on narrowing the 10s window.
    Candidate (a) — shorten the TTL only for cached "error" so a
    recovery is noticed sooner — was measured and rejected: in the
    outage state the cached value IS "error", so the error TTL is
    what stops the pile-up, not the ok TTL as the task framed it, and
    a 2s error TTL dispatches 5x as often against a dead worker.
    Candidate (b) — lower the TTL overall — fails the same way on
    its error half; its ok half is the free part, and that is what
    was built: the TTL now depends on the stored probe outcome
    instead of the value. No other cheap narrowing was found: the
    remaining 10s window is exactly the pile-up bound, and the live
    ping already reports a dead worker immediately, so only the
    worker_tasks field lags at all — by at most 2s for a death and
    10s for a recovery.

    (round 40) The cache is now strict under concurrency. The
    cache check, the leader election and the cache store run under
    _worker_tasks_lock, and a probe in flight is recorded in
    _worker_tasks_in_flight: the first caller that misses becomes
    the leader and dispatches; a later caller that finds a probe
    in flight is a follower, it waits on the leader's event,
    bounded by its own shared deadline, and reuses the leader's
    decided result instead of dispatching its own, so concurrent
    health calls that all miss dispatch exactly one probe between
    them. The lock is never held across the dispatch or the wait,
    so followers never queue behind the leader and the endpoint's
    worst case stays ~2s. If the leader still has not published
    by the follower's deadline (a leader thread delayed past its
    own deadline, the leader itself is bounded by its deadline,
    so this needs a scheduling delay, not a hung probe), the
    follower falls back to "error" without dispatching and
    without caching: the budget is spent, and caching the fallback
    would poison the cache with a value the leader may contradict
    a moment later. The leader always publishes in a finally, so
    a stuck probe can never leave the marker set.

    (round 43) The follower no longer inherits the leader's gated
    result. The leader publishes its raw probe outcome
    (entry["probe_ok"]) as well as its gated result, and the
    follower re-applies the gate with its OWN ping outcome via the
    shared _gate_probe_result helper — the gate rule exists once,
    so this is not the duplication round 40 rejected. A leader
    whose ping failed no longer hands its follower "error" when
    the follower's own ping answered and the probe round-tripped,
    and a follower whose own ping failed no longer reports the
    leader's "ok". The follower still does not cache its own
    value: the leader's gated result is what the TTL cache holds,
    so the documented 10s staleness (a cached "error" hiding a
    recovery) is unchanged. The follower's deadline fallback is
    unchanged too: if the leader has not published by the
    follower's deadline it returns "error" — waiting past the
    deadline would break the ~2s worst case, and dispatching its
    own probe would break the one-probe-per-10s bound, so that
    corner stays a known trade-off.
    """
    global _worker_tasks_in_flight
    url = (settings.redis_url or "").strip()
    if not url:
        with _worker_tasks_lock:
            _worker_tasks_cache["value"] = "not_configured"
            _worker_tasks_cache["at"] = time.monotonic()
            # No probe was dispatched, so probe_ok None: the long TTL
            # (round 49). A previous entry may have stored True; a
            # blank-broker entry must not inherit the short TTL.
            _worker_tasks_cache["probe_ok"] = None
        return "not_configured"
    # Cache lookup + leader election, under the lock only: cheap,
    # never across the dispatch or the wait (see the module comment
    # above _worker_tasks_lock). A plain lock around the cache read
    # + write alone would not be enough: two callers can both check
    # (miss) before either stores, so the election happens here
    # too, in the same critical section.
    with _worker_tasks_lock:
        now = time.monotonic()
        if (_worker_tasks_cache["value"] is not None
                and now - _worker_tasks_cache["at"]
                < _probe_cache_ttl_s(_worker_tasks_cache.get("probe_ok"))):
            return _worker_tasks_cache["value"]
        if _worker_tasks_in_flight is None:
            entry = {"event": threading.Event(), "result": None, "probe_ok": None}
            _worker_tasks_in_flight = entry
            leader = True
        else:
            entry = _worker_tasks_in_flight
            leader = False
    if not leader:
        # Follower: wait for the leader's probe outcome, bounded by
        # this call's own shared deadline, with no lock held while
        # waiting, so followers wait in parallel and wake together.
        # (round 43) The leader publishes its raw probe outcome
        # (entry["probe_ok"]) as well as its gated result: the
        # follower re-applies the gate with its OWN ping outcome
        # via the shared _gate_probe_result helper, instead of
        # inheriting the leader's gated result — a leader whose
        # ping failed no longer hands its follower "error" when
        # the follower's own ping answered. Waiting for the own
        # ping is bounded by the same deadline, and health() joins
        # the ping thread anyway, so it adds no latency to the
        # call. If the leader has not published by the deadline,
        # fall back to "error" without dispatching and without
        # caching: the budget is spent, and caching the fallback
        # would poison the cache with a value the leader may
        # contradict a moment later. The follower does not cache
        # its own gated value either: the leader's gated result is
        # what the TTL cache holds. See the docstring.
        entry["event"].wait(timeout=max(0.0, deadline - time.monotonic()))
        if entry["result"] is not None:
            own_status = _wait_worker_status(worker_results, deadline)
            return _gate_probe_result(entry.get("probe_ok"), own_status)
        return "error"
    # Leader: dispatch the probe and decide, publishing in a
    # finally so the in-flight marker is always cleared and the
    # event always set, hung probe or not. The finally also
    # publishes the raw probe outcome (entry["probe_ok"]) so a
    # follower can re-apply the gate with its own ping outcome
    # (round 43); the raw outcome is set before the gated result
    # and the event, so a follower that sees a published result
    # always sees the outcome too.
    result = "error"
    probe_ok = False
    try:
        outcome = {}

        def _probe():
            try:
                from worker.tasks import celery_app

                result = celery_app.send_task("health_probe")
                reply = result.get(timeout=max(0.0, deadline - time.monotonic()))
                outcome["ok"] = isinstance(reply, dict) and reply.get("ok") is True
            except Exception:  # noqa: BLE001 - any probe failure means "down"
                outcome["ok"] = False

        t = threading.Thread(target=_probe, daemon=True)
        t.start()
        t.join(timeout=max(0.0, deadline - time.monotonic()))
        # The ping outcome decides how the probe result is reported. Read
        # it only now, bounded by the same shared deadline: the probe was
        # already dispatched in parallel, so a slow ping can no longer
        # starve it, but a ping that never answered by the deadline still
        # means "error", probe result or not. The gate itself lives in
        # _gate_probe_result, shared with the follower (round 43).
        worker_status = _wait_worker_status(worker_results, deadline)
        probe_ok = outcome.get("ok") is True
        result = _gate_probe_result(probe_ok, worker_status)
    finally:
        # Store whatever was decided (including "error" and
        # "not_configured") so the next call inside the TTL reuses it
        # without dispatching another probe; see the TTL trade-off in
        # the docstring above. Also store whether the probe
        # round-tripped (round 49): the next call's TTL depends on
        # it — short when the probe was consumed, the full 10s when
        # it was not. Clear this leader's marker (identity
        # check: a test reset may already have cleared it) and
        # publish the result before setting the event, so a follower
        # waking on the event always sees the result.
        with _worker_tasks_lock:
            _worker_tasks_cache["value"] = result
            _worker_tasks_cache["at"] = time.monotonic()
            _worker_tasks_cache["probe_ok"] = probe_ok
            if _worker_tasks_in_flight is entry:
                _worker_tasks_in_flight = None
        # Raw outcome first, then the gated result, then the event:
        # a follower waking on the event always sees both (round 43).
        entry["probe_ok"] = probe_ok
        entry["result"] = result
        entry["event"].set()
    return result


@app.get("/api/health")
def health():
    # Status rule: "ok" is false (503) only when the DB is down. The API
    # can still serve reads with Redis down or the worker dead — the
    # Celery worker is a separate process, and a dead broker or worker
    # only breaks the crawl-queueing path. So Redis down is reported as
    # "redis": "error", a dead worker as "worker": "error", and a failed
    # probe round trip as "worker_tasks": "error", all with a 200,
    # letting a monitor see the degraded worker path without the API
    # looking dead; only a dead DB makes the endpoint 503.
    # All four pings run concurrently (round 33, extended rounds 35-36):
    # each is already bounded at 2s by its own daemon thread + join, so
    # running them one after the other made the worst case ~6s when all
    # three services hang. Started side by side, the worst case is ~2s
    # — the slowest of the four, not the sum. Each join adds a small
    # slack over its ping's own bound for thread-start overhead; a ping
    # that still has not returned by then falls back to its "down" value
    # below. The probe-task check shares the worker ping's deadline and
    # is dispatched in parallel with the ping (round 37: it no longer
    # waits for the ping outcome first, so a slow ping cannot starve
    # it), and the ping outcome is only read after the probe wait — so
    # the ping + probe pair together still cost at most one 2s budget.
    results = {}
    deadline = time.monotonic() + HEALTH_WORKER_TIMEOUT_S

    def _run_db():
        results["db_ok"] = _db_ok()

    def _run_redis():
        results["redis"] = _redis_status()

    def _run_worker():
        results["worker"] = _worker_status()

    def _run_worker_tasks():
        results["worker_tasks"] = _worker_tasks_status(results, deadline)

    t_db = threading.Thread(target=_run_db, daemon=True)
    t_redis = threading.Thread(target=_run_redis, daemon=True)
    t_worker = threading.Thread(target=_run_worker, daemon=True)
    t_worker_tasks = threading.Thread(target=_run_worker_tasks, daemon=True)
    t_db.start()
    t_redis.start()
    t_worker.start()
    t_worker_tasks.start()
    t_db.join(timeout=HEALTH_DB_TIMEOUT_S + 0.5)
    t_redis.join(timeout=HEALTH_REDIS_TIMEOUT_S + 0.5)
    t_worker.join(timeout=HEALTH_WORKER_TIMEOUT_S + 0.5)
    t_worker_tasks.join(timeout=HEALTH_WORKER_TIMEOUT_S + 0.5)
    redis_status = results.get("redis", "error")
    worker_status = results.get("worker", "error")
    worker_tasks_status = results.get("worker_tasks", "error")
    if results.get("db_ok", False):
        return {"ok": True, "db": "ok", "redis": redis_status, "worker": worker_status, "worker_tasks": worker_tasks_status}
    return JSONResponse(status_code=503, content={"ok": False, "db": "error", "redis": redis_status, "worker": worker_status, "worker_tasks": worker_tasks_status})


@app.post("/api/crawls", status_code=201, dependencies=[Depends(require_api_token)])
def create_crawl(body: CrawlIn, s: Session = Depends(db)):
    if not body.confirm_permission:
        raise HTTPException(400, "Confirm that you own this site or have the owner's permission to audit it.")
    url = body.url.strip()
    if "://" not in url:
        url = "https://" + url
    start = normalize(url, url)
    if not start:
        raise HTTPException(400, "Invalid URL")
    # normalize() accepts hosts with spaces ("https://not a url/") because
    # urlsplit does not reject them; refuse such hosts here instead of
    # queueing a crawl that can never connect.
    _host = urlsplit(start).hostname or ""
    if not re.fullmatch(r"(localhost|\d{1,3}(\.\d{1,3}){3}|[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+)", _host, re.I):
        raise HTTPException(400, "Invalid URL")
    # SSRF guard (crawler/ssrf.py): the regex above only checks hostname
    # syntax — localhost used to be explicitly allowed, and a hostname
    # resolving to 169.254.169.254 (cloud metadata) or 192.168.x.x sailed
    # through. Refuse targets that resolve to a loopback, private,
    # link-local or unspecified address, before anything is queued.
    # List-mode URLs are fetched directly too, so each distinct host in
    # the list is checked once (one DNS lookup per host, not per URL).
    try:
        validate_crawl_target(start)
        seen_hosts = {urlsplit(start).hostname}
        for raw in (body.list_urls or []):
            listed = normalize(raw.strip(), start)
            if not listed:
                continue
            host = urlsplit(listed).hostname
            if host and host not in seen_hosts:
                seen_hosts.add(host)
                validate_crawl_target(listed)
    except SSRFBlockedError as e:
        raise HTTPException(400, str(e))
    except (socket.gaierror, OSError) as e:
        raise HTTPException(400, f"Could not resolve the crawl target host ({_host}): {e}. Check the address and try again.")
    except ValueError:
        raise HTTPException(400, "Invalid URL")
    domain = bare_host(urlsplit(start).netloc)  # keeps a non-standard port, so localhost:8090 and :8091 are different sites
    site = s.scalar(select(Site).where(Site.domain == domain))
    if not site:
        site = Site(domain=domain, start_url=start, client_name=body.client_name)
        s.add(site)
        s.flush()
    else:
        site.start_url = start
    crawl = Crawl(site_id=site.id, status="queued", options=body.model_dump(exclude={"url", "client_name", "confirm_permission"}), progress=[], stats={})
    s.add(crawl)
    s.commit()
    from worker.tasks import crawl_task
    if settings.celery_eager:
        import threading
        threading.Thread(target=crawl_task.delay, args=(crawl.id,), daemon=True).start()
    else:
        crawl_task.delay(crawl.id)
    return {"id": crawl.id, "site_id": site.id, "status": crawl.status}


@app.get("/api/sites", dependencies=[Depends(require_api_token)])
def sites(request: Request, s: Session = Depends(db)):
    out = []
    allowed = visible_site_ids(request)
    for site in s.scalars(select(Site).order_by(Site.created_at.desc())):
        if allowed is not None and site.id not in allowed:
            continue
        last = s.scalar(select(Crawl).where(Crawl.site_id == site.id).order_by(Crawl.id.desc()).limit(1))
        out.append({"id": site.id, "domain": site.domain, "cms": site.cms, "client_name": site.client_name,
                    "last_crawl": last and {"id": last.id, "status": last.status, "started_at": last.started_at, "health": (last.stats or {}).get("health"), "counts": (last.stats or {}).get("counts")}})
    return out


@app.get("/api/sites/{site_id}/crawls", dependencies=[Depends(require_api_token)])
def site_crawls(site_id: int, limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), s: Session = Depends(db)):
    """Every crawl for one site, newest first, in the same {"rows", "total",
    "limit", "offset"} envelope as the spider endpoints. The sites list
    only carries each site's latest crawl, so older crawls had no
    dashboard delete path; this is the list the crawl-history panel
    reads. 404 when the site does not exist."""
    if s.get(Site, site_id) is None:
        raise HTTPException(404, "Site not found")
    total = s.scalar(select(func.count()).select_from(Crawl).where(Crawl.site_id == site_id)) or 0
    rows = s.scalars(select(Crawl).where(Crawl.site_id == site_id).order_by(Crawl.id.desc()).limit(limit).offset(offset)).all()
    return {"rows": [{"id": c.id, "status": c.status, "started_at": c.started_at, "finished_at": c.finished_at,
                      "health": (c.stats or {}).get("health")} for c in rows],
            "total": total, "limit": limit, "offset": offset}


@app.get("/api/crawls", dependencies=[Depends(require_api_token)])
def crawls(request: Request, site_id: int | None = None, s: Session = Depends(db)):
    q = select(Crawl, Site.domain).join(Site).order_by(Crawl.id.desc()).limit(100)
    if site_id:
        q = q.where(Crawl.site_id == site_id)
    allowed = visible_site_ids(request)
    if allowed is not None:
        q = q.where(Crawl.site_id.in_(allowed or [-1]))
    return [{"id": c.id, "domain": d, "status": c.status, "started_at": c.started_at, "finished_at": c.finished_at,
             "health": (c.stats or {}).get("health"), "counts": (c.stats or {}).get("counts"), "fetched": (c.stats or {}).get("fetched")} for c, d in s.execute(q)]


def _get(s, crawl_id) -> Crawl:
    c = s.get(Crawl, crawl_id)
    if not c:
        raise HTTPException(404, "Crawl not found")
    return c


def _progress_lines(s, c: Crawl):
    """Progress lines for the dashboard, in the same {"t", "msg"} shape the
    dashboard already renders. The stored Crawl.progress list (crawls
    written before the progress_logs table) comes first, then the
    append-only table rows ordered by id. log_progress never writes to
    both, so the two sources never overlap and no line is duplicated."""
    lines = list(c.progress or [])
    rows = s.scalars(select(ProgressLog).where(ProgressLog.crawl_id == c.id).order_by(ProgressLog.id)).all()
    lines.extend({"t": r.created_at.isoformat() if r.created_at is not None else "", "msg": r.message}
                 for r in rows)
    return lines


@app.get("/api/crawls/{crawl_id}/progress", dependencies=[Depends(require_api_token)])
def progress(crawl_id: int, since: int = 0, s: Session = Depends(db)):
    c = _get(s, crawl_id)
    lines = _progress_lines(s, c)
    return {"status": c.status, "error": c.error, "lines": lines[since:], "next": len(lines)}


@app.post("/api/crawls/{crawl_id}/cancel", dependencies=[Depends(require_api_token)])
def cancel_crawl(crawl_id: int, s: Session = Depends(db)):
    """Stop a queued or running crawl. The worker notices the flag on its
    next check (every few seconds) and stops fetching, keeping the pages
    fetched so far; the crawl ends as "cancelled", not "failed". A crawl
    that already finished cannot be cancelled. No Celery task id is stored
    for a crawl, so there is nothing to revoke — the DB flag is the stop
    signal, and a queued crawl that starts later sees it and exits at once."""
    c = _get(s, crawl_id)
    if c.status == "cancelled":
        return {"id": c.id, "status": c.status}
    if c.status in ("done", "failed"):
        raise HTTPException(409, f"Crawl already {c.status}; it cannot be cancelled")
    c.status = "cancelled"
    c.finished_at = datetime.now(timezone.utc)
    # Append-only row (P3-07): the old read-modify-write of c.progress
    # here could drop a line the worker logged at the same moment.
    s.add(ProgressLog(crawl_id=crawl_id, message="Cancelled by user"))
    s.commit()
    return {"id": c.id, "status": c.status}


@app.delete("/api/crawls/{crawl_id}", dependencies=[Depends(require_api_token)])
def delete_crawl(crawl_id: int, s: Session = Depends(db)):
    """Delete a finished crawl and every row that belongs to it — pages,
    page_html (the big disk user: zlib-compressed raw HTML per page),
    issues, root causes, links, templates, sitemap URLs, PSI/GSC results,
    the stored AI review and the progress log rows — so old crawls do not grow the disk forever.
    There is no automatic retention: callers delete crawls they no longer
    need. A crawl that is still queued or running is refused with 409, so
    its rows are never pulled out from under the worker — cancel it first,
    then delete it. The site's cached Google listing (nap_listings) is
    keyed by site, not crawl, and is shared across re-crawls, so it is
    kept. The child rows are deleted explicitly (not left to the
    ondelete="CASCADE" foreign keys) so the delete works the same on any
    database, including one where the cascade was never created."""
    c = _get(s, crawl_id)
    if c.status in ("queued", "running"):
        raise HTTPException(409, f"Crawl is {c.status}; cancel it first, then delete it")
    for model in (Page, PageHtml, Issue, RootCause, Link, Template, SitemapUrl, PsiResult, GscData, AiReview, ProgressLog):
        s.execute(delete(model).where(model.crawl_id == crawl_id))
    s.delete(c)
    s.commit()
    return {"id": crawl_id, "status": "deleted"}


def _diff(s, c: Crawl):
    prev = s.scalar(select(Crawl).where(Crawl.site_id == c.site_id, Crawl.id < c.id, Crawl.status == "done").order_by(Crawl.id.desc()).limit(1))
    if not prev:
        return None
    cur = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == c.id))}
    old = {i.key: i for i in s.scalars(select(Issue).where(Issue.crawl_id == prev.id))}
    return {"previous_crawl": prev.id,
            "fixed": [old[k].title for k in old if k not in cur],
            "new": [cur[k].title for k in cur if k not in old],
            "changed": [{"title": cur[k].title, "before": len(old[k].pages), "after": len(cur[k].pages)} for k in cur if k in old and len(cur[k].pages) != len(old[k].pages)]}


@app.get("/api/crawls/{crawl_id}", dependencies=[Depends(require_api_token)])
def crawl_summary(crawl_id: int, s: Session = Depends(db)):
    c = _get(s, crawl_id)
    site = s.get(Site, c.site_id)
    cnt = lambda *w: s.scalar(select(func.count()).select_from(Page).where(Page.crawl_id == crawl_id, *w))
    gsc = s.scalar(select(GscData).where(GscData.crawl_id == crawl_id, GscData.kind == "summary"))
    # Deep copy: a shallow dict() would leave stats["probes"] pointing at
    # the ORM object's own nested dict, so the pop below would delete
    # robots_txt from the stored stats on a later commit in this session.
    stats = copy.deepcopy(c.stats or {})
    stats.get("probes", {}).pop("robots_txt", None)
    # Overview aggregates (P2-07): the dashboard used to compute these from
    # the full page list, which it no longer downloads. Same definitions as
    # the old client-side code in dashboard/components/CrawlView.js.
    internal = (Page.source.in_(INTERNAL_PAGE_SOURCES),)
    depth_rows = s.execute(select(Page.depth, func.count()).where(
        Page.crawl_id == crawl_id, *internal, Page.depth.is_not(None)).group_by(Page.depth)).all()
    max_depth = max([d for d, _ in depth_rows], default=0)
    hist = [0] * (min(max_depth, 10) + 1)
    for d, n in depth_rows:
        hist[min(d, 10)] += n
    ms_rows = s.scalars(select(Page.response_ms).where(
        Page.crawl_id == crawl_id, *internal, Page.status == 200,
        Page.response_ms.is_not(None), Page.response_ms != 0).order_by(Page.response_ms)).all()
    reasons = {}
    for reason, n in s.execute(select(Page.index_reason, func.count()).where(
            Page.crawl_id == crawl_id, *internal,
            or_(Page.indexable.is_(False), Page.indexable.is_(None))).group_by(Page.index_reason)).all():
        r = reason or "Unknown"
        r = re.sub(r"^Redirect \d+$", "Redirect", r)
        r = re.sub(r"^HTTP \d+$", "Error status", r)
        reasons[r] = reasons.get(r, 0) + n
    overview = {
        "status_classes": {
            "2": cnt(*internal, Page.status.between(200, 299)),
            "3": cnt(*internal, Page.status.between(300, 399)),
            "4": cnt(*internal, Page.status.between(400, 499)),
            "5": cnt(*internal, or_(Page.status >= 500, Page.status == 0)),
        },
        "max_depth": max_depth, "depth_hist": hist,
        "median_ms": ms_rows[len(ms_rows) // 2] if ms_rows else None,
        "non_indexable": sorted(reasons.items(), key=lambda kv: -kv[1]),
    }
    return {
        "id": c.id, "status": c.status, "error": c.error, "started_at": c.started_at, "finished_at": c.finished_at, "options": c.options, "stats": stats,
        "site": {"id": site.id, "domain": site.domain, "cms": site.cms, "start_url": site.start_url, "client_name": site.client_name},
        "totals": {
            "crawled": cnt(Page.source == "crawl"),
            "pages": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES)),
            "indexable": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), Page.indexable.is_(True)),
            "redirects": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), Page.status.between(300, 399)),
            "errors": cnt(Page.source.in_(INTERNAL_PAGE_SOURCES), or_(Page.status >= 400, Page.status == 0)),
            "sitemap": s.scalar(select(func.count(func.distinct(SitemapUrl.url))).where(SitemapUrl.crawl_id == crawl_id)),
            "templates": s.scalar(select(func.count()).select_from(Template).where(Template.crawl_id == crawl_id)),
        },
        "overview": overview,
        "templates": [{"id": t.id, "name": t.name, "pattern": t.pattern, "page_count": t.page_count, "sample_url": t.sample_url}
                      for t in s.scalars(select(Template).where(Template.crawl_id == crawl_id).order_by(Template.page_count.desc()))],
        "psi": [r.data for r in s.scalars(select(PsiResult).where(PsiResult.crawl_id == crawl_id))],
        "gsc": gsc.data if gsc else None,
        "diff": _diff(s, c) if c.status == "done" else None,
    }


# Round 47: filter validation for the list endpoints. An unknown filter
# value used to return 200 with an empty list (issues) or fall back to
# the default order (pages sort/dir), which looks exactly like "no
# results" and hides a typo or a stale dashboard option. Unknown values
# are now a 400 naming the parameter and the allowed values. Matching
# is case-insensitive and ignores surrounding whitespace, so "critical"
# and " Critical " still filter as "Critical".
ISSUE_CATEGORIES = tuple(CATEGORY_ORDER)  # the only four categories score() ever assigns


def _match_enum(value, allowed):
    """Canonical spelling of `value` if it matches one of `allowed`
    case-insensitively (ignoring surrounding whitespace), else None."""
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    for a in allowed:
        if a.lower() == v:
            return a
    return None


@app.get("/api/crawls/{crawl_id}/issues", dependencies=[Depends(require_api_token)])
def issues(crawl_id: int, category: str | None = None, module: str | None = None, s: Session = Depends(db)):
    _get(s, crawl_id)
    q = select(Issue).where(Issue.crawl_id == crawl_id).order_by(Issue.id)
    if category:
        canonical = _match_enum(category, ISSUE_CATEGORIES)
        if canonical is None:
            raise HTTPException(400, f'Unknown category "{category}". Must be one of: {", ".join(ISSUE_CATEGORIES)}.')
        q = q.where(Issue.category == canonical)
    if module:
        # Modules are an open set (each check names its own), so there is
        # no fixed list to validate against: the allowed values are the
        # modules this crawl actually has. A module with no issues in
        # this crawl is therefore a 400 naming what exists, not a silent
        # empty list. A crawl with no issues at all has no modules, so
        # the filter is left alone and returns [] as before.
        present = sorted({m for (m,) in s.execute(select(Issue.module).where(Issue.crawl_id == crawl_id).distinct()) if m})
        if present:
            canonical = _match_enum(module, present)
            if canonical is None:
                raise HTTPException(400, f'Unknown module "{module}" for this crawl. Modules in this crawl: {", ".join(present)}.')
            q = q.where(Issue.module == canonical)
    causes = list(s.scalars(select(RootCause).where(RootCause.crawl_id == crawl_id)))
    out = []
    for i in s.scalars(q):
        d = issue_dict(i)
        d["causes"] = [{"id": c.id, "key": c.key, "title": c.title} for c in causes if i.key in (c.issue_keys or [])]
        out.append(d)
    return out


@app.get("/api/crawls/{crawl_id}/root-causes", dependencies=[Depends(require_api_token)])
def root_causes(crawl_id: int, s: Session = Depends(db)):
    _get(s, crawl_id)
    return [{c.name: getattr(r, c.name) for c in RootCause.__table__.columns} for r in s.scalars(select(RootCause).where(RootCause.crawl_id == crawl_id).order_by(RootCause.rank.desc()))]


@app.get("/api/crawls/{crawl_id}/nap-listing", dependencies=[Depends(require_api_token)])
def nap_listing(crawl_id: int, s: Session = Depends(db)):
    """The Google listing for this crawl's site, next to the site's own
    NAP: what Google thinks the business is, in one place (P2-08).

    The Google side is the stored nap_listings row (Knowledge Graph +
    Places, cached 30 days by integrations/google_listings.py) — the
    endpoint never fetches anything live and never invents a listing.
    The site side is the same most-common-wins NAP the NAP comparison
    check uses (checks/nap_consistency._site_nap). No row means the
    listing was never fetched (no key when the crawl ran, or an older
    crawl): the response still carries the site side and says
    "not_fetched" — never a crash, never a made-up business."""
    from checks.context import load as load_ctx
    from checks.contact import _main_phone_display
    from checks.nap_consistency import _site_nap

    c = _get(s, crawl_id)
    site = s.get(Site, c.site_id)
    ctx = load_ctx(s, crawl_id)
    site_nap = _site_nap(ctx)
    # "phone" stays the 10 digit comparison key (what the NAP check
    # matches on); "phone_display" is the same number as the site shows
    # it, for people.
    site_side = {"name": site_nap.get("name") or "", "address": site_nap.get("address") or "",
                 "phone": site_nap.get("phone") or "",
                 "phone_display": _main_phone_display(ctx) or site_nap.get("phone") or "",
                 "hours": site_nap.get("hours") or [],
                 "website": site.start_url or site.domain}
    row = s.get(NapListing, c.site_id)
    if row is None:
        return {"crawl_id": crawl_id, "status": "not_fetched", "google": None,
                "alternatives": [], "sources": [], "searched": None, "fetched_at": None,
                "site": site_side}
    data = row.data or {}
    status = data.get("status") or "found"
    if status == "not_found":
        return {"crawl_id": crawl_id, "status": "not_found", "google": None,
                "alternatives": [], "sources": data.get("sources") or [],
                "searched": data.get("searched"), "fetched_at": row.fetched_at,
                "site": site_side}
    google = {"name": data.get("name"), "address": data.get("address"), "phone": data.get("phone"),
              "website": data.get("website"), "hours": data.get("hours") or [],
              "maps_url": data.get("maps_url"), "place_id": data.get("place_id")}
    return {"crawl_id": crawl_id, "status": status, "google": google,
            "alternatives": data.get("alternatives") or [], "sources": data.get("sources") or [],
            "searched": data.get("searched"), "fetched_at": row.fetched_at, "site": site_side}


# URL-grid filter language (P2-07), a server-side port of the dashboard's
# `compile()` in dashboard/components/query.js: field:value terms, bare words
# (URL or title substring), a leading "-" negates a term. The dashboard
# validates with compile() before fetching, so an invalid query reaching
# here is a 400 carrying the same message the dashboard shows.
# Every condition is built NULL-safe, so negating a term matches the
# dashboard: a row whose value is missing fails the positive test and
# passes the negated one.
_TOKEN_RE = re.compile(r'-?[\w]+:"[^"]*"|-?[\w]+:\S+|"[^"]*"|\S+')
_NUM_RE = re.compile(r"^(\d+(?:\.\d+)?)\.\.(\d+(?:\.\d+)?)$")
_CMP_RE = re.compile(r"^(>=|<=|>|<|=)?(\d+(?:\.\d+)?)$")
_NUM_COLUMNS = {
    "depth": Page.depth, "inlinks": Page.inlinks, "outlinks": Page.outlinks,
    "words": Page.word_count, "ms": Page.response_ms, "bytes": Page.bytes,
}
_NUM_FIELDS = set(_NUM_COLUMNS) | {"titlelen", "metalen", "h1", "jswords"}
_TEXT_FIELDS = {"canonical", "robots", "template", "source", "title", "url", "schema", "reason"}
_ALL_FIELDS = _NUM_FIELDS | _TEXT_FIELDS | {"status", "indexable"}


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _text_cond(col, val, substring=False):
    """Case-insensitive text match, mirroring query.js textTest: without "*"
    a substring match; with "*" a whole-value match where "*" is any run
    ("%" and "_" in the value stay literal). `substring` forces substring
    semantics even with "*": the schema value is matched against the JSON
    array text, where whole-value anchoring cannot apply."""
    if "*" in val:
        pat = "".join("%" if ch == "*" else _like_escape(ch) for ch in val)
        if substring:
            pat = "%" + pat + "%"
    else:
        pat = "%" + _like_escape(val) + "%"
    return col.ilike(pat, escape="\\")


def _num_cond(expr, val, field):
    m = _NUM_RE.match(val)
    if m:
        return and_(expr.is_not(None), expr >= float(m[1]), expr <= float(m[2])), None
    m = _CMP_RE.match(val)
    if m:
        n = float(m[2])
        cmp = {">": expr > n, "<": expr < n, ">=": expr >= n, "<=": expr <= n, "=": expr == n}[(m[1] or "=")]
        return and_(expr.is_not(None), cmp), None
    return None, f'"{field}" needs a number, a comparison (>3, <=1) or a range (100..300)'


def _json_len(col, s):
    # Postgres keeps JSON as JSONB (jsonb_array_length); SQLite as JSON text.
    if s.get_bind().dialect.name == "postgresql":
        return func.jsonb_array_length(col)
    return func.json_array_length(col)


def _rendered_words(s):
    # Postgres: rendered ->> 'words' as an integer; SQLite: json_extract.
    if s.get_bind().dialect.name == "postgresql":
        return cast(Page.rendered["words"].astext, Integer)
    return cast(func.json_extract(Page.rendered, "$.words"), Integer)


def _canonical_expr():
    # Same derivation as _page_row: no canonical -> "none", canonical that
    # is the URL itself (ignoring a trailing slash) -> "self", else "other".
    return case(
        (or_(Page.canonical.is_(None), Page.canonical == ""), "none"),
        (func.rtrim(Page.canonical, "/") == func.rtrim(Page.url, "/"), "self"),
        else_="other",
    )


def _robots_expr():
    # Same falsy-or as _page_row: meta_robots, else x_robots, else "".
    return func.coalesce(func.nullif(Page.meta_robots, ""), func.nullif(Page.x_robots, ""), "")


def _numeric_expr(field, s):
    if field in _NUM_COLUMNS:
        return _NUM_COLUMNS[field]
    if field == "titlelen":
        return func.length(func.coalesce(Page.title, ""))
    if field == "metalen":
        return func.length(func.coalesce(Page.meta_description, ""))
    if field == "h1":
        return func.coalesce(_json_len(Page.h1, s), 0)
    if field == "jswords":
        return _rendered_words(s)
    return None


def _text_expr(field):
    if field == "canonical":
        return _canonical_expr()
    if field == "robots":
        return _robots_expr()
    if field == "template":
        return func.coalesce(Template.name, "")
    if field == "source":
        return Page.source
    if field == "title":
        return func.coalesce(Page.title, "")
    if field == "url":
        return func.coalesce(Page.url, "")
    if field == "schema":
        return func.coalesce(func.cast(Page.schema_types, String), "")
    if field == "reason":
        return func.coalesce(Page.index_reason, "")
    return None


def _status_cond(val):
    if re.match(r"^[1-5]xx$", val, re.I):
        c = int(val[0])
        return and_(Page.status.is_not(None), Page.status >= c * 100, Page.status < (c + 1) * 100), None
    if val == "error" or val == "0":
        return or_(Page.status == 0, Page.status.is_(None)), None
    cond, _ = _num_cond(Page.status, val, "status")
    if cond is None:
        return None, "status takes 200, 4xx, >=400 or error"
    return cond, None


def _field_cond(field, val, s):
    if field == "status":
        return _status_cond(val)
    if field == "indexable":
        if re.match(r"^(yes|true|1)$", val, re.I):
            return Page.indexable.is_(True), None
        if re.match(r"^(no|false|0)$", val, re.I):
            return Page.indexable.is_(False), None
        return None, '"indexable" takes yes or no'
    if field in _NUM_FIELDS:
        return _num_cond(_numeric_expr(field, s), val, field)
    if field in _TEXT_FIELDS:
        return _text_cond(_text_expr(field), val, substring=(field == "schema")), None
    return None, f'Unknown field "{field}"'


def _page_conditions(q, s):
    conds = []
    for raw in _TOKEN_RE.findall((q or "").strip()):
        token = raw.replace('"', "")
        neg = token.startswith("-") and len(token) > 1
        t = token[1:] if neg else token
        m = re.match(r"^(\w+):(.*)$", t)
        if m:
            field = m[1].lower()
            if field not in _ALL_FIELDS:
                raise ValueError(f'Unknown field "{m[1]}". Press ? for the field list.')
            cond, err = _field_cond(field, m[2], s)
            if err:
                raise ValueError(err)
        else:
            cond = or_(_text_cond(func.coalesce(Page.url, ""), t),
                       _text_cond(func.coalesce(Page.title, ""), t))
        conds.append(~cond if neg else cond)
    return conds


# Round 47: the grid column keys /pages accepts for `sort`, and the
# two sort directions. Kept as literals beside _sort_expr (whose values
# need the session, so the dict itself cannot live here);
# tests/test_filter_validation.py pins the two in sync. An unknown sort
# key used to fall back to the default order silently.
PAGE_SORT_KEYS = frozenset({
    "url", "status", "indexable", "index_reason", "canonical", "meta_robots",
    "depth", "inlinks", "outlinks", "template", "title", "title_len",
    "meta_len", "h1_count", "word_count", "js_words", "schema", "found_from",
    "final_url", "response_ms", "bytes",
})
PAGE_SORT_DIRS = ("asc", "desc")


def _sort_expr(key, s):
    # Grid column key (dashboard/components/CrawlView.js URL_COLS) -> SQL.
    exprs = {
        "url": func.coalesce(Page.url, ""), "status": Page.status,
        "indexable": Page.indexable, "index_reason": Page.index_reason,
        "canonical": _canonical_expr(), "meta_robots": _robots_expr(),
        "depth": Page.depth, "inlinks": Page.inlinks, "outlinks": Page.outlinks,
        "template": func.coalesce(Template.name, ""), "title": func.coalesce(Page.title, ""),
        "title_len": func.length(func.coalesce(Page.title, "")),
        "meta_len": func.length(func.coalesce(Page.meta_description, "")),
        "h1_count": func.coalesce(_json_len(Page.h1, s), 0),
        "word_count": Page.word_count, "js_words": _rendered_words(s),
        "schema": func.coalesce(func.cast(Page.schema_types, String), ""),
        "found_from": func.coalesce(Page.found_from, ""),
        "final_url": func.coalesce(Page.final_url, ""),
        "response_ms": Page.response_ms, "bytes": Page.bytes,
    }
    return exprs.get(key)


@app.get("/api/crawls/{crawl_id}/pages", dependencies=[Depends(require_api_token)])
def pages(crawl_id: int, q: str = "", limit: int = Query(200, le=5000), offset: int = 0,
          issue_id: int | None = None, sort: str | None = None, dir: str = "asc", s: Session = Depends(db)):
    """One page of crawl URLs, server-side filtered and sorted.

    `q` is the dashboard URL-grid filter language (dashboard/components/query.js):
    field:value terms, bare words matching URL or title, "-" to negate. The
    response is {"rows", "total", "limit", "offset"} — the same envelope as
    the spider /pages endpoint (P2-05) — so the dashboard can page without
    downloading the whole crawl. `issue_id` limits rows to one issue's URLs
    (for the Problems view); `sort` is a grid column key, `dir` asc/desc.
    An unknown `sort` key or `dir` is a 400 naming the allowed values
    (round 47); before that an unknown key silently fell back to the
    default order and any other `dir` silently meant asc. Row shape is unchanged."""
    _get(s, crawl_id)
    if sort is not None:
        canonical = _match_enum(sort, PAGE_SORT_KEYS)
        if canonical is None:
            raise HTTPException(400, f'Unknown sort "{sort}". Must be one of: {", ".join(sorted(PAGE_SORT_KEYS))}.')
        sort = canonical
    canonical_dir = _match_enum(dir, PAGE_SORT_DIRS)
    if canonical_dir is None:
        raise HTTPException(400, f'Unknown dir "{dir}". Must be one of: asc, desc.')
    dir = canonical_dir
    where = [Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES)]
    if issue_id is not None:
        issue = s.get(Issue, issue_id)
        if not issue or issue.crawl_id != crawl_id:
            raise HTTPException(404, "Issue not in this crawl")
        if not issue.pages:
            return {"rows": [], "total": 0, "limit": limit, "offset": offset}
        where.append(Page.url.in_(issue.pages))
    try:
        where.extend(_page_conditions(q, s))
    except ValueError as e:
        raise HTTPException(400, str(e))
    total = s.scalar(select(func.count()).select_from(Page)
                     .outerjoin(Template, Template.id == Page.template_id).where(*where)) or 0
    stmt = (select(Page, Template.name).outerjoin(Template, Template.id == Page.template_id)
            .where(*where))
    expr = _sort_expr(sort, s) if sort else None
    if expr is not None:
        ordered = expr.desc().nulls_last() if dir == "desc" else expr.asc().nulls_last()
        stmt = stmt.order_by(ordered, Page.id)
    else:
        stmt = stmt.order_by(Page.depth.asc().nulls_last(), Page.inlinks.desc(), Page.id)
    stmt = stmt.limit(limit).offset(offset)
    return {"rows": [_page_row(p, t) for p, t in s.execute(stmt)], "total": total, "limit": limit, "offset": offset}


def _page_row(p: Page, template: str | None) -> dict:
    canon = "none" if not p.canonical else "self" if p.canonical.rstrip("/") == p.url.rstrip("/") else "other"
    return {"url": p.url, "status": p.status, "depth": p.depth, "inlinks": p.inlinks, "outlinks": p.outlinks, "word_count": p.word_count,
            "title": p.title, "title_len": len(p.title) if p.title else 0, "meta_len": len(p.meta_description) if p.meta_description else 0,
            "h1_count": len(p.h1 or []), "canonical": canon, "canonical_url": p.canonical, "meta_robots": p.meta_robots or p.x_robots or "",
            "indexable": p.indexable, "index_reason": p.index_reason, "response_ms": p.response_ms, "bytes": p.bytes, "source": p.source,
            "template": template, "found_from": p.found_from, "final_url": p.final_url, "content_type": p.content_type,
            "schema": ", ".join(t for t in (p.schema_types or []) if t != "INVALID_JSON"), "js_words": (p.rendered or {}).get("words")}


@app.get("/api/crawls/{crawl_id}/url", dependencies=[Depends(require_api_token)])
def inspect_url(crawl_id: int, u: str, s: Session = Depends(db)):
    """Everything known about one URL: record, inlinks with position, outlinks, redirect chain, click path, issues and causes."""
    _get(s, crawl_id)
    row = s.execute(select(Page, Template.name).outerjoin(Template, Template.id == Page.template_id).where(Page.crawl_id == crawl_id, Page.url == u)).first()
    if not row:
        raise HTTPException(404, "URL not in this crawl")
    p, tname = row
    # Links are indexed on md5(url), not the raw URL (Postgres btree cannot
    # index values over ~2704 bytes). Filter on the hash so the index is
    # used; keep the exact-url predicate too (md5-collision safety).
    u_md5 = hashlib.md5(u.encode("utf-8")).hexdigest()
    inl = s.scalars(select(Link).where(Link.crawl_id == crawl_id, func.md5(Link.to_url) == u_md5, Link.to_url == u).limit(2000))
    outl = s.scalars(select(Link).where(Link.crawl_id == crawl_id, func.md5(Link.from_url) == u_md5, Link.from_url == u).limit(2000))
    status = dict(s.execute(select(Page.url, Page.status).where(Page.crawl_id == crawl_id)).all())
    chain, cur, seen = [], p, set()
    while cur is not None and cur.status and 300 <= cur.status < 400 and cur.final_url and cur.url not in seen:
        seen.add(cur.url)
        chain.append({"url": cur.url, "status": cur.status})
        cur = s.scalar(select(Page).where(Page.crawl_id == crawl_id, Page.url == cur.final_url))
    if chain and cur is not None:
        chain.append({"url": cur.url, "status": cur.status})
    path, cur, seen = [], p, set()
    while cur is not None and cur.found_from and cur.url not in seen and len(path) < 20:
        seen.add(cur.url)
        path.append(cur.found_from)
        cur = s.scalar(select(Page).where(Page.crawl_id == crawl_id, Page.url == cur.found_from))
    issues = [i for i in s.scalars(select(Issue).where(Issue.crawl_id == crawl_id)) if u in (i.pages or [])]
    keys = {i.key for i in issues}
    causes = [c for c in s.scalars(select(RootCause).where(RootCause.crawl_id == crawl_id)) if keys & set(c.issue_keys or [])]
    return {
        "page": {**_page_row(p, tname), "h1": p.h1, "meta_description": p.meta_description, "hreflang": p.hreflang, "lang": p.lang,
                 "images": len(p.images or []), "images_no_alt": sum(1 for i in (p.images or []) if i.get("alt") is None),
                 "rendered": p.rendered, "mobile": p.mobile, "tech": p.tech, "x_robots": p.x_robots, "headings": p.headings,
                 "http_headers": p.headers or {}, "image_list": (p.images or [])[:150], "resources": p.res or {}, "og": p.og or {}, "heads": p.heads or [],
                 "nap": p.nap or {}, "flags": p.flags or []},
        "inlinks": [{"from": l.from_url, "anchor": l.anchor, "zone": l.zone, "nofollow": l.nofollow} for l in inl],
        "outlinks": [{"to": l.to_url, "anchor": l.anchor, "zone": l.zone, "nofollow": l.nofollow, "internal": l.internal, "status": status.get(l.to_url)} for l in outl],
        "redirect_chain": chain,
        "click_path": list(reversed(path)) + [u],
        "issues": [{"id": i.id, "title": i.title, "impact": i.impact, "category": i.category, "module": i.module} for i in issues],
        "causes": [{"id": c.id, "title": c.title, "impact": c.impact} for c in causes],
    }


@app.get("/api/crawls/{crawl_id}/tasks.csv", dependencies=[Depends(require_api_token)])
def tasks(crawl_id: int, s: Session = Depends(db)):
    _get(s, crawl_id)
    body = tasks_csv(list(s.scalars(select(Issue).where(Issue.crawl_id == crawl_id).order_by(Issue.id))))
    return Response(body, media_type="text/csv; charset=utf-8", headers={"content-disposition": f'attachment; filename="tasks-crawl-{crawl_id}.csv"'})


@app.get("/api/crawls/{crawl_id}/report.pdf", dependencies=[Depends(require_api_token)])
def report_pdf(crawl_id: int, s: Session = Depends(db), lang: str | None = Query(None, pattern="^(en|ur)$")):
    from reports.pdf import branding, render_html, render_pdf
    c = _get(s, crawl_id)
    if c.status != "done":
        raise HTTPException(409, "The crawl has not finished yet")
    domain = s.get(Site, c.site_id).domain
    pdf = render_pdf(render_html(s, crawl_id, lang), domain, branding(lang)["agency"])
    name = f"seo-audit-{domain}-{c.started_at:%Y-%m-%d}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"content-disposition": f'inline; filename="{name}"'})


@app.get("/api/crawls/{crawl_id}/report.html", response_class=HTMLResponse, dependencies=[Depends(require_api_token)])
def report_html(crawl_id: int, s: Session = Depends(db), lang: str | None = Query(None, pattern="^(en|ur)$")):
    from reports.pdf import render_html
    c = _get(s, crawl_id)
    if c.status != "done":
        raise HTTPException(409, "The crawl has not finished yet")
    return render_html(s, crawl_id, lang)


# ---------- PDF Studio (designed reports) ----------
PDF_STUDIO_DOWN = ("PDF Studio is not running. The Designed PDF is made by the separate PDF Studio "
                   "service, which starts only with docker-compose.full-platform.yml. "
                   "The normal PDF report works without it.")


def _pdf_studio_down(e: Exception) -> str:
    """Plain message for the dashboard. A connection or DNS failure means the
    service is simply not part of this setup; anything else keeps its detail."""
    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) or "Name or service not known" in str(e):
        return PDF_STUDIO_DOWN
    return f"PDF Studio at {settings.paperform_url} did not answer properly: {e}"


@app.get("/api/pdf-studio/options", dependencies=[Depends(require_api_token)])
def pdf_studio_options():
    from reports import paperform
    try:
        o = paperform.options()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, _pdf_studio_down(e))
    return {"templates": o.get("templates"), "cover_styles": o.get("cover_styles"), "typography": o.get("typography"),
            "chart_palettes": o.get("chart_palettes"), "statuses": o.get("statuses"), "paper": o.get("paper")}


@app.get("/api/crawls/{crawl_id}/report-designed.pdf", dependencies=[Depends(require_api_token)])
def report_designed(crawl_id: int, template_id: str = "northstar", cover_style: str = "template", accent: str = "#1F4BD8",
                    typography: str = "Modern Sans", chart_palette: str = "brand", status: str = "none", paper: str = "A4",
                    company: str = "", author: str = "", s: Session = Depends(db)):
    from reports import paperform
    c = _get(s, crawl_id)
    if c.status != "done":
        raise HTTPException(409, "The crawl has not finished yet")
    try:
        pdf = paperform.generate(s, crawl_id, {"template_id": template_id, "cover_style": cover_style, "accent": accent, "typography": typography,
                                               "chart_palette": chart_palette, "status": status, "paper": paper, "company": company, "author": author})
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(503, _pdf_studio_down(e))
    domain = s.get(Site, c.site_id).domain
    return Response(pdf, media_type="application/pdf", headers={"content-disposition": f'inline; filename="seo-audit-{domain}-designed.pdf"'})
