"""Content extraction for a WordPress-to-custom migration export. New file;
no existing file is touched.

Reads the HTML a finished crawl already stored (PageHtml, zlib-compressed)
and turns each internal HTML page into one Markdown file with YAML
frontmatter, plus an index.csv and one zip. Read-only on the crawl, no
re-crawl, no fetch, no network, no AI key, no new dependency: parsing is
selectolax, already in requirements.txt. Everything is deterministic:
the same stored HTML always produces the same files.

How the main content is chosen (readability-style heuristics, in order):
  1. A known content container (WordPress ``.entry-content`` /
     ``.post-content`` / ``.page-content`` / ``.site-content`` and the
     generic ``.content-area`` / ``.main-content`` / ``.article-body`` /
     ``.post-body``), or an ``<article>``, ``<main>`` or ``[role=main]``
     element with at least 20 characters of text. The candidate with the
     highest text-density score wins.
  2. Otherwise the ``<div>`` / ``<section>`` with the highest
     text-density score (at least 50 characters).
  3. Otherwise the whole ``<body>``.
Text-density score is ``text_chars - 2 * link_chars``: a block that is
mostly links (navigation, link lists) scores low even when it is long,
so menus and footer link farms never win over the article body.

Boilerplate is stripped before scoring: ``script``, ``style``,
``noscript``, ``template``, ``svg``, ``form``, ``iframe`` and friends,
plus class/id boilerplate (sidebar, widgets, comments, related posts,
share buttons, newsletter, cookie notices, ads, popups). ``nav`` /
``header`` / ``footer`` / ``aside`` and the banner/contentinfo roles
are stripped everywhere EXCEPT inside an article, main or known
content container, so an article's own entry header (which holds its
H1) is kept.

Markdown conversion keeps headings (H1-H6), paragraphs, lists
(including nested), blockquotes, fenced code blocks, tables, images
as ``![alt](src)`` and links as ``[text](href)``. Relative image and
link URLs are resolved against the page URL, so the files stay usable
outside the crawl. Inline ``data:`` images are dropped (they would
bloat the files with base64).
"""
import csv
import io
import re
import unicodedata
import zipfile
import zlib
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from selectolax.parser import HTMLParser
from sqlalchemy import select

from db.models import Crawl, INTERNAL_PAGE_SOURCES, Page, PageHtml

INDEX_COLUMNS = ["url", "file", "title", "word_count", "status", "reason"]

# WordPress + generic content containers, matched as whole class/id tokens.
KNOWN_CONTENT_CLASSES = {
    "entry-content", "post-content", "page-content", "site-content",
    "content-area", "main-content", "article-body", "post-body",
    "entry", "hentry",
}

# Never content: removed from the whole tree before scoring.
ALWAYS_STRIP = ("script,style,noscript,template,svg,form,iframe,object,"
                "embed,button,input,select,textarea,label,video,audio,"
                "canvas,map")

# Page chrome: removed everywhere except inside a protected container
# (article / main / [role=main] / known content class).
CHROME_SELECTOR = ("nav,header,footer,aside,[role=banner],"
                   "[role=contentinfo],[role=navigation],[role=complementary]")

# Class/id boilerplate, matched as whole whitespace-separated tokens
# (so "related-services" does NOT match "related-posts").
STRIP_CLASS_EXACT = {
    "sidebar", "widget", "widget-area", "comments", "comments-area",
    "comment-form", "related-posts", "share-buttons", "social-share",
    "newsletter", "newsletter-form", "breadcrumb", "breadcrumbs",
    "pagination", "site-header", "site-footer", "masthead", "colophon",
    "skip-link", "screen-reader-text", "author-box", "post-navigation",
    "page-links", "sharedaddy", "sd-sharing", "jp-relatedposts",
    "yarpp-related",
}
STRIP_CLASS_PREFIXES = ("ad-", "ads-", "cookie-", "popup-", "modal-")

BLOCK_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol",
              "blockquote", "pre", "table", "hr", "div", "section",
              "article", "main", "figure", "figcaption", "address", "img"}


def decompress_html(blob):
    """Decode a stored PageHtml blob to an HTML string (same rule as
    checks/linking/textutil.py and api/spider.py)."""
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


def _children(node):
    """Child nodes in document order, text nodes included (tag '-text')."""
    out = []
    child = node.child
    while child is not None:
        out.append(child)
        child = child.next
    return out


def _clean_text(text):
    """Collapse whitespace runs to one space, keep edge spaces (the
    caller strips at block level, so words never glue together)."""
    return re.sub(r"\s+", " ", text or "")


def _strip_nodes(root, selector):
    for node in list(root.css(selector)):
        node.decompose()


def _strip_boilerplate_classes(root):
    for node in list(root.css("[class], [id]")):
        tokens = set((node.attributes.get("class") or "").lower().split())
        node_id = (node.attributes.get("id") or "").lower()
        if node_id:
            tokens.add(node_id)
        if any(tok in STRIP_CLASS_EXACT
               or tok.startswith(STRIP_CLASS_PREFIXES) for tok in tokens):
            node.decompose()


def _inside_protected(node):
    """True when an ancestor is article / main / [role=main] / a known
    content container: chrome inside the article itself is kept."""
    ancestor = node.parent
    while ancestor is not None:
        if ancestor.tag in ("article", "main"):
            return True
        if (ancestor.attributes.get("role") or "").lower() == "main":
            return True
        classes = set((ancestor.attributes.get("class") or "").lower().split())
        if classes & KNOWN_CONTENT_CLASSES:
            return True
        ancestor = ancestor.parent
    return False


def _strip_chrome(tree):
    for node in list(tree.css(CHROME_SELECTOR)):
        if not _inside_protected(node):
            node.decompose()


def _score(node):
    """(density score, text chars). Link-heavy blocks score low."""
    text = node.text() or ""
    link_chars = sum(len(a.text() or "") for a in node.css("a"))
    return len(text) - 2 * link_chars, len(text)


def _has_known_class(node):
    tokens = set((node.attributes.get("class") or "").lower().split())
    node_id = (node.attributes.get("id") or "").lower()
    if node_id:
        tokens.add(node_id)
    return bool(tokens & KNOWN_CONTENT_CLASSES)


def _pick_main(tree):
    """(container node, method). Method is one of article / main /
    role-main / known-class / dense-block / body."""
    candidates = list(tree.css("article, main, [role=main]"))
    candidates += [n for n in tree.css("[class], [id]") if _has_known_class(n)]
    seen, ordered = set(), []
    for node in candidates:
        if id(node) not in seen:
            seen.add(id(node))
            ordered.append(node)
    best, best_score, method = None, -1, "body"
    for node in ordered:
        score, chars = _score(node)
        if chars < 20:
            continue
        if score > best_score:
            best, best_score = node, score
            if node.tag == "article":
                method = "article"
            elif node.tag == "main":
                method = "main"
            elif (node.attributes.get("role") or "").lower() == "main":
                method = "role-main"
            else:
                method = "known-class"
    if best is not None:
        return best, method
    for node in tree.css("div, section"):
        score, chars = _score(node)
        if chars < 50:
            continue
        if score > best_score:
            best, best_score, method = node, score, "dense-block"
    if best is not None:
        return best, method
    body = tree.css_first("body")
    return (body if body is not None else tree), "body"


def _resolve_url(page_url, ref):
    ref = (ref or "").strip()
    if not ref:
        return ""
    if ref.startswith(("http://", "https://", "mailto:", "tel:", "#", "data:")):
        return ref
    try:
        return urljoin(page_url, ref)
    except Exception:  # noqa: BLE001 - keep the raw value then
        return ref


def _image_md(node, page_url):
    src = (node.attributes.get("src") or "").strip()
    if not src or src.startswith("data:"):
        return ""
    src = _resolve_url(page_url, src)
    alt = _clean_text(node.attributes.get("alt") or "").strip()
    alt = alt.replace("[", "").replace("]", "")
    return f"![{alt}]({src})"


def _link_md(node, page_url):
    href = (node.attributes.get("href") or "").strip()
    text = _inline(node, page_url)
    if not href or not text:
        return text
    return f"[{text}]({_resolve_url(page_url, href)})"


def _inline(node, page_url):
    """Inline Markdown for a node: text, links, emphasis, images."""
    parts = []
    for child in _children(node):
        tag = child.tag
        if tag == "-text":
            parts.append(_clean_text(child.text()))
        elif tag == "a":
            parts.append(_link_md(child, page_url))
        elif tag in ("strong", "b"):
            text = _inline(child, page_url)
            parts.append(f"**{text}**" if text else "")
        elif tag in ("em", "i"):
            text = _inline(child, page_url)
            parts.append(f"*{text}*" if text else "")
        elif tag in ("del", "s"):
            text = _inline(child, page_url)
            parts.append(f"~~{text}~~" if text else "")
        elif tag == "code":
            text = _clean_text(child.text()).strip()
            parts.append(f"`{text}`" if text else "")
        elif tag == "img":
            parts.append(_image_md(child, page_url))
        elif tag == "br":
            parts.append("\n")
        elif tag in ("script", "style", "noscript", "template", "svg",
                     "button", "input", "select", "textarea", "label"):
            continue
        else:
            parts.append(_inline(child, page_url))
    return re.sub(r"[ \t]+", " ", "".join(parts)).strip()


def _list_lines(node, page_url, depth):
    """One Markdown line per <li>; nested lists follow indented."""
    lines = []
    items = [c for c in _children(node) if c.tag == "li"]
    for index, item in enumerate(items):
        prefix = "- " if node.tag == "ul" else f"{index + 1}. "
        indent = "  " * depth
        inline_parts, nested = [], []
        for child in _children(item):
            if child.tag in ("ul", "ol"):
                nested.append(child)
            elif child.tag == "-text":
                inline_parts.append(_clean_text(child.text()))
            else:
                inline_parts.append(_inline(child, page_url))
        head = re.sub(r"\s+", " ", "".join(inline_parts)).strip()
        lines.append(f"{indent}{prefix}{head}" if head else f"{indent}{prefix}".rstrip())
        for sub in nested:
            lines.extend(_list_lines(sub, page_url, depth + 1))
    return lines


def _table_md(node, page_url):
    rows = []
    for tr in node.css("tr"):
        cells = [c for c in _children(tr) if c.tag in ("td", "th")]
        if cells:
            rows.append([_inline(c, page_url).strip().replace("|", "\\|")
                         for c in cells])
    rows = [row for row in rows if any(cell for cell in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    if width <= 1:  # layout table: render cells as plain paragraphs
        return "\n\n".join(cell for row in rows for cell in row if cell)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(rows[0]) + " |",
             "| " + " | ".join("---" for _ in rows[0]) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _block(node, page_url):
    tag = node.tag
    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        text = _inline(node, page_url)
        return ("#" * int(tag[1])) + " " + text if text else ""
    if tag == "p":
        return _inline(node, page_url)
    if tag in ("ul", "ol"):
        return "\n".join(_list_lines(node, page_url, 0))
    if tag == "blockquote":
        inner = "\n\n".join(_blocks(node, page_url))
        return "\n".join("> " + line for line in inner.split("\n")) if inner else ""
    if tag == "pre":
        code = (node.text() or "").strip("\n")
        return f"```\n{code}\n```" if code.strip() else ""
    if tag == "table":
        return _table_md(node, page_url)
    if tag == "hr":
        return "---"
    if tag == "img":
        return _image_md(node, page_url)
    if tag == "figcaption":
        text = _inline(node, page_url)
        return f"*{text}*" if text else ""
    if tag in ("div", "section", "article", "main", "figure", "address",
               "html", "body"):
        return "\n\n".join(_blocks(node, page_url))
    children = _children(node)
    if any(c.tag in BLOCK_TAGS for c in children):
        return "\n\n".join(_blocks(node, page_url))
    return _inline(node, page_url)


def _blocks(node, page_url):
    out = []
    for child in _children(node):
        if child.tag == "-text":
            text = _clean_text(child.text()).strip()
            if text:
                out.append(text)
            continue
        block = _block(child, page_url)
        if block and block.strip():
            out.append(block)
    return out


def extract_page_markdown(html, page_url):
    """Main content of one stored HTML page as Markdown.

    Returns {"markdown", "word_count", "method"}; word_count is 0 when
    the page has no extractable text.
    """
    if not html:
        return {"markdown": "", "word_count": 0, "method": "empty"}
    tree = HTMLParser(html)
    _strip_nodes(tree, ALWAYS_STRIP)
    _strip_boilerplate_classes(tree)
    _strip_chrome(tree)
    container, method = _pick_main(tree)
    markdown = "\n\n".join(_blocks(container, page_url))
    return {"markdown": markdown, "word_count": len(markdown.split()),
            "method": method}


def slug_from_url(url):
    """URL path as a filename-safe slug; the homepage becomes "index"."""
    path = unquote(urlsplit(url).path or "").strip("/")
    for suffix in (".html", ".htm", ".php", ".aspx"):
        if path.lower().endswith(suffix):
            path = path[:-len(suffix)]
            break
    if not path:
        return "index"
    slug = "-".join(seg for seg in path.split("/") if seg)
    slug = unicodedata.normalize("NFKD", slug).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    if len(slug) > 80:
        cut = slug[:80]
        slug = cut.rsplit("-", 1)[0] if "-" in cut[20:] else cut
        slug = slug.strip("-")
    return slug or "page"


def filename_for(url, used):
    """(filename, slug) for a page URL; collisions get -2, -3, ..."""
    slug = slug_from_url(url)
    name = f"{slug}.md"
    if name.lower() in used:
        index = 2
        while f"{slug}-{index}.md".lower() in used:
            index += 1
        name = f"{slug}-{index}.md"
    used.add(name.lower())
    return name, slug


def _yaml_str(value):
    """One double-quoted YAML scalar; None becomes an empty string."""
    if value is None:
        return '""'
    text = re.sub(r"\s+", " ", str(value)).strip()
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _frontmatter(url, slug, title, meta_description, h1, canonical,
                 crawled_at, word_count, status):
    return "\n".join([
        "---",
        f"url: {_yaml_str(url)}",
        f"slug: {_yaml_str(slug)}",
        f"title: {_yaml_str(title)}",
        f"meta_description: {_yaml_str(meta_description)}",
        f"h1: {_yaml_str(h1)}",
        f"canonical: {_yaml_str(canonical)}",
        f"crawled_at: {_yaml_str(crawled_at)}",
        f"word_count: {word_count}",
        f"status: {status}",
        "---",
    ])


def _csv_safe(value):
    """Neutralise CSV formula injection (same rule as the spider export)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def write_content_export(session, crawl_id, outdir):
    """Write one .md per internal page of a finished crawl, plus
    index.csv and a zip of all of it. Read-only on the crawl.

    Returns {"exported", "skipped", "total", "files", "zip", "rows"}.
    Skipped pages (non-200, non-HTML, no stored HTML, empty content)
    get no .md file but are listed in index.csv with a reason.
    """
    crawl = session.get(Crawl, crawl_id)
    if crawl is None:
        raise ValueError(f"no crawl with id {crawl_id}")
    pages = list(session.scalars(
        select(Page).where(Page.crawl_id == crawl_id,
                           Page.source.in_(INTERNAL_PAGE_SOURCES))
        .order_by(Page.url)))
    html_by_url = dict(session.execute(
        select(PageHtml.url, PageHtml.html)
        .where(PageHtml.crawl_id == crawl_id)).all())
    stamp = getattr(crawl, "finished_at", None) or getattr(crawl, "started_at", None)
    crawled_at = stamp.isoformat() if stamp is not None else ""

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    used, rows, files = set(), [], {}
    exported = skipped = 0
    for page in pages:
        status = page.status or 0
        # A skipped page is listed under the URL that was crawled. Using
        # final_url here listed a 301 (/old-offers/ -> /services/) under
        # its destination, so the index showed /services/ twice: once
        # "skipped" with no title and once exported.
        url = (page.final_url or page.url) if status == 200 else page.url
        row = {"url": url, "file": "", "title": page.title or "",
               "word_count": 0, "status": "skipped", "reason": ""}
        if 300 <= status < 400:
            row["reason"] = "redirect"
        elif status != 200:
            row["reason"] = "non_200"
        elif page.content_type and "html" not in page.content_type.lower():
            row["reason"] = "non_html"
        else:
            blob = html_by_url.get(page.url)
            if blob is None and url != page.url:
                blob = html_by_url.get(url)
            if blob is None:
                row["reason"] = "no_stored_html"
            else:
                result = extract_page_markdown(decompress_html(blob), url)
                if result["word_count"] == 0:
                    row["reason"] = "empty_content"
                else:
                    filename, slug = filename_for(url, used)
                    h1 = (page.h1 or [None])[0] or ""
                    frontmatter = _frontmatter(
                        url, slug, page.title or "",
                        page.meta_description or "", h1,
                        page.canonical or "", crawled_at,
                        result["word_count"], page.status)
                    path = out / filename
                    path.write_text(frontmatter + "\n\n" + result["markdown"] + "\n",
                                    encoding="utf-8")
                    files[filename] = path
                    row.update({"file": filename,
                                "word_count": result["word_count"],
                                "status": "exported"})
                    exported += 1
                    rows.append(row)
                    continue
        skipped += 1
        rows.append(row)

    index_path = out / "index.csv"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(INDEX_COLUMNS)
    for row in rows:
        writer.writerow([_csv_safe(row[c]) if isinstance(row[c], str) else row[c]
                         for c in INDEX_COLUMNS])
    index_path.write_text(buffer.getvalue(), encoding="utf-8")

    zip_path = out / f"content-export-crawl-{crawl_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename in sorted(files):
            archive.write(files[filename], arcname=filename)
        archive.write(index_path, arcname="index.csv")
    files["index.csv"] = index_path
    files["zip"] = zip_path
    return {"exported": exported, "skipped": skipped, "total": len(pages),
            "files": files, "zip": zip_path, "rows": rows}
