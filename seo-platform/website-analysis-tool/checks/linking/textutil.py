"""Stored-HTML text extraction for the linking engine.

Reads data already stored from a finished crawl: ``PageHtml.html`` is
zlib-compressed raw HTML (same decoding as ``api/spider.py``), run through
the existing ``crawler.extract.visible_text`` helper (chrome stripped).
No fetch, no network. If a page has no stored HTML, the caller falls
back to title + H1 + headings + meta description and records that.
"""
import re
import zlib

from selectolax.parser import HTMLParser

from crawler import extract

_TAG_STRIP = re.compile(r"<[^>]+>")


def decompress_html(blob):
    """Decode a stored PageHtml blob to an HTML string."""
    if blob is None:
        return ""
    if isinstance(blob, str):
        return blob
    try:
        return zlib.decompress(blob).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - stored blob may already be plain
        try:
            return bytes(blob).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""


def visible_text_from_html(html):
    """Visible text with nav/header/footer stripped (existing helper)."""
    if not html:
        return ""
    try:
        return extract.visible_text(lambda: HTMLParser(html), drop_chrome=True)
    except Exception:  # noqa: BLE001 - fall back to a plain tag strip
        text = _TAG_STRIP.sub(" ", html)
        return re.sub(r"\s+", " ", text).strip()


def page_text(page_url, html_by_url):
    """(text, source) for one URL. Source is "stored_html" when PageHtml
    existed and yielded text, else "metadata_only"."""
    blob = (html_by_url or {}).get(page_url)
    if blob is not None:
        text = visible_text_from_html(decompress_html(blob))
        if text:
            return text, "stored_html"
    return "", "metadata_only"
