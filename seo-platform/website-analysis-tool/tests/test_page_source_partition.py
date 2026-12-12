"""Round 45: Page.source is a closed 3-value partition ("crawl" /
"sitemap" / "external", one producer family in crawler/engine.py), but
the column is a free String(16) with no CHECK constraint, so a row can
hold any value — and the readers did not agree on what an unknown value
means. Every SQL reader that used `Page.source != "external"` was
fail-open: an unknown value was silently treated as internal (counted
in "pages" and "errors", fed to every check via checks/context.py
load()), while the positive `== "crawl"` readers excluded it from the
"crawled" count and the crawl-specific check sets. The same row was
therefore both internal and not-crawled. The dict-level
_feed_url_waste had the same shape: a bare `else` labelled any
non-"crawl", non-"external" page "sitemap".

Fix: db/models.py pins the closed set (PAGE_SOURCES /
INTERNAL_PAGE_SOURCES) and every SQL reader now uses
`Page.source.in_(INTERNAL_PAGE_SOURCES)`, so an unknown value is
consistently excluded from every internal bucket; _feed_url_waste
labels "sitemap" only on an explicit `== "sitemap"`. Canonical rows
(crawl / sitemap / external) behave byte-identically: the predicates
agree on them exactly.

Mocks / synthetic data only: in-memory SQLite, no live crawl, Postgres,
Redis or Gemini. Run: pytest -q tests/test_page_source_partition.py
"""
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from checks import context as ctx_mod  # noqa: E402
from checks import indexability  # noqa: E402
from checks.context import Ctx  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site, PAGE_SOURCES, INTERNAL_PAGE_SOURCES  # noqa: E402
from reports import pdf as pdf_report  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

ROOT = Path(__file__).resolve().parent.parent
HOME = "https://example.com/"
SITEMAP_ONLY = "https://example.com/only-sitemap/"
LEGACY = "https://example.com/legacy-row/"
EXTERNAL = "https://other.com/x"


# ---------- Closed set ----------

def test_page_source_constants_are_the_closed_partition():
    assert PAGE_SOURCES == ("crawl", "sitemap", "external")
    assert INTERNAL_PAGE_SOURCES == ("crawl", "sitemap")
    assert set(INTERNAL_PAGE_SOURCES) < set(PAGE_SOURCES)


def test_no_fail_open_source_predicate_in_production():
    # Round-42 style source guard: `Page.source != "external"` must never
    # come back. Comment lines (the ban is documented in db/models.py)
    # do not count; any code line matching is a regression.
    bad = []
    for path in sorted(ROOT.rglob("*.py")):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            if re.search(r"Page\.source\s*!=\s*[\"']external[\"']", line):
                bad.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert bad == [], bad


def test_crawler_writes_only_closed_source_values():
    # Producer guard: every source literal the crawler can write into a
    # queue tuple or a pages dict must be inside PAGE_SOURCES, and the
    # three values must all still be written (a producer that silently
    # stops writing one is a behaviour change, not a cleanup).
    src = (ROOT / "crawler" / "engine.py").read_text()
    literals = set(re.findall(r'"source":\s*"([^"]+)"', src))
    literals |= set(re.findall(r"queue\.put\(\([^)]*,\s*\"([a-z]+)\"\)", src))
    assert literals == set(PAGE_SOURCES), literals
    assert literals <= set(PAGE_SOURCES)


# ---------- Behavioural fixture: one row per bucket + one unknown ----------

@pytest.fixture(scope="module")
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine, expire_on_commit=False)
    s = make()
    site = Site(domain="example.com", start_url=HOME)
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.flush()
    s.add_all([
        Page(crawl_id=crawl.id, source="crawl", url=HOME, status=200,
             content_type="text/html", indexable=True, depth=0),
        Page(crawl_id=crawl.id, source="sitemap", url=SITEMAP_ONLY, status=200,
             content_type="text/html", indexable=True, depth=None),
        # Unknown value, error status: the pre-fix code counted this row
        # in "pages" and "errors" and fed it to every check.
        Page(crawl_id=crawl.id, source="legacy", url=LEGACY, status=500,
             content_type="text/html", indexable=False, depth=1),
        Page(crawl_id=crawl.id, source="external", url=EXTERNAL, status=200,
             content_type="text/html", indexable=False, depth=None),
    ])
    s.commit()
    yield {"make": make, "crawl_id": crawl.id}


def test_context_load_excludes_unknown_source(env):
    s = env["make"]()
    ctx = ctx_mod.load(s, env["crawl_id"])
    urls = {p["url"] for p in ctx.pages}
    assert urls == {HOME, SITEMAP_ONLY}
    assert LEGACY not in urls and EXTERNAL not in urls
    assert {p["source"] for p in ctx.pages} == {"crawl", "sitemap"}


def test_crawl_summary_totals_exclude_unknown_source(env):
    s = env["make"]()
    totals = api_main.crawl_summary(env["crawl_id"], s)["totals"]
    assert totals["crawled"] == 1
    assert totals["pages"] == 2
    assert totals["indexable"] == 2
    assert totals["errors"] == 0
    assert totals["redirects"] == 0


def test_pdf_report_totals_exclude_unknown_source(env):
    s = env["make"]()
    totals = pdf_report.report_data(s, env["crawl_id"])["totals"]
    assert totals["crawled"] == 1
    assert totals["errors"] == 0
    assert totals["redirects"] == 0


# ---------- Dict level: _feed_url_waste must not label unknown "sitemap" ----------

def _page(url, **kw):
    p = {"url": url, "source": "crawl", "depth": 1, "status": 200, "content_type": "text/html",
         "indexable": True, "index_reason": "Indexable", "inlinks": 0, "outlinks": 0, "final_url": None,
         "canonical": None, "meta_robots": None, "x_robots": None, "hreflang": [], "h1": [],
         "images": [], "schema_types": [], "headings": {}, "footers": [], "hidden_blocks": [], "tech": {}}
    p.update(kw)
    return p


def _ctx(pages, sitemap=None):
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    ctx = Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="e.com", start_url=HOME, cms=None),
              pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[],
              verification={})
    ctx._links_to = {}
    return ctx


def test_feed_url_waste_ignores_unknown_source():
    # Hand-built Ctx bypasses context.load, so this pins the dict-level
    # branch itself: the old bare `else` labelled the unknown row
    # "sitemap" and counted it in the finding.
    pages = [_page(HOME, depth=0),
             _page("https://e.com/feed/", source="crawl"),
             _page("https://e.com/blog/feed/", source="sitemap"),
             _page("https://e.com/news/feed/", source="legacy")]
    ctx = _ctx(pages, sitemap={"https://e.com/blog/feed/"})
    indexability._feed_url_waste(ctx)
    found = next((i for i in ctx.issues if i["key"] == "feed-url-waste"), None)
    assert found is not None
    assert set(found["pages"]) == {"https://e.com/feed/", "https://e.com/blog/feed/"}
    assert found["evidence"]["https://e.com/feed/"] == "Found: crawled"
    assert found["evidence"]["https://e.com/blog/feed/"] == "Found: sitemap"


def test_feed_url_waste_still_reports_known_sources():
    # Control: with no unknown row, the finding is unchanged.
    pages = [_page(HOME, depth=0),
             _page("https://e.com/feed/", source="crawl"),
             _page("https://e.com/blog/feed/", source="sitemap")]
    ctx = _ctx(pages, sitemap={"https://e.com/blog/feed/"})
    indexability._feed_url_waste(ctx)
    found = next((i for i in ctx.issues if i["key"] == "feed-url-waste"), None)
    assert found is not None
    assert "2 feed URLs waste crawl budget" in found["title"]


def test_report_headline_counts_use_one_url_set(env):
    # "We crawled X URLs ... Y of them can appear in Google": X must include
    # sitemap-only pages, because Y (indexable) does. Before, X counted only
    # link-found URLs (29) while Y counted the sitemap-only page too.
    s = env["make"]()
    totals = pdf_report.report_data(s, env["crawl_id"])["totals"]
    assert totals["pages"] == 2 and totals["indexable"] == 2
    assert totals["indexable"] <= totals["pages"]
