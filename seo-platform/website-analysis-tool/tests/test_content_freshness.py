"""Tests for the content freshness checks (B-N29 + B-N50, round 20) and
the parse-time article-date extraction behind them.

Evidence: junkreliefsquad.com (JR-12: most pages not updated since
Apr-May 2026) and shelbydesigngroup.com (SD-16: last blog post
published 17 June 2026, nothing in five months).

Run: SKIP_DB_TESTS=1 pytest tests/test_content_freshness.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the dates the checks read are the ones a real crawl
would record. The HTTP Last-Modified header is set on the fake page
dicts directly: headers come from the HTTP response, not the HTML.
Never a live crawl.

The crawl date is fixed at 3 Dec 2026, the date of the audits the
findings came from, so month counts are exact calendar months.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_freshness import (  # noqa: E402
    _content_freshness_check,
    _stale_last_modified_check,
    crawl_date,
    full_months,
    parse_date,
    run,
)
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

CRAWL_DATE = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
DOMAIN = "junkreliefsquad.com"


def _html(body: str, title: str, head_extra: str = "") -> str:
    return (f"<html><head><title>{title}</title>{head_extra}</head>"
            f"<body>{body}</body></html>")


def _post_html(date: str, title: str = "A post") -> str:
    return _html(f"<main><h1>{title}</h1><p>Useful post content here.</p></main>",
                 title,
                 head_extra=(f'<meta property="article:published_time" content="{date}">'
                             f'<meta property="og:type" content="article">'))


def _page(url, html, headers=None, indexable=True):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": indexable, "headers": headers or {},
              "source": "crawl", "template_id": None})
    return p


def _ctx(pages, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}, started_at=CRAWL_DATE),
               site=SimpleNamespace(domain=domain,
                                    start_url=f"https://{domain}/",
                                    cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=[p for p in pages if p["indexable"]], sitemap=set(),
               sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- date helpers ----------

def test_parse_date_http_iso_and_bad():
    assert parse_date("Sun, 03 May 2026 10:00:00 GMT") == datetime(2026, 5, 3, 10, 0, tzinfo=timezone.utc)
    assert parse_date("2026-06-17T09:00:00Z") == datetime(2026, 6, 17, 9, 0, tzinfo=timezone.utc)
    assert parse_date("2026-06-17") == datetime(2026, 6, 17, 0, 0, tzinfo=timezone.utc)
    assert parse_date("not a date") is None
    assert parse_date("") is None
    assert parse_date(None) is None


def test_full_months_is_calendar_months():
    assert full_months(datetime(2026, 5, 3, tzinfo=timezone.utc), CRAWL_DATE) == 7
    assert full_months(datetime(2026, 5, 5, tzinfo=timezone.utc), CRAWL_DATE) == 6
    assert full_months(datetime(2026, 9, 3, tzinfo=timezone.utc), CRAWL_DATE) == 3
    # 17 June to 3 Dec is 5 months and 16 days: 5 whole months (SD-16
    # calls this "five months").
    assert full_months(datetime(2026, 6, 17, tzinfo=timezone.utc), CRAWL_DATE) == 5
    assert full_months(datetime(2027, 1, 4, tzinfo=timezone.utc), CRAWL_DATE) == -2  # future: negative either way


def test_crawl_date_uses_started_at_not_wall_clock():
    c = _ctx([])
    assert crawl_date(c) == CRAWL_DATE


# ---------- parse-time article dates ----------

def test_article_meta_dates_land_in_og():
    p = parse_page(_post_html("2026-06-17T09:00:00Z")
                   .replace('<meta property="og:type" content="article">',
                            '<meta property="og:type" content="article">'
                            '<meta property="article:modified_time" content="2026-07-01T09:00:00Z">'),
                   f"https://{DOMAIN}/blog/a-post/")
    assert p["og"]["article:published_time"] == "2026-06-17T09:00:00Z"
    assert p["og"]["article:modified_time"] == "2026-07-01T09:00:00Z"


def test_json_ld_date_fills_gap_when_no_meta():
    html = _html("<main><h1>A post</h1><p>Useful post content here.</p></main>", "A post",
                 head_extra=('<script type="application/ld+json">'
                             '{"@context": "https://schema.org", "@type": "BlogPosting", '
                             '"datePublished": "2026-06-17", "dateModified": "2026-06-20"}'
                             "</script>"))
    p = parse_page(html, f"https://{DOMAIN}/blog/a-post/")
    assert p["og"]["article:published_time"] == "2026-06-17"
    assert p["og"]["article:modified_time"] == "2026-06-20"


def test_time_element_date_fills_gap():
    # WordPress emits one <time> with both classes when a post was never
    # modified: that date is the publish date, not the modified date.
    html = _html("<main><article><h1>A post</h1>"
                 '<p><time class="entry-date published updated" datetime="2026-06-17T09:00:00+00:00">'
                 "17 June 2026</time></p><p>Useful post content here.</p></article></main>",
                 "A post")
    p = parse_page(html, f"https://{DOMAIN}/blog/a-post/")
    assert p["og"]["article:published_time"] == "2026-06-17T09:00:00+00:00"
    assert "article:modified_time" not in p["og"]


def test_meta_wins_over_json_ld():
    html = _html("<main><h1>A post</h1><p>Useful post content here.</p></main>", "A post",
                 head_extra=('<meta property="article:published_time" content="2026-06-17T09:00:00Z">'
                             '<script type="application/ld+json">'
                             '{"@context": "https://schema.org", "@type": "BlogPosting", '
                             '"datePublished": "2020-01-01"}'
                             "</script>"))
    p = parse_page(html, f"https://{DOMAIN}/blog/a-post/")
    assert p["og"]["article:published_time"] == "2026-06-17T09:00:00Z"


def test_no_date_anywhere_leaves_og_clean():
    p = parse_page(_html("<main><h1>A page</h1><p>Plain content.</p></main>", "A page"),
                   f"https://{DOMAIN}/services/junk-removal/")
    assert "article:published_time" not in p["og"]
    assert "article:modified_time" not in p["og"]


# ---------- B-N29: stale last-modified ----------

def _service_page(path, lastmod):
    return _page(f"https://{DOMAIN}{path}",
                 _html(f"<main><h1>Service</h1><p>Service content here.</p></main>", "Service"),
                 headers={"last-modified": lastmod} if lastmod else {})


def test_stale_7_months_flags_and_6_month_boundary_flags():
    pages = [_service_page("/services/junk-removal/", "Sun, 03 May 2026 10:00:00 GMT"),
             _service_page("/services/furniture-removal/", "Tue, 05 May 2026 10:00:00 GMT")]
    c = _ctx(pages)
    _stale_last_modified_check(c)
    assert _keys(c) == {"stale-last-modified"}
    issue = _issue(c, "stale-last-modified")
    assert issue["module"] == "Content"
    assert issue["impact"] == 2 and issue["effort"] == 2
    assert len(issue["pages"]) == 2
    by_url = {e["url"]: e for e in issue["evidence"]["pages"]}
    assert by_url[f"https://{DOMAIN}/services/junk-removal/"]["months_stale"] == 7
    assert by_url[f"https://{DOMAIN}/services/furniture-removal/"]["months_stale"] == 6
    assert issue["evidence"]["checked_with_last_modified"] == 2


def test_stale_3_months_quiet():
    c = _ctx([_service_page("/services/junk-removal/", "Thu, 03 Sep 2026 10:00:00 GMT")])
    _stale_last_modified_check(c)
    assert _keys(c) == set()


def test_no_last_modified_header_quiet():
    c = _ctx([_service_page("/services/junk-removal/", None)])
    _stale_last_modified_check(c)
    assert _keys(c) == set()


def test_future_last_modified_quiet():
    c = _ctx([_service_page("/services/junk-removal/", "Mon, 04 Jan 2027 10:00:00 GMT")])
    _stale_last_modified_check(c)
    assert _keys(c) == set()


def test_old_article_date_without_header_is_not_stale_lastmod():
    # B-N29 reads the HTTP header only: an old publish date with no
    # header is B-N50 territory, never a stale-last-modified flag.
    p = _page(f"https://{DOMAIN}/blog/old-post/",
              _post_html("2026-01-05T09:00:00Z"), headers={})
    c = _ctx([p])
    _stale_last_modified_check(c)
    assert _keys(c) == set()


# ---------- B-N50: content freshness ----------

def _blog_post(path, date, recent_header=True):
    headers = {"last-modified": "Tue, 03 Nov 2026 10:00:00 GMT"} if recent_header else {}
    return _page(f"https://{DOMAIN}{path}", _post_html(date), headers=headers)


def test_newest_post_5_months_ago_flags_site_level():
    # SD-16 as crawled: last post 17 June 2026, nothing since. That is
    # 5 whole months before the 3 Dec 2026 crawl: exactly the threshold.
    pages = [_blog_post("/blog/first-post/", "2026-06-03T09:00:00Z"),
             _blog_post("/blog/latest-post/", "2026-06-17T09:00:00Z")]
    c = _ctx(pages)
    _content_freshness_check(c)
    assert _keys(c) == {"no-recent-posts"}
    issue = _issue(c, "no-recent-posts")
    assert issue["module"] == "Content"
    assert issue["impact"] == 2 and issue["effort"] == 2
    assert issue["pages"] == []
    assert issue["evidence"]["newest_post"] == f"https://{DOMAIN}/blog/latest-post/"
    assert issue["evidence"]["published"] == "2026-06-17"
    assert issue["evidence"]["months_ago"] == 5
    assert issue["evidence"]["dated_posts"] == 2


def test_newest_post_6_months_ago_flags_site_level():
    c = _ctx([_blog_post("/blog/only-post/", "2026-06-03T09:00:00Z")])
    _content_freshness_check(c)
    assert _keys(c) == {"no-recent-posts"}
    assert _issue(c, "no-recent-posts")["evidence"]["months_ago"] == 6


def test_newest_post_last_month_quiet():
    pages = [_blog_post("/blog/old-post/", "2026-06-17T09:00:00Z"),
             _blog_post("/blog/new-post/", "2026-11-03T09:00:00Z")]
    c = _ctx(pages)
    _content_freshness_check(c)
    assert _keys(c) == set()


def test_no_post_dates_anywhere_quiet():
    pages = [_page(f"https://{DOMAIN}/blog/undated-post/",
                   _html("<main><h1>Undated</h1><p>Post with no date anywhere.</p></main>", "Undated")),
             _page(f"https://{DOMAIN}/blog/also-undated/",
                   _html("<main><h1>Also undated</h1><p>Post with no date anywhere.</p></main>", "Also undated"))]
    c = _ctx(pages)
    _content_freshness_check(c)
    assert _keys(c) == set()


def test_old_date_on_non_post_page_does_not_count():
    # A service page carrying an old article date is not a post: the
    # site has no dated posts at all, so the check stays quiet.
    p = _page(f"https://{DOMAIN}/services/junk-removal/",
              _post_html("2026-01-05T09:00:00Z").replace('content="article"', 'content="website"'))
    c = _ctx([p])
    _content_freshness_check(c)
    assert _keys(c) == set()


def test_time_element_date_feeds_freshness_check():
    html = _html("<main><article><h1>A post</h1>"
                 '<p><time class="entry-date published updated" datetime="2026-06-17T09:00:00+00:00">'
                 "17 June 2026</time></p><p>Useful post content here.</p></article></main>",
                 "A post")
    c = _ctx([_page(f"https://{DOMAIN}/blog/time-post/", html)])
    _content_freshness_check(c)
    assert _keys(c) == {"no-recent-posts"}
    assert _issue(c, "no-recent-posts")["evidence"]["months_ago"] == 5


def test_no_blog_at_all_quiet():
    c = _ctx([_service_page("/services/junk-removal/", "Tue, 03 Nov 2026 10:00:00 GMT")])
    _content_freshness_check(c)
    assert _keys(c) == set()


# ---------- both checks together ----------

def test_run_flags_both_issues_independently():
    stale_service = _service_page("/services/junk-removal/", "Sun, 03 May 2026 10:00:00 GMT")
    old_post = _blog_post("/blog/latest-post/", "2026-06-17T09:00:00Z")
    c = _ctx([stale_service, old_post])
    run(c)
    assert _keys(c) == {"stale-last-modified", "no-recent-posts"}
    # The post's own header is recent, so only the service page is stale.
    assert _issue(c, "stale-last-modified")["pages"] == [f"https://{DOMAIN}/services/junk-removal/"]
