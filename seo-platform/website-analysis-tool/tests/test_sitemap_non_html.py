"""Tests for the sitemap-non-html check (B-N15). Run: pytest -q

A page sitemap should list HTML pages only — PDFs, images, video and
other files belong in a dedicated image/video sitemap. Only positive
evidence flags: a known non-HTML extension, or a crawled content-type
that is not HTML. An extensionless sitemap URL never crawled stays
quiet. Mocks / synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _sitemap_non_html, run as indexability_run  # noqa: E402

BASE = "https://example.com"


def _page(url, indexable=True, source="crawl", status=200,
          content_type="text/html", index_reason=None, meta_robots="",
          x_robots=""):
    # A crawled non-HTML URL is not an HTML page: the real crawler
    # records it with index_reason "Not HTML" and no indexable flag.
    if content_type != "text/html":
        indexable, index_reason = None, "Not HTML"
    return {"url": url, "status": status, "content_type": content_type,
            "indexable": indexable,
            "index_reason": index_reason if index_reason is not None else ("Indexable" if indexable else "noindex"),
            "source": source, "meta_robots": meta_robots,
            "x_robots": x_robots, "canonical": "", "hreflang": [], "inlinks": 0,
            "depth": 1}


def _ctx(pages, sitemap=None):
    # html / indexable computed the same way Ctx.load does: only 200
    # HTML pages are html, only flagged pages are indexable.
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    idx = [p for p in pages if p.get("indexable")]
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain="example.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "sitemap-non-html")


def test_sitemap_pdf_flagged():
    c = _ctx([_page(BASE + "/brochure.pdf", source="sitemap", content_type="application/pdf")],
             sitemap=[BASE + "/brochure.pdf"])
    _sitemap_non_html(c)
    assert "sitemap-non-html" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/brochure.pdf"] == "PDF document (.pdf)"
    assert BASE + "/brochure.pdf" in _issue(c)["pages"]


def test_sitemap_jpg_flagged():
    c = _ctx([_page(BASE + "/images/hero.jpg", source="sitemap", content_type="image/jpeg")],
             sitemap=[BASE + "/images/hero.jpg"])
    _sitemap_non_html(c)
    assert "sitemap-non-html" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/images/hero.jpg"] == "JPEG image (.jpg)"


def test_sitemap_html_page_quiet():
    c = _ctx([_page(BASE + "/about/")], sitemap=[BASE + "/about/"])
    _sitemap_non_html(c)
    assert _keys(c) == set()


def test_non_html_content_type_flagged_without_extension():
    # Extensionless URL, but the crawl fetched it as a PDF: positive
    # evidence from the content-type alone is enough to flag it.
    c = _ctx([_page(BASE + "/download/12345", content_type="application/pdf")],
             sitemap=[BASE + "/download/12345"])
    _sitemap_non_html(c)
    assert "sitemap-non-html" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/download/12345"] == "Content-Type: application/pdf"


def test_extensionless_sitemap_url_with_no_crawl_data_quiet():
    # In the sitemap, never fetched, no telling extension: unknown,
    # not evidence — it may well be a normal page.
    c = _ctx([], sitemap=[BASE + "/services/packaging"])
    _sitemap_non_html(c)
    assert _keys(c) == set()


def test_sitemap_only_pdf_with_no_page_row_flagged():
    # Never crawled at all, but the .pdf extension is positive
    # evidence on its own.
    c = _ctx([], sitemap=[BASE + "/files/price-list.pdf"])
    _sitemap_non_html(c)
    assert "sitemap-non-html" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/files/price-list.pdf"] == "PDF document (.pdf)"


def test_html_content_type_stays_quiet_despite_dot_in_slug():
    # A dot in the last segment is not an extension unless it matches
    # a known non-HTML one.
    c = _ctx([_page(BASE + "/blog/version-2.0-release/")],
             sitemap=[BASE + "/blog/version-2.0-release/"])
    _sitemap_non_html(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_sitemap_non_html():
    pages = [_page(BASE + "/"),
             _page(BASE + "/about/"),
             _page(BASE + "/brochure.pdf", source="sitemap", content_type="application/pdf"),
             _page(BASE + "/images/hero.png", source="sitemap", content_type="image/png")]
    c = _ctx(pages, sitemap=[BASE + "/", BASE + "/about/", BASE + "/brochure.pdf",
                             BASE + "/images/hero.png"])
    indexability_run(c)
    assert "sitemap-non-html" in _keys(c)
    assert set(_issue(c)["pages"]) == {BASE + "/brochure.pdf", BASE + "/images/hero.png"}
    assert "2 non-HTML URLs" in _issue(c)["title"]
