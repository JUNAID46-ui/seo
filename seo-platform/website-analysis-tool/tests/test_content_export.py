"""Tests for the content extraction / migration export (new files only).
Seeded SQLite in-memory crawls, no live crawl, no live Postgres, no
network, no AI key. Run: pytest tests/test_content_export.py -q

DATABASE_URL must point at SQLite before run_content_export is
imported: checks.content_extract only imports db.models at module
level (no engine), but the CLI imports db.session lazily, and the
suite keeps the same guard as test_spider_export.py.
"""
import os
import sys
import zipfile
import zlib
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_content_export  # noqa: E402
from checks.content_extract import (  # noqa: E402
    extract_page_markdown, filename_for, slug_from_url)
from db.models import Base, Page, PageHtml  # noqa: E402
from test_linking import _build_crawl, _sqlite_engine, BASE  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402


PAGE_SHELL = """<html><head><title>{title}</title></head><body>{body}</body></html>"""


def _seed(session, pages):
    """pages: list of dicts {url, status, content_type, title, meta, h1,
    html (or None for no stored HTML)}. Returns the crawl id."""
    _site, crawl = _build_crawl(session)
    for spec in pages:
        session.add(Page(
            crawl_id=crawl.id, url=spec["url"],
            status=spec.get("status", 200),
            content_type=spec.get("content_type", "text/html; charset=utf-8"),
            title=spec.get("title", "T"), meta_description=spec.get("meta", "M"),
            h1=spec.get("h1", ["H1"]), headings={},
            canonical=spec.get("canonical"), final_url=spec.get("final_url"),
            word_count=spec.get("word_count", 100)))
        if spec.get("html") is not None:
            session.add(PageHtml(
                crawl_id=crawl.id, url=spec["url"],
                html=zlib.compress(spec["html"].encode("utf-8"))))
    session.commit()
    return crawl.id


# ---------- main-content selection ----------

def test_article_preferred_over_chrome():
    html = PAGE_SHELL.format(title="T", body="""
        <nav><a href="/a">Home</a> <a href="/b">About</a></nav>
        <header><p>Site banner text</p></header>
        <article><h1>Real Heading</h1><p>The real article body text here.</p></article>
        <aside><p>Sidebar promo text</p></aside>
        <footer><p>Footer copyright text</p></footer>""")
    result = extract_page_markdown(html, BASE + "/post/")
    assert result["method"] == "article"
    assert "Real Heading" in result["markdown"]
    assert "real article body" in result["markdown"]
    assert "Site banner" not in result["markdown"]
    assert "Sidebar promo" not in result["markdown"]
    assert "Footer copyright" not in result["markdown"]
    assert "Home" not in result["markdown"]


def test_wordpress_entry_content_preferred():
    html = PAGE_SHELL.format(title="T", body="""
        <div class="site-header"><p>Welcome to our site menu</p></div>
        <div class="entry-content"><p>WordPress post content goes here.</p></div>
        <div class="sidebar"><p>Buy our widgets now</p></div>""")
    result = extract_page_markdown(html, BASE + "/hello-world/")
    assert result["method"] == "known-class"
    assert "WordPress post content" in result["markdown"]
    assert "Buy our widgets" not in result["markdown"]


def test_dense_block_fallback_when_no_article():
    html = PAGE_SHELL.format(title="T", body="""
        <div><a href="/1">L1</a> <a href="/2">L2</a> <a href="/3">L3</a></div>
        <div><p>""" + "Dense real content sentence. " * 20 + """</p></div>""")
    result = extract_page_markdown(html, BASE + "/plain/")
    assert result["method"] == "dense-block"
    assert "Dense real content" in result["markdown"]
    assert "L1" not in result["markdown"]


def test_entry_header_h1_kept_inside_article():
    html = PAGE_SHELL.format(title="T", body="""
        <article><header><h1>Post Title Here</h1><p>By Author</p></header>
        <p>Body text.</p></article>""")
    result = extract_page_markdown(html, BASE + "/post/")
    assert "# Post Title Here" in result["markdown"]


def test_wordpress_share_and_related_blocks_stripped():
    html = PAGE_SHELL.format(title="T", body="""
        <article><div class="entry-content"><p>Real content here.</p></div>
        <div class="sharedaddy"><p>Share this: Twitter Facebook</p></div>
        <div class="jp-relatedposts"><p>Related: another post</p></div>
        </article>""")
    result = extract_page_markdown(html, BASE + "/post/")
    assert "Real content here." in result["markdown"]
    assert "Share this" not in result["markdown"]
    assert "Related:" not in result["markdown"]


# ---------- markdown conversion ----------

def test_markdown_conversion():
    html = PAGE_SHELL.format(title="T", body="""
        <article>
        <h1>Guide</h1><h2>Step one</h2>
        <p>Intro with <strong>bold</strong>, <em>italic</em> and a
        <a href="/services/">service link</a> plus
        <a href="https://other.example/x">external</a>.</p>
        <ul><li>First item</li><li>Second with <a href="/y">link</a>
        <ul><li>Nested item</li></ul></li></ul>
        <ol><li>One</li><li>Two</li></ol>
        <blockquote><p>Quoted words.</p></blockquote>
        <table><tr><th>Name</th><th>Price</th></tr>
        <tr><td>Basic</td><td>10</td></tr></table>
        <p><img src="/img/photo.jpg" alt="A photo"></p>
        <pre>code line one
code line two</pre>
        </article>""")
    md = extract_page_markdown(html, BASE + "/guide/")["markdown"]
    assert "# Guide" in md
    assert "## Step one" in md
    assert "**bold**" in md and "*italic*" in md
    assert "[service link](" + BASE + "/services/)" in md
    assert "[external](https://other.example/x)" in md
    assert "- First item" in md
    assert "  - Nested item" in md
    assert "1. One\n2. Two" in md
    assert "> Quoted words." in md
    assert "| Name | Price |" in md and "| Basic | 10 |" in md
    assert "![A photo](" + BASE + "/img/photo.jpg)" in md
    assert "```\ncode line one\ncode line two\n```" in md


def test_relative_links_and_images_resolved():
    html = PAGE_SHELL.format(title="T", body="""
        <article><p>See <a href="other-page/">other</a> and
        <img src="images/pic.png" alt="pic"></p></article>""")
    md = extract_page_markdown(html, BASE + "/blog/post/")["markdown"]
    assert "[other](" + BASE + "/blog/post/other-page/)" in md
    assert "![pic](" + BASE + "/blog/post/images/pic.png)" in md


def test_empty_page_has_zero_words():
    result = extract_page_markdown("<html><body><p>   </p></body></html>", BASE + "/e/")
    assert result["word_count"] == 0
    assert result["markdown"] == ""


# ---------- filenames ----------

def test_slug_and_filename():
    assert slug_from_url("https://example.com/") == "index"
    assert slug_from_url("https://example.com/services/car-detailing/") == "services-car-detailing"
    assert slug_from_url("https://example.com/About-Us.html") == "about-us"
    assert slug_from_url("https://example.com/caf%C3%A9-m%C3%BCnchen/") == "cafe-munchen"
    long_url = "https://example.com/" + "word-" * 30
    assert len(slug_from_url(long_url)) <= 80
    used = set()
    name1, _ = filename_for("https://example.com/a-b/", used)
    name2, _ = filename_for("https://example.com/a/b/", used)
    assert name1 == "a-b.md"
    assert name2 == "a-b-2.md"


# ---------- end to end: files, index, zip, skips ----------

def _rich_pages():
    return [
        {"url": BASE + "/", "title": "Home", "meta": "Home meta",
         "h1": ["Welcome"], "html": PAGE_SHELL.format(
             title="Home", body="<article><h1>Welcome</h1><p>Home body text.</p></article>")},
        {"url": BASE + "/services/", "title": "Services", "meta": "Svc meta",
         "h1": ["Our Services"], "canonical": BASE + "/services/",
         "html": PAGE_SHELL.format(
             title="Services", body="<article><h1>Our Services</h1><p>Service body.</p></article>")},
        {"url": BASE + "/gone/", "status": 404, "title": "Gone",
         "html": PAGE_SHELL.format(title="Gone", body="<p>Not found</p>")},
        {"url": BASE + "/no-html/", "title": "No HTML", "html": None},
        {"url": BASE + "/file.pdf", "status": 200,
         "content_type": "application/pdf", "title": "PDF",
         "html": PAGE_SHELL.format(title="PDF", body="<p>pdf text</p>")},
        {"url": BASE + "/empty/", "title": "Empty",
         "html": PAGE_SHELL.format(title="Empty", body="<article><p>   </p></article>")},
    ]


def test_write_export_files_index_and_zip(tmp_path):
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed(session, _rich_pages())
    session.close()
    outdir = tmp_path / "out"
    outcome = run_content_export.run(crawl_id, outdir, factory)
    assert outcome["exported"] == 2
    assert outcome["skipped"] == 4
    assert outcome["total"] == 6
    home = (outdir / "index.md").read_text(encoding="utf-8")
    assert home.startswith("---\n")
    assert 'url: "https://example.com/"' in home
    assert 'title: "Home"' in home
    assert 'h1: "Welcome"' in home
    assert 'word_count: 5' in home  # "# Welcome" + "Home body text."
    assert "# Welcome" in home
    services = (outdir / "services.md").read_text(encoding="utf-8")
    assert 'canonical: "https://example.com/services/"' in services
    assert not (outdir / "gone.md").exists()
    assert not (outdir / "no-html.md").exists()
    assert not (outdir / "file-pdf.md").exists()
    assert not (outdir / "empty.md").exists()
    index = (outdir / "index.csv").read_text(encoding="utf-8")
    assert "url,file,title,word_count,status,reason" in index
    assert "exported" in index and "non_200" in index
    assert "no_stored_html" in index and "non_html" in index
    assert "empty_content" in index
    with zipfile.ZipFile(outdir / f"content-export-crawl-{crawl_id}.zip") as z:
        assert sorted(z.namelist()) == ["index.csv", "index.md", "services.md"]


def test_cli_unknown_crawl_returns_2(tmp_path, capsys):
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    url = f"sqlite:///{db_path}"
    assert run_content_export.main(
        ["9999", "--out", str(tmp_path / "out"), "--database-url", url]) == 2
    assert "no crawl with id 9999" in capsys.readouterr().err


def test_cli_prints_summary(tmp_path, capsys):
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed(session, _rich_pages())
    session.close()
    url = f"sqlite:///{db_path}"
    assert run_content_export.main(
        [str(crawl_id), "--out", str(tmp_path / "out"),
         "--database-url", url]) == 0
    out = capsys.readouterr().out
    assert f"crawl {crawl_id}: 2 pages exported, 4 skipped, 6 total" in out
    assert "content-export-crawl-" in out and ".zip" in out


def test_redirect_listed_under_its_own_url_not_its_target(tmp_path):
    """A 301 used to be listed under its destination (final_url), so the
    index carried the destination URL twice: once skipped, once exported."""
    import csv as _csv
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    pages = _rich_pages()[:2] + [{"url": BASE + "/old-offers/", "status": 301, "title": None,
                                   "final_url": BASE + "/services/", "html": None}]
    crawl_id = _seed(session, pages)
    session.close()
    outdir = tmp_path / "out"
    run_content_export.run(crawl_id, outdir, factory)
    with (outdir / "index.csv").open(encoding="utf-8") as fh:
        rows = list(_csv.DictReader(fh))
    urls = [r["url"] for r in rows]
    assert len(urls) == len(set(urls)), urls
    old = next(r for r in rows if r["url"] == BASE + "/old-offers/")
    assert old["status"] == "skipped" and old["reason"] == "redirect"
