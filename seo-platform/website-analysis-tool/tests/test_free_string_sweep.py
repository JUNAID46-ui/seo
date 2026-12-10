"""Round 42: systematic sweep for other free-string comparisons gating
behaviour (round-41 follow-up (a)).

The confidence rounds (39-41) fixed one label family: exact string
equality on a free string silently changing behaviour when the string
is renamed. This file pins the two load-bearing families the sweep
found outside confidence, each with a renamed-spelling variant:

  * issue module "Opportunity" (scoring/priority.py health() and
    reports/pdf.py unexplained): a single writer
    (checks/search_console striking-distance) and two readers. A
    renamed spelling used to cost up to 6 health points (impact 3)
    and list the opportunity under "unexplained" in the PDF.
  * Page index_reason literals (checks/indexability, site_quality,
    navigation): "Blocked by robots.txt" (one writer in
    crawler/engine.py, three readers), the "Bot protection" prefix
    (two writers, two readers plus the already-normalised
    _feed_handled), and the "Recovered on re-check (content not
    re-fetched)" label, which now comes from the single
    scoring.verification.RECOVERED_UNPARSED constant instead of a
    duplicated literal.

Mocks / synthetic data only, never live crawls. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import indexability, navigation  # noqa: E402
from checks.context import Ctx  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402
from reports import pdf as pdf_report  # noqa: E402
from scoring import verification  # noqa: E402
from scoring.priority import health  # noqa: E402
from scoring.verification import RECOVERED_UNPARSED  # noqa: E402

BASE = "https://e.com"


def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(pages, verification=None, sitemap=None):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="e.com", start_url=BASE + "/", cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[],
              verification=verification or {})
    ctx._links_to = {}
    return ctx


def _by_key(ctx, key):
    return next((i for i in ctx.issues if i["key"] == key), None)


def _home_pages(extra):
    return [_page(BASE + "/", depth=0), _page(BASE + "/ok1"), _page(BASE + "/ok2")] + extra


# ---------- Fix 1: module "Opportunity" ----------

def test_opportunity_module_spelling_ignored_by_health():
    # Impact 3, no pages: full cost is WEIGHT[3] = 6 -> health 94 when
    # the issue counts, 100 when it is skipped as an opportunity.
    base = {"impact": 3, "pages": [], "confidence": "Confirmed"}
    assert health([{**base, "module": "Opportunity"}], 10) == 100
    assert health([{**base, "module": "opportunity"}], 10) == 100
    assert health([{**base, "module": "  Opportunity "}], 10) == 100
    assert health([{**base, "module": "On-page"}], 10) == 94
    assert health([{**base, "module": None}], 10) == 94


@pytest.fixture
def session():
    # SQLite has no md5(): drop the md5 indexes first, as the other
    # PDF tests do, so Base.metadata.create_all works here.
    for _tbl in (Page.__table__, Link.__table__):
        for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
            _tbl.indexes.discard(_idx)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="e.com", start_url=BASE + "/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={"health": 94, "counts": {}})
    s.add(crawl)
    s.flush()
    s.add(Page(crawl_id=crawl.id, url=BASE + "/", status=200, content_type="text/html",
               response_ms=100, inlinks=0, indexable=True, title="Home"))
    # An opportunity issue no root cause explains, plus a real
    # unexplained issue as the control: only the control may appear
    # under "unexplained" in the report data.
    s.add(Issue(crawl_id=crawl.id, key="striking-distance", module="opportunity",
                title="3 queries ranking on page 2", detail="", fix="",
                severity="medium", impact=3, effort=2, confidence="Confirmed",
                source="Google Search Console", pages=[BASE + "/"], evidence={},
                priority=1.0, category="Quick win"))
    s.add(Issue(crawl_id=crawl.id, key="img-broken", module="Images",
                title="Images return an error", detail="", fix="",
                severity="high", impact=3, effort=2, confidence="Confirmed",
                source="check", pages=[BASE + "/"], evidence={},
                priority=1.0, category="Critical"))
    s.commit()
    return s, crawl.id


def test_opportunity_module_spelling_ignored_by_pdf_unexplained(session):
    s, cid = session
    keys = [i.key for i in pdf_report.report_data(s, cid)["unexplained"]]
    assert "striking-distance" not in keys
    assert "img-broken" in keys


# ---------- Fix 2a: "Blocked by robots.txt" ----------

def test_robots_blocked_spelling_variants_raise_robots_blocks():
    for reason in ("Blocked by robots.txt", "blocked by robots.txt", "  Blocked By Robots.Txt "):
        blocked = _page(BASE + "/admin/", status=None, content_type="", indexable=False,
                        index_reason=reason)
        ctx = _ctx(_home_pages([blocked]), sitemap={BASE + "/admin/"})
        indexability.run(ctx)
        row = _by_key(ctx, "robots-blocks-sitemap")
        assert row is not None, reason
        assert BASE + "/admin/" in row["pages"]


def test_robots_blocked_spelling_variants_excluded_from_sitemap_dirty():
    # A genuinely dirty 404 control page must still be listed; the
    # robots-blocked page must not be, whatever its spelling.
    for reason in ("Blocked by robots.txt", "blocked by robots.txt"):
        dirty = _page(BASE + "/gone", status=404, indexable=False, index_reason="HTTP 404")
        blocked = _page(BASE + "/admin/", status=404, indexable=False, index_reason=reason)
        ctx = _ctx(_home_pages([dirty, blocked]),
                   sitemap={BASE + "/gone", BASE + "/admin/"})
        indexability.run(ctx)
        row = _by_key(ctx, "sitemap-dirty")
        assert row is not None and row["pages"] == [BASE + "/gone"], reason


# ---------- Fix 2b: "Bot protection" prefix ----------

def test_bot_protection_spelling_variants_raise_issue():
    for reason in ("Bot protection: Cloudflare", "bot protection: Cloudflare",
                   "BOT PROTECTION: Cloudflare"):
        blocked = _page(BASE + "/blocked", status=200, content_type="blocked",
                        indexable=False, index_reason=reason)
        ctx = _ctx(_home_pages([blocked]))
        indexability.run(ctx)
        row = _by_key(ctx, "bot-protection")
        assert row is not None, reason
        assert BASE + "/blocked" in row["pages"]


def test_bot_protection_lowercase_menu_target_flagged():
    # navigation._dead_menu_targets reads the same prefix; a lowercase
    # reason must still mark the menu target blocked, keeping the
    # original reason text in the state shown.
    for reason in ("Bot protection: Cloudflare", "bot protection: cloudflare"):
        target = _page(BASE + "/services/", status=200, content_type="blocked",
                       indexable=False, index_reason=reason)
        ctx = _ctx(_home_pages([target]))
        entries = [{"url": BASE + "/services/", "label": "Services", "position": 1,
                    "pages": 1, "sources": [BASE + "/"]}]
        dead = navigation._dead_menu_targets(ctx, entries)
        assert len(dead) == 1, reason
        assert dead[0]["state"] == f"Blocked: {reason}"
        assert dead[0]["confirmed"] is True


# ---------- Fix 2c: recovered-unparsed label + "noindex" ----------

def test_recovered_unparsed_spelling_variants_excluded_from_sitemap_dirty():
    # The reader must use the shared RECOVERED_UNPARSED constant (not
    # a duplicated literal) and match it case-insensitively.
    assert indexability.RECOVERED_UNPARSED == verification.RECOVERED_UNPARSED
    for reason in (RECOVERED_UNPARSED, "recovered on re-check (content not re-fetched)"):
        dirty = _page(BASE + "/gone", status=404, indexable=False, index_reason="HTTP 404")
        recovered = _page(BASE + "/recovered", status=200, content_type=None,
                          indexable=False, index_reason=reason)
        ctx = _ctx(_home_pages([dirty, recovered]),
                   sitemap={BASE + "/gone", BASE + "/recovered"})
        indexability.run(ctx)
        row = _by_key(ctx, "sitemap-dirty")
        assert row is not None and row["pages"] == [BASE + "/gone"], reason


def test_noindex_capitalised_excluded_from_sitemap_dirty():
    dirty = _page(BASE + "/gone", status=404, indexable=False, index_reason="HTTP 404")
    noindex = _page(BASE + "/hidden", status=200, indexable=False, index_reason="Noindex")
    ctx = _ctx(_home_pages([dirty, noindex]),
               sitemap={BASE + "/gone", BASE + "/hidden"})
    indexability.run(ctx)
    row = _by_key(ctx, "sitemap-dirty")
    assert row is not None and row["pages"] == [BASE + "/gone"]
