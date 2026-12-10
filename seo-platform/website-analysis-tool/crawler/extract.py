"""Extra page data used by the audit checks and the SEO Spider tabs.

Everything here is deterministic parsing of the HTML. No guessing, no AI.
"""
import json
import re
from collections import Counter
from urllib.parse import parse_qsl, quote, urljoin, urlsplit, urlunsplit

try:  # httpx normalises IDN hosts with the `idna` package (UTS 46);
    # the stdlib codec disagrees on labels like faß, so prefer it.
    import idna as _idna_pkg
except ImportError:  # pragma: no cover - httpx always brings idna
    _idna_pkg = None


def _idna(host: str) -> str:
    """Host as punycode, or unchanged when it cannot be encoded.

    The same site spelled Unicode (münchen.de) and punycode
    (xn--mnchen-3ya.de) must compare equal, and must match the form
    httpx stores for a fetched URL.
    """
    try:
        if _idna_pkg is not None:
            return _idna_pkg.encode(host).decode("ascii")
        return host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return host


# Characters quote() may leave alone in a path: every printable ASCII
# except space. httpx leaves the same bytes untouched (a bare "%", "+",
# "|", ...), so only non-ASCII and spaces are percent-encoded, and a
# URL that is already in that form is unchanged.
_PATH_SAFE = "".join(chr(c) for c in range(0x21, 0x7F))


def canon_netloc(u) -> str:
    """netloc with a punycode host and the default port dropped, the form
    httpx stores for a fetched URL. Falls back to today's lowercased
    netloc when the port is invalid (an unfetchable URL anyway)."""
    try:
        host = _idna(u.hostname or "")
        port = u.port
        if (u.scheme == "https" and port == 443) or (u.scheme == "http" and port == 80):
            port = None
        auth = ""
        if u.username:
            auth = u.username + (f":{u.password}" if u.password else "") + "@"
        if ":" in host:  # IPv6 literal: hostname drops the brackets
            host = f"[{host}]"
        return auth + host + (f":{port}" if port else "")
    except ValueError:
        return u.netloc.lower()


def canon_path(path: str) -> str:
    """Path percent-encoded the way httpx does it, so /café and
    /caf%C3%A9 (or a literal space and %20) are the same string."""
    return quote(path or "/", safe=_PATH_SAFE)

US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())

# Shortcodes and template tags that leaked into visible text, e.g. [contact-form-7 id="1"], [roa_inquiry_form], {{ name }}, %%title%%
SHORTCODE = re.compile(r"\[(/?[a-z][a-z0-9]*(?:[_-][a-z0-9]+)+)(?:\s[^\]\n]{0,160})?\]")
PLACEHOLDERS = [
    (re.compile(r"\{\{\s*[\w.]+\s*\}\}"), "Template variable"),
    (re.compile(r"\{%\s*\w+"), "Template tag"),
    (re.compile(r"%%[a-z_]+%%"), "SEO plugin variable"),
    (re.compile(r"\blorem ipsum\b", re.I), "Lorem ipsum filler text"),
    # "Loream" is the typo seen live on packboxes.co.uk (mega-menu blocks,
    # audit PB-05: "Loream Ipsum" and bare "Loream"). "Loremipsum" is the
    # same filler with the space dropped.
    (re.compile(r"\bloream\b", re.I), "Lorem ipsum filler text"),
    (re.compile(r"\bloremipsum\b", re.I), "Lorem ipsum filler text"),
    # Generic stand-ins for unfinished copy. These phrases can also appear
    # in prose about design, so the match is shown as evidence and a false
    # positive is easy to dismiss.
    (re.compile(r"\bdummy text\b", re.I), "Placeholder text"),
    (re.compile(r"\bplaceholder text\b", re.I), "Placeholder text"),
    (re.compile(r"\b(your (company|business) name here|insert (text|content) here|sample page)\b", re.I), "Placeholder text"),
    # B-N41 builder sample text (Belle Femme BF-06: "Thank you for using
    # Themify Popup. This is a sample pop up." live on the Contact page).
    # Default copy a page builder or CMS ships with, still showing on a
    # published page. "pop ?up" covers "pop up" and "popup". The edit
    # instruction needs a lookahead so real UI copy such as "Click here
    # to edit your profile" stays quiet.
    (re.compile(r"\bthank you for using themify\b", re.I), "Placeholder text"),
    (re.compile(r"\bsample pop ?up\b", re.I), "Placeholder text"),
    (re.compile(r"\bthis is a sample (pop ?up|text|page|post|heading)\b", re.I), "Placeholder text"),
    (re.compile(r"\bthis is an example page\b", re.I), "Placeholder text"),
    (re.compile(r"\b(click here|double[- ]click) to edit(?!\s+(your|this|that|the|a|an|my)\b)", re.I), "Placeholder text"),
    (re.compile(r"\byour content goes here\b", re.I), "Placeholder text"),
    (re.compile(r"\badd your (heading )?(text|content) here\b", re.I), "Placeholder text"),
    (re.compile(r"\bsample heading\b", re.I), "Placeholder text"),
    (re.compile(r"\breplace this text with your own\b", re.I), "Placeholder text"),
    # Bracketed template placeholders left in published copy, e.g.
    # [Your Company Address], [Company Name], [Insert address here],
    # [TODO: add the address]. The bracket must open with a placeholder
    # word (your/company/insert/todo/lorem/...) so ordinary brackets
    # such as [1], [Updated 2024] or a citation [Smith, 2020] are not
    # flagged. checks/content_integrity.py re-applies the same tight
    # list to these matches on legal pages — keep the two in sync.
    (re.compile(r"\[\s*(?:your|company|business|insert|todo|lorem|placeholder|replace|xxx|tbc)\b[^\]\n]{0,80}\]", re.I), "Template placeholder"),
]

PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b([2-9]\d{2})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})\b")
# UK phone candidates in visible text. The US pattern above mangles UK numbers
# (it still captures the right digits) but misses ones that are too short or
# too long to match its 3-3-4 shape, which are exactly the invalid ones.
# A candidate must start with +44 or a 0 and contain a separator (or +44),
# so bare digit runs such as order numbers are not picked up.
UK_PHONE_CAND = re.compile(r"\+44[\s().-]*\d(?:[\s().-]*\d){8,12}|\b0[1-9](?:[\s().-]*\d){8,12}")
EMAIL_TEXT = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
STREET = r"(?:St|Street|Rd|Road|Ave|Avenue|Blvd|Boulevard|Dr|Drive|Ln|Lane|Way|Trail|Trl|Pkwy|Parkway|Ct|Court|Pl|Place|Hwy|Highway|Cir|Circle)"
ADDRESS = re.compile(r"(\d{1,6}\s+)?((?:[NSEW]\.?\s)?[A-Z][a-z]+(?:\s[A-Z][a-z]+){0,3}\s" + STREET + r")\.?,?\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?),?\s+([A-Z]{2})\s+(\d{5})(?:-\d{4})?")
CITY_STATE_ZIP = re.compile(r"\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)?),?\s+([A-Z]{2})\s+(\d{5})\b")
# UK postcode: outward (area + district) + inward (sector + unit), e.g. B1 1AA, SW1A 1AA.
UK_POSTCODE = re.compile(r"\b([A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2})\b")
# UK street suffixes. A UK address is house number + street + town + postcode:
# "12 High Street, Birmingham B1 1AA". The house number is optional (a
# business park address may start at the street), the postcode is not:
# it is what pins the address and keeps delivery-area mentions out.
UK_STREET = r"(?:Street|Road|Lane|Avenue|Close|Crescent|Drive|Way|Court|Place|Square|Terrace|Gardens?|Grove|Hill|Park|Mews|Rise|Walk|View|Row|Parade|Quay|Embankment|Highway|Boulevard)"
UK_ADDRESS = re.compile(
    r"(\d{1,6}[A-Za-z]?(?:-\d{1,6})?\s+)?"
    r"([A-Z][a-z]+(?:'[A-Za-z]+)?(?:\s+[A-Z][a-z]+(?:'[A-Za-z]+)?){0,3}\s+" + UK_STREET + r")\.?,?\s+"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?),?\s+([A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2})")
# Country / region names that may close an international address
# ("..., Dubai, United Arab Emirates"): the city is the segment
# before them, never the country itself. Only the names the city
# derivation needs to skip, not a full country list.
COUNTRY_NAMES = {"UNITED ARAB EMIRATES", "UAE", "UNITED KINGDOM", "UK",
                 "GREAT BRITAIN", "ENGLAND", "SCOTLAND", "WALES",
                 "NORTHERN IRELAND", "UNITED STATES", "USA", "US",
                 "UNITED STATES OF AMERICA", "CANADA", "AUSTRALIA",
                 "NEW ZEALAND", "IRELAND", "INDIA", "PAKISTAN",
                 "SINGAPORE", "MALAYSIA", "SOUTH AFRICA"}
# International addresses: comma-separated street + area + city with
# no postcode, e.g. "Shop 12, Jumeirah Beach Road, Jumeirah, Dubai"
# or "Shop 5, Bay Square, Business Bay, Dubai". The US pattern needs
# a state + ZIP and the UK pattern needs a postcode, so neither sees
# these. The regex only pins the comma shape — every segment title
# case (or a short acronym such as SLS), 3 to 5 segments — and nap()
# then requires a numbered unit or a street word, so a bare sentence
# with commas never becomes an address. A segment may end in a
# number ("Arabian Ranches 2"); a bare state code plus a ZIP never
# forms a segment, so a US address cannot be swallowed whole.
INTL_UNIT_WORD = r"(?:Shop|Unit|Office|Villa|Suite|Flat|Apartment|Building|Tower|Floor)"
INTL_STREET_WORD = r"(?:Street|Road|Lane|Avenue|Close|Crescent|Drive|Way|Court|Place|Square|Boulevard|Highway|Park|Gardens?|Terrace|Plaza|Centre|Center|Mall|Corniche|Marina)"
INTL_WORD = r"(?:[A-Z][a-z]+|[A-Z]{2,4})"
INTL_SEG = INTL_WORD + r"(?:\s+" + INTL_WORD + r"){0,2}(?:\s+\d{1,3})?"
INTL_ADDRESS = re.compile(
    r"\b(?:(" + INTL_UNIT_WORD + r"\s+\d{1,6}[A-Za-z]?),\s+)?"
    r"((?:\d{1,6}\s+)?" + INTL_SEG + r")"
    r"(?:\s*,\s*" + INTL_SEG + r"){2,3}")
INTL_UNIT_RE = re.compile(r"\b" + INTL_UNIT_WORD + r"\s+\d", re.I)
INTL_STREET_RE = re.compile(r"\b" + INTL_STREET_WORD + r"\b")
ZIP_RUN = re.compile(r"\b\d{5}\b(?:[\s,;|/•·-]+(?:and\s+)?\b\d{5}\b){2,}")
HOURS = re.compile(r"\b(mon(day)?|tue(s|sday)?|wed(nesday)?|thu(rs|rsday)?|fri(day)?|sat(urday)?|sun(day)?)\b[^.\n]{0,40}?\b\d{1,2}(:\d{2})?\s?(am|pm|a\.m\.|p\.m\.)", re.I)
OPEN_24 = re.compile(r"\bopen 24 hours\b|\b24/7\b", re.I)

ANALYTICS = re.compile(r"googletagmanager|google-analytics|gtag/js|facebook\.net|connect\.facebook|hotjar|clarity\.ms|bat\.bing|tiktok", re.I)
HEAVY_THIRD_PARTY = [
    ("reCAPTCHA", re.compile(r"recaptcha", re.I)),
    ("Google Maps", re.compile(r"maps\.googleapis|google\.com/maps|maps\.gstatic", re.I)),
    ("YouTube embed", re.compile(r"youtube\.com/embed|youtube-nocookie", re.I)),
    ("Chat widget", re.compile(r"tawk\.to|intercom|crisp\.chat|livechatinc|zopim|tidio|drift\.com", re.I)),
    ("Review widget", re.compile(r"trustindex|elfsight|birdeye|trustpilot", re.I)),
]

FILENAME_ALT = re.compile(r"(^|[\s_-])(img|dsc|pxl|screenshot|pexels|unsplash|shutterstock|istock|adobestock|whatsapp image)[\s_-]|\.(jpe?g|png|webp|gif|avif)\b|^\d{5,}$|\b[0-9a-f]{12,}\b|[_-]\d{3,4}x\d{3,4}\b", re.I)

# ---------- Version exposure (B-N22) ----------
# A known software name followed by a version number, e.g. "WordPress
# 6.4.1", "jQuery JavaScript Library v3.7.1", "Joomla! 4.4.0". The gap
# between name and number only allows whitespace, "version", "v" and
# separators, so "WordPress) { x = 2.5" in code does not match, and a
# bare name with no number ("WordPress", "version 2 of this guide")
# never matches. The name must not be followed by a letter, so
# "PHPStorm 2024.1" is not read as PHP.
SOFTWARE_VERSION = re.compile(
    r"\b(WordPress|WooCommerce|Elementor|Drupal|Joomla|PHP|jQuery)(?![A-Za-z])"
    r"(?:\s*(?:version|JavaScript\s+Library)?\s*v?[\s:.–—\-/!]*)"
    r"(\d+\.\d+(?:\.\d+){0,2})", re.I)
SOFTWARE_LABELS = {"wordpress": "WordPress", "woocommerce": "WooCommerce", "elementor": "Elementor",
                   "drupal": "Drupal", "joomla": "Joomla", "php": "PHP", "jquery": "jQuery"}
# A ?ver= / ?version= value that looks like a version (major.minor at
# least): a bare ?ver=1 is usually a cache-buster, not a version.
VER_PARAM_RE = re.compile(r"^\d+\.\d+(\.\d+){0,2}$")
VER_PARAMS_CAP = 20  # per page
VERSION_TEXTS_CAP = 10  # per page


def version_texts(tree) -> list[dict]:
    """Version strings in HTML comments and inline scripts.

    Only the matched snippet is kept (an inline script can be huge),
    and only where a known software name is followed by a version
    number. Body text is never read: "version 2 of this guide" in page
    copy is content, not exposure.
    """
    out = []
    root = tree.root
    if root is None:
        return out
    for n in root.traverse():
        if n.tag != "_comment":
            continue
        text = re.sub(r"\s+", " ", (n.html or "")[4:-3]).strip()
        m = SOFTWARE_VERSION.search(text) if text else None
        if m:
            out.append({"where": "HTML comment", "software": SOFTWARE_LABELS[m.group(1).lower()],
                        "version": m.group(2), "text": text[:120]})
        if len(out) >= VERSION_TEXTS_CAP:
            return out
    for s in tree.css("script"):
        if s.attributes.get("src"):
            continue
        text = s.text() or ""
        for m in SOFTWARE_VERSION.finditer(text):
            start = max(0, m.start() - 40)
            out.append({"where": "inline script", "software": SOFTWARE_LABELS[m.group(1).lower()],
                        "version": m.group(2),
                        "text": re.sub(r"\s+", " ", text[start:m.end() + 40]).strip()[:120]})
            if len(out) >= VERSION_TEXTS_CAP:
                return out
    return out


def _ver_params(tree, page_url: str) -> list[dict]:
    """Script and stylesheet URLs carrying a ?ver= / ?version= parameter.

    Only values that look like a version are kept. The URL is resolved
    to absolute, so the check can show exactly which asset exposes it.
    """
    out, seen = [], set()
    for kind, nodes, attr in (("script", tree.css("script[src]"), "src"),
                              ("stylesheet", tree.css('link[rel="stylesheet"]'), "href")):
        for node in nodes:
            raw = (node.attributes.get(attr) or "").strip()
            if not raw or raw.lower().startswith(("data:", "javascript:")):
                continue
            try:
                u = urlsplit(urljoin(page_url, raw))
            except ValueError:
                continue
            for k, v in parse_qsl(u.query, keep_blank_values=True):
                if k.lower() in ("ver", "version") and VER_PARAM_RE.match(v.strip()):
                    url = urlunsplit((u.scheme, canon_netloc(u), canon_path(u.path), u.query, ""))
                    key = (kind, url, v.strip())
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({"type": kind, "url": url, "version": v.strip()})
            if len(out) >= VER_PARAMS_CAP:
                return out
    return out


def zone_of(node) -> str:
    n = node.parent
    while n is not None and n.tag not in ("body", "html"):
        if n.tag in ("nav", "header", "footer", "aside"):
            return n.tag
        role = (n.attributes.get("role") or "").lower()
        if role in ("navigation", "banner", "contentinfo", "complementary"):
            return {"navigation": "nav", "banner": "header", "contentinfo": "footer", "complementary": "aside"}[role]
        hook = f"{n.attributes.get('class') or ''} {n.attributes.get('id') or ''}".lower()
        if re.search(r"\bfooter\b|elementor-location-footer", hook):
            return "footer"
        if re.search(r"\b(header|masthead|topbar)\b|elementor-location-header", hook):
            return "header"
        if re.search(r"\b(menu|navbar|nav|navigation)\b", hook):
            return "nav"
        n = n.parent
    return "main"


def open_graph(tree) -> dict:
    out = {}
    for m in tree.css("meta[property], meta[name]"):
        key = (m.attributes.get("property") or m.attributes.get("name") or "").lower()
        # article:* carries the post dates (published / modified time) that
        # the freshness checks read; product:* carries the WooCommerce
        # price meta (product:price:amount / product:price:currency) the
        # product-price check reads; og:/twitter: are the share data.
        if key.startswith("og:") or key.startswith("twitter:") or key.startswith("article:") or key.startswith("product:") or key == "generator":
            val = (m.attributes.get("content") or "").strip()
            if key == "generator":
                out.setdefault("generator", []).append(val[:120])
            elif key not in out:
                out[key] = val[:300]
    return out


_ARTICLE_TYPES = ("Article", "BlogPosting", "NewsArticle", "WebPage")


def article_dates(tree) -> dict:
    """Publish / modified dates for the page, as article:* meta keys.

    Sources, in the order they are tried (first value per key wins):
    JSON-LD datePublished / dateModified on an Article, BlogPosting,
    NewsArticle or WebPage node, then a visible <time datetime> with
    itemprop datePublished / dateModified or a date-ish class/id
    (published, entry-date, post-date, updated). Only the two keys are
    ever returned, so the caller can merge them into the og dict with
    setdefault and meta (read by open_graph) always wins. A page with
    no date anywhere returns {}.
    """
    out = {}

    def walk(d):
        if isinstance(d, list):
            for x in d:
                walk(x)
        elif isinstance(d, dict):
            t = d.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x in _ARTICLE_TYPES for x in types):
                if "article:published_time" not in out and d.get("datePublished"):
                    out["article:published_time"] = str(d["datePublished"]).strip()[:100]
                if "article:modified_time" not in out and d.get("dateModified"):
                    out["article:modified_time"] = str(d["dateModified"]).strip()[:100]
            for v in d.values():
                if isinstance(v, (dict, list)):
                    walk(v)

    for s in tree.css('script[type="application/ld+json"]'):
        try:
            walk(json.loads(s.text() or ""))
        except (json.JSONDecodeError, ValueError):
            pass
    for node in tree.css("time[datetime]"):
        if "article:published_time" in out and "article:modified_time" in out:
            break
        prop = (node.attributes.get("itemprop") or "").strip()
        hook = f"{node.attributes.get('class') or ''} {node.attributes.get('id') or ''}"
        val = (node.attributes.get("datetime") or "").strip()[:100]
        if not val:
            continue
        # itemprop decides first. Otherwise a "published" hook wins over
        # an "updated" hook: WordPress emits one <time> with both classes
        # when a post was never modified, and that date is the publish date.
        if prop == "datePublished":
            out.setdefault("article:published_time", val)
        elif prop == "dateModified":
            out.setdefault("article:modified_time", val)
        elif re.search(r"(published|entry-date|post-date|date-published)", hook, re.I):
            out.setdefault("article:published_time", val)
        elif re.search(r"(updated|date-modified|modified)", hook, re.I):
            out.setdefault("article:modified_time", val)
    return out


HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

WORD = re.compile(r"\w+", re.U)

# Tags whose text is not visible page copy (visible_text drops the same set).
_NON_VISIBLE = ("script", "style", "noscript", "template", "svg")


def heading_nodes(tree) -> list:
    """Headings in document order (a CSS group selector returns them grouped by tag)."""
    body = tree.body or tree.root
    return [n for n in body.traverse() if n.tag in HEADING_TAGS] if body else []


def headings(tree) -> list[dict]:
    """Headings in document order. Each entry also carries "w": the number
    of words of visible main-zone text that precede the heading in the
    document, so a check can tell how deep in the page an H1 sits. Chrome
    words (nav/header/footer/aside, e.g. a mega menu) do not count: a menu
    sits before the H1 on nearly every page, so counting it would flag
    pages whose H1 is first in the real content. One document-order walk
    counts each text node once -- text(deep=False) returns only an
    element's own direct text, so a parent never double-counts its
    children, and a heading's own words are counted after its snapshot.
    """
    body = tree.body or tree.root
    if not body:
        return []
    out = []
    words = 0
    for n in body.traverse():
        if n.tag in HEADING_TAGS and len(out) < 80:
            out.append({"l": int(n.tag[1]), "t": re.sub(r"\s+", " ", n.text()).strip()[:140], "z": zone_of(n), "w": words,
                        "hidden": _hidden_how(n)})  # B-N26: hidden popup headings (JR-07) carry their hiding mechanism, None when visible
        if n.tag in _NON_VISIBLE or zone_of(n) != "main":
            continue
        words += len(WORD.findall(n.text(deep=False) or ""))
    return out


def visible_text(html_tree_factory, drop_chrome: bool, drop_code: bool = False) -> str:
    t = html_tree_factory()
    # Code samples are documentation, not live copy: a shortcode or lorem
    # block shown inside <code>/<pre> is not a leak.
    for n in t.css("script,style,noscript,template,svg" + (",nav,header,footer" if drop_chrome else "") + (",code,pre" if drop_code else "")):
        n.decompose()
    return re.sub(r"\s+", " ", t.body.text(separator=" ") if t.body else "").strip()


def text_flags(full_text: str) -> list[dict]:
    flags = []
    for m in SHORTCODE.finditer(full_text):
        flags.append({"kind": "Shortcode printed as text", "match": m.group(0)[:120]})
    for rx, kind in PLACEHOLDERS:
        # Every distinct match, not just the first: a page can carry
        # several placeholders at once ([Insert ...] and [TODO] on the
        # same legal page), and each one belongs in the evidence. The
        # dedupe below and the cap of 10 keep this bounded, as with
        # shortcodes above.
        for m in rx.finditer(full_text):
            flags.append({"kind": kind, "match": m.group(0)[:120]})
    seen, out = set(), []
    for f in flags:
        if f["match"] not in seen:
            seen.add(f["match"])
            out.append(f)
    return out[:10]


# Repeated content blocks (B-N51 + B-N53, audits SD-14 and AM-04): the
# same sentence or paragraph twice or more in the main-zone text of one
# page. A repeat only counts when it is long enough to be real copy:
# at least 8 words and at least 40 characters once normalised
# (lowercase, punctuation and whitespace collapsed), so short repeated
# labels such as "Read more" or "Call us today" never flag. Chrome
# never reaches this function: parse.py passes the tree with nav /
# header / footer already decomposed, so a sentence repeated only in
# the header, nav or footer is not a block.
#
# Sentences are read per copy-bearing block element (p, li, headings,
# ...), never from the flat page text: flat text runs a heading straight
# into the sentence that follows it ("Latest Work We create bespoke
# designs..."), so the same intro sentence after two different headings
# — the AM-04 shape — would never match. A block nested inside another
# copy block (a p inside a blockquote or li) is skipped: its text is
# already in the ancestor's segment, and counting it twice would invent
# a repeat. Copy sitting directly in a div or section, with no p or li
# around it, is not seen here — a false negative, the safe direction.
# Consecutive repeated sentences are merged into one block (a repeated
# paragraph is one block, not one flag per sentence); the block's count
# is the number of times the whole block occurs as a consecutive run,
# so a block is only reported when it really repeats. At most 3 blocks
# per page, in document order.
REPEAT_MIN_WORDS = 8
REPEAT_MIN_CHARS = 40
REPEAT_BLOCKS_CAP = 3
REPEAT_MATCH_CHARS = 200
REPEATED_BLOCK_KIND = "Repeated content block"
# One flag per distinct repeatable sentence, for cross-page comparison
# (B-N33). Capped per page so long pages do not bloat stored flags.
SHARED_BLOCK_KIND = "Content block"
SHARED_BLOCKS_CAP = 20

_COPY_BLOCK_TAGS = ("p", "li", "h1", "h2", "h3", "h4", "h5", "h6",
                    "blockquote", "figcaption", "td", "th", "dd", "dt")
_SENT_END = re.compile(r"(?<=[.!?])\s+")
_NORM_NONWORD = re.compile(r"[^a-z0-9]+")


def _norm_sentence(s: str) -> str:
    """Lowercase, punctuation to spaces, one space each."""
    return _NORM_NONWORD.sub(" ", (s or "").lower()).strip()


def _is_repeatable(norm: str) -> bool:
    return len(norm) >= REPEAT_MIN_CHARS and len(norm.split()) >= REPEAT_MIN_WORDS


def _run_occurrences(sentences: list[str], start: int, size: int) -> int:
    """Times the normalised sentence run sentences[start:start+size]
    occurs as a consecutive run in the page's sentences."""
    block = sentences[start:start + size]
    return sum(1 for i in range(len(sentences) - size + 1)
               if sentences[i:i + size] == block)


def _copy_segments(tree) -> list[str]:
    """Text of each copy-bearing block element, in document order."""
    body = tree.body or tree.root
    if not body:
        return []
    out: list[str] = []
    for n in body.traverse():
        if n.tag not in _COPY_BLOCK_TAGS or n.tag in _NON_VISIBLE:
            continue
        # Skip a block nested in another copy block: its text is
        # already in the ancestor's segment.
        a = n.parent
        nested = False
        while a is not None and a.tag not in ("body", "html"):
            if a.tag in _COPY_BLOCK_TAGS:
                nested = True
                break
            a = a.parent
        if nested:
            continue
        t = re.sub(r"\s+", " ", n.text(separator=" ") or "").strip()
        if t:
            out.append(t)
    return out


def repeated_block_flags(tree) -> list[dict]:
    """Repeated-sentence signatures in main-zone text, as flags.

    Takes the tree with chrome already decomposed (parse.py: text_tree).
    Each flag is {"kind": "Repeated content block", "match": <text as
    written, truncated>, "count": <times the block occurs>}. The check
    in checks/content_integrity.py reads these flags; site_quality's
    content-leak check excludes this kind (a repeated block is not a
    leak). Two occurrences at different positions in the text are the
    signal — the segments carry no section boundaries, so "different
    sections" (AM-04) is read as "different places on the page".
    """
    raw: list[str] = []
    for seg in _copy_segments(tree):
        raw += [s.strip() for s in _SENT_END.split(seg) if s.strip()]
    if len(raw) < 2:
        return []
    normed = [_norm_sentence(s) for s in raw]
    counts = Counter(n for n in normed if _is_repeatable(n))
    repeated = {n for n, c in counts.items() if c >= 2}
    if not repeated:
        return []
    # Maximal runs of consecutive repeated sentences.
    runs: list[list[int]] = []
    cur: list[int] = []
    for i, n in enumerate(normed):
        if n in repeated:
            cur.append(i)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    seen: set[str] = set()
    out: list[dict] = []
    for run in runs:
        if len(run) > 1:
            count = _run_occurrences(normed, run[0], len(run))
            if count >= 2:
                key = " ".join(normed[i] for i in run)
                if key not in seen:
                    seen.add(key)
                    out.append({"kind": REPEATED_BLOCK_KIND,
                                "match": " ".join(raw[i] for i in run)[:REPEAT_MATCH_CHARS],
                                "count": count})
                continue
        for i in run:
            key = normed[i]
            if key in seen:
                continue
            seen.add(key)
            out.append({"kind": REPEATED_BLOCK_KIND,
                        "match": raw[i][:REPEAT_MATCH_CHARS],
                        "count": counts[key]})
        if len(out) >= REPEAT_BLOCKS_CAP:
            return out[:REPEAT_BLOCKS_CAP]
    return out


def content_block_flags(tree) -> list[dict]:
    """One flag per distinct repeatable sentence in main-zone text, as a
    signature for cross-page comparison (B-N33, audit RO-03).

    Unlike repeated_block_flags, which only records a sentence when it
    repeats WITHIN the page, this records every distinct sentence of at
    least 8 words / 40 characters -- including sentences that occur only
    once here -- so the check in checks/content_integrity.py can find
    the same sentence on pages for DIFFERENT services (fridge text
    pasted onto the Microwave page). The flag carries the sentence as
    written, truncated to REPEAT_MATCH_CHARS, not full page text: a
    signature, not a copy of the page. Same segments and normalisation
    as repeated_block_flags, so the two never disagree about what a
    sentence is. Capped at SHARED_BLOCKS_CAP sentences per page, in
    document order, so a long page does not bloat the stored flags; a
    contaminated block past the cap is missed, a false negative, the
    safe direction. The site_quality content-leak check, the spider
    "Leaked code" column and the dashboard inspector all exclude this
    kind: a content sentence is not a leak.
    """
    raw: list[str] = []
    for seg in _copy_segments(tree):
        raw += [s.strip() for s in _SENT_END.split(seg) if s.strip()]
    seen: set[str] = set()
    out: list[dict] = []
    for s in raw:
        norm = _norm_sentence(s)
        if not _is_repeatable(norm) or norm in seen:
            continue
        seen.add(norm)
        out.append({"kind": SHARED_BLOCK_KIND,
                    "match": s[:REPEAT_MATCH_CHARS]})
        if len(out) >= SHARED_BLOCKS_CAP:
            break
    return out


def _resolve_action(raw: str, page_url: str) -> str:
    """A form action as an absolute URL, or the raw value when it is not one.

    Missing/empty stays "". javascript: and mailto: are kept verbatim so
    the checks can name the cause instead of seeing a resolved URL.
    A relative or root-relative action resolves against the page URL;
    "#" resolves to the page itself (a form posting back to its own page).
    """
    raw = (raw or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("javascript:"):
        return raw
    try:
        u = urlsplit(urljoin(page_url, raw))
    except ValueError:
        return raw
    if u.scheme in ("http", "https") and u.netloc:
        return urlunsplit((u.scheme, canon_netloc(u), canon_path(u.path), u.query, ""))
    return raw


def _has_submit(form) -> bool:
    """True when the form has a control that submits it.

    <input type=submit> and <input type=image> submit; a <button> with
    no type (or type=submit) submits too — submit is the default button
    type. type=button and type=reset do not. A form with no submit
    control can still submit by pressing Enter in a text field or via
    JavaScript, which is why the check reports it as Likely, not
    Confirmed.
    """
    for n in form.css("input, button"):
        t = (n.attributes.get("type") or "").strip().lower()
        if n.tag == "input" and t in ("submit", "image"):
            return True
        if n.tag == "button" and t in ("", "submit"):
            return True
    return False


FORMS_DETAIL_CAP = 20  # per page; the "forms" count itself is uncapped


# Consent / spam-protection markers for the form checks
# (checks/functionality.py, B-N21). All static HTML facts — nothing is
# fetched and nothing is ever submitted.
CONSENT_RX = re.compile(r"consent|privacy|gdpr|terms|agree|opt.?in|marketing|data.protection", re.I)
CONSENT_LABEL_RX = re.compile(r"consent|i agree|agree to|opt.?in", re.I)
CAPTCHA_RX = re.compile(r"g-recaptcha|h-captcha|hcaptcha|turnstile|captcha", re.I)
HONEYPOT_RX = re.compile(r"honeypot|\bhp[-_]", re.I)
HIDDEN_STYLE_RX = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
# A visible note next to a file input, e.g. "PDF or JPG only, max 10MB"
# or "Maximum file size 5MB". A size/type word must be present, so a
# bare "max" elsewhere in the form does not count.
FILE_NOTE_RX = re.compile(
    r"(max(?:imum)?\s*(?:file\s*)?size|up\s*to\s*\d+\s*(?:mb|kb)|"
    r"allowed\s*(?:file\s*)?types?|only\s+(?:pdf|jpe?g|png|gif|docx?|zip)|"
    r"(?:pdf|jpe?g|png|gif|docx?)\s*(?:files?\s*)?(?:only|allowed|accepted))", re.I)
# Input types that carry visitor data (a submit button labelled "Email us"
# is not an email field, and a hidden token is not a phone field).
TEXTUAL_INPUT_TYPES = ("", "text", "email", "tel", "number", "search")


def _input_attrs_text(n) -> str:
    """name + id + class + value + aria-label, for marker matching."""
    a = n.attributes
    return " ".join(a.get(k) or "" for k in ("name", "id", "class", "value", "aria-label"))


# Input types that never need a visible label: they submit the form or
# carry no visitor data (a hidden token, a submit button).
_UNLABELLED_SKIP_TYPES = ("hidden", "submit", "button", "image", "reset")
_UNLABELLED_CAP = 5  # descriptors kept per form; the count itself is uncapped


def _describe_field(n) -> str:
    """Short identifier for a form field, e.g. input[name=email] (type=email)."""
    a = n.attributes
    ident = a.get("name") or a.get("id") or ""
    return f"{n.tag}[name={ident}] (type={(a.get('type') or 'text').strip().lower() or 'text'})" if n.tag == "input" else f"{n.tag}[name={ident}]"


def _unlabeled_inputs(form) -> list[str]:
    """Form fields with no accessible name (P2-14).

    A field is labelled when a <label for=id> points at it, a <label>
    wraps it, or it carries aria-label / aria-labelledby / title.
    A placeholder alone is NOT a label (WCAG 1.3.1 / 3.3.2): it
    disappears as soon as the visitor types, so it never counts here.
    """
    label_for = {(l.attributes.get("for") or "").strip()
                 for l in form.css("label") if (l.attributes.get("for") or "").strip()}
    out = []
    for n in form.css("input, select, textarea"):
        a = n.attributes
        if n.tag == "input" and (a.get("type") or "").strip().lower() in _UNLABELLED_SKIP_TYPES:
            continue
        if ((a.get("aria-label") or "").strip() or (a.get("aria-labelledby") or "").strip()
                or (a.get("title") or "").strip()):
            continue
        if (a.get("id") or "").strip() in label_for:
            continue
        # Wrapped in a <label>? Walk up to (not past) the form itself.
        p, wrapped = n.parent, False
        while p is not None and p is not form:
            if p.tag == "label":
                wrapped = True
                break
            p = p.parent
        if wrapped:
            continue
        out.append(_describe_field(n))
        if len(out) >= _UNLABELLED_CAP:
            break
    return out


def _unnamed_buttons(tree) -> list[str]:
    """Buttons with no accessible name (P2-14), capped per page.

    A <button> is named by its text, an <img> with alt text inside it,
    or aria-label / aria-labelledby / title. A submit/button input is
    named by its value or the same aria attributes; an image input by
    its alt text. An icon-only button with no name is silent to a
    screen reader — the visitor hears only "button".
    """
    out = []
    for b in tree.css("button"):
        a = b.attributes
        if ((b.text() or "").strip() or (a.get("aria-label") or "").strip()
                or (a.get("aria-labelledby") or "").strip() or (a.get("title") or "").strip()):
            continue
        img = b.css_first("img")
        if img is not None and (img.attributes.get("alt") or "").strip():
            continue
        out.append(f"button[type={(a.get('type') or 'submit').strip().lower() or 'submit'}]"
                   + (f"#{a['id']}" if a.get("id") else ""))
        if len(out) >= 10:
            return out
    for n in tree.css("input"):
        a = n.attributes
        t = (a.get("type") or "").strip().lower()
        if t in ("submit", "button"):
            if (a.get("value") or "").strip() or (a.get("aria-label") or "").strip() \
                    or (a.get("aria-labelledby") or "").strip() or (a.get("title") or "").strip():
                continue
            out.append(f"input[type={t}]" + (f"[name={a['name']}]" if a.get("name") else ""))
        elif t == "image":
            if (a.get("alt") or "").strip() or (a.get("aria-label") or "").strip() \
                    or (a.get("aria-labelledby") or "").strip():
                continue
            out.append("input[type=image]" + (f"[name={a['name']}]" if a.get("name") else ""))
        if len(out) >= 10:
            return out
    return out


def _forms_detail(forms, page_url: str) -> list[dict]:
    """One cheap static fact per form: action, method, submit control, inputs.

    Only what is visible in the HTML itself — nothing is fetched and
    nothing is ever submitted. The consent / spam-protection facts
    (has_consent, has_privacy_link, has_captcha, has_honeypot, file
    facts) feed the form-no-consent checks in checks/functionality.py.
    """
    out = []
    for f in forms[:FORMS_DETAIL_CAP]:
        a = f.attributes
        fields = f.css("input, select, textarea")
        inputs = [i for i in fields if i.tag == "input"]
        text = f.text() or ""
        file_inputs = [i for i in inputs
                       if (i.attributes.get("type") or "").strip().lower() == "file"]
        out.append({"action": _resolve_action(a.get("action"), page_url),
                    "method": (a.get("method") or "get").strip().lower() or "get",
                    "submit": _has_submit(f),
                    "inputs": len(fields),
                    "unlabeled": _unlabeled_inputs(f),
                    "required": sum(1 for i in fields if "required" in i.attributes),
                    # form id/class/name, lowercased, for kind detection
                    "ident": " ".join(x for x in (a.get("id"), a.get("class"), a.get("name")) if x).strip().lower(),
                    "has_textarea": any(i.tag == "textarea" for i in fields),
                    "has_email_phone": any(
                        (i.attributes.get("type") or "").strip().lower() in ("email", "tel")
                        or re.search(r"email|phone|tel|mobile", _input_attrs_text(i), re.I)
                        for i in inputs
                        if (i.attributes.get("type") or "").strip().lower() in TEXTUAL_INPUT_TYPES),
                    "has_password": any((i.attributes.get("type") or "").strip().lower() == "password"
                                        for i in inputs),
                    "has_search_input": any((i.attributes.get("type") or "").strip().lower() == "search"
                                            for i in inputs),
                    "has_file": bool(file_inputs),
                    "file_has_accept": any((i.attributes.get("accept") or "").strip() for i in file_inputs),
                    "file_has_note": bool(file_inputs and FILE_NOTE_RX.search(text)),
                    "has_consent": any(
                        (i.attributes.get("type") or "").strip().lower() == "checkbox"
                        and CONSENT_RX.search(_input_attrs_text(i))
                        for i in inputs)
                        or any(CONSENT_LABEL_RX.search(l.text() or "") for l in f.css("label")),
                    "has_privacy_link": any(
                        "privacy" in (l.attributes.get("href") or "").lower()
                        or "privacy policy" in (l.text() or "").lower()
                        for l in f.css("a")),
                    "has_captcha": bool(CAPTCHA_RX.search(f.html or "")),
                    "has_honeypot": any(
                        HONEYPOT_RX.search(_input_attrs_text(i))
                        or ((i.attributes.get("type") or "").strip().lower() in ("text", "")
                            and HIDDEN_STYLE_RX.search(i.attributes.get("style") or ""))
                        for i in inputs)})
    return out


INSECURE_RES_CAP = 50  # per page; the check counts the rest


def _insecure_assets(tree, page_url: str) -> list[dict]:
    """http:// assets on the page, resolved to absolute URLs.

    Only the scheme matters: a relative or protocol-relative URL
    inherits the page scheme, so it is never mixed content, and data:
    or javascript: URLs are not fetched over the network. The URLs
    come from the HTML already fetched for the crawl — nothing new
    is fetched. Images and iframes fall back to data-src, as in
    parse_page. Duplicates (one asset used twice) are listed once.
    """
    out, seen = [], set()
    for kind, nodes, attr in (("script", tree.css("script[src]"), "src"),
                              ("stylesheet", tree.css('link[rel="stylesheet"]'), "href"),
                              ("iframe", tree.css("iframe"), "src"),
                              ("image", tree.css("img"), "src")):
        for node in nodes:
            raw = (node.attributes.get(attr) or "").strip()
            if not raw and kind in ("iframe", "image"):
                raw = (node.attributes.get("data-src") or "").strip()
            if not raw or raw.lower().startswith(("data:", "javascript:")):
                continue
            try:
                u = urlsplit(urljoin(page_url, raw))
            except ValueError:
                continue
            if u.scheme != "http" or not u.netloc:
                continue
            url = urlunsplit(("http", canon_netloc(u), canon_path(u.path), u.query, ""))
            if (kind, url) in seen:
                continue
            seen.add((kind, url))
            out.append({"type": kind, "url": url})
            if len(out) >= INSECURE_RES_CAP:
                return out
    return out


# ---------- Booking-widget IDs (B-N45) ----------
# A booking link that names one specific service, carried on a page for
# a different service, books the visitor into the wrong service (audit
# BF-03, Belle Femme: Top Roots, Roots Colour and Long Roots share one
# Fresha booking ID). Fresha has no documented inline widget: its Book
# Now button is a booking link made in Fresha under Online presence,
# then Direct links (Fresha help centre, via Bloom Street's guide,
# Nov 2026). Real links seen live look like:
#   https://www.fresha.com/book-now/<venue-code>/all-offer?id=816254&pId=763166
#   https://www.fresha.com/a/<venue-slug>/all-offer?menu=true&pId=772612
# The service-specific part is the ?id= query value (the offer/service
# ID): a link with no id= is the whole menu (all-offer), which every
# service page may legitimately share, so it carries no ID here. pId=
# is the venue/partner ID, the same on every page of one business, so
# it is never an ID either (the regex requires ? or & directly before
# "id=", so "&pId=" never matches). Calendly is the same shape, verified
# against Calendly's own help (Advanced embed for developers): the
# inline widget is <div class="calendly-inline-widget"
# data-url="https://calendly.com/<user>/<event>">, so the ID is the
# user/event path; a bare profile link (calendly.com/<user>) is the
# whole calendar and carries no ID. Booksy / Square Appointments are
# NOT extracted: no ID pattern for them was verified, and guessing one
# would invent findings.
# Only main-zone markup counts: a booking link in the header / nav /
# footer is site chrome on every page, not a button belonging to the
# service the page is about (zone_of, same as headings()). An inline
# script's text is scanned too, so a widget configured in JS
# (Calendly.initInlineWidget({url: ...})) is still seen.
BOOKING_IDS_CAP = 10  # per page; the check groups by ID, it needs IDs, not all of them
_FRESHA_ID = re.compile(r"https?://(?:www\.)?fresha\.com/(?:book-now|a)/[^\s\"'<>]*?[?&]id=(\d+)", re.I)
_CALENDLY_ID = re.compile(r"https?://(?:www\.)?calendly\.com/([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)", re.I)


def booking_ids(tree) -> list[dict]:
    """Booking-widget IDs on the page, as [{"provider": "fresha" |
    "calendly", "id": ...}]. One entry per distinct ID, in document
    order, capped: the check groups pages by ID, and a page carrying
    many IDs is a template problem, not many findings."""
    body = tree.body or tree.root
    if body is None:
        return []
    out, seen = [], set()
    for n in body.traverse():
        if n.tag == "-text":
            continue
        if zone_of(n) != "main":
            continue
        texts = [v for v in n.attributes.values() if v]
        if n.tag == "script" and not n.attributes.get("src"):
            texts.append(n.text() or "")
        for t in texts:
            for m in _FRESHA_ID.finditer(t):
                key = ("fresha", m.group(1))
                if key not in seen:
                    seen.add(key)
                    out.append({"provider": "fresha", "id": m.group(1)})
            for m in _CALENDLY_ID.finditer(t):
                key = ("calendly", f"{m.group(1).lower()}/{m.group(2).lower()}")
                if key not in seen:
                    seen.add(key)
                    out.append({"provider": "calendly", "id": key[1]})
        if len(out) >= BOOKING_IDS_CAP:
            return out
    return out


def resources(tree, page_url: str, html: str) -> dict:
    host = urlsplit(page_url).hostname or ""
    bare = lambda h: _idna((h or "").lower()).removeprefix("www.")
    scripts = [s.attributes.get("src") for s in tree.css("script[src]") if s.attributes.get("src")]
    styles = [l.attributes.get("href") for l in tree.css('link[rel="stylesheet"]') if l.attributes.get("href")]
    iframes = [f.attributes.get("src") or f.attributes.get("data-src") or "" for f in tree.css("iframe")]
    third = sorted({bare(urlsplit(u if "//" in u else "https://x/").hostname) for u in scripts + iframes if "//" in u and bare(urlsplit(u).hostname) != bare(host)} - {""})
    heavy = [name for name, rx in HEAVY_THIRD_PARTY if rx.search(" ".join(scripts + iframes)) or rx.search(html[:400000])]
    versions = {}
    for m in re.finditer(r"/(elementor(?:-pro)?|woocommerce|contact-form-7|wordpress-seo|seo-by-rank-math)/[^\"'?]*\?ver=([\d.]+)", html):
        versions.setdefault(m.group(1), m.group(2))
    # Render-blocking resources (P1-12): only <head> counts, because that is
    # what delays first paint. A script with async or defer does not block,
    # and type=module scripts are deferred by default. A stylesheet with
    # media=print (or disabled) does not block either. Inline JS/CSS bytes
    # are measured from the HTML itself; the sizes of external JS/CSS files
    # are NOT measured here — the crawler fetches HTML only, never the
    # linked files — so weight checks use resource counts + inline bytes.
    blocking_scripts = blocking_styles = 0
    head = tree.css_first("head")
    if head is not None:
        for s in head.css("script"):
            a = s.attributes
            if not a.get("src"):
                continue
            if "async" in a or "defer" in a:
                continue
            if (a.get("type") or "").strip().lower() == "module":
                continue
            blocking_scripts += 1
        for l in head.css('link[rel="stylesheet"]'):
            a = l.attributes
            if "disabled" in a:
                continue
            if (a.get("media") or "").strip().lower() == "print":
                continue
            blocking_styles += 1
    inline_js_bytes = sum(len((s.text() or "").encode("utf-8", "ignore")) for s in tree.css("script") if not s.attributes.get("src"))
    inline_css_bytes = sum(len((s.text() or "").encode("utf-8", "ignore")) for s in tree.css("style"))
    forms = tree.css("form")
    return {"scripts": len(scripts), "styles": len(styles), "iframes": len(iframes), "third_party": third[:40],
            "heavy": heavy, "analytics": bool(ANALYTICS.search(" ".join(scripts)) or ANALYTICS.search(html[:200000])),
            "forms": len(forms), "forms_detail": _forms_detail(forms, page_url), "versions": versions,
            "unnamed_buttons": _unnamed_buttons(tree),
            "ver_params": _ver_params(tree, page_url), "version_texts": version_texts(tree),
            "insecure": _insecure_assets(tree, page_url),
            "blocking_scripts": blocking_scripts, "blocking_styles": blocking_styles,
            "inline_js_bytes": inline_js_bytes, "inline_css_bytes": inline_css_bytes,
            "booking_ids": booking_ids(tree)}


def nap(full_text: str, tree) -> dict:
    phones = sorted({f"({a}) {b}-{c}" for a, b, c in PHONE.findall(full_text)})
    tel = sorted({re.sub(r"\D", "", (a.attributes.get("href") or "")[4:])[-10:] for a in tree.css('a[href^="tel:"]')} - {""})
    # tel: links in the header zone (the header call/book CTA), full digits:
    # the last-10 convention of tel_links assumes a 10-digit NSN, which
    # would chop the country code off an international number.
    header_tel = sorted({re.sub(r"\D", "", (a.attributes.get("href") or "")[4:])
                         for a in tree.css('a[href^="tel:"]') if zone_of(a) == "header"} - {""})
    addresses = sorted({" ".join(x for x in m.groups() if x).strip() for m in ADDRESS.finditer(full_text)})[:5]
    cities = sorted({f"{c}, {s}" for c, s, z in CITY_STATE_ZIP.findall(full_text) if s in US_STATES})[:5]
    # UK addresses go in the same list, so the NAP checks see whichever
    # the site has; the town also feeds the listing-search city.
    uk_cities = set()
    for m in UK_ADDRESS.finditer(full_text):
        house, street, town, postcode = (g.strip() if g else "" for g in m.groups())
        # Comma form ("12 High Street, Birmingham B1 1AA"), as Google
        # formats addresses, so the NAP comparison can show the site's
        # address next to Google's without reformatting.
        addr = f"{house} {street}".strip() + f", {town} {postcode.upper()}"
        addresses.append(addr)
        uk_cities.add(town)
    addresses = sorted(set(addresses))[:5]
    cities = sorted(set(cities) | uk_cities)[:5]
    # International addresses go in the same list, so the NAP checks
    # see whichever the site has; the last segment is the city, as
    # with the UK towns above.
    intl_cities = set()
    for m in INTL_ADDRESS.finditer(full_text):
        segs = [s.strip() for s in m.group(0).split(",") if s.strip()]
        # A second unit starts the next address, not this one: a
        # comma-joined address list ("..., Dubai, Shop 5, ...") must
        # not become one long address.
        for i in range(1, len(segs)):
            if INTL_UNIT_RE.match(segs[i]):
                segs = segs[:i]
                break
        # A trailing country is not part of the address.
        while len(segs) > 2 and segs[-1].upper() in COUNTRY_NAMES:
            segs.pop()
        if len(segs) < 3:
            continue
        addr = ", ".join(segs)
        # The shape alone is not enough: a numbered unit or a street
        # word is what makes this an address rather than a sentence
        # that happens to have commas.
        if not INTL_UNIT_RE.search(addr) and not INTL_STREET_RE.search(addr):
            continue
        # A ZIP in the last segment, or a ZIP / UK postcode straight
        # after the match, means the regex only caught the front of
        # a US/UK postal address ("Acme Inc, 1600 Amphitheatre
        # Parkway, Mountain View, CA 94043", "Unit 5, Apex Business
        # Park, 27 Station Road, Leeds LS1 4DY"): the US/UK pattern
        # above already has the whole address, so skip the prefix.
        if re.search(r"\b\d{5}(?:-\d{4})?\b", segs[-1]):
            continue
        rest = full_text[m.end():].lstrip()
        if UK_POSTCODE.match(rest) or re.match(r"\d{5}(?:-\d{4})?\b", rest):
            continue
        addresses.append(addr)
        intl_cities.add(segs[-1])
    addresses = sorted(set(addresses))[:5]
    cities = sorted(set(cities) | intl_cities)[:5]
    zip_lists = []
    for m in ZIP_RUN.finditer(full_text):
        zips = sorted(set(re.findall(r"\b\d{5}\b", m.group(0))))
        if len(zips) >= 3:
            zip_lists.append(zips)
    hours = [m.group(0)[:80] for m in HOURS.finditer(full_text)][:3] or [m.group(0) for m in OPEN_24.finditer(full_text)][:1]
    states = sorted({s for _, s, _ in CITY_STATE_ZIP.findall(full_text) if s in US_STATES})
    emails = sorted({(a.attributes.get("href") or "")[7:].split("?")[0].lower() for a in tree.css('a[href^="mailto:"]')})[:20]
    # Plain text addresses, e.g. a competitor's email printed in page copy.
    # mailto: links above are capped separately; the two lists are merged by the checks.
    emails_text = sorted({m.group(0).lower() for m in EMAIL_TEXT.finditer(full_text)})[:20]
    # Raw UK phone candidates as written on the page (validated by the checks).
    # Only candidates with a separator or a +44 prefix are kept, so bare digit
    # runs such as order or account numbers are not mistaken for phones.
    phones_uk = []
    seen_digits = set()
    for m in UK_PHONE_CAND.finditer(full_text):
        raw = m.group(0).strip()
        if not raw.startswith("+") and not re.search(r"[\s().\-]", raw):
            continue
        digits = re.sub(r"\D", "", raw)
        if digits in seen_digits:
            continue
        seen_digits.add(digits)
        phones_uk.append(raw)
    return {"phones": phones[:6], "tel_links": tel[:6], "header_tel": header_tel[:6], "phones_uk": phones_uk[:6], "addresses": addresses, "cities": cities, "states": states,
            "zip_lists": zip_lists[:4], "hours": hours, "emails": emails, "emails_text": emails_text}


_UK_COUNTRIES = {"GB", "UK", "UNITED KINGDOM", "GREAT BRITAIN", "ENGLAND", "SCOTLAND", "WALES", "NORTHERN IRELAND"}
_US_COUNTRIES = {"US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"}


def _country_of(raw) -> str:
    """addressCountry as "UK" / "US", or "" when it names neither."""
    v = str(raw or "").strip().upper()
    if v in _UK_COUNTRIES:
        return "UK"
    if v in _US_COUNTRIES:
        return "US"
    return ""


def _product_offer(d: dict) -> dict:
    """Price + currency from a Product node's offers, or Nones.

    offers may be one Offer, a list of them, or an AggregateOffer
    (lowPrice). Price may be a number or a string ("0.00", "$0.00").
    A Product with no offers at all still counts as a product — its
    price is missing, which is itself the finding (B-N20).
    """
    out = {"price": None, "currency": None}
    offers = d.get("offers")
    if isinstance(offers, dict):
        offers = [offers]
    if isinstance(offers, list):
        for o in offers:
            if not isinstance(o, dict):
                continue
            if out["price"] is None and o.get("price") is not None:
                out["price"] = str(o["price"])[:30]
            if out["price"] is None and o.get("lowPrice") is not None:
                out["price"] = str(o["lowPrice"])[:30]
            if out["currency"] is None and o.get("priceCurrency"):
                out["currency"] = str(o["priceCurrency"])[:10]
            if out["price"] is not None and out["currency"] is not None:
                break
    return out


def schema_info(tree) -> dict:
    """Business facts from JSON-LD: name, phone, address, opening hours, sameAs."""
    info = {"names": [], "telephone": [], "address": False, "hours": False, "same_as": 0, "local_business": False,
            "address_country": "",  # "UK" / "US" from PostalAddress.addressCountry, else ""
            "product": None}  # {"price": str|None, "currency": str|None} when a Product schema is present, else None
    def walk(d):
        if isinstance(d, list):
            for x in d:
                walk(x)
        elif isinstance(d, dict):
            t = d.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x == "Product" for x in types):
                # Prefer a Product that actually carries a price: a
                # category page can list several Products, and the first
                # need not be the one with offers.
                offer = _product_offer(d)
                if info["product"] is None:
                    info["product"] = offer
                elif info["product"]["price"] is None and offer["price"] is not None:
                    info["product"] = offer
            if any(isinstance(x, str) and re.search(r"LocalBusiness|Organization|Store|Service|Repair|Contractor|Plumber|Electrician|HVAC", x) for x in types):
                if re.search(r"LocalBusiness|Repair|Store|Contractor|Plumber|Electrician|HVAC", " ".join(str(x) for x in types)):
                    info["local_business"] = True
                if d.get("name"):
                    info["names"].append(str(d["name"])[:100])
                if d.get("telephone"):
                    info["telephone"].append(str(d["telephone"])[:30])
                info["address"] = info["address"] or bool(d.get("address"))
                addr = d.get("address")
                if isinstance(addr, dict) and not info["address_country"]:
                    info["address_country"] = _country_of(addr.get("addressCountry"))
                info["hours"] = info["hours"] or bool(d.get("openingHours") or d.get("openingHoursSpecification"))
                sa = d.get("sameAs")
                info["same_as"] = max(info["same_as"], len(sa) if isinstance(sa, list) else (1 if sa else 0))
            for v in d.values():
                if isinstance(v, (dict, list)):
                    walk(v)
    for s in tree.css('script[type="application/ld+json"]'):
        try:
            walk(json.loads(s.text() or ""))
        except (json.JSONDecodeError, ValueError):
            pass
    return info


# ---------- Reviews ----------
# Product-page reviews, from JSON-LD Review objects and from visible
# schema.org microdata (itemprop="reviewBody"). Stored in the page's
# nap blob as nap["reviews"] (no new column: reviews are business
# content, and nap is the page's business-facts JSON). B-N17, audit
# PB-16: the Custom Vape Boxes page carried 87 spam reviews — generic
# praise, repeated text, no verified-purchase signal, outbound links
# to unrelated sites — even though the page says you must be logged
# in to review. checks/review_spam.py judges them; this only records
# what the page says.
REVIEW_MAX = 50  # per page; the check needs counts + samples, not all 87
REVIEW_TEXT_MAX = 400
REVIEW_AUTHOR_MAX = 80
_URL_IN_TEXT = re.compile(r"https?://\S+", re.I)
_NORM_NON_ALNUM = re.compile(r"[^a-z0-9]+", re.I)


def _review_author(v) -> str | None:
    if isinstance(v, str):
        return v.strip()[:REVIEW_AUTHOR_MAX] or None
    if isinstance(v, dict):
        name = v.get("name")
        return str(name).strip()[:REVIEW_AUTHOR_MAX] or None if name else None
    return None


def _review_rating(v) -> str | None:
    if isinstance(v, dict):
        rv = v.get("ratingValue")
        return str(rv)[:10] if rv is not None else None
    if v is not None:
        return str(v)[:10]
    return None


def _clean_review(text, author, rating, date, extra_links: int = 0) -> dict | None:
    """One review as stored, or None when there is no review text.

    "links" counts URLs inside the review text (plus, for visible
    markup, <a> links inside the review body): a genuine customer
    review almost never links out, and the packboxes spam carried
    outbound links to unrelated sites (PB-16).
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return None
    return {"author": author,
            "text": t[:REVIEW_TEXT_MAX],
            "rating": rating,
            "date": str(date or "").strip()[:30] or None,
            "links": extra_links + len(_URL_IN_TEXT.findall(t))}


def _reviews_from_json_ld(tree) -> list[dict]:
    found = []
    def walk(d):
        if isinstance(d, list):
            for x in d:
                walk(x)
        elif isinstance(d, dict):
            t = d.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x == "Review" for x in types):
                r = _clean_review(d.get("reviewBody") or d.get("description"),
                                  _review_author(d.get("author")),
                                  _review_rating(d.get("reviewRating")),
                                  d.get("datePublished") or d.get("dateCreated"))
                if r:
                    found.append(r)
            for v in d.values():
                if isinstance(v, (dict, list)):
                    walk(v)
    for s in tree.css('script[type="application/ld+json"]'):
        try:
            walk(json.loads(s.text() or ""))
        except (json.JSONDecodeError, ValueError):
            pass
    return found


def _prop_value(container, name: str) -> str | None:
    """Text (or content attribute, for <meta>) of the first node in the
    container with itemprop=name, e.g. author, ratingValue, datePublished."""
    for c in container.traverse():
        if c.tag == "-text" or (c.attributes.get("itemprop") or "").strip() != name:
            continue
        v = (c.attributes.get("content") or "").strip() or re.sub(r"\s+", " ", c.text()).strip()
        return v[:REVIEW_AUTHOR_MAX] or None
    return None


def _reviews_from_markup(tree) -> list[dict]:
    """Visible reviews marked up with schema.org microdata.

    Each itemprop="reviewBody" is one review; author, rating and date
    are read from the nearest ancestor marked itemtype Review (or the
    review's parent when there is none). WooCommerce / WordPress
    comment markup without microdata is not read: class names vary too
    much to guess safely, and the JSON-LD above already covers the
    shops that publish reviews as structured data.
    """
    body = tree.body or tree.root
    if body is None:
        return []
    found = []
    for node in body.traverse():
        if node.tag == "-text" or (node.attributes.get("itemprop") or "").strip() != "reviewBody":
            continue
        container = node.parent
        n = node
        while n is not None and n.tag not in ("body", "html"):
            if "Review" in (n.attributes.get("itemtype") or ""):
                container = n
                break
            n = n.parent
        if container is None:
            continue
        r = _clean_review(node.text(), _prop_value(container, "author"),
                          _prop_value(container, "ratingValue"),
                          _prop_value(container, "datePublished"),
                          extra_links=len(node.css("a[href]")))
        if r:
            found.append(r)
    return found


def reviews(tree) -> list[dict]:
    """Reviews on the page: JSON-LD first, then visible microdata.

    The same review is usually published both ways (a shop's JSON-LD
    repeats what its review list shows), so a review is deduped on its
    normalised text + author. Two different authors posting identical
    text stay separate — that is itself the spam signal.
    """
    out, seen = [], set()
    for r in _reviews_from_json_ld(tree) + _reviews_from_markup(tree):
        key = (_NORM_NON_ALNUM.sub(" ", r["text"].lower()).strip(), (r["author"] or "").lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
        if len(out) >= REVIEW_MAX:
            break
    return out


# ---------- Review-schema provenance (P3-04, round 31) ----------
# The schema-review check needs to know whether reviews already live
# in JSON-LD, and nap["reviews"] alone cannot say: it merges JSON-LD
# reviews and visible microdata reviews without recording provenance,
# and schema_types only records top-level / @graph @type values, so a
# valid Review nested inside Product JSON-LD is invisible to it.
# Two options were considered. (a) Recurse crawler/parse.py
# _walk_schema into nested dicts so schema_types gains nested types:
# rejected, because schema_types feeds every existing schema check
# (schema-home, PAGE_TYPES, breadcrumbs, content_freshness), so it
# would change their behaviour too. (b) Record separately whether any
# Review @type exists in the page's JSON-LD: chosen, as a bool in the
# existing nap JSON blob (no new column, no migration). Only the new
# check reads it, so nothing else changes.
# A standalone walk, not a reuse of _reviews_from_json_ld: that
# function only records Review objects carrying reviewBody /
# description text, so a nested Review with only a rating would leave
# no nap["reviews"] entry and still be invisible. This counts ANY
# Review @type object, with or without body text, and stops at the
# first one found.
def json_ld_has_review(tree) -> bool:
    """True when any JSON-LD block carries a Review @type, at the top
    level, inside @graph, or nested under another type (Product >
    review is the common case)."""
    found = False

    def walk(d):
        nonlocal found
        if found:
            return
        if isinstance(d, list):
            for x in d:
                walk(x)
        elif isinstance(d, dict):
            t = d.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x == "Review" for x in types):
                found = True
                return
            for v in d.values():
                if isinstance(v, (dict, list)):
                    walk(v)

    for s in tree.css('script[type="application/ld+json"]'):
        if found:
            break
        try:
            walk(json.loads(s.text() or ""))
        except (json.JSONDecodeError, ValueError):
            pass
    return found


# Visible review signal with no structured data behind it: shops that
# publish reviews as plain text (WooCommerce comments without
# microdata are one case; _reviews_from_markup deliberately does not
# guess class names) still show a count or a star rating. A bare word
# "reviews" in prose is NOT a signal — a number must sit next to it.
_REVIEW_COUNT_RX = re.compile(r"\b\d[\d,]*\s+reviews?\b|\breviews?\s*\(\s*\d[\d,]*\s*\)", re.I)
_REVIEW_STARS_RX = re.compile(r"\b\d\.\d\s*(?:out of 5|/\s*5|stars?)\b", re.I)


def review_text_signal(text: str) -> bool:
    """True when the page's visible text shows a review count or a star
    rating ("127 reviews", "4.8 out of 5"). Call with the lowercased,
    chrome-stripped visible text, so a count in the nav or footer does
    not count. Plain review prose with no count, no stars and no markup
    is not detected — see the check's limits."""
    t = text or ""
    return bool(_REVIEW_COUNT_RX.search(t) or _REVIEW_STARS_RX.search(t))


def alt_problems(images: list[dict], site_state: str | None) -> list[dict]:
    out = []
    for i in images:
        alt = i.get("alt")
        if not alt:
            continue
        if FILENAME_ALT.search(alt):
            out.append({"src": i["src"], "alt": alt, "why": "File name or stock photo ID used as alt text"})
            continue
        if site_state:
            m = re.search(r"(?:^|[\s,_-])([A-Z]{2})(?:$|[\s,._-])", alt)
            if m and m.group(1) in US_STATES and m.group(1) != site_state:
                out.append({"src": i["src"], "alt": alt, "why": f"Mentions {m.group(1)}, the business is in {site_state}"})
    return out


# ---------- Footers and hidden content ----------
# A page should have exactly one visible footer. Two footers usually mean
# the theme footer and a page builder footer are both active, and a hidden
# one usually means someone hid the spare instead of removing it. Only
# hiding that is visible in the HTML itself is detected: an inline style,
# the hidden attribute, or aria-hidden. A footer hidden only by a class
# in an external stylesheet cannot be seen statically (see README).
FOOTER_HOOK = re.compile(r"\bfooter\b|elementor-location-footer", re.I)
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
DISPLAY_NONE = re.compile(r"display\s*:\s*none", re.I)
FOOTER_MIN_TEXT = 10  # chars of text (or 1 link) for a footer to count


def _hidden_how(node) -> str | None:
    """First hiding mechanism on the node or an ancestor (nearest wins)."""
    n = node
    while n is not None and n.tag not in ("body", "html"):
        if "hidden" in n.attributes:
            return "hidden attribute"
        if (n.attributes.get("aria-hidden") or "").strip().lower() == "true":
            return "aria-hidden"
        style = n.attributes.get("style") or ""
        if HIDDEN_STYLE.search(style):
            return "display:none" if DISPLAY_NONE.search(style) else "visibility:hidden"
        n = n.parent
    return None


def _is_footer_node(node) -> str | None:
    """What marks this node as a footer, or None: the tag, the role, or a hook."""
    if node.tag == "footer":
        return "footer"
    if (node.attributes.get("role") or "").strip().lower() == "contentinfo":
        return "contentinfo"
    hook = f"{node.attributes.get('class') or ''} {node.attributes.get('id') or ''}".strip()
    if hook and FOOTER_HOOK.search(hook):
        return hook[:60]
    return None


def _is_main_block(node) -> bool:
    return node.tag in ("main", "article") or (node.attributes.get("role") or "").strip().lower() == "main"


def _is_nested(node, predicate) -> bool:
    """True when an ancestor (up to <body>) already matches the predicate."""
    p = node.parent
    while p is not None and p.tag not in ("body", "html"):
        if predicate(p):
            return True
        p = p.parent
    return False


def _clean_text(node, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", node.text()).strip()[:limit]


def footers(tree) -> list[dict]:
    """One entry per footer on the page (outermost match only).

    A footer counts when it has at least FOOTER_MIN_TEXT chars of text or
    one link, so empty shells do not count. Two footers with identical
    text still count twice: rendered twice is itself the bug.
    """
    body = tree.body or tree.root
    if body is None:
        return []
    out = []
    for n in body.traverse():
        if n.tag == "-text" or not _is_footer_node(n):
            continue
        if _is_nested(n, _is_footer_node):
            continue
        text = re.sub(r"\s+", " ", n.text()).strip()
        links = len(n.css("a[href]"))
        if len(text) < FOOTER_MIN_TEXT and links == 0:
            continue
        out.append({"tag": n.tag, "hook": _is_footer_node(n), "text": text[:120], "chars": len(text),
                    "links": links, "hidden": _hidden_how(n)})
    return out[:6]


def hidden_blocks(tree) -> list[dict]:
    """Main content that is hidden: <main>/<article> (or role=main) with
    at least 300 chars of text hidden by an inline style, the hidden
    attribute or aria-hidden. Tab panels and accordions are <section> or
    <div>, so they are not counted here."""
    body = tree.body or tree.root
    if body is None:
        return []
    out = []
    for n in body.traverse():
        if n.tag == "-text" or not _is_main_block(n):
            continue
        if _is_nested(n, _is_main_block):
            continue
        text = re.sub(r"\s+", " ", n.text()).strip()
        if len(text) < 300:
            continue
        how = _hidden_how(n)
        if how:
            out.append({"tag": n.tag, "text": text[:120], "chars": len(text), "hidden": how})
    return out[:6]
