"""P2-16: template pattern collision.

Two different single-segment layout groups used to end up as two Template
rows with the same pattern "/*" (the readable-names loop rewrote every
/*#<sig> pattern to "/*"). The stored pattern is now kept distinct
(/*#<sig>) and only the name is the readable display label.

Synthetic in-memory SQLite only; no live crawl, no network.
Run: pytest -q tests/test_template_pattern_collision.py
"""
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.models import Base, Link, Page, Template  # noqa: E402
from scoring.templates import build_templates  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)


@pytest.fixture
def s():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def _page(url, sig, crawl_id=1):
    return Page(crawl_id=crawl_id, url=url, status=200,
                content_type="text/html", source="crawl", struct_sig=sig)


def _templates(s, crawl_id=1):
    return s.execute(select(Template).where(Template.crawl_id == crawl_id)
                     .order_by(Template.pattern)).scalars().all()


def test_two_layout_groups_keep_distinct_patterns(s):
    # Two different top-level layouts, two pages each so neither is merged
    # away as a singleton group.
    s.add_all([
        _page("https://example.com/about", "aaa111"),
        _page("https://example.com/services", "aaa111"),
        _page("https://example.com/contact", "bbb222"),
        _page("https://example.com/pricing", "bbb222"),
    ])
    s.commit()
    build_templates(s, 1)
    rows = _templates(s)
    assert len(rows) == 2
    patterns = [t.pattern for t in rows]
    assert patterns == ["/*#aaa111", "/*#bbb222"]
    assert len(set(patterns)) == len(patterns)
    # Pages still linked to their own layout's template row.
    by_url = {p.url: p.template_id for p in
              s.execute(select(Page).where(Page.crawl_id == 1)).scalars().all()}
    about_tpl = next(t.id for t in rows if t.pattern == "/*#aaa111")
    contact_tpl = next(t.id for t in rows if t.pattern == "/*#bbb222")
    assert by_url["https://example.com/about"] == about_tpl
    assert by_url["https://example.com/services"] == about_tpl
    assert by_url["https://example.com/contact"] == contact_tpl
    assert by_url["https://example.com/pricing"] == contact_tpl


def test_readable_name_still_displays_sensibly(s):
    s.add_all([
        _page("https://example.com/about", "aaa111"),
        _page("https://example.com/services", "aaa111"),
    ])
    s.commit()
    build_templates(s, 1)
    rows = _templates(s)
    assert len(rows) == 1
    assert rows[0].pattern == "/*#aaa111"
    assert rows[0].name == "Top level pages like /about"
    assert rows[0].page_count == 2
    assert rows[0].sample_url in ("https://example.com/about",
                                  "https://example.com/services")


def test_multi_segment_grouping_unchanged(s):
    s.add_all([
        _page("https://example.com/blog/first-post", "aaa111"),
        _page("https://example.com/blog/second-post", "bbb222"),
        _page("https://example.com/blog/third/deep", "aaa111"),
        _page("https://example.com/services/plumbing", "ccc333"),
        _page("https://example.com/services/drains", "ccc333"),
    ])
    s.commit()
    build_templates(s, 1)
    rows = _templates(s)
    by_pattern = {t.pattern: t for t in rows}
    assert by_pattern["/blog/*"].name == "/blog/ pages"
    assert by_pattern["/blog/*"].page_count == 2
    assert by_pattern["/blog/*/*"].name == "/blog/ pages"
    assert by_pattern["/blog/*/*"].page_count == 1
    assert by_pattern["/services/*"].name == "/services/ pages"
    assert by_pattern["/services/*"].page_count == 2


def test_homepage_and_singleton_merge_unchanged(s):
    # Homepage keeps "/"; singleton top-level layouts still merge into one
    # "/*" row (the pre-existing small-group behaviour), so there is at most
    # one row with pattern "/*" and it never collides with a layout group.
    s.add_all([
        _page("https://example.com/", "aaa111"),
        _page("https://example.com/only-one", "aaa111"),
        _page("https://example.com/only-two", "bbb222"),
        _page("https://example.com/about", "ccc333"),
        _page("https://example.com/team", "ccc333"),
    ])
    s.commit()
    build_templates(s, 1)
    rows = _templates(s)
    by_pattern = {t.pattern: t for t in rows}
    assert by_pattern["/"].name == "Homepage"
    assert by_pattern["/"].page_count == 1
    assert by_pattern["/*"].name == "Top level pages (mixed layouts)"
    assert by_pattern["/*"].page_count == 2
    assert by_pattern["/*#ccc333"].page_count == 2
    assert [t.pattern for t in rows].count("/*") == 1
    # No two rows share a pattern at all.
    assert len({t.pattern for t in rows}) == len(rows)
