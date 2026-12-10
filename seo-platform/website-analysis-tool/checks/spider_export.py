"""Full SEO Spider report export. New file; no existing file is touched.

Johna reported (2026-12-04) that the Spider report has no full CSV
export: the dashboard only exports the currently visible tab. This
module builds the whole report, all 21 tabs plus a summary and the
issues list, from the stored crawl data. It reads a finished crawl
read-only, never crawls again, and writes only new files.

Tab definitions mirror dashboard/components/spider/tabs.js exactly:
same tabs, same columns, same "All" view (no per-filter export; the
dashboard filters are a view on these same rows). Boolean columns are
written Yes/No, list columns are joined with " | ", matching the
Indexability column the dashboard already exports that way. Two
documented differences from the single-tab browser export: booleans
that the browser writes as true/false are written Yes/No here, and
the Size KB column is written as the same one-decimal number the
browser shows.

CSV formula injection is neutralised the same way as the linking
report: a cell starting with =, +, -, @, tab or CR gets a leading
single quote. Titles, URLs and anchors come from crawled content.

Usage (from this folder):
    python run_spider_export.py <crawl_id>
or through the standalone API:
    uvicorn spider_export_api:app --host 127.0.0.1 --port 8013
"""
import csv
import io
import zipfile
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from db.models import Crawl, Issue, Site

# api.spider is imported lazily inside build_tables: it pulls in
# db.session, which creates a Postgres engine at import time. Lazy
# import keeps this module (and the API) importable in a test run
# that points DATABASE_URL at SQLite, and in production the import
# happens exactly when the first export is built.

TAB_KEYS = ("internal", "response", "url", "titles", "meta", "h1", "h2",
            "content", "images", "canonicals", "directives", "hreflang",
            "js", "links", "schema", "social", "local", "tech", "security",
            "external", "sitemaps")
EXPORT_NAMES = TAB_KEYS + ("summary", "issues")

TAB_LABELS = {
    "internal": "Internal", "response": "Response Codes", "url": "URL",
    "titles": "Page Titles", "meta": "Meta Description", "h1": "H1",
    "h2": "H2", "content": "Content", "images": "Images",
    "canonicals": "Canonicals", "directives": "Directives",
    "hreflang": "Hreflang", "js": "JavaScript", "links": "Links",
    "schema": "Structured Data", "social": "Open Graph", "local": "Local",
    "tech": "Development", "security": "Security", "external": "External",
    "sitemaps": "Sitemaps",
}


def _csv_safe(value):
    """Neutralise CSV formula injection (same rule as the linking report)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _yes(value):
    return "Yes" if value else "No"


def _join(value):
    if value is None:
        return ""
    return " | ".join(str(v) for v in value)


def _num(value):
    return "" if value is None else value


def _is_html_page(r):
    return (r.get("status") == 200 and "html" in (r.get("content_type") or "")
            and r.get("source") != "external")


def _derive(pages, issues):
    """Duplicate counters and lookup sets, mirroring tabs.js derive()."""
    h = [r for r in pages if _is_html_page(r)]
    counter = lambda f: Counter(f(r) for r in h if f(r))
    pages_for = lambda key: set(
        next((i.get("pages") or [] for i in issues if i.get("key") == key), []))
    return {
        "dup_title": counter(lambda r: (r.get("title") or "").strip().lower()),
        "dup_meta": counter(lambda r: (r.get("meta") or "").strip().lower()),
        "dup_h1": counter(lambda r: (r.get("h1_1") or "").strip().lower()),
        "dup_h2": counter(lambda r: ((r.get("h2") or [""])[0] or "").strip().lower()),
        "dup_body": counter(lambda r: r.get("content_hash")),
        "near": pages_for("duplicate-near"),
        "hreflang_ret": pages_for("hreflang-return"),
        "orphan": {p["url"] for p in pages if p.get("source") == "sitemap"},
        "by_url": {p["url"]: p for p in pages},
    }


# Each tab: (label, [(column header, getter), ...]).
# Getters take one row dict from the matching spider source.
def _tab_columns():
    u = lambda r: r.get("url", "")
    s = lambda r: _num(r.get("status"))
    idx = lambda r: _yes(r.get("indexable"))
    return {
        "internal": [
            ("Address", u), ("Content type", lambda r: r.get("content_type", "")),
            ("Status", s), ("Indexability", idx),
            ("Title 1", lambda r: r.get("title", "")),
            ("Word count", lambda r: _num(r.get("words"))),
            ("Crawl depth", lambda r: _num(r.get("depth"))),
            ("Inlinks", lambda r: _num(r.get("inlinks"))),
            ("Outlinks", lambda r: _num(r.get("outlinks"))),
            ("Response ms", lambda r: _num(r.get("response_ms"))),
            ("Size KB", lambda r: f"{r['bytes'] / 1024:.1f}" if r.get("bytes") else ""),
        ],
        "response": [
            ("Address", u), ("Status", s),
            ("Status text", lambda r: r.get("index_reason", "")),
            ("Redirect URL", lambda r: r.get("final_url", "")),
            ("Inlinks", lambda r: _num(r.get("inlinks"))),
            ("Response ms", lambda r: _num(r.get("response_ms"))),
        ],
        "url": [
            ("Address", u), ("Status", s),
            ("Length", lambda r: len(r.get("url") or "")),
        ],
        "titles": [
            ("Address", u), ("Title 1", lambda r: r.get("title", "")),
            ("Length", lambda r: _num(r.get("title_len"))),
            ("H1 1", lambda r: r.get("h1_1", "")), ("Indexability", idx),
        ],
        "meta": [
            ("Address", u), ("Meta description 1", lambda r: r.get("meta", "")),
            ("Length", lambda r: _num(r.get("meta_len"))), ("Indexability", idx),
        ],
        "h1": [
            ("Address", u), ("H1 1", lambda r: r.get("h1_1", "")),
            ("Length", lambda r: len(r.get("h1_1") or "")),
            ("H1 count", lambda r: _num(r.get("h1_count"))),
            ("First heading on page", lambda r: r.get("first_heading", "")),
        ],
        "h2": [
            ("Address", u),
            ("H2 1", lambda r: (r.get("h2") or [""])[0] or ""),
            ("H2 2", lambda r: ((r.get("h2") or []) + ["", ""])[1] or ""),
            ("H2 count (main)", lambda r: _num(r.get("h2_count"))),
        ],
        "content": [
            ("Address", u), ("Word count", lambda r: _num(r.get("words"))),
            ("Words after JS", lambda r: _num(r.get("js_words"))),
            ("Content hash", lambda r: r.get("content_hash", "")),
            ("Leaked code", lambda r: _join(r.get("flags"))),
        ],
        "images": [
            ("Image", lambda r: r.get("src", "")),
            ("Alt text", lambda r: r.get("alt") or ""),
            ("Alt length", lambda r: _num(r.get("alt_len"))),
            ("Pages", lambda r: _num(r.get("pages"))),
            ("Missing alt", lambda r: _num(r.get("missing_alt"))),
            ("No size attrs", lambda r: _num(r.get("no_size"))),
        ],
        "canonicals": [
            ("Address", u),
            ("Canonical link element", lambda r: r.get("canonical_url", "")),
            ("Type", lambda r: r.get("canonical", "")),
            ("Indexability", idx),
        ],
        "directives": [
            ("Address", u),
            ("Meta robots", lambda r: r.get("meta_robots", "")),
            ("X-Robots-Tag", lambda r: r.get("x_robots", "")),
            ("Indexability", idx),
        ],
        "hreflang": [
            ("Address", u), ("HTML lang", lambda r: r.get("lang", "")),
            ("Hreflang values", lambda r: _join(r.get("hreflang"))),
        ],
        "js": [
            ("Address", u),
            ("Words (HTML)", lambda r: _num(r.get("raw_words"))),
            ("Words (rendered)", lambda r: _num(r.get("js_words"))),
            ("Rendered title", lambda r: r.get("js_title") or ""),
            ("Scripts", lambda r: _num(r.get("scripts"))),
        ],
        "links": [
            ("Address", u),
            ("Crawl depth", lambda r: _num(r.get("depth"))),
            ("Unique inlinks", lambda r: _num(r.get("inlinks"))),
            ("Outlinks", lambda r: _num(r.get("outlinks"))),
            ("First found on", lambda r: r.get("found_from", "")),
        ],
        "schema": [
            ("Address", u), ("Types", lambda r: _join(r.get("schema"))),
            ("Parse error", lambda r: _yes(r.get("schema_invalid"))),
        ],
        "social": [
            ("Address", u), ("og:title", lambda r: r.get("og_title", "")),
            ("og:type", lambda r: r.get("og_type", "")),
            ("og:site_name", lambda r: r.get("og_site_name", "")),
            ("og:image", lambda r: r.get("og_image", "")),
        ],
        "local": [
            ("Address", u), ("Phones", lambda r: _join(r.get("phones"))),
            ("Address", lambda r: _join(r.get("addresses"))),
            ("Hours", lambda r: _join(r.get("hours"))),
            ("ZIP list sizes", lambda r: _join(r.get("zips"))),
        ],
        "tech": [
            ("Address", u), ("Generator", lambda r: r.get("generator", "")),
            ("Plugin versions", lambda r: ", ".join(
                f"{k} {v}" for k, v in (r.get("versions") or {}).items())),
            ("3rd party hosts", lambda r: _num(r.get("third_party"))),
            ("Heavy widgets", lambda r: _join(r.get("heavy"))),
            ("Forms", lambda r: _num(r.get("forms"))),
        ],
        "security": [
            ("Address", u), ("HSTS", lambda r: _yes(r.get("hsts"))),
            ("X-Content-Type-Options", lambda r: _yes(r.get("xcto"))),
            ("Referrer-Policy", lambda r: _yes(r.get("referrer"))),
            ("CSP", lambda r: _yes(r.get("csp"))),
            ("Server", lambda r: r.get("server", "")),
            ("Compression", lambda r: r.get("encoding", "")),
        ],
        "external": [
            ("Address", u), ("Status", s),
            ("Inlinks", lambda r: _num(r.get("inlinks"))),
            ("Anchor", lambda r: r.get("anchor", "")),
            ("First found on", lambda r: r.get("first_source", "")),
        ],
        "sitemaps": [
            ("Address", u), ("Status", s),
            ("Indexability", lambda r: r.get("index_reason", "")),
            ("Linked internally", lambda r: _yes(r.get("linked"))),
            ("Sitemap file", lambda r: r.get("sitemap", "")),
        ],
    }


def _fetch_all(endpoint, session, crawl_id):
    """Call a spider endpoint with the real session and page through it.

    The spider endpoints are FastAPI route functions: limit/offset are
    Query() params and the session is Depends(db), so the session must
    be passed as s=session (keyword) and the {"rows", "total"} envelope
    unwrapped. limit=5000 is the endpoint maximum; offset pages until
    total is reached so crawls over 100 pages are not truncated.
    """
    rows, offset = [], 0
    while True:
        page = endpoint(crawl_id, limit=5000, offset=offset, s=session)
        rows.extend(page["rows"])
        if len(rows) >= page["total"]:
            return rows
        offset += 5000


def build_tables(session, crawl_id):
    """Build every tab: {tab_key: {"label": str, "columns": [str], "rows": [dict]}}.

    Rows are plain dicts keyed by column header. Raises ValueError
    when the crawl does not exist. Read-only: no writes to any table.
    """
    crawl = session.get(Crawl, crawl_id)
    if crawl is None:
        raise ValueError(f"no crawl with id {crawl_id}")
    from api.spider import external as spider_external  # noqa: E402 - lazy, see header
    from api.spider import images as spider_images  # noqa: E402
    from api.spider import pages as spider_pages  # noqa: E402
    from api.spider import sitemaps as spider_sitemaps  # noqa: E402
    pages = _fetch_all(spider_pages, session, crawl_id)
    ext = _fetch_all(spider_external, session, crawl_id)
    imgs = _fetch_all(spider_images, session, crawl_id)
    sm_rows = _fetch_all(spider_sitemaps, session, crawl_id)
    issues = [{c.name: getattr(i, c.name) for c in Issue.__table__.columns}
              for i in session.scalars(
                  select(Issue).where(Issue.crawl_id == crawl_id).order_by(Issue.id))]
    _derive(pages, issues)  # counters mirror tabs.js; kept for parity checks
    html_pages = [r for r in pages if _is_html_page(r)]
    sources = {
        "pages": pages, "html": html_pages, "external": ext,
        "images": imgs, "sitemaps": sm_rows,
    }
    tab_source = {k: "pages" for k in TAB_KEYS}
    tab_source.update({"images": "images", "external": "external",
                       "sitemaps": "sitemaps"})
    for k in ("titles", "meta", "h1", "h2", "content", "canonicals",
              "directives", "hreflang", "js", "links", "schema", "social",
              "local", "tech", "security"):
        tab_source[k] = "html"
    tables, counts = {}, {}
    for key, cols in _tab_columns().items():
        rows = [{label: getter(r) for label, getter in cols}
                for r in sources[tab_source[key]]]
        tables[key] = {"label": TAB_LABELS[key],
                       "columns": [label for label, _ in cols], "rows": rows}
        counts[key] = len(rows)
    site = session.get(Site, crawl.site_id)
    summary = [
        {"metric": "crawl_id", "value": crawl_id},
        {"metric": "status", "value": crawl.status or ""},
        {"metric": "site_domain", "value": site.domain if site else ""},
        {"metric": "started_at", "value": str(crawl.started_at or "")},
        {"metric": "finished_at", "value": str(crawl.finished_at or "")},
        {"metric": "pages_total", "value": len(pages)},
        {"metric": "html_pages", "value": len(html_pages)},
        {"metric": "external_urls", "value": len(ext)},
        {"metric": "images_total", "value": len(imgs)},
        {"metric": "sitemap_urls", "value": len(sm_rows)},
        {"metric": "issues_total", "value": len(issues)},
    ]
    for key in TAB_KEYS:
        summary.append({"metric": f"tab_{key}_rows", "value": counts[key]})
    issue_rows = [{
        "id": i.get("id"), "key": i.get("key", ""), "title": i.get("title", ""),
        "module": i.get("module", ""), "category": i.get("category", ""),
        "severity": i.get("severity", ""), "impact": _num(i.get("impact")),
        "effort": _num(i.get("effort")), "confidence": i.get("confidence", ""),
        "priority": _num(i.get("priority")),
        "page_count": len(i.get("pages") or []),
        "pages": _join(i.get("pages")),
        "detail": i.get("detail", ""), "fix": i.get("fix", ""),
        "source": i.get("source", ""),
    } for i in issues]
    tables["summary"] = {"label": "Summary", "columns": ["metric", "value"],
                         "rows": summary}
    tables["issues"] = {"label": "Issues",
                        "columns": ["id", "key", "title", "module", "category",
                                    "severity", "impact", "effort", "confidence",
                                    "priority", "page_count", "pages", "detail",
                                    "fix", "source"],
                        "rows": issue_rows}
    return tables


def _table_csv(table):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=table["columns"])
    w.writeheader()
    for row in table["rows"]:
        w.writerow({k: _csv_safe(row.get(k, "")) for k in table["columns"]})
    return buf.getvalue()


def write_spider_export(session, crawl_id, outdir):
    """Write all 23 CSVs plus a zip of them. Returns {name: path}."""
    tables = build_tables(session, crawl_id)
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in EXPORT_NAMES:
        path = out / f"{name}.csv"
        path.write_text(_table_csv(tables[name]), encoding="utf-8")
        files[name] = path
    zip_path = out / f"spider-export-crawl-{crawl_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in EXPORT_NAMES:
            z.write(files[name], arcname=f"{name}.csv")
    files["zip"] = zip_path
    return {"tables": tables, "files": files}
