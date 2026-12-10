"""Tests for the sitemap-template-user check (B-N43). Run: pytest -q

The sitemap index should offer content sitemaps (posts, pages,
categories) to Google — not builder template/layout parts or a users
sitemap. Real examples from Johna's audits: Belle Femme (BF-12) —
builder layout parts and a users sitemap next to posts/pages; Shelby
Design Group (SD-12) — pxl-template, jkit-header and jkit-footer
sitemaps among 15 sub-sitemaps. Only positive evidence flags: the
type token must be the last token of the sitemap file name, or sit
next to the "sitemap" token. Content sitemaps, generic names and
ambiguous names (user-guide-sitemap.xml) stay quiet. Mocks /
synthetic data only, never live crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.indexability import _sitemap_entry_kind, _sitemap_template_user, run as indexability_run  # noqa: E402

BASE = "https://example.com"


def _page(url, indexable=True, source="crawl", status=200,
          content_type="text/html", index_reason=None, meta_robots="",
          x_robots=""):
    if content_type != "text/html":
        indexable, index_reason = None, "Not HTML"
    return {"url": url, "status": status, "content_type": content_type,
            "indexable": indexable,
            "index_reason": index_reason if index_reason is not None else ("Indexable" if indexable else "noindex"),
            "source": source, "meta_robots": meta_robots,
            "x_robots": x_robots, "canonical": "", "hreflang": [], "inlinks": 0,
            "depth": 1}


def _file(url, kind="urlset", final_url=None):
    f = {"url": url, "status": 200, "kind": kind, "generator": "Yoast SEO", "count": 3}
    if final_url:
        f["final_url"] = final_url
    return f


def _ctx(pages=None, sitemap=None, sitemap_files=None, probe_files=None):
    pages = pages or []
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    idx = [p for p in pages if p.get("indexable")]
    stats = {"probes": {"sitemap_files": probe_files}} if probe_files is not None else {}
    return Ctx(crawl=SimpleNamespace(stats=stats), site=SimpleNamespace(domain="example.com", start_url=BASE + "/", cms="WordPress"),
               pages=pages, by_url={p["url"]: p for p in pages}, html=html, indexable=idx,
               sitemap=set(sitemap or []), sitemap_files=dict(sitemap_files or {}), templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "sitemap-template-user")


def test_wp_core_users_sitemap_flagged():
    # WordPress core names its users sitemap wp-sitemap-users-1.xml.
    c = _ctx(probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/wp-sitemap-posts-post-1.xml"),
                          _file(BASE + "/wp-sitemap-posts-page-1.xml"),
                          _file(BASE + "/wp-sitemap-users-1.xml")])
    _sitemap_template_user(c)
    assert "sitemap-template-user" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/wp-sitemap-users-1.xml"] == "user sitemap"
    assert BASE + "/wp-sitemap-users-1.xml" in _issue(c)["pages"]
    assert BASE + "/wp-sitemap-posts-post-1.xml" not in _issue(c)["pages"]
    assert "expose the site's author accounts" in _issue(c)["detail"]


def test_yoast_author_sitemap_flagged_via_final_url():
    # Yoast author-sitemap.xml, reached here after a redirect: the
    # final URL is the entry Google is offered, so it is classified.
    c = _ctx(probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/post-sitemap.xml"),
                          _file(BASE + "/author-redirect", final_url=BASE + "/author-sitemap.xml")])
    _sitemap_template_user(c)
    assert "sitemap-template-user" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/author-sitemap.xml"] == "author sitemap"


def test_shelby_template_parts_flagged():
    # SD-12: pxl-template, jkit-header and jkit-footer sitemaps.
    c = _ctx(probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/post-sitemap.xml"),
                          _file(BASE + "/page-sitemap.xml"),
                          _file(BASE + "/pxl-template-sitemap.xml"),
                          _file(BASE + "/jkit-header-sitemap.xml"),
                          _file(BASE + "/jkit-footer-sitemap.xml")])
    _sitemap_template_user(c)
    assert "sitemap-template-user" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/pxl-template-sitemap.xml"] == "template sitemap"
    assert _issue(c)["evidence"][BASE + "/jkit-header-sitemap.xml"] == "template-part sitemap (header)"
    assert _issue(c)["evidence"][BASE + "/jkit-footer-sitemap.xml"] == "template-part sitemap (footer)"
    assert "3 sitemap entries" in _issue(c)["title"]


def test_content_sitemaps_quiet():
    # Posts, pages, categories, products and tags are content — tag
    # sitemaps belong to the tag-archive bloat check (B-N4), not this one.
    c = _ctx(probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/post-sitemap.xml"),
                          _file(BASE + "/page-sitemap.xml"),
                          _file(BASE + "/category-sitemap.xml"),
                          _file(BASE + "/product-sitemap.xml"),
                          _file(BASE + "/post_tag-sitemap.xml")])
    _sitemap_template_user(c)
    assert _keys(c) == set()


def test_generic_sitemap_names_quiet():
    c = _ctx(probe_files=[_file(BASE + "/sitemap.xml", kind="urlset"),
                          _file(BASE + "/main-sitemap.xml"),
                          _file(BASE + "/sitemap-1.xml"),
                          _file(BASE + "/custom-sitemap.xml")])
    _sitemap_template_user(c)
    assert _keys(c) == set()


def test_ambiguous_names_quiet():
    # "user" in user-guide-sitemap.xml describes the content (a guide
    # for users), not the sitemap type; builder prefixes alone
    # (jkit-, elementor-) without a type token are not evidence either.
    assert _sitemap_entry_kind(BASE + "/user-guide-sitemap.xml") is None
    assert _sitemap_entry_kind(BASE + "/jkit-sitemap.xml") is None
    assert _sitemap_entry_kind(BASE + "/elementor-library-sitemap.xml") is None
    c = _ctx(probe_files=[_file(BASE + "/user-guide-sitemap.xml"),
                          _file(BASE + "/jkit-sitemap.xml"),
                          _file(BASE + "/elementor-library-sitemap.xml")])
    _sitemap_template_user(c)
    assert _keys(c) == set()


def test_entry_from_sitemap_files_values_flagged():
    # No probe data at all: the parent-sitemap column of the stored
    # sitemap URLs still names the child sitemap file, gzipped here.
    c = _ctx(sitemap_files={BASE + "/about/": BASE + "/sitemap/users.xml.gz",
                            BASE + "/blog/post-1/": BASE + "/post-sitemap.xml"})
    _sitemap_template_user(c)
    assert "sitemap-template-user" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/sitemap/users.xml.gz"] == "user sitemap"


def test_missing_file_entry_quiet():
    # A template-named URL that does not load is not offered to
    # Google, so it stays quiet even with a telling name.
    c = _ctx(probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/template-sitemap.xml", kind="missing"),
                          _file(BASE + "/users-sitemap.xml", kind="not a sitemap")])
    _sitemap_template_user(c)
    assert _keys(c) == set()


def test_no_sitemap_files_quiet():
    c = _ctx()
    _sitemap_template_user(c)
    assert _keys(c) == set()


def test_full_indexability_run_reports_sitemap_template_user():
    pages = [_page(BASE + "/"), _page(BASE + "/about/")]
    c = _ctx(pages, sitemap=[BASE + "/", BASE + "/about/"],
             probe_files=[_file(BASE + "/sitemap_index.xml", kind="index"),
                          _file(BASE + "/post-sitemap.xml"),
                          _file(BASE + "/users-sitemap.xml")])
    indexability_run(c)
    assert "sitemap-template-user" in _keys(c)
    assert _issue(c)["evidence"][BASE + "/users-sitemap.xml"] == "user sitemap"
    assert _issue(c)["pages"] == [BASE + "/users-sitemap.xml"]
