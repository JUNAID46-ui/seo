"""Round 52 fixes found while the user tested the Docker setup.

- Designed PDF: when PDF Studio is not part of the setup (the
  website-analysis-tool compose has no paperform-api service), the API
  answers with a plain message instead of a raw DNS error.
- Sitemap-only crawl: only post and page URLs from the sitemap, never
  tags, categories, authors or other archives.
"""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from reports import paperform  # noqa: E402

TOKEN = "round52-test-token"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WAT_API_TOKEN", TOKEN)
    return TestClient(api_main.app)


def _auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_pdf_studio_not_running_gives_plain_message(client, monkeypatch):
    def down():
        raise httpx.ConnectError("[Errno -2] Name or service not known")
    monkeypatch.setattr(paperform, "options", down)
    r = client.get("/api/pdf-studio/options", headers=_auth())
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert detail == api_main.PDF_STUDIO_DOWN
    assert "Errno" not in detail


def test_pdf_studio_other_error_keeps_detail(client, monkeypatch):
    def broken():
        raise ValueError("bad JSON from PDF Studio")
    monkeypatch.setattr(paperform, "options", broken)
    r = client.get("/api/pdf-studio/options", headers=_auth())
    assert r.status_code == 503
    assert "bad JSON from PDF Studio" in r.json()["detail"]


# ------------------------------------------------- sitemap scope posts_pages
import asyncio  # noqa: E402

from crawler import engine  # noqa: E402
from crawler.sitemap_scope import is_archive_url, is_post_page_sitemap, pick_children  # noqa: E402
from test_mobile_comparison import _FakeResponse, _FakeSession, _fake_scope, _saved_page_rows  # noqa: E402


@pytest.mark.parametrize("url,ok", [
    ("https://x.com/post-sitemap.xml", True),
    ("https://x.com/post-sitemap2.xml", True),
    ("https://x.com/page-sitemap.xml", True),
    ("https://x.com/wp-sitemap-posts-post-1.xml", True),
    ("https://x.com/wp-sitemap-posts-page-1.xml", True),
    ("https://x.com/category-sitemap.xml", False),
    ("https://x.com/post_tag-sitemap.xml", False),
    ("https://x.com/author-sitemap.xml", False),
    ("https://x.com/product-sitemap.xml", False),
    ("https://x.com/wp-sitemap-taxonomies-category-1.xml", False),
    ("https://x.com/wp-sitemap-users-1.xml", False),
])
def test_post_page_sitemap_names(url, ok):
    assert is_post_page_sitemap(url) is ok


def test_pick_children_prefers_post_and_page():
    kids = ["https://x.com/post-sitemap.xml", "https://x.com/page-sitemap.xml",
            "https://x.com/category-sitemap.xml", "https://x.com/product-sitemap.xml"]
    assert pick_children(kids) == kids[:2]
    # Not WordPress: read everything except taxonomy and author children.
    assert pick_children(["https://x.com/sitemap-1.xml", "https://x.com/tag-sitemap.xml"]) == ["https://x.com/sitemap-1.xml"]


@pytest.mark.parametrize("url,archive", [
    ("https://x.com/tag/seo/", True),
    ("https://x.com/category/news/", True),
    ("https://x.com/author/admin/", True),
    ("https://x.com/blog/page/2/", True),
    ("https://x.com/2024/05/", True),
    ("https://x.com/feed/", True),
    ("https://x.com/?cat=3", True),
    ("https://x.com/2024/05/my-post/", False),
    ("https://x.com/about-us/", False),
    ("https://x.com/", False),
    ("https://x.com/blog/how-to-tag-photos/", False),
])
def test_archive_urls(url, archive):
    assert is_archive_url(url) is archive


START = "https://wp.example/"
SITEMAPS = {
    "robots.txt": "User-agent: *\nSitemap: https://wp.example/sitemap_index.xml\n",
    "sitemap_index.xml": "<sitemapindex>" + "".join(
        f"<sitemap><loc>https://wp.example/{n}</loc></sitemap>" for n in
        ("post-sitemap.xml", "page-sitemap.xml", "category-sitemap.xml", "post_tag-sitemap.xml", "author-sitemap.xml")) + "</sitemapindex>",
    "post-sitemap.xml": "<urlset><url><loc>https://wp.example/hello-world/</loc></url><url><loc>https://wp.example/second-post/</loc></url></urlset>",
    "page-sitemap.xml": "<urlset><url><loc>https://wp.example/</loc></url><url><loc>https://wp.example/about/</loc></url></urlset>",
    "category-sitemap.xml": "<urlset><url><loc>https://wp.example/category/news/</loc></url></urlset>",
    "post_tag-sitemap.xml": "<urlset><url><loc>https://wp.example/tag/seo/</loc></url></urlset>",
    "author-sitemap.xml": "<urlset><url><loc>https://wp.example/author/admin/</loc></url></urlset>",
}
HOME = ('<html><head><title>Home</title></head><body><h1>Home</h1><p>' + " ".join(f"w{i}" for i in range(150)) +
        '</p><a href="/tag/seo/">SEO</a><a href="/category/news/">News</a><a href="/shop/">Shop</a></body></html>')


class _WpClient:
    def __init__(self):
        self.requested = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        url = str(url)
        self.requested.append(url)
        path = url[len(START):]
        if path in SITEMAPS:
            return _FakeResponse(url, 200, SITEMAPS[path])
        if path in ("", "hello-world/", "second-post/", "about/"):
            return _FakeResponse(url, 200, HOME.replace("Home", path or "Home"))
        return _FakeResponse(url, 404, "")

    async def head(self, url, **kw):
        return _FakeResponse(str(url), 200, "")


def _crawl(monkeypatch, scope):
    session = _FakeSession(0)
    session.site.start_url = START
    session.site.domain = "wp.example"
    session.crawl.options = {"max_pages": 50, "concurrency": 1, "delay_ms": 0, "respect_robots": False,
                             "rendering": "raw", "render_count": 0, "mobile_count": 0, "external_check": 0,
                             "sitemap_scope": scope}
    client = _WpClient()
    monkeypatch.setattr(engine, "session_scope", _fake_scope(session))
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda **kw: client)
    monkeypatch.setattr(engine, "_ssrf_check", lambda *a, **k: asyncio.sleep(0))
    asyncio.run(engine.crawl_site(1))
    return session, client


def test_sitemap_scope_crawls_only_posts_and_pages(monkeypatch):
    session, client = _crawl(monkeypatch, "posts_pages")
    crawled = set(_saved_page_rows(session))
    assert crawled == {"https://wp.example/", "https://wp.example/hello-world/",
                       "https://wp.example/second-post/", "https://wp.example/about/"}
    # Tag, category and author sitemaps are never even downloaded, and
    # links on the pages are not followed.
    assert not any(x in u for u in client.requested for x in
                   ("category-sitemap", "post_tag-sitemap", "author-sitemap", "/tag/", "/category/", "/shop/"))


def test_without_scope_links_are_still_followed(monkeypatch):
    session, client = _crawl(monkeypatch, None)
    crawled = set(_saved_page_rows(session))
    assert "https://wp.example/tag/seo/" in crawled  # normal crawl unchanged
