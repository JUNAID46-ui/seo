"""SEO Spider API: Screaming Frog style raw data tabs, custom search and custom extraction.

Rows are built once per request from the crawl tables. Custom search and extraction run over the
zlib-compressed HTML stored during the crawl, so no page is fetched again.
"""
import csv
import io
import re
import zlib
from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.models import Crawl, Link, Page, PageHtml, SitemapUrl, Template, INTERNAL_PAGE_SOURCES
from db.session import SessionLocal
from crawler.extract import SHARED_BLOCK_KIND  # "Content block" flags are cross-page signatures, not leaked code

router = APIRouter(prefix="/api/crawls/{crawl_id}/spider", tags=["SEO Spider"])


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _crawl(s, crawl_id):
    c = s.get(Crawl, crawl_id)
    if not c:
        raise HTTPException(404, "Crawl not found")
    return c


def page_row(p: Page, template: str | None) -> dict:
    og, nap, res, hd = p.og or {}, p.nap or {}, p.res or {}, {k.lower(): v for k, v in (p.headers or {}).items()}
    heads, rend = p.heads or [], p.rendered or {}
    h2 = [h["t"] for h in heads if h["l"] == 2 and h["z"] == "main"]
    canon = "none" if not p.canonical else "self" if p.canonical.rstrip("/") == p.url.rstrip("/") else "other"
    imgs = p.images or []
    return {
        "url": p.url, "status": p.status, "content_type": (p.content_type or "").split(";")[0], "source": p.source,
        "indexable": p.indexable, "index_reason": p.index_reason, "depth": p.depth, "inlinks": p.inlinks, "outlinks": p.outlinks,
        "found_from": p.found_from, "final_url": p.final_url, "template": template, "response_ms": p.response_ms, "bytes": p.bytes,
        "title": p.title or "", "title_len": len(p.title or ""), "meta": p.meta_description or "", "meta_len": len(p.meta_description or ""),
        "h1": p.h1 or [], "h1_count": len(p.h1 or []), "h1_1": (p.h1 or [""])[0] if p.h1 else "", "h2": h2[:6], "h2_count": len(h2),
        "first_heading": f"H{heads[0]['l']} {heads[0]['t']}" if heads else "", "words": p.word_count,
        "js_words": rend.get("words"), "raw_words": rend.get("raw_words", p.word_count if rend else None), "js_title": rend.get("title"), "js_mode": rend.get("mode") == "js",
        "canonical": canon, "canonical_url": p.canonical or "", "meta_robots": p.meta_robots or "", "x_robots": p.x_robots or hd.get("x-robots-tag", ""),
        "hreflang": [h.get("lang") for h in (p.hreflang or [])], "lang": p.lang or "",
        "schema": [t for t in (p.schema_types or []) if t != "INVALID_JSON"], "schema_invalid": "INVALID_JSON" in (p.schema_types or []),
        "images": len(imgs), "images_no_alt": sum(1 for i in imgs if i.get("alt") is None), "images_no_size": sum(1 for i in imgs if not i.get("w") or not i.get("h")),
        "og_title": og.get("og:title", ""), "og_image": og.get("og:image", ""), "og_type": og.get("og:type", ""), "og_site_name": og.get("og:site_name", ""),
        "generator": ", ".join(og.get("generator", [])) if isinstance(og.get("generator"), list) else "",
        "scripts": res.get("scripts"), "third_party": len(res.get("third_party") or []), "heavy": res.get("heavy") or [], "forms": res.get("forms"),
        "versions": res.get("versions") or {}, "flags": [f["match"] for f in (p.flags or []) if f.get("kind") != SHARED_BLOCK_KIND],
        "phones": nap.get("phones") or [], "addresses": nap.get("addresses") or [], "hours": nap.get("hours") or [], "zips": [len(z) for z in (nap.get("zip_lists") or [])],
        "hsts": bool(hd.get("strict-transport-security")), "xcto": bool(hd.get("x-content-type-options")), "referrer": bool(hd.get("referrer-policy")),
        "csp": bool(hd.get("content-security-policy")), "cache_control": hd.get("cache-control", ""), "encoding": hd.get("content-encoding", ""),
        "server": hd.get("server", ""), "last_modified": hd.get("last-modified", ""), "content_hash": (p.content_hash or "")[:12],
    }


# Custom search/extraction guardrails (P0-05): the endpoint decompresses stored
# HTML row by row, so an unbounded scan can OOM the API worker — a 5,000-page
# crawl at ~100 KB/page is ~500 MB decompressed in one request. Rows are read
# in batches and the scan stops early once the decompressed-bytes budget is
# spent; the response says how much was skipped so callers know it is partial.
MAX_CUSTOM_SEARCH_BYTES = 50_000_000  # 50 MB decompressed HTML per request
CUSTOM_SEARCH_BATCH = 500  # rows fetched per DB round-trip


# Paginated like the main /api/crawls/{id}/pages endpoint (limit/offset +
# total). Default limit 100 keeps a 5,000-page crawl from returning 5,000
# full rows in one payload; rows are ordered by Page.id so pages are stable.
@router.get("/pages")
def pages(crawl_id: int, limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), s: Session = Depends(db)):
    _crawl(s, crawl_id)
    where = (Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES))
    total = s.scalar(select(func.count()).select_from(Page).where(*where)) or 0
    q = (select(Page, Template.name).outerjoin(Template, Template.id == Page.template_id)
         .where(*where).order_by(Page.id).limit(limit).offset(offset))
    return {"rows": [page_row(p, t) for p, t in s.execute(q)], "total": total, "limit": limit, "offset": offset}


@router.get("/external")
def external(crawl_id: int, limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), s: Session = Depends(db)):
    _crawl(s, crawl_id)
    status = {u: (st, fu) for u, st, fu in s.execute(select(Page.url, Page.status, Page.final_url).where(Page.crawl_id == crawl_id, Page.source == "external"))}
    agg = defaultdict(lambda: {"inlinks": set(), "anchors": Counter(), "nofollow": 0})
    for to, frm, anchor, nf in s.execute(select(Link.to_url, Link.from_url, Link.anchor, Link.nofollow).where(Link.crawl_id == crawl_id, Link.internal.is_(False))):
        a = agg[to]
        a["inlinks"].add(frm)
        if anchor:
            a["anchors"][anchor] += 1
        a["nofollow"] += 1 if nf else 0
    # P3-14: first_source was next(iter(a["inlinks"])) — a set, so its
    # iteration order varies per process (string hash randomisation) and
    # the same crawl could report a different "first" source on each
    # request. The Link rows carry no crawl-order field here, so
    # first_source is defined as the lexicographically smallest source
    # page URL: deterministic for a given set of linking pages.
    # P3-14 follow-up (round 31): anchor was
    # a["anchors"].most_common(1), which on a tie returns whichever
    # text was inserted first, so the same crawl could report a
    # different anchor on each run. On a tie the anchor is defined as
    # the lexicographically smallest text among those tied at the
    # highest count.
    # External links are aggregated in Python (one row per distinct URL),
    # so the page is sliced after aggregation; rows are sorted by URL so
    # pages are stable. Same envelope as /pages and /images (P2-05).
    rows = [{"url": u, "status": status.get(u, (None, None))[0], "checked": u in status, "redirect": status.get(u, (None, None))[1],
             "inlinks": len(a["inlinks"]), "first_source": min(a["inlinks"]), "anchor": min(a["anchors"], key=lambda t: (-a["anchors"][t], t)) if a["anchors"] else "",
             "nofollow": a["nofollow"]} for u, a in agg.items()]
    rows.sort(key=lambda r: r["url"])
    return {"rows": rows[offset:offset + limit], "total": len(rows), "limit": limit, "offset": offset}


@router.get("/images")
def images(crawl_id: int, limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), s: Session = Depends(db)):
    _crawl(s, crawl_id)
    agg = {}
    for url, imgs in s.execute(select(Page.url, Page.images).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES)).order_by(Page.id)):
        for i in imgs or []:
            a = agg.setdefault(i.get("src") or "", {"src": i.get("src") or "", "alts": Counter(), "missing_alt": 0, "no_size": 0, "pages": 0, "first_page": url, "lazy": 0})
            a["pages"] += 1
            if i.get("alt") is None:
                a["missing_alt"] += 1
            else:
                a["alts"][i["alt"]] += 1
            a["no_size"] += 1 if not i.get("w") or not i.get("h") else 0
            a["lazy"] += 1 if i.get("loading") == "lazy" else 0
    out = []
    for a in agg.values():
        # P3-14 follow-up (round 32): alt was a["alts"].most_common(1),
        # which on a tie returns whichever text was inserted first, so
        # the same crawl could report a different alt on each run. On a
        # tie the alt is defined as the lexicographically smallest text
        # among those tied at the highest count (same rule as the
        # /external anchor, round 31).
        alt = min(a["alts"], key=lambda t: (-a["alts"][t], t)) if a["alts"] else None
        out.append({"src": a["src"], "alt": alt, "alt_len": len(alt or ""), "alt_variants": len(a["alts"]), "missing_alt": a["missing_alt"], "no_size": a["no_size"],
                    "pages": a["pages"], "first_page": a["first_page"], "lazy": a["lazy"], "file": a["src"].rsplit("/", 1)[-1].split("?")[0]})
    # Images are aggregated in Python (one row per distinct src), so the
    # page is sliced after aggregation; total is the distinct-image count.
    return {"rows": out[offset:offset + limit], "total": len(out), "limit": limit, "offset": offset}


@router.get("/sitemaps")
def sitemaps(crawl_id: int, limit: int = Query(100, ge=1, le=5000), offset: int = Query(0, ge=0), s: Session = Depends(db)):
    c = _crawl(s, crawl_id)
    pages = {p.url: p for p in s.scalars(select(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES)))}
    rows = []
    for url, sm in s.execute(select(SitemapUrl.url, SitemapUrl.sitemap).where(SitemapUrl.crawl_id == crawl_id).order_by(SitemapUrl.id)):
        p = pages.get(url)
        rows.append({"url": url, "sitemap": sm, "status": p.status if p else None, "indexable": bool(p and p.indexable),
                     "index_reason": p.index_reason if p else "Not fetched", "linked": bool(p and p.source == "crawl"), "inlinks": p.inlinks if p else 0})
    files = ((c.stats or {}).get("probes") or {}).get("sitemap_files") or []
    # Same envelope as /pages, /images and /external (P2-05): the URL rows
    # are paginated, the sitemap file list is small and stays whole.
    return {"rows": rows[offset:offset + limit], "total": len(rows), "limit": limit, "offset": offset, "files": files}


class CustomIn(BaseModel):
    kind: str = Field("search", pattern="^(search|extract)$")
    mode: str = Field("contains", pattern="^(contains|not_contains|regex|css|xpath)$")
    query: str = Field(..., min_length=1, max_length=400)
    attribute: str | None = Field(None, max_length=60, description="Extraction: attribute to read instead of the text, e.g. href, content, src")
    scope: str = Field("html", pattern="^(html|text)$", description="Search in the raw HTML or the visible text")
    limit: int = Field(20000, ge=1, le=50000)


def _visible_text(html: str) -> str:
    from selectolax.parser import HTMLParser
    t = HTMLParser(html)
    for n in t.css("script,style,noscript,template,svg"):
        n.decompose()
    return re.sub(r"\s+", " ", t.body.text(separator=" ") if t.body else "")


@router.post("/custom")
def custom(crawl_id: int, body: CustomIn, s: Session = Depends(db)):
    """Custom Search (does a page contain X?) and Custom Extraction (pull values with CSS, XPath or regex)."""
    _crawl(s, crawl_id)
    rx = None
    if body.mode == "regex":
        try:
            rx = re.compile(body.query, re.I | re.S)
        except re.error as e:
            raise HTTPException(400, f"Invalid regular expression: {e}")
    if body.mode in ("css", "xpath"):
        from lxml import html as lh
        from lxml.etree import XPathError
        if body.mode == "css":
            from lxml.cssselect import CSSSelector
            try:
                sel = CSSSelector(body.query)
            except Exception as e:  # noqa: BLE001
                raise HTTPException(400, f"Invalid CSS selector: {e}")
            find = lambda doc: sel(doc)
        else:
            from lxml.etree import XPath
            try:
                xp = XPath(body.query)
            except XPathError as e:
                raise HTTPException(400, f"Invalid XPath: {e}")
            find = lambda doc: xp(doc)
    rows, scanned = [], 0
    bytes_scanned = 0
    partial = False
    total = s.scalar(select(func.count()).select_from(PageHtml).where(PageHtml.crawl_id == crawl_id)) or 0
    candidate = min(total, body.limit)  # rows the request asked to consider
    while scanned < body.limit and not partial:
        batch_n = min(CUSTOM_SEARCH_BATCH, body.limit - scanned)
        batch = s.execute(select(PageHtml.url, PageHtml.html).where(PageHtml.crawl_id == crawl_id)
                          .order_by(PageHtml.id).offset(scanned).limit(batch_n)).all()
        if not batch:
            break
        for url, blob in batch:
            raw = zlib.decompress(blob)
            # Stop before this row would push the request over the byte
            # budget; the first row is always searched so a single large
            # page still returns a result instead of an empty one.
            if bytes_scanned and bytes_scanned + len(raw) > MAX_CUSTOM_SEARCH_BYTES:
                partial = True
                break
            bytes_scanned += len(raw)
            scanned += 1
            html = raw.decode("utf-8", "replace")
            if body.mode in ("contains", "not_contains", "regex"):
                hay = _visible_text(html) if body.scope == "text" else html
                if body.mode == "regex":
                    found = [m.group(1) if m.groups() else m.group(0) for m in rx.finditer(hay[:3_000_000])][:50]
                else:
                    found = [body.query] * hay.lower().count(body.query.lower())
                hit = bool(found) if body.mode != "not_contains" else not found
                if body.kind == "search" and hit:
                    rows.append({"url": url, "matches": len(found), "values": found[:5] if body.mode == "regex" else []})
                elif body.kind == "extract" and found:
                    rows.append({"url": url, "matches": len(found), "values": [str(v)[:300] for v in found[:20]]})
            else:
                try:
                    doc = lh.fromstring(html)
                    res = find(doc)
                except Exception:  # noqa: BLE001  broken HTML on one page must not stop the scan
                    continue
                vals = []
                for r in res if isinstance(res, list) else [res]:
                    if isinstance(r, str):
                        vals.append(r.strip())
                    elif hasattr(r, "get"):
                        vals.append((r.get(body.attribute) if body.attribute else r.text_content()).strip() if (r.get(body.attribute) if body.attribute else True) else "")
                    else:
                        vals.append(str(r))
                vals = [v[:300] for v in vals if v]
                if body.kind == "search" and vals:
                    rows.append({"url": url, "matches": len(vals), "values": vals[:5]})
                elif body.kind == "extract" and vals:
                    rows.append({"url": url, "matches": len(vals), "values": vals[:20]})
    skipped = candidate - scanned if partial else 0
    return {"scanned": scanned, "rows": rows, "total": total, "skipped": skipped,
            "bytes_scanned": bytes_scanned, "byte_cap": MAX_CUSTOM_SEARCH_BYTES, "partial": partial}


# Full-report xlsx packing: same cell rules as run_spider_export_xlsx.py
# (which packs the 23 CSVs into one workbook). Each sheet is written
# from its table's CSV text, so the sheets match the CSV builder
# output cell for cell, and the workbook is built in memory: the API
# writes no files at runtime (the container filesystem is read-only).
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Headers whose cells are plain counts / measures, safe to write as
# Excel numbers so they sort and filter numerically. Anything else
# (addresses, titles, URLs) stays text, even if it looks numeric.
_NUMERIC_HEADERS = {
    "status", "word count", "crawl depth", "inlinks", "outlinks",
    "response ms", "size kb", "length", "count", "total", "pages",
    "issues", "rows",
}
_NUMBER_RE = re.compile(r"^-?\d+(\.\d+)?$")


def _xlsx_cell(header, value):
    """Convert one CSV cell to an xlsx value (mirrors
    run_spider_export_xlsx._cell). Numeric-looking cells under a
    numeric header become int/float. A cell starting with =, +, - or
    @ is prefixed with a single quote so Excel never treats crawled
    content as a formula (the CSV export already does this; this is
    the same guard applied again at the workbook layer). Empty stays
    an empty string, not None: openpyxl drops a row whose cells are
    all None when the workbook is saved, so a None here would
    silently delete an all-empty row from the report. Excel shows ""
    as blank and openpyxl reads it back as None, so the cell still
    reads as empty.
    """
    if value is None or value == "":
        return ""
    if value[0] in ("=", "+", "-", "@"):
        return "'" + value
    if header and header.strip().lower() in _NUMERIC_HEADERS \
            and _NUMBER_RE.match(value.strip()):
        try:
            return int(value) if "." not in value else float(value)
        except ValueError:
            return value
    return value


def _build_workbook_bytes(tables):
    """One xlsx workbook in memory: one sheet per table, in
    EXPORT_NAMES order, sheet names from the tables' labels (same as
    run_spider_export_xlsx.py). Raises RuntimeError when openpyxl is
    not installed.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        raise RuntimeError(
            "openpyxl is not installed. Add openpyxl to requirements.txt "
            "and rebuild the wat-api image.")
    # Lazy import, same reason as in checks/spider_export.py: it keeps
    # this module importable without pulling the export builder in.
    from checks.spider_export import EXPORT_NAMES, _table_csv
    wb = Workbook()
    wb.remove(wb.active)
    for name in EXPORT_NAMES:
        table = tables[name]
        rows = list(csv.reader(io.StringIO(_table_csv(table))))
        if not rows:
            continue
        ws = wb.create_sheet(table["label"])
        headers = rows[0]
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
        for row in rows[1:]:
            ws.append([_xlsx_cell(headers[i] if i < len(headers) else "",
                                  value)
                       for i, value in enumerate(row)])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col, header in enumerate(headers, start=1):
            width = len(header)
            for (value,) in ws.iter_rows(min_col=col, max_col=col,
                                         values_only=True):
                if value is not None:
                    width = max(width, len(str(value)))
            ws.column_dimensions[
                ws.cell(row=1, column=col).column_letter].width = \
                min(width + 2, 60)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@router.get("/export-full.xlsx")
def export_full_xlsx(crawl_id: int, s: Session = Depends(db)):
    """Download the whole Spider report as one xlsx workbook.

    One sheet per tab, same order and labels as the 23 CSVs (all 21
    tabs plus summary and issues), built by checks/spider_export.py
    from the stored crawl data. Same content, columns and cell values
    as the run_spider_export.py CLI output: each sheet is written from
    that table's CSV text. The workbook is built in memory: the API
    writes no files at runtime. Auth is not done here: api/main.py
    mounts this router with the require_api_token dependency, so a
    missing or wrong Bearer token is 401 (503 when no token is
    configured) before this runs.
    """
    _crawl(s, crawl_id)
    # Lazy import, same reason as in checks/spider_export.py: it keeps
    # this module importable without pulling the export builder in.
    from checks.spider_export import build_tables
    try:
        tables = build_tables(s, crawl_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    try:
        content = _build_workbook_bytes(tables)
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="spider-export-crawl-{crawl_id}.xlsx"'},
    )
