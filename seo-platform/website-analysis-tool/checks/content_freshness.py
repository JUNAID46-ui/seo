"""Content freshness (B-N29 + B-N50, round 20): stale pages and a stalled blog.

Evidence: junkreliefsquad.com (JR-12: most pages not updated since
Apr-May 2026) and shelbydesigngroup.com (SD-16: last blog post published
17 June 2026, nothing in five months).

The two checks share date handling but measure different things, so
they stay separate issues:

- B-N29 `stale-last-modified` is PER PAGE: an indexable page whose HTTP
  Last-Modified header is 6+ months older than the crawl date.
- B-N50 `no-recent-posts` is SITE LEVEL: the newest dated post on the
  whole site is 5+ months older than the crawl date. It only fires when
  the site actually has dated posts; a site with no blog, or with posts
  that carry no date anywhere, stays quiet.

Where the dates already live in the crawl (no second date source, no
new Page column, no migration):

- Last-Modified: Page.headers, stored per page by crawler/engine.py
  (HEADER_KEYS includes "last-modified"). The sitemap <lastmod> is NOT
  reused: read_sitemaps keeps only lastmod_max per sitemap file and the
  per-URL value is discarded, so there is no per-page sitemap date to
  read. A page whose server sends no Last-Modified header stays quiet
  rather than being flagged for a missing header.
- Post dates: Page.og, article:published_time. crawler/extract.py
  reads it from article:* meta tags, then fills any gap from JSON-LD
  datePublished (Article / BlogPosting / NewsArticle / WebPage) and
  from <time datetime> with a date-ish itemprop or class. Only the
  publish date counts for B-N50: a recently modified old post is not a
  new post.

"Now" is the crawl date, never the wall clock at check time:
Crawl.started_at, falling back to finished_at. The wall clock is used
only as a last resort for synthetic contexts that carry neither (real
crawls always have started_at). A date in the future never flags:
a clock skew or a wrong header is not a stale page.

Both checks are low priority by design (impact 2, effort 2): stale
content is worth a review, not an emergency. The fix is practical:
refresh the pages that still matter, noindex the ones that do not,
and restart publishing at a steady cadence.
"""
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from checks.context import Ctx

# Mirrors checks/site_quality.py ARTICLE_PATH and checks/schema: a post
# lives under a content section of the URL.
ARTICLE_PATH = re.compile(r"/(blog|blogs|news|articles?|posts?|insights|guides?)/", re.I)
ARTICLE_SCHEMA = {"Article", "BlogPosting", "NewsArticle"}

STALE_LASTMOD_MONTHS = 6
NO_RECENT_POST_MONTHS = 5
EVIDENCE_MAX = 20


def parse_date(value) -> datetime | None:
    """An HTTP date, an ISO 8601 date/datetime or None.

    Returns an aware datetime (naive values are read as UTC) or None
    when the value is empty or unparseable. Never raises: a bad date
    in a header or a meta tag is a quiet page, not a crashed audit.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def crawl_date(c: Ctx) -> datetime:
    """The "now" for both checks: when the crawl started.

    finished_at is the fallback; the wall clock only when a synthetic
    context carries neither (a real crawl always has started_at).
    """
    crawl = c.crawl or {}
    started = getattr(crawl, "started_at", None) if not isinstance(crawl, dict) else crawl.get("started_at")
    finished = getattr(crawl, "finished_at", None) if not isinstance(crawl, dict) else crawl.get("finished_at")
    for value in (started, finished):
        dt = parse_date(value) if isinstance(value, str) else value
        if isinstance(dt, datetime):
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def full_months(earlier: datetime, later: datetime) -> int:
    """Whole calendar months from earlier to later (negative when earlier is in the future)."""
    months = (later.year - earlier.year) * 12 + (later.month - earlier.month)
    if later.day < earlier.day:
        months -= 1
    return months


def _post_date(page: dict) -> datetime | None:
    """The page's publish date: article:published_time in the og JSON column."""
    return parse_date((page.get("og") or {}).get("article:published_time"))


def _is_post_like(page: dict) -> bool:
    """A page that reads as a post: content-section URL, og:type article, or Article schema."""
    if ARTICLE_PATH.search(urlsplit(page.get("url") or "").path):
        return True
    if ((page.get("og") or {}).get("og:type") or "").lower() == "article":
        return True
    return bool(ARTICLE_SCHEMA.intersection(page.get("schema_types") or []))


def _stale_last_modified_check(c: Ctx):
    """B-N29: indexable pages whose Last-Modified header is 6+ months old."""
    ref = crawl_date(c)
    stale = []
    checked = 0
    for p in c.indexable:
        header = (p.get("headers") or {}).get("last-modified")
        if header:
            checked += 1
        lastmod = parse_date(header)
        if lastmod is None:
            continue
        months = full_months(lastmod, ref)
        if months >= STALE_LASTMOD_MONTHS:
            stale.append({"url": p["url"], "last_modified": lastmod.date().isoformat(), "months_stale": months})
    if not stale:
        return
    stale.sort(key=lambda s: -s["months_stale"])
    c.add(key="stale-last-modified", module="Content",
          title=f"{len(stale)} pages not updated in 6+ months", impact=2, effort=2,
          detail=(f"Their Last-Modified header is {STALE_LASTMOD_MONTHS}+ months older than the crawl date "
                  f"({ref.date().isoformat()}). Untouched pages go stale: facts, prices and examples drift, "
                  f"and readers and search engines trust them less. {checked} indexable pages sent a "
                  f"Last-Modified header; pages without one are not counted."),
          fix=("Review each page: refresh the content and republish the ones that still matter, "
               "or add noindex to the ones that no longer deserve to rank. Start with the pages "
               "that still get traffic."),
          pages=[s["url"] for s in stale],
          evidence={"checked_with_last_modified": checked, "stale": len(stale),
                    "pages": stale[:EVIDENCE_MAX]})


def _content_freshness_check(c: Ctx):
    """B-N50: no dated post published in the last 5+ months (site level)."""
    ref = crawl_date(c)
    dated = []
    for p in c.indexable:
        if not _is_post_like(p):
            continue
        published = _post_date(p)
        if published is None:
            continue
        dated.append({"url": p["url"], "published": published})
    if not dated:
        return
    newest = max(dated, key=lambda d: d["published"])
    months = full_months(newest["published"], ref)
    if months < NO_RECENT_POST_MONTHS:
        return
    c.add(key="no-recent-posts", module="Content",
          title=f"No new posts in {NO_RECENT_POST_MONTHS}+ months", impact=2, effort=2,
          detail=(f"The newest dated post is {newest['published'].date().isoformat()} "
                  f"({newest['url']}), {months} months before the crawl date "
                  f"({ref.date().isoformat()}). A blog that stops publishing reads as an "
                  f"inactive site, and the older posts keep ageing. {len(dated)} dated "
                  f"posts were found; posts with no date anywhere are not counted."),
          fix=("Restart publishing at a steady cadence (two quality posts a month is enough "
               "for most small sites) and refresh the oldest high-traffic posts while you are at it."),
          pages=[],
          evidence={"newest_post": newest["url"], "published": newest["published"].date().isoformat(),
                    "months_ago": months, "dated_posts": len(dated)})


def run(c: Ctx):
    _stale_last_modified_check(c)
    _content_freshness_check(c)
