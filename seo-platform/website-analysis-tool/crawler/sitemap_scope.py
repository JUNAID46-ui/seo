"""Sitemap scope "posts_pages": crawl only post and page URLs from the sitemap.

Tags, categories, authors, date archives, pagination, feeds, products and
other custom post types are left out. Two filters work together:

1. Child sitemaps. In a sitemap index the SEO plugins name each child by
   content type, so only the post and page children are read:
     Yoast, Rank Math, AIOSEO, SEOPress: post-sitemap.xml, page-sitemap.xml
       (also post-sitemap2.xml, ...)
     WordPress core: wp-sitemap-posts-post-1.xml, wp-sitemap-posts-page-1.xml
   An index with no post/page child (not WordPress) is read in full, minus
   children that are clearly taxonomy or author sitemaps.
2. URLs. Every URL is checked against archive path patterns (/tag/,
   /category/, /author/, /page/2/, /feed/ ...), so a plain sitemap.xml
   without an index is filtered too.
"""
import re
from urllib.parse import urlsplit

POSTS_PAGES = "posts_pages"

# post-sitemap.xml, page-sitemap.xml, post-sitemap2.xml, page-sitemap-1.xml,
# posts-sitemap.xml, pages-sitemap.xml, and WordPress core's
# wp-sitemap-posts-post-1.xml / wp-sitemap-posts-page-1.xml.
_POST_PAGE_FILE = re.compile(
    r"(?:^|/)(?:(?:posts?|pages?)[-_]sitemap[-_]?\d*|wp-sitemap-posts-(?:post|page)-\d+)\.xml(?:\.gz)?$", re.I)

# Children that are never posts or pages.
_ARCHIVE_FILE = re.compile(
    r"(?:^|/)(?:(?:post_tag|tag|tags|category|categories|product_cat|product_tag|author|authors|"
    r"user|users|local|news|video|image|archive)[-_]sitemap[-_]?\d*|"
    r"wp-sitemap-(?:taxonomies|users)-[^/]*)\.xml(?:\.gz)?$", re.I)

# Archive and utility paths inside any sitemap.
_ARCHIVE_PATH = re.compile(
    r"/(?:tag|tags|category|categories|author|authors|product-category|product-tag|"
    r"feed|attachment|wp-json|wp-content|wp-admin)(?:/|$)"
    r"|/page/\d+/?$"
    r"|/(?:19|20)\d{2}/(?:\d{2}/)?(?:\d{2}/)?$", re.I)


def is_post_page_sitemap(url: str) -> bool:
    return bool(_POST_PAGE_FILE.search(urlsplit(url).path))


def is_archive_sitemap(url: str) -> bool:
    return bool(_ARCHIVE_FILE.search(urlsplit(url).path))


def pick_children(children: list[str]) -> list[str]:
    """Which child sitemaps of an index to read."""
    post_page = [c for c in children if is_post_page_sitemap(c)]
    if post_page:
        return post_page
    return [c for c in children if not is_archive_sitemap(c)]


def is_archive_url(url: str) -> bool:
    """True for tag, category, author, date, pagination and feed URLs."""
    parts = urlsplit(url)
    if parts.query and re.search(r"(?:^|&)(?:cat|tag|author|feed|paged|s|m)=", parts.query, re.I):
        return True
    return bool(_ARCHIVE_PATH.search(parts.path or "/"))
