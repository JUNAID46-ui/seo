"""Tag/category archive index bloat (B-N4).

Real example from desertwaterservices.com (Johna's audit, DW-04):
~370 of 478 indexed URLs were tag archives, while real content was
the minority. Tag and category archives are listing pages, not
content — when they dominate the index, crawl budget and ranking
signals go to near-duplicate listing pages instead of real posts.

Where the indexed set comes from, in order:
1. Google Search Console — distinct pages in the search-analytics
   rows (a page with impressions is indexed) plus URL Inspection
   results with verdict PASS. This is the honest source, but it is
   partial: rows only cover pages that got impressions in the last
   90 days, so tag archives with no impressions are missed and the
   real archive share may be higher. The finding says so.
2. If no GSC data is available at all, the crawled indexable pages
   are used instead — but only as an estimate: the crawl cannot
   confirm which pages Google has actually indexed, so the finding
   is labelled an estimate, carries confidence "Needs manual check",
   and tells the user to verify in Search Console.
"""
from urllib.parse import urlsplit

from checks.context import Ctx
from scoring.priority import normalize_url

# First path segment of a tag/category archive URL (WordPress and
# most other CMSs use /tag/ and /category/; /tags/ and /categories/
# are the common variants).
ARCHIVE_SEGMENTS = {"tag", "tags", "category", "categories"}
# Flag when archives are more than half of the indexed set — i.e.
# archives outnumber real content URLs.
ARCHIVE_SHARE_THRESHOLD = 0.5
# Do not flag tiny sites: a handful of tag pages on a small site is
# normal, not bloat.
MIN_ARCHIVE_URLS = 10
# How many archive URLs to list in the evidence (pages lists them all).
TOP_ARCHIVES = 25


def _is_archive(url: str) -> bool:
    """True when the URL is a tag/category archive page.

    Only the first path segment counts, so a real post such as
    /blog/tagging-tips/ or /water-softener-tag/ stays quiet.
    """
    segs = [s for s in urlsplit(url).path.strip("/").split("/") if s]
    return bool(segs) and segs[0].lower() in ARCHIVE_SEGMENTS


def _gsc_indexed_urls(c: Ctx) -> set[str]:
    """Distinct URLs Google reports as indexed, from GSC data.

    Search-analytics rows are pages that got impressions (indexed by
    definition); URL Inspection verdict PASS is Google's direct
    confirmation. Anything else — a FAIL/NEUTRAL verdict, or a page
    with no GSC evidence at all — is not counted as indexed.
    """
    g = c.gsc or {}
    urls = set()
    for r in g.get("rows", []):
        if r.get("page"):
            urls.add(normalize_url(r["page"]))
    for i in g.get("inspections", []):
        if i.get("verdict") == "PASS" and i.get("url"):
            urls.add(normalize_url(i["url"]))
    return urls


def run(c: Ctx):
    indexed = sorted(_gsc_indexed_urls(c))
    if indexed:
        source, estimate = "Google Search Console", False
    else:
        # No per-URL index status from Google: fall back to what the
        # crawl found indexable, and say so plainly.
        indexed = sorted(p["url"] for p in c.indexable)
        source, estimate = "Crawler (estimate — verify in Search Console)", True
    archives = [u for u in indexed if _is_archive(u)]
    total = len(indexed)
    if len(archives) < MIN_ARCHIVE_URLS or not total:
        return
    share = len(archives) / total
    if share <= ARCHIVE_SHARE_THRESHOLD:
        return
    pct = round(100 * share)
    content = total - len(archives)
    if estimate:
        title = (f"{len(archives)} of {total} crawled indexable URLs are tag/category archives "
                 f"({pct}%) — estimate, verify in Search Console")
        detail = ("No Search Console data was available for this crawl, so this is an estimate from "
                  "the crawled indexable pages: the crawl may not have found every tag page, and it "
                  "cannot confirm which of these Google has actually indexed. Verify in Search Console "
                  "(Indexing > Pages) before acting — if tags really are more than half of the indexed "
                  "URLs, noindex them.")
        impact, confidence = 3, "Needs manual check"
    else:
        title = f"{len(archives)} of {total} indexed URLs are tag/category archives ({pct}%)"
        detail = ("Tag and category archives are listing pages, not content — when they dominate the "
                  "index, crawl budget and ranking signals go to near-duplicate listing pages instead "
                  "of the real posts and pages. Search Console rows only cover pages that got "
                  "impressions in the last 90 days, so archives with no impressions are not counted "
                  "here and the real share may be higher — verify in Search Console (Indexing > Pages).")
        impact, confidence = 4, "Likely"
    c.add(key="tag-archive-bloat", module="Indexability", title=title, impact=impact, effort=1,
          source=source, confidence=confidence, detail=detail,
          fix="Noindex tag and category archives (WordPress / SEO plugin: Taxonomies → Tags and Categories → Show in search results: No), remove them from the sitemap, and disable tag/category feeds. Keep the real posts and pages indexed.",
          pages=archives,
          evidence={"indexed_total": total, "archive_urls": len(archives), "content_urls": content,
                    "archive_share": round(share, 3), "source": source, "top_archives": archives[:TOP_ARCHIVES]})
