"""HTML parsing helpers: URL normalisation, page extraction, SimHash, CMS detection."""
import hashlib
import json
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from selectolax.parser import HTMLParser

from crawler import extract

TRACKING = re.compile(r"^(utm_\w+|gclid|fbclid|msclkid|mc_cid|mc_eid|_ga|ref)$", re.I)
NON_HTML = re.compile(r"\.(pdf|jpe?g|png|gif|webp|avif|svg|ico|css|js|mjs|json|xml|txt|zip|rar|gz|mp4|webm|mp3|wav|woff2?|ttf|eot|docx?|xlsx?|pptx?|csv)$", re.I)
WORD = re.compile(r"\w+", re.U)


def bare_host(host: str) -> str:
    host = (host or "").lower()
    host = host[4:] if host.startswith("www.") else host
    if host.startswith("["):  # IPv6 literal, e.g. "[::1]:8080" from a netloc
        return host
    if ":" in host:  # host:port, as passed from api/main.py (netloc)
        h, _, port = host.rpartition(":")
        if h and ":" not in h and port.isdigit():
            return f"{extract._idna(h)}:{port}"
        return host
    return extract._idna(host)


def normalize(href: str, base: str) -> str | None:
    try:
        u = urlsplit(urljoin(base, (href or "").strip()))
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.netloc:
        return None
    # Host is punycoded and the path percent-encoded the way httpx does
    # it for a fetched URL, so the same logical URL is one string
    # whether it came from a link in the HTML or from a redirect.
    query = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunsplit((u.scheme, extract.canon_netloc(u), extract.canon_path(u.path), query, ""))


# ---------- SimHash (64 bit, word 3-shingles) ----------
def _fnv64(s: str) -> int:
    h = 0xCBF29CE484222325
    for ch in s:
        h ^= ord(ch)
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def simhash(words: list[str]) -> str | None:
    if len(words) < 3:
        return None
    v = [0] * 64
    for i in range(len(words) - 2):
        h = _fnv64(f"{words[i]} {words[i + 1]} {words[i + 2]}")
        for b in range(64):
            v[b] += 1 if (h >> b) & 1 else -1
    out = 0
    for b in range(64):
        if v[b] > 0:
            out |= 1 << b
    return f"{out:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _struct_sig(tree: HTMLParser) -> str:
    parts = []
    body = tree.body
    if body is None:
        return ""
    kids = [n for n in body.iter() if n.tag != "-text"][:12]
    for el in kids:
        cls = ".".join([c for c in (el.attributes.get("class") or "").split() if not re.search(r"\d{3,}", c)][:3])
        parts.append(f"{el.tag}.{cls}")
        parts.extend(f" {c.tag}" for c in [c for c in el.iter() if c.tag != "-text"][:6])
    return hashlib.md5("|".join(parts).encode()).hexdigest()[:10]


def _walk_schema(d, out: list):
    if isinstance(d, list):
        for x in d:
            _walk_schema(x, out)
    elif isinstance(d, dict):
        t = d.get("@type")
        if t:
            out.extend(t if isinstance(t, list) else [t])
        if "@graph" in d:
            _walk_schema(d["@graph"], out)


ZONE_ROLE = {"navigation": "nav", "banner": "header", "contentinfo": "footer", "complementary": "aside"}


def link_zone(node) -> str:
    """Where a link sits on the page: nav, header, footer, aside or main content."""
    n = node.parent
    while n is not None and n.tag not in ("body", "html"):
        if n.tag in ("nav", "header", "footer", "aside"):
            return n.tag
        role = (n.attributes.get("role") or "").lower()
        if role in ZONE_ROLE:
            return ZONE_ROLE[role]
        hook = f"{n.attributes.get('class') or ''} {n.attributes.get('id') or ''}".lower()
        if re.search(r"\b(menu|navbar|nav|navigation|main-menu)\b", hook):
            return "nav"
        if re.search(r"\bfooter\b", hook):
            return "footer"
        if re.search(r"\b(header|masthead|topbar)\b", hook):
            return "header"
        if re.search(r"\b(sidebar|widget)\b", hook):
            return "aside"
        n = n.parent
    return "main"


def tech_hints(html: str) -> dict:
    """Signals that explain why content may only appear after JavaScript."""
    fw = None
    for pattern, name in [(r"__NEXT_DATA__", "Next.js"), (r"__NUXT__|data-n-head", "Nuxt"), (r"ng-version=", "Angular"),
                          (r"data-reactroot|react-dom|/static/js/main\.[a-f0-9]+\.js", "React"), (r"data-v-app|vue(\.runtime)?(\.global)?(\.prod)?\.js", "Vue"),
                          (r"elementor", "Elementor"), (r"wp-content", "WordPress")]:
        if re.search(pattern, html, re.I):
            fw = name
            break
    empty_root = re.search(r'<div[^>]+id="(root|app|__next|__nuxt|svelte)"[^>]*>\s*</div>', html, re.I)
    return {"framework": fw, "empty_root": empty_root.group(1) if empty_root else None,
            "scripts": len(re.findall(r"<script\b", html, re.I))}


def parse_page(html: str, url: str) -> dict:
    tree = HTMLParser(html)
    attr = lambda n, a: (n.attributes.get(a) or "") if n else ""
    head_title = tree.css("head title")
    levels = [int(n.tag[1]) for n in extract.heading_nodes(tree)]
    schema: list = []
    for s in tree.css('script[type="application/ld+json"]'):
        try:
            _walk_schema(json.loads(s.text() or ""), schema)
        except (json.JSONDecodeError, ValueError):
            schema.append("INVALID_JSON")
    links = []
    for a in tree.css("a[href]"):
        href = attr(a, "href")
        if re.match(r"^(mailto|tel|javascript|data):", href, re.I) or href.startswith("#"):
            continue
        to = normalize(href, url)
        if not to:
            continue
        img = a.css_first("img")
        anchor = (re.sub(r"\s+", " ", a.text()).strip() or attr(a, "aria-label") or attr(img, "alt"))[:150]
        links.append({"to": to, "anchor": anchor, "nofollow": "nofollow" in attr(a, "rel").lower(), "zone": link_zone(a)})
    images = [{
        "src": normalize(attr(i, "src") or attr(i, "data-src"), url) or "",
        "alt": (i.attributes.get("alt") or "") if "alt" in i.attributes else None,  # alt="" is a valid decorative image
        "w": attr(i, "width") or None, "h": attr(i, "height") or None, "loading": attr(i, "loading") or None,
    } for i in tree.css("img")[:150]]
    canon = tree.css('link[rel="canonical"]')
    robots = " ".join(attr(m, "content") for m in tree.css('meta[name="robots"], meta[name="googlebot"]')).strip()
    desc = tree.css_first('meta[name="description"]')

    full_text = extract.visible_text(lambda: HTMLParser(html), drop_chrome=False)
    # Text for leak / placeholder flags: the same visible text, but code
    # samples stripped, so a shortcode or lorem block shown as documentation
    # is not flagged as live on the page. Attributes are never in .text(),
    # so marker words in alt / title / data attributes never match either.
    flag_text = extract.visible_text(lambda: HTMLParser(html), drop_chrome=False, drop_code=True)

    # Article dates land in the existing og JSON column (no new column,
    # no migration): open_graph reads the article:* meta tags, and
    # article_dates fills any gap from JSON-LD / <time datetime>.
    # Meta wins: setdefault only fills keys the meta did not supply.
    og = extract.open_graph(tree)
    for k, v in extract.article_dates(tree).items():
        og.setdefault(k, v)
    text_tree = HTMLParser(html)
    for n in text_tree.css("script,style,noscript,template,svg,nav,header,footer"):
        n.decompose()
    text = re.sub(r"\s+", " ", text_tree.body.text(separator=" ") if text_tree.body else "").strip().lower()
    words = WORD.findall(text)
    return {
        "title": head_title[0].text().strip() if head_title else "",
        "meta_description": attr(desc, "content").strip(),
        "h1": [re.sub(r"\s+", " ", n.text()).strip() for n in tree.css("h1")],
        "headings": {"levels": levels[:80], "skip": any(levels[i] - levels[i - 1] > 1 for i in range(1, len(levels)))},
        "canonical": normalize(attr(canon[0], "href"), url) if canon else None,
        "meta_robots": robots,
        "lang": attr(tree.css_first("html"), "lang"),
        "hreflang": [{"lang": attr(n, "hreflang"), "href": normalize(attr(n, "href"), url)} for n in tree.css('link[rel="alternate"][hreflang]')],
        "schema_types": sorted(set(schema)),
        "links": links,
        "images": images,
        "word_count": len(words),
        "content_hash": hashlib.sha1(text.encode()).hexdigest() if words else None,
        "simhash": simhash(words),
        "struct_sig": _struct_sig(tree),
        "tech": tech_hints(html),
        "og": og,
        "heads": extract.headings(tree),
        "footers": extract.footers(tree),
        "hidden_blocks": extract.hidden_blocks(tree),
        "flags": extract.text_flags(flag_text) + extract.repeated_block_flags(text_tree) + extract.content_block_flags(text_tree),
        "res": extract.resources(tree, url, html),
        "nap": {**extract.nap(full_text, tree), "schema": extract.schema_info(tree), "reviews": extract.reviews(tree),
                # P3-04 (round 31): review-schema provenance for the
                # schema-review check. reviews_json_ld is True when any
                # Review @type exists in JSON-LD, top-level or nested
                # (see extract.json_ld_has_review); reviews_visible is
                # True when the visible text shows a review count or
                # star rating with no markup behind it. Both ride the
                # existing nap JSON column: no new column, no migration.
                "reviews_json_ld": extract.json_ld_has_review(tree),
                "reviews_visible": extract.review_text_signal(text)},
    }


def detect_cms(html: str, headers) -> str:
    checks = [(r"wp-content|wp-includes", "WordPress"), (r"cdn\.shopify\.com|Shopify\.theme", "Shopify"),
              (r"static\.wixstatic\.com|wix\.com", "Wix"), (r"webflow", "Webflow"), (r"squarespace", "Squarespace"),
              (r"__NEXT_DATA__|/_next/", "Next.js")]
    for pattern, name in checks:
        if re.search(pattern, html, re.I):
            return name
    return headers.get("x-powered-by") or "Unknown"
