"""Module 4: on-page analysis, duplicates and internal linking graph."""
import re
from collections import defaultdict
from urllib.parse import urlsplit

from checks.context import Ctx
from checks.indexability import _junk_kind  # indexability imports only checks.context: no cycle
from crawler.parse import bare_host, hamming

GENERIC = {"click here", "here", "read more", "more", "learn more", "link", "this"}

# B-N42 conversion leak (Belle Femme BF-13: the membership page linked
# twice to pines.thashreef.com, a different website). A conversion page
# exists to convert; a link in its own content that sends the visitor to
# another domain is a leak, not a generic external-link complaint, so
# ordinary content pages stay quiet.
#
# Decisions, made explicitly (not silently):
# - Conversion pages are recognised by URL slug tokens only. Path segments
#   are split on -/_ and matched as whole tokens, so /ebook/ never matches
#   "book" and /paper/ never matches "pay"; the squashed segment also
#   matches, so /sign-up/ matches "signup". Title / H1 signals are NOT
#   used: a blog post titled "How to book a flight" is not a conversion
#   page, and guessing from titles would misclassify content pages. The
#   same applies to slugs: a conversion token under a content section
#   (/blog/how-to-book-a-flight/) is a content page, not a conversion
#   page, so the first path segment decides — a leading content prefix
#   exempts the whole URL.
_CONTENT_PREFIXES = {"blog", "news", "article", "articles", "guide", "guides",
                     "tips", "story", "stories", "press", "help", "support",
                     "docs", "documentation", "faq", "faqs", "learn",
                     "resources", "insights", "journal", "magazine",
                     "podcast", "podcasts", "video", "videos", "gallery",
                     "case-study", "case-studies", "whitepaper",
                     "whitepapers", "ebook", "ebooks"}
# - Only the page's own content counts: links in the nav / header / footer
#   / aside are site-wide chrome, not a leak specific to this page. A
#   missing zone counts as content, so old crawls without zone data still
#   flag real leaks.
# - Social / profile links (facebook, instagram, wa.me, ...) are exempt
#   everywhere: they are site chrome on every page, and flagging them
#   would fire on every conversion page and teach owners to ignore the
#   check. WhatsApp counts here too — for many small businesses it IS the
#   booking / contact channel (BF-03).
# - Payment-provider links are exempt ONLY on checkout / payment pages,
#   where the provider is the conversion flow itself. On a membership /
#   quote / booking page a payment link is unusual enough to flag; the
#   issue names the domain, so the owner can judge in one glance.
# - Booking-platform links (Fresha, Booksy, ...) are flagged, not exempt:
#   BF-03 shows they are often mis-routed (wrong branch / service), and a
#   booking page handing the visitor to a third party mid-flow is exactly
#   the leak. The named domain lets the owner confirm in one glance
#   whether it is their real booking flow.
# - rel="nofollow" does NOT exempt a link: it still takes the visitor away
#   when clicked. The leak is about the visitor leaving, not link equity.
# - A link to a subdomain of the site itself (bookings.example.com) is the
#   same organisation, not a leak, so it stays quiet.
_CONVERSION_TOKENS = {"membership", "member", "members", "join", "signup",
                      "register", "quote", "quotes", "book", "booking",
                      "bookings", "reserve", "reservation", "reservations",
                      "appointment", "appointments", "checkout", "payment",
                      "payments", "pay", "subscribe", "subscription",
                      "subscriptions", "enroll", "enrol", "trial", "demo",
                      "order", "orders", "cart", "donate", "donation",
                      "donations"}
_PAYMENT_PAGE_TOKENS = {"checkout", "payment", "payments", "pay", "cart",
                        "order", "orders"}
_CHROME_ZONES = {"nav", "header", "footer", "aside"}
_SOCIAL_HOSTS = {"facebook.com", "instagram.com", "twitter.com", "x.com",
                 "linkedin.com", "youtube.com", "youtu.be", "tiktok.com",
                 "pinterest.com", "snapchat.com", "threads.net", "wa.me",
                 "whatsapp.com", "telegram.me", "t.me", "discord.com",
                 "discord.gg", "reddit.com", "medium.com", "linktr.ee"}
_PAYMENT_HOSTS = {"stripe.com", "paypal.com", "paypal.me", "squareup.com",
                  "square.site", "checkout.com", "adyen.com", "worldpay.com",
                  "authorize.net", "2checkout.com", "payu.com",
                  "razorpay.com", "klarna.com", "afterpay.com", "affirm.com"}


def _path_tokens(url: str) -> set:
    """Whole tokens of a URL path: each segment split on -/_ , plus the
    squashed segment, so /sign-up/ matches "signup" but /ebook/ never
    matches "book"."""
    tokens = set()
    for seg in urlsplit(url).path.lower().split("/"):
        if not seg:
            continue
        parts = [t for t in re.split(r"[-_]", seg) if t]
        tokens.update(parts)
        if len(parts) > 1:
            tokens.add("".join(parts))
    return tokens


def _is_conversion_page(url: str) -> bool:
    segs = [s for s in urlsplit(url).path.lower().split("/") if s]
    if segs and segs[0] in _CONTENT_PREFIXES:
        return False
    return bool(_path_tokens(url) & _CONVERSION_TOKENS)


def _host_matches(host: str, hosts) -> bool:
    return any(host == h or host.endswith("." + h) for h in hosts)


def _conversion_external_links(c: Ctx) -> list:
    """[(page_url, {target_domain: link_count})] for conversion pages whose
    own content links out to another domain. Uses the links captured at
    crawl time (c.links); no new parse-time data is needed."""
    site_host = bare_host(getattr(getattr(c, "site", None), "domain", "") or "")
    conv = {p["url"] for p in c.html if _is_conversion_page(p["url"])}
    if not conv:
        return []
    out = {}
    for l in c.links:
        if l["from_url"] not in conv or l["internal"]:
            continue
        if (l.get("zone") or "") in _CHROME_ZONES:
            continue
        host = bare_host(urlsplit(l["to_url"]).hostname or "")
        if not host:
            continue
        if site_host and (host == site_host or host.endswith("." + site_host)):
            continue
        if _host_matches(host, _SOCIAL_HOSTS):
            continue
        if _host_matches(host, _PAYMENT_HOSTS) and _path_tokens(l["from_url"]) & _PAYMENT_PAGE_TOKENS:
            continue
        out.setdefault(l["from_url"], {}).setdefault(host, 0)
        out[l["from_url"]][host] += 1
    return [(u, out[u]) for u in sorted(out)]

# Flag kinds (crawler.extract.PLACEHOLDERS, matched at parse time on visible
# text) that mean unfinished placeholder copy is live on the page. The
# patterns themselves live in PLACEHOLDERS so the list is auditable in one
# place. Code / template leaks (shortcodes, {{ vars }}) stay with the
# content-leak check in site_quality.
PLACEHOLDER_FLAG_KINDS = ("Lorem ipsum filler text", "Placeholder text")

# B-N32 service words. The job nouns that END an H1's leading service
# phrase ("Refrigerator Repair in Tucson" -> "refrigerator"); filler that
# is skipped before it ("Expert", "Best", "Welcome to"); and words that
# mean a slug names no service at all (/about/, /contact-us/).
_WS_STOP = {"repair", "repairs", "service", "services", "installation",
            "install", "installations", "maintenance", "fix", "fixes",
            "fixing", "replacement", "replace", "replacements", "cleaning",
            "clean", "inspection", "inspect"}
_WS_SKIP = {"in", "near", "for", "and", "or", "of", "the", "a", "an", "to",
            "with", "best", "top", "local", "expert", "experts",
            "professional", "professionals", "emergency", "same", "day",
            "affordable", "residential", "commercial", "licensed",
            "trusted", "quality", "fast", "reliable", "welcome", "our",
            "we", "you", "your", "get", "call", "now", "today", "company",
            "team", "specialist", "specialists", "pro", "pros", "llc",
            "inc", "ltd"}
_WS_NO_SERVICE = {"about", "contact", "blog", "home", "book", "booking",
                  "faq", "faqs", "privacy", "terms", "sitemap", "search",
                  "login", "cart", "checkout", "account", "us", "how",
                  "why", "when", "what", "is", "are", "do", "does", "can",
                  "should", "guide", "guides", "tips"}
_WS_GENERIC = _WS_STOP | _WS_SKIP | _WS_NO_SERVICE
# Second words of two-word service names (washing machine, dish washer):
# a slug's service is its first content word plus one of these when it
# follows; anything else after the first word is usually the city.
_WS_SECONDS = {"machine", "washer"}
# Synonyms, so fridge/refrigerator count as one service and a fridge slug
# with a refrigerator H1 stays quiet. Keyed on the squashed phrase.
_WS_ALIASES = {"fridge": "refrigerator", "fridges": "refrigerator",
               "refrigerators": "refrigerator", "freezers": "freezer",
               "washer": "washingmachine", "washers": "washingmachine",
               "dryers": "dryer", "microwaves": "microwave",
               "ovens": "oven", "stoves": "stove", "cooktops": "cooktop",
               "dishwashers": "dishwasher"}


def _norm_service(phrase, vocab):
    """Alias + singularise a squashed service phrase against the vocabulary."""
    if phrase in _WS_ALIASES:
        return _WS_ALIASES[phrase]
    if phrase.endswith("s") and phrase[:-1] in vocab:
        return phrase[:-1]
    return phrase


def _slug_service(url):
    """Service named by a URL slug: first content word(s) of the last
    segment, or None when the slug names no service (/about/, /contact/)."""
    path = urlsplit(url).path.strip("/")
    if not path:
        return None
    words = [w for w in re.split(r"[^a-z0-9]+", path.rsplit("/", 1)[-1].lower()) if w]
    content = [w for w in words if w not in _WS_GENERIC]
    if not content:
        return None
    phrase = [content[0]]
    if len(content) > 1 and content[1] in _WS_SECONDS:
        phrase.append(content[1])
    return "".join(phrase)


def _h1_service(h1, vocab):
    """Service named by an H1's LEADING phrase: filler skipped, stops at
    the first job noun (repair/service/...), so a service mentioned later
    in the H1 ("Freezer Repair - we also fix refrigerators") never counts.
    Returns the service only when it is one the site itself offers (in the
    slug-derived vocabulary); otherwise None."""
    words = [w for w in re.split(r"[^a-z0-9]+", (h1 or "").lower()) if w]
    lead = []
    for w in words:
        if w in _WS_STOP:
            break
        if w in _WS_GENERIC:
            continue
        lead.append(w)
        if len(lead) == 2:
            break
    if not lead:
        return None
    for cand in ("".join(lead), lead[0]):
        norm = _norm_service(cand, vocab)
        if norm in vocab:
            return norm
    return None


def _booking_service(url):
    """Service named by a URL slug, for the shared-booking-ID check
    (B-N45): ALL content words of the last segment, squashed, so
    "top-roots", "roots-colour" and "long-roots" stay three services
    instead of collapsing to "roots" the way B-N32's first-word-only
    _slug_service would. Same generic-word list as B-N32, so the
    vocabulary is still the site's own slugs, not a hardcoded list."""
    path = urlsplit(url).path.strip("/")
    if not path:
        return None
    words = [w for w in re.split(r"[^a-z0-9]+", path.rsplit("/", 1)[-1].lower()) if w]
    content = [w for w in words if w not in _WS_GENERIC]
    if not content:
        return None
    return "".join(content)


def _near_duplicate_pairs(cand):
    """Near-duplicate pairs among candidate pages, without the O(n^2) scan.

    SimHash LSH: the 64-bit hash is split into 4 blocks of 16 bits and two
    pages are only compared when they share at least one block exactly.
    Two hashes at Hamming distance <= 3 can differ in at most 3 of the 4
    blocks, so at least one block is identical -- no pair the old double
    loop flagged is ever missed. For unrelated pages a shared 16-bit block
    is rare (~4/65536 per pair), so a 2,000-page crawl compares hundreds
    of pairs instead of ~2M. Pairs are returned in the same (i, j) order
    as the old scan, so the reported issue is unchanged. Worst case is a
    crawl where nearly every page is a near-duplicate of the rest; then
    most pairs genuinely share a block and the work is O(n^2) again, but
    so is the (huge) output.
    """
    buckets = defaultdict(list)
    for idx, p in enumerate(cand):
        v = int(p["simhash"], 16)
        for b in range(4):
            buckets[(b, (v >> (16 * b)) & 0xFFFF)].append(idx)
    pairs = set()
    for idxs in buckets.values():
        for a in range(len(idxs)):
            for b in range(a + 1, len(idxs)):
                pairs.add((idxs[a], idxs[b]))
    near = []
    for i, j in sorted(pairs):
        if cand[i]["content_hash"] == cand[j]["content_hash"]:
            continue
        d = hamming(cand[i]["simhash"], cand[j]["simhash"])
        if d <= 3:
            near.append((cand[i]["url"], cand[j]["url"], round((1 - d / 64) * 100)))
    return near


# P3-03: legal / utility pages that are thin by design, so thin-content
# must not flag them. Two sources, kept separate on purpose:
# - Thank-you / confirmation pages are REUSED from the junk-page
#   classifier (_junk_kind in checks/indexability, round 6, B-N7): it
#   already knows thank-you / thankyou / thanks / confirmation as whole
#   path segments (with a -2 duplicate suffix stripped), so a real post
#   such as /blog/thank-you-notes/ stays flagged while /thank-you/
#   stays quiet. Only that one junk kind is reused: the other kinds
#   _junk_kind knows (404 page, author archive, uncategorized, coming-
#   soon) are NOT exempt here -- they are junk-indexed's job, and
#   exempting them from thin-content too would widen this fix beyond
#   legal / utility pages.
# - Privacy / terms pages are NOT in _junk_kind, so they get their own
#   small whole-segment list here instead of a second pattern list in
#   indexability: /privacy/, /privacy-policy/, /terms/,
#   /terms-of-service/ and the same family's cookie page
#   (/cookie-policy/) -- cookie-policy is the named sibling, not a
#   _junk_kind pattern (verified: _junk_kind has no cookie entry).
#   Whole segments only, with a -2 suffix stripped like _junk_kind, so
#   /blog/privacy-tips/ or a bakery's /cookies/ page never match.
# The older contact / login / cart / checkout / account exclusion in
# run() is substring matching on the whole URL and is left exactly as it is.
_LEGAL_THIN_SLUGS = {"privacy", "privacy-policy", "privacy-notice",
                     "privacy-statement", "terms", "terms-of-service",
                     "terms-and-conditions", "terms-of-use",
                     "terms-conditions", "cookie-policy", "cookie-notice"}
_DUP_SUFFIX = re.compile(r"-\d+$")


def _is_thin_exempt(url: str) -> bool:
    """True when a URL is a legal / utility page that is thin by design."""
    path = urlsplit(url).path
    kind, _ = _junk_kind(path)
    if kind == "thank-you / confirmation page":
        return True
    for seg in path.strip("/").split("/"):
        if not seg:
            continue
        if _DUP_SUFFIX.sub("", seg.lower()) in _LEGAL_THIN_SLUGS:
            return True
    return False


def run(c: Ctx):
    html, indexable = c.html, c.indexable

    missing = [p for p in html if not p["title"]]
    if missing:
        c.add(key="title-missing", module="On-page", title=f"{len(missing)} pages have no title", impact=4, effort=1,
              detail="The title is the clickable headline in Google results.", fix="Add a unique 50 to 60 character title with the main keyword first.", pages=[p["url"] for p in missing])

    def dups(field):
        m = defaultdict(list)
        for p in indexable:
            val = (p[field] or "").strip().lower()
            if val:
                m[val].append(p["url"])
        return [(k, u) for k, u in m.items() if len(u) > 1]

    dt = dups("title")
    if dt:
        c.add(key="title-duplicate", module="On-page", title=f"{sum(len(u) for _, u in dt)} pages share {len(dt)} duplicate titles", impact=3, effort=2,
              detail="Duplicate titles make pages compete and confuse which one should rank.",
              fix="Write a unique title per page. For paginated or filtered templates, add the differentiator.",
              pages=[x for _, u in dt for x in u], evidence={k: u[:6] for k, u in dt[:15]})
    long_t = [p for p in indexable if p["title"] and len(p["title"]) > 60]
    if long_t:
        c.add(key="title-long", module="On-page", title=f"{len(long_t)} titles are longer than 60 characters", impact=1, effort=2,
              detail="Google truncates titles at about 600 px.", fix="Shorten and keep the keyword at the start.", pages=[p["url"] for p in long_t])
    short_t = [p for p in indexable if p["title"] and len(p["title"]) < 30]
    if short_t:
        c.add(key="title-short", module="On-page", title=f"{len(short_t)} titles are shorter than 30 characters", impact=1, effort=2,
              detail="A very short title gives Google little to work with and is often rewritten in the results. Under 30 characters it rarely carries the main keyword and a reason to click.",
              fix="Expand the title to 50 to 60 characters with the main keyword first.", pages=[p["url"] for p in short_t])
    no_desc = [p for p in indexable if not p["meta_description"]]
    if no_desc:
        c.add(key="desc-missing", module="On-page", title=f"{len(no_desc)} pages have no meta description", impact=2, effort=2,
              detail="Google writes its own snippet, which often lowers click through rate.", fix="Write 120 to 155 characters with the keyword and a reason to click.",
              pages=[p["url"] for p in no_desc])
    dd = dups("meta_description")
    if dd:
        c.add(key="desc-duplicate", module="On-page", title=f"{sum(len(u) for _, u in dd)} pages share duplicate meta descriptions", impact=2, effort=2,
              detail="Duplicate descriptions are usually template defaults.", fix="Make each description unique.",
              pages=[x for _, u in dd for x in u], evidence={k[:100]: u[:5] for k, u in dd[:10]})
    no_h1 = [p for p in indexable if not p["h1"]]
    if no_h1:
        c.add(key="h1-missing", module="On-page", title=f"{len(no_h1)} pages have no H1", impact=3, effort=1,
              detail="The H1 tells users and search engines what the page is about.", fix="Make the main page heading an <h1> in the template.", pages=[p["url"] for p in no_h1])
    multi = [p for p in indexable if len(p["h1"]) > 1]
    if multi:
        c.add(key="h1-multiple", module="On-page", title=f"{len(multi)} pages have more than one H1", impact=1, effort=1,
              detail="Allowed, but usually the logo or widgets use H1.", fix="Keep one H1 for the main topic.", pages=[p["url"] for p in multi])
    # B-N10 (audit PB-06, packboxes.co.uk): the real H1 ("Welcome to Pack
    # Boxes UK") sits near the bottom of the homepage, after the FAQ intro
    # and 19 FAQ H2s, while the hero line is not an H1 at all. This is a
    # depth problem, not the heading-before-h1 problem: a single kicker H2
    # above the H1 is covered by heading-before-h1 in site_quality and
    # stays quiet here. Rule: the first H1 is buried when 300+ words of
    # main-zone text precede it, or 5+ main-zone headings precede it (the
    # FAQ-intro pattern). Chrome words never count -- extract.headings
    # stores the words-before count as "w" excluding nav/header/footer/
    # aside, so a big mega menu alone never flags. Pages with no H1 stay
    # quiet: that is h1-missing's job. Old crawls without "w" fall back to
    # the heading-count rule on all headings.
    late_h1 = []
    for p in indexable:
        heads = p.get("heads") or []
        h1_i = next((i for i, h in enumerate(heads) if h["l"] == 1), None)
        if h1_i is None:
            continue
        main_before = sum(1 for h in heads[:h1_i] if h.get("z") == "main")
        w = heads[h1_i].get("w")
        if (w is not None and w >= 300) or main_before >= 5 or (w is None and h1_i >= 5):
            ev = f"H1 \"{heads[h1_i]['t']}\" after {w} words, {main_before} headings before it" if w is not None else f"H1 \"{heads[h1_i]['t']}\" after {main_before} main headings before it"
            late_h1.append((p["url"], ev))
    if late_h1:
        c.add(key="h1-position", module="On-page", title=f"{len(late_h1)} pages bury the H1 deep in the content", impact=2, effort=1,
              detail="The first H1 comes only after a long intro or many sections, so the page topic is not the first thing users and search engines see. The hero line at the top is often plain text instead of the H1.",
              fix="Make the hero line the single H1 at the top of the main content, and move the intro and FAQ sections below it.",
              pages=[u for u, _ in late_h1], evidence={u: ev for u, ev in late_h1[:20]})
    skip = [p for p in indexable if p["headings"].get("skip")]
    if skip:
        c.add(key="heading-skip", module="On-page", title=f"{len(skip)} pages skip heading levels", impact=1, effort=2,
              detail="For example an H2 followed directly by an H4.", fix="Use headings in order and style with CSS.", pages=[p["url"] for p in skip])

    # B-N28 (audit JR-12, junkreliefsquad.com): blog slugs keyword-stuffed,
    # e.g. trusted-professional-local-moving-services-in-san-francisco-
    # safe-efficient-movers (11 hyphenated words, 81 characters). Rule: the
    # last URL segment is stuffed when it has 8+ hyphenated words or is
    # longer than 60 characters. 8 words catches the JR-12 example and
    # other keyword piles while leaving normal slugs quiet (3 words like
    # water-softener-cost, and legitimate 5-6 word slugs). The homepage
    # has no slug and stays quiet. Only the last segment counts, so deep
    # paths with short final segments are not punished for their parents.
    stuffed = []
    for p in indexable:
        path = urlsplit(p["url"]).path.strip("/")
        if not path:
            continue
        slug = path.rsplit("/", 1)[-1]
        words = [w for w in slug.split("-") if w]
        if len(words) >= 8 or len(slug) > 60:
            stuffed.append((p["url"], slug, len(words)))
    if stuffed:
        c.add(key="keyword-stuffed-slug", module="On-page", title=f"{len(stuffed)} pages have keyword-stuffed URL slugs", impact=2, effort=2,
              detail="The URL slug piles up keywords instead of naming the core topic. Over-long slugs look spammy in search results and are hard to share or remember.",
              fix="Shorten the slug to the core topic (2 to 5 words) and 301 redirect the old URL to the new one.",
              pages=[u for u, _, _ in stuffed], evidence={u: f'slug "{s}" has {n} words, {len(s)} characters' for u, s, n in stuffed[:20]})

    # B-N32 (audit RO-02, rightonappliance.com): the Freezer page H1 reads
    # "Refrigerator Repair in tucosn" and the body talks about refrigerators,
    # so it competes with the site's own Fridge page and leaves freezer
    # repair Tucson uncovered. The service vocabulary is the site's own:
    # the first content word(s) of every indexable page's last URL segment,
    # so there is no hardcoded service list and the check works on any
    # trade site. A page is flagged only when the H1's leading phrase names
    # a DIFFERENT service the site itself offers; an H1 that names no known
    # service ("Appliance Repair"), a service mentioned only later in the
    # H1, and a slug with no service word (/about/, /contact/) all stay
    # quiet. Limits: the H1 service must be offered on another page of the
    # site -- a lone page whose H1 names a service the site never offers
    # is out of scope -- and slugs that lead with the city or an adjective
    # (tucson-freezer-repair, leaky-faucet-repair) mis-extract.
    raw_services = {}
    for p in indexable:
        s = _slug_service(p["url"])
        if s:
            raw_services[p["url"]] = s
    vocab = {_norm_service(s, set(raw_services.values())) for s in raw_services.values()}
    wrong = []
    for p in indexable:
        slug_svc = raw_services.get(p["url"])
        h1s = p.get("h1") or []
        if not slug_svc or not h1s:
            continue
        slug_norm = _norm_service(slug_svc, vocab)
        h1_svc = _h1_service(h1s[0], vocab)
        if h1_svc and h1_svc != slug_norm:
            wrong.append((p["url"], slug_norm, h1_svc, h1s[0]))
    if wrong:
        c.add(key="wrong-service-page", module="On-page", title=f"{len(wrong)} pages target a different service than their URL names", impact=4, effort=2,
              detail="The URL slug names one service but the H1 names another service the site offers elsewhere, so the page competes with that service's own page and leaves its own service uncovered.",
              fix="Rewrite the H1 and body for the service the URL names, or 301 redirect the URL to the page for the service the H1 names.",
              pages=[u for u, _, _, _ in wrong], evidence={u: f'slug service "{s}", H1 service "{h}" ("{t}")' for u, s, h, t in wrong[:20]})

    # B-N45 (audit BF-03, Belle Femme): several Fresha booking IDs shared
    # across different services -- Top Roots, Roots Colour and Long Roots
    # share one ID, so a visitor booking from any of those pages lands in
    # the same Fresha flow. The IDs are the parse-time booking_ids in res
    # (crawler/extract.py: booking_ids): Fresha ?id= on a book-now /
    # venue link, Calendly user/event. The service is the page's own slug,
    # via the B-N32 vocabulary approach (the site's own slugs, aliases
    # folded), but with ALL slug content words, not just the first: the
    # first-word-only _slug_service would collapse all three BF-03
    # services to "roots" and stay quiet on the real case. An ID on pages
    # for the SAME service stays quiet (one service offered under two URLs
    # legitimately shares its booking flow), as does an ID on one page
    # only, a page with no booking ID, and a page whose slug names no
    # service. Limits: only Fresha and Calendly IDs are recognised; a
    # service page whose booking link sits only in the header / nav /
    # footer carries no ID (chrome, not the page's own button), and a
    # service offered on a page whose slug names no service is out of
    # scope here.
    raw_booking = {}
    for p in indexable:
        s = _booking_service(p["url"])
        if s:
            raw_booking[p["url"]] = s
    bvocab = {_norm_service(s, set(raw_booking.values())) for s in raw_booking.values()}
    by_bid = defaultdict(lambda: defaultdict(list))
    for p in indexable:
        svc = raw_booking.get(p["url"])
        if not svc:
            continue
        svc = _norm_service(svc, bvocab)
        for b in (p.get("res") or {}).get("booking_ids") or []:
            if not b.get("id") or not b.get("provider"):
                continue
            by_bid[f"{b['provider']}:{b['id']}"][svc].append(p["url"])
    shared = {bid: svcs for bid, svcs in by_bid.items() if len(svcs) > 1}
    if shared:
        shared_pages = sorted({u for svcs in shared.values() for urls in svcs.values() for u in urls})
        c.add(key="shared-booking-id", module="On-page",
              title=f"{len(shared)} booking IDs are shared across different services",
              impact=4, effort=2,
              detail="The same booking-widget ID is used on pages for different services, so a visitor who books from one service page lands in another service's booking flow -- the Belle Femme case, where Top Roots, Roots Colour and Long Roots shared one Fresha ID. A booking ID shared by pages for the same service is not flagged: one service offered under two URLs legitimately shares its flow.",
              fix="In the booking platform, create one booking link per service (Fresha: Direct links, one custom link per service; Calendly: one event type per service) and put each service page's own link on that page only. Check the header button too: it must open the general menu, not one service's link.",
              pages=shared_pages,
              evidence={bid: "; ".join(f'"{svc}" ({", ".join(sorted(urls)[:3])})' for svc, urls in sorted(svcs.items())) for bid, svcs in sorted(shared.items())})

    alt_pages = [p for p in html if any(i.get("alt") is None for i in p["images"])]
    alt_n = sum(1 for p in html for i in p["images"] if i.get("alt") is None)
    if alt_n:
        c.add(key="img-alt", module="On-page", title=f"{alt_n} image{'s' if alt_n != 1 else ''} without alt text on {len(alt_pages)} page{'s' if len(alt_pages) != 1 else ''}", impact=2, effort=2,
              detail="Alt text helps image search and screen readers.", fix="Describe meaningful images, use alt=\"\" for decorative ones.", pages=[p["url"] for p in alt_pages])
    dim = [p for p in html if any(not i.get("w") or not i.get("h") for i in p["images"])]
    if dim:
        c.add(key="img-dimensions", module="Performance", title=f"Images without width/height on {len(dim)} pages", impact=2, effort=2,
              detail="Missing dimensions cause layout shift (CLS).", fix="Add width and height attributes to every <img> in the templates.", pages=[p["url"] for p in dim])
    # Thin content. Depth 0 (the homepage) is excluded ON PURPOSE, not by
    # accident: a homepage is a hub, not a content page, so the 200-word
    # bar that fits a service or blog page would false-flag normal
    # homepages built around a hero, visuals and links to sections. A
    # homepage with almost no copy at all is still a real finding
    # (audit AM-02, Angela Morris: one intro paragraph plus an address
    # line, a phone number and an email, nothing more), so it has its
    # own check below, thin-homepage, with a much lower bar (100 words)
    # and homepage wording -- the two checks must not be merged.
    thin = [p for p in indexable if (p["word_count"] or 0) < 200 and p["depth"] != 0 and not any(x in p["url"].lower() for x in ("contact", "login", "cart", "checkout", "account")) and not _is_thin_exempt(p["url"])]
    if thin:
        c.add(key="thin-content", module="On-page", title=f"{len(thin)} indexable pages have under 200 words", impact=2, effort=4, confidence="Likely",
              detail="Word count alone does not prove low quality, but very short pages rarely rank for competitive terms.",
              fix="Expand with useful content, merge into a stronger page, or noindex pages with no search value.",
              pages=[p["url"] for p in thin], evidence={p["url"]: f"{p['word_count']} words" for p in thin[:20]})

    # AM-02 (audit AM-02, Angela Morris Interior Design Group): the
    # homepage is a short intro paragraph, an address line, a phone
    # number and an email, nothing more. The homepage is the site's
    # most-linked and most-visited page, so a homepage with almost no
    # copy tells Google and visitors almost nothing about what the
    # business does, where it works, or why to choose it. Bar is 100
    # words, not the 200 of thin-content: a homepage is legitimately
    # shorter than a service page (hero, visuals, links to sections),
    # so only a near-empty homepage flags, and a homepage with real
    # sections -- services, areas, process, proof -- stays quiet.
    # word_count here is main-zone copy (parse.py strips nav/header/
    # footer before counting), so chrome never inflates it. Depth 0
    # only: thin pages below the homepage are thin-content's job.
    home_thin = [p for p in indexable if (p["word_count"] or 0) < 100 and (p["depth"] or 0) == 0]
    if home_thin:
        c.add(key="thin-homepage", module="On-page", title=f"{len(home_thin)} homepage{'s' if len(home_thin) != 1 else ''} ha{'s' if len(home_thin) == 1 else 've'} under 100 words of copy", impact=2, effort=3, confidence="Likely",
              detail="The homepage has almost no copy of its own: visitors and search engines learn little about what the business does, where it works, or why to choose it. Word count alone does not prove low quality -- a visual or portfolio homepage can legitimately be short -- but under 100 words is a homepage with barely an introduction.",
              fix="Add real homepage content: the services offered, the areas served, how the work goes, and proof (projects, reviews, awards).",
              pages=[p["url"] for p in home_thin], evidence={p["url"]: f"{p['word_count']} words" for p in home_thin[:20]})

    # Placeholder copy live on the site (real case, audit PB-05: "Loream
    # Ipsum" blocks in the packboxes.co.uk mega menu, rendered 3x). One
    # stable issue key, never per-URL; evidence names the matched marker
    # per page. Placeholder blocks in a shared menu or template repeat on
    # every page that uses it, so this usually traces to one template.
    ph = [(p, f) for p in html for f in (p.get("flags") or []) if f.get("kind") in PLACEHOLDER_FLAG_KINDS]
    if ph:
        ph_pages = list(dict.fromkeys(p["url"] for p, _ in ph))
        first = {}
        for p, f in ph:
            first.setdefault(p["url"], f.get("match") or f.get("kind"))
        c.add(key="placeholder-content", module="On-page", title=f"Placeholder content is live on {len(ph_pages)} page{'s' if len(ph_pages) != 1 else ''}", impact=4, effort=1,
              detail="Visitors see lorem ipsum filler text or other unfinished placeholder copy instead of real content. Placeholder text on a live page reads as an unfinished site, and Google can index it.",
              fix="Delete the placeholder block, or replace it with finished copy written for that page. Search the templates for 'lorem' to find the shared block.",
              pages=ph_pages, evidence={u: first[u] for u in ph_pages[:30]})

    # Duplicates
    groups = defaultdict(list)
    for p in indexable:
        if p["content_hash"] and (p["word_count"] or 0) > 50:
            groups[p["content_hash"]].append(p["url"])
    exact = [u for u in groups.values() if len(u) > 1]
    if exact:
        c.add(key="duplicate-exact", module="On-page", title=f"{sum(map(len, exact))} indexable pages have identical content", impact=4, effort=2,
              detail="Exact duplicates split ranking signals, often from URL variants without canonicals.", fix="Canonicalise or 301 redirect duplicates to one URL.",
              pages=[x for u in exact for x in u], evidence={"groups": exact[:15]})
    cand = [p for p in indexable if p["simhash"] and (p["word_count"] or 0) > 150][:2000]
    near = _near_duplicate_pairs(cand)
    if near:
        c.add(key="duplicate-near", module="On-page", title=f"{len(near)} pairs of near duplicate pages", impact=3, effort=3, confidence="Likely",
              detail="SimHash similarity of 95 percent or more. Typical for location pages where only the city name changes (doorway page risk).",
              fix="Make each page genuinely different (local details, projects, reviews, FAQs) or consolidate them.",
              pages=list(dict.fromkeys(x for a, b, _ in near for x in (a, b))), evidence={"pairs": [f"{a}  ~  {b} ({s}% similar)" for a, b, s in near[:30]]})

    # Internal linking graph
    deep = [p for p in indexable if (p["depth"] or 0) > 3]
    if deep:
        c.add(key="deep-pages", module="Internal links", title=f"{len(deep)} indexable pages are more than 3 clicks from the homepage", impact=3, effort=3,
              detail="Deep pages get crawled less often and receive less internal authority.", fix="Add links from hubs, the homepage or related posts.",
              pages=[p["url"] for p in deep], evidence={p["url"]: f"depth {p['depth']}" for p in deep[:20]})
    weak = [p for p in indexable if (p["depth"] or 0) > 0 and p["inlinks"] <= 1 and p["source"] == "crawl"]
    if weak:
        c.add(key="weak-inlinks", module="Internal links", title=f"{len(weak)} pages get only one internal link", impact=2, effort=2,
              detail="Pages with very few internal links receive little authority.", fix="Add contextual links from related pages and hubs.", pages=[p["url"] for p in weak])
    internal = [l for l in c.links if l["internal"]]
    generic = defaultdict(int)
    for l in internal:
        if (l["anchor"] or "").strip().lower() in GENERIC:
            generic[(l["anchor"] or "").strip().lower()] += 1
    if sum(generic.values()) > 5:
        c.add(key="generic-anchors", module="Internal links", title=f"{sum(generic.values())} internal links use generic anchor text", impact=1, effort=2,
              detail=", ".join(f'"{k}" x{n}' for k, n in generic.items()), fix="Use descriptive anchors that name the target topic.")
    empty = sum(1 for l in internal if not (l["anchor"] or "").strip())
    if empty > 5:
        c.add(key="empty-anchors", module="Internal links", title=f"{empty} internal links have no anchor text", impact=1, effort=2,
              detail="Image links without alt and icon links without aria-label.", fix="Add alt text to linked images and aria-label to icon links.")
    nf = list(dict.fromkeys(l["from_url"] for l in internal if l["nofollow"]))
    if nf:
        c.add(key="internal-nofollow", module="Internal links", title=f"Internal nofollow links on {len(nf)} pages", impact=2, effort=1,
              detail="Nofollow on internal links stops link equity flowing to your own pages.", fix='Remove rel="nofollow" from internal links.', pages=nf)

    # B-N42: external links from conversion pages (conversion leak). One
    # issue for all leaky pages; the evidence names the target domain(s)
    # per page, so the owner can judge each in one glance.
    leaky = _conversion_external_links(c)
    if leaky:
        c.add(key="conversion-external-link", module="On-page", title=f"{len(leaky)} conversion pages link out to other websites", impact=3, effort=1,
              detail="A page whose job is to convert (membership, booking, quote, checkout) sends visitors to another website in its own content instead of finishing the action — the Belle Femme membership page linked twice to pines.thashreef.com. Social links and payment links on a checkout page are not flagged: social icons are site chrome, and the payment provider is the checkout flow there.",
              fix="Remove the link from the conversion page, or move it to after the action is complete (confirmation page, footer, FAQ). If the outside site is genuinely part of the flow — your booking platform, for example — check the link goes to the right branch and service, as a mis-routed one is the same leak.",
              pages=[u for u, _ in leaky],
              evidence={u: ", ".join(f"{d} x{n}" if n > 1 else d for d, n in sorted(domains.items())) for u, domains in leaky})
