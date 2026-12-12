"""Content integrity on legal pages: template placeholders and brand variants.

Johna's audit of packboxes.co.uk found the privacy / terms pages still
carrying the template they were copied from: "[Your Company Address]",
"[Company Name]", and the business written two ways ("Pack Boxes Co UK"
on the legal pages, "Pack Boxes UK" everywhere else). A visitor reading
a privacy policy that still says [Your Company Address] cannot tell who
holds their data, and two spellings of the business read as two
businesses.

Why this module reads flags, not page text: the crawl stores no full
page text. What a check can see is the per-page ``flags`` the crawler
recorded while it had the text (crawler/extract.py: text_flags), plus
title, headings, og tags and schema names. The bracketed-placeholder
pattern lives in both places: the extractor captures it at crawl time
(PLACEHOLDERS in crawler/extract.py, kind "Template placeholder") and
this module re-applies the same tight list to the recorded matches, so
a flag recorded for another reason (e.g. a shortcode) only counts as a
legal placeholder when it really looks like one. Keep the two in sync.

Brand variants are found the same way: the legal page's title suffix,
its own og:site_name, its schema names, and brand-like phrases inside
its headings. Body copy itself is not stored, so a variant that appears
only in a paragraph — and nowhere in a title, heading, og tag or schema
— is not visible to this check (or to any other check).

Repeated content blocks are the exception that proves the rule: the
crawler records them as flags while it has the text
(crawler/extract.py: repeated_block_flags, kind "Repeated content
block"), because a repeated sentence is a signature — the sentence
itself plus how many times it occurs — not full page text. The check
below reads those flags, so it sees body-copy repetition no other
check can see, without the crawl storing the page's text.

Template demo content (B-N23) is judged the same way: a page that
declares a minority brand that is wholly different from the site's own,
or names another city in an address or a heading, is showing another
business's content. What counts as "another business" is defined in
_template_signals: a declared brand that is not the site's own and not
a spelling variant of it, and a major city that is not one of the
site's own service cities (slug, NAP address, or homepage address
form — never a heading claim).
"""
import re
from collections import Counter
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from checks.contact import _is_own, _site_domain
from checks.context import Ctx
from checks.nap_consistency import _site_nap
from checks.onpage import _WS_ALIASES, _WS_SECONDS, _norm_service, _slug_service  # onpage imports only checks.context + crawler.parse: no cycle
from crawler.extract import COUNTRY_NAMES, REPEATED_BLOCK_KIND, SHARED_BLOCK_KIND, UK_POSTCODE, _norm_sentence
from crawler.parse import bare_host

# URL path markers for legal pages. "terms" also covers terms-of-service
# and terms-and-conditions; "privacy" also covers privacy-policy.
LEGAL_PAGE_MARKERS = ("privacy", "terms", "cookie-policy", "disclaimer")

# Bracketed template placeholders, kept tight: the bracket must open with
# a placeholder word, so ordinary brackets such as [1], [Updated 2024]
# or a citation [Smith, 2020] are never flagged. [Your ...] and
# [Company ...] also accept a hyphen/underscore separator
# ([your-company-name]) as well as a space.
LEGAL_PLACEHOLDER_PATTERNS = [
    # [Your Company Address], [Your Name], [your-company-name]
    re.compile(r"\[\s*your[\s\-_]+[^\]\n]{1,60}\]", re.I),
    # [Company Name], [Company Address], [Business Name]
    re.compile(r"\[\s*(?:company|business)[\s\-_]+[^\]\n]{1,60}\]", re.I),
    # [Insert address here], [Insert ...]
    re.compile(r"\[\s*insert\b[^\]\n]{0,60}\]", re.I),
    # [TODO], [TODO: add the address]
    re.compile(r"\[\s*todo\b[^\]\n]{0,60}\]", re.I),
    # [Lorem ipsum ...], [Placeholder ...], [Replace this ...], [XXX], [TBC]
    re.compile(r"\[\s*(?:lorem|placeholder|replace|xxx|tbc)\b[^\]\n]{0,60}\]", re.I),
]

# Flag kinds the crawler records that are placeholders by definition,
# whatever the bracketed list above says: bare "Lorem ipsum" with no
# brackets, or a {{ company_name }} template variable.
LEGAL_PLACEHOLDER_KINDS = {"Template placeholder", "Lorem ipsum filler text",
                           "Template variable", "Template tag"}

_WORD = re.compile(r"[A-Za-z0-9]+")
_TITLE_SEP = re.compile(r"\s[|\-–—:]\s")


def _is_legal_page(url: str) -> bool:
    path = urlsplit(url or "").path.lower()
    return any(m in path for m in LEGAL_PAGE_MARKERS)


def _legal_placeholders(page: dict) -> list[str]:
    """Placeholder strings the crawler recorded on this legal page."""
    found: list[str] = []
    for f in page.get("flags") or []:
        match = (f.get("match") or "").strip()
        if not match or match in found:
            continue
        if (f.get("kind") in LEGAL_PLACEHOLDER_KINDS
                or any(rx.search(match) for rx in LEGAL_PLACEHOLDER_PATTERNS)):
            found.append(match)
    return found


def _norm_brand(s: str) -> str:
    """Case/punctuation/whitespace-insensitive form. "Co" and "UK" are
    kept: they are what makes "Pack Boxes Co UK" a different string from
    "Pack Boxes UK" (the NAP normaliser drops them, so it cannot see it)."""
    return " ".join(_WORD.findall((s or "").lower()))


def _same_brand(a: str, b: str) -> bool:
    """Same once case and punctuation are ignored, or one is a short form
    of the other ("Pack Boxes" for "Pack Boxes UK")."""
    na, nb = _norm_brand(a), _norm_brand(b)
    return bool(na and nb) and (na == nb or na in nb or nb in na)


def _is_variant(candidate: str, main: str) -> bool:
    """A different spelling of the same business: same first word and
    close (SequenceMatcher > 0.55, as site_quality's brand check), but
    not the same string once case and punctuation are ignored. A wholly
    different name is not a variant — it is another business, which this
    check does not judge."""
    nc, nm = _norm_brand(candidate), _norm_brand(main)
    if not nc or not nm or _same_brand(candidate, main):
        return False
    if nc.split()[0] != nm.split()[0]:
        return False
    return SequenceMatcher(None, nc, nm).ratio() > 0.55


def _brand_mentions_in_text(text: str, main: str) -> list[str]:
    """Brand-like phrases inside a longer string: every window of words
    starting with the brand's first word, up to one word longer than the
    brand itself — so "Pack Boxes Co UK" is found inside a heading that
    says "How Pack Boxes Co UK uses your data"."""
    main_tokens = _norm_brand(main).split()
    if not main_tokens:
        return []
    words = [m.group(0) for m in _WORD.finditer(text or "")]
    first = main_tokens[0]
    out: list[str] = []
    for i, w in enumerate(words):
        if w.lower() != first:
            continue
        for n in (len(main_tokens) + 1, len(main_tokens)):
            if i + n > len(words):
                continue
            cand = " ".join(words[i:i + n])
            if _is_variant(cand, main) and cand not in out:
                out.append(cand)
    return out


def _page_brand_strings(page: dict) -> list[str]:
    """Brand strings stated as a whole on this page: title suffix, the
    page's own og:site_name, and schema organisation names."""
    out: list[str] = []

    def add(s):
        s = (s or "").strip()
        if s and s not in out:
            out.append(s)

    parts = _TITLE_SEP.split(page.get("title") or "")
    if len(parts) > 1:
        add(parts[-1])
    add((page.get("og") or {}).get("og:site_name"))
    for n in ((page.get("nap") or {}).get("schema") or {}).get("names") or []:
        add(n)
    return out


def _brand_variants(page: dict, main: str) -> list[str]:
    """Brand variants used on this legal page, as written."""
    out: list[str] = []

    def add(cand):
        if _is_variant(cand, main) and cand not in out:
            out.append(cand)

    for s in _page_brand_strings(page):
        add(s)
    texts = [page.get("title") or "", page.get("meta_description") or "",
             (page.get("og") or {}).get("og:title") or ""]
    texts += [h for h in (page.get("h1") or [])]
    texts += [h.get("t") or "" for h in (page.get("heads") or []) if h.get("z") == "main"]
    for t in texts:
        for m in _brand_mentions_in_text(t, main):
            add(m)
    # One finding, not two: drop a variant contained in a longer one
    # found on the same page ("Pack Boxes Co" inside "Pack Boxes Co UK").
    return [v for v in out
            if not any(v != o and _norm_brand(v) in _norm_brand(o) for o in out)]


# ---------- Product price / currency (B-N20, audit PB-19) ----------
# packboxes.co.uk showed $0.00 (USD) in its product metadata on a UK
# site. A $0.00 price reads as free (or broken), a missing price means
# the visitor cannot buy, and the wrong currency (USD on a UK site)
# reads as a foreign shop and breaks price comparison. The price comes
# from the Product schema offers the crawler records (crawler/extract.py
# schema_info) and, as a second source alongside it, the WooCommerce
# Open Graph price meta (product:price:amount / product:price:currency,
# collected by crawler/extract.py open_graph into the og dict). Both
# sources are judged by the same rules; a page counts as a product page
# when it carries Product schema or og:type product.
EXPECTED_CURRENCY = {"UK": "GBP", "US": "USD"}
_CURRENCY_ALIASES = {"$": "USD", "US$": "USD", "USD": "USD",
                     "£": "GBP", "GBP": "GBP", "€": "EUR", "EUR": "EUR"}
_PRICE_NUM = re.compile(r"\d+(?:\.\d+)?")


def _determinable_country(c: Ctx) -> str:
    """"UK" / "US" when a concrete signal pins the site's country, else "".

    The same signals checks/contact.py detect_country reads, in the same
    order — schema addressCountry, a UK postcode in an extracted address,
    a US state, the .uk/.us domain — minus its UK fallback and its
    phone-only signal. The fallback is the main market for phone
    validation, but for a currency it would be a guess: a .com site with
    no address, postcode or schema country must not have its USD prices
    flagged as wrong. Only $0.00 / missing prices are flagged there.
    """
    for p in c.html:
        ac = ((p.get("nap") or {}).get("schema") or {}).get("address_country") or ""
        if ac in ("UK", "US"):
            return ac
    for p in c.html:
        for a in ((p.get("nap") or {}).get("addresses") or []):
            if UK_POSTCODE.search(a or ""):
                return "UK"
    for p in c.html:
        if (p.get("nap") or {}).get("states"):
            return "US"
    host = _site_domain(c)
    if host.endswith(".uk"):
        return "UK"
    if host.endswith(".us"):
        return "US"
    return ""


def _price_value(raw) -> float | None:
    """First number in a schema price ("0.00", "$0.00", 0, "1,299.00"), else None."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = _PRICE_NUM.search(str(raw).replace(",", ""))
    return float(m.group(0)) if m else None


def _norm_currency(raw) -> str | None:
    """ISO code for a schema priceCurrency ("USD", "$", "£"), else None when unrecognisable."""
    if raw is None:
        return None
    v = str(raw).strip().upper()
    if v in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[v]
    return v if re.fullmatch(r"[A-Z]{3}", v) else None


def _product_price_problems(page: dict, country: str) -> list[str]:
    """Why this product page's price is bad, or [] when it looks fine.

    A page with og:type product but no Product schema has no price the
    crawl can see, so it is left alone — the price is not visible, not
    necessarily missing. A Product schema with no price is flagged: the
    schema is there, the price should be too. The Open Graph price meta
    is a second price source alongside the schema offers, judged by the
    same rules: a $0.00 or wrong-currency OG price flags even when the
    schema price is fine, and a valid OG price never excuses a bad
    schema price (or vice versa).
    """
    schema = (page.get("nap") or {}).get("schema") or {}
    prod = schema.get("product")
    has_schema_product = isinstance(prod, dict)
    og_product = (page.get("og") or {}).get("og:type") == "product"
    if not has_schema_product and not og_product:
        return []
    price = _price_value(prod.get("price")) if has_schema_product else None
    currency = _norm_currency(prod.get("currency")) if has_schema_product else None
    problems = []
    if price is None:
        if has_schema_product:
            problems.append("no price in the Product schema")
    elif price == 0:
        shown = str(prod.get("price"))[:30]
        problems.append(f"price is {shown}" + (f" {currency}" if currency else " (no currency shown)"))
    if currency and country and currency != EXPECTED_CURRENCY[country]:
        problems.append(f"priced in {currency} but the site is {country} (expected {EXPECTED_CURRENCY[country]})")
    og = page.get("og") or {}
    og_price = _price_value(og.get("product:price:amount"))
    og_currency = _norm_currency(og.get("product:price:currency"))
    if og_price is not None:
        if og_price == 0:
            shown = str(og.get("product:price:amount"))[:30]
            problems.append(f"Open Graph product:price:amount is {shown}"
                            + (f" {og_currency}" if og_currency else " (no currency shown)"))
        if og_currency and country and og_currency != EXPECTED_CURRENCY[country]:
            problems.append(f"Open Graph product:price:currency is {og_currency} but the site is {country} "
                            f"(expected {EXPECTED_CURRENCY[country]})")
    return problems


def _product_price_check(c: Ctx):
    country = _determinable_country(c)
    flagged = [(p, _product_price_problems(p, country)) for p in c.html]
    flagged = [(p, probs) for p, probs in flagged if probs]
    if not flagged:
        return
    expected = EXPECTED_CURRENCY.get(country)
    c.add(key="product-price-bad", module="Content",
          title=f"{len(flagged)} product page{'s' if len(flagged) != 1 else ''} show a $0.00, missing or wrong-currency price",
          detail="Product metadata carries a $0.00 price, no price at all, or the wrong currency for the site's country (audit PB-19: $0.00 USD on a UK site). A $0.00 price tells a shopper the product is free — or the shop is broken — a missing price means they cannot buy, and the wrong currency reads as a foreign shop and breaks price comparison.",
          fix="Check the shop's currency settings (WooCommerce → Settings → General → Currency) and the Product schema or Merchant Center feed on each page below: set the real price" + (f" in {expected}" if expected else " in the site's own currency") + ". Then re-crawl to confirm the prices read correctly.",
          impact=3, effort=1,
          pages=[p["url"] for p, _ in flagged],
          evidence={p["url"]: "; ".join(probs) for p, probs in flagged[:20]})


# ---------- Template demo content left live (B-N23, audit JR-01) ----------
# junkreliefsquad.com is a junk-removal site built on the Clany Eco
# house-cleaning template, and the template's content is still live on
# it: /palo-alto/ and /hayward/ show "The Ideal Cleaning Services in
# Atlanta", Atlanta neighbourhoods, atlanta@clanyeco.com and a New York
# address, while /free-quote/ is a house-cleaning booking form. A
# visitor — and Google — sees the wrong business in the wrong city.
#
# What counts as "another business" vs the site's own entity:
# - Own brand: the most common brand the site itself declares
#   (og:site_name / schema names), most common wins. A brand is foreign
#   only when it is declared on FEWER pages than the main brand and is
#   neither the same brand, a short form of it, nor a spelling variant
#   of it — a variant ("Pack Boxes Co UK" for "Pack Boxes UK", same first
#   word) is B-N16's within-site inconsistency, while a wholly different
#   name ("Clany Eco" for "Junk Relief Squad", different first word) is
#   another business. An evenly split site (two brands on as many pages
#   each) is not judged here either: that is B-N16 territory, not a
#   leftover. And a main brand supported by one page only cannot make
#   another brand foreign — with no established own brand, the check
#   stays quiet on brands. Title suffixes are not used as brand
#   evidence: "Pack Boxes UK | Custom Boxes" has a tagline, not a brand,
#   after the separator — but a suffix that matches a foreign brand
#   declared elsewhere does count against the page.
# - Own cities: a major city is the site's own when the site built pages
#   for it (it appears as a URL slug segment on any page), when it is the
#   town of the site's most common NAP address, or when it is named in
#   address form ("City, ST ZIP") on the homepage. Headings are
#   deliberately NOT a source: a heading is a claim, and a template
#   leftover's headings are exactly what is suspect.
# - A foreign city in a heading/title/meta only counts when the page is
#   about a different city (its slug names another gazetteer city) or the
#   page carries another foreign signal (brand, address, or an email on
#   another domain). A lone city name in a heading can be a legitimate
#   mention, so it is not enough on its own. A foreign city in address
#   form (nap cities / addresses: "City, ST ZIP") counts on its own — a
#   postal address is not a passing mention. A foreign email domain never
#   flags a page on its own here (the foreign-emails check owns that);
#   it only corroborates a heading city. Blog pages never contribute a
#   heading city: blogs legitimately discuss other cities, and body copy
#   is not stored by the crawl anyway, so a generic city mention in blog
#   copy can never reach this check at all.

# Major US/UK cities only, and only names that are not ordinary words:
# Washington, Lincoln, Madison, Franklin, Clinton, Jackson, Charlotte
# and Columbus are presidents, surnames or first names as often as they
# are cities; Bath, Reading, Mobile, Orange and Salem are ordinary
# words. A leftover naming a small town is not in this list, so it is
# missed here and left to the LLM review (api/ai_review.py) — a false
# negative, which is the safe direction for a deterministic check.
_MAJOR_CITIES = (
    # US
    "New York", "Los Angeles", "Chicago", "Houston", "Phoenix",
    "Philadelphia", "San Antonio", "San Diego", "Dallas", "San Jose",
    "Austin", "Jacksonville", "Fort Worth", "San Francisco",
    "Indianapolis", "Seattle", "Denver", "Oklahoma City", "Nashville",
    "El Paso", "Boston", "Detroit", "Louisville", "Portland", "Memphis",
    "Las Vegas", "Baltimore", "Milwaukee", "Albuquerque", "Tucson",
    "Mesa", "Sacramento", "Atlanta", "Kansas City", "Colorado Springs",
    "Omaha", "Raleigh", "Miami", "Long Beach", "Virginia Beach",
    "Oakland", "Minneapolis", "Tulsa", "Bakersfield", "Wichita",
    "Arlington", "Tampa", "New Orleans", "Aurora", "Anaheim",
    "Santa Ana", "St. Louis", "Riverside", "Corpus Christi", "Lexington",
    "Henderson", "Stockton", "St. Paul", "Cincinnati", "St. Petersburg",
    "Pittsburgh", "Greensboro", "Plano", "Orlando", "Irvine", "Newark",
    "Durham", "Chula Vista", "Toledo", "Fort Wayne", "Laredo",
    "Jersey City", "Chandler", "Lubbock", "Scottsdale", "Reno", "Buffalo",
    "Gilbert", "Glendale", "North Las Vegas", "Winston-Salem",
    "Chesapeake", "Norfolk", "Fremont", "Boise", "Richmond",
    "Baton Rouge", "Spokane", "Des Moines", "Tacoma", "San Bernardino",
    "Modesto", "Fontana", "Santa Clarita", "Birmingham", "Oxnard",
    "Fayetteville", "Moreno Valley", "Rochester", "Hialeah", "Yonkers",
    "Salt Lake City", "Grand Rapids", "Little Rock", "Fort Lauderdale",
    "Knoxville", "Worcester", "Newport News", "Brownsville",
    "Santa Rosa", "Oceanside", "Eugene", "Springfield", "Providence",
    "Fort Collins", "Alexandria", "Cleveland",
    # Bay Area service cities from the JR-10 areas-served evidence
    # (B-N27): the menu/homepage comparison needs them, and the other
    # gazetteer checks (B-N23, B-N31, B-N35) read the same list.
    "Berkeley", "Concord", "Hayward", "Palo Alto", "Walnut Creek",
    "Alameda",
    # SD-07 / B-N49 evidence cities: Beverly Hills and Menlo Park are
    # the off-market targets on shelbydesigngroup.com, and neither is
    # a top-100 city — but both names are distinctive, not ordinary
    # words, so they belong in the gazetteer like the Bay Area cities.
    "Beverly Hills", "Menlo Park",
    # UK
    "London", "Manchester", "Leeds", "Glasgow", "Liverpool", "Bristol",
    "Edinburgh", "Sheffield", "Cardiff", "Belfast", "Newcastle",
    "Nottingham", "Leicester", "Coventry", "Bradford", "Plymouth",
    "Derby", "Southampton", "Portsmouth", "Oxford", "Cambridge",
    "Brighton", "York", "Hull", "Stoke-on-Trent", "Sunderland", "Swansea",
    "Bournemouth", "Middlesbrough", "Blackpool",
)

# Consumer inboxes, not businesses: a gmail address is not another
# business, so it never corroborates a foreign city.
_FREEMAIL_DOMAINS = {"gmail.com", "googlemail.com", "yahoo.com", "hotmail.com",
                     "outlook.com", "live.com", "msn.com", "icloud.com", "me.com",
                     "aol.com", "protonmail.com", "proton.me", "gmx.com", "mail.com"}

BLOG_PATH_MARKERS = ("blog", "news", "posts", "articles")


def _norm_text(s: str) -> str:
    """Lowercase, hyphens/periods/underscores to spaces, one space each."""
    return re.sub(r"\s+", " ", re.sub(r"[.\-_]+", " ", (s or "").lower())).strip()


_CITY_BY_NORM = {_norm_text(c): c for c in _MAJOR_CITIES}
_CITY_RE = re.compile(r"\b(?:" + "|".join(
    re.escape(n) for n in sorted(_CITY_BY_NORM, key=len, reverse=True)) + r")\b")


def _find_cities(text: str) -> list[str]:
    """Major cities named in text, as written in the gazetteer, in order, deduped."""
    out = []
    for m in _CITY_RE.finditer(_norm_text(text)):
        name = _CITY_BY_NORM[m.group(0)]
        if name not in out:
            out.append(name)
    return out


# Countries, for the off-market check (B-N49) only: SD-07's trivia
# posts chase "celebrities in Quinta do Lago, Portugal", and Portugal
# is a country, not a city, so the city gazetteer cannot see it. Kept
# deliberately small and unambiguous — Georgia (a US state), Turkey
# (a bird and a dish), Chad and Mali (given names) and the like are
# left out, because a title naming them is as likely to mean the
# other thing. "America" and "USA" are in the list but never flag on
# their own: _home_countries below treats the site's own country as
# home, and when the site's country cannot be determined at all both
# the UK and US names are treated as home, so a post naming England
# on an undetermined site stays quiet instead of being flagged on a
# guess. The same word-boundary matching as _find_cities applies, so
# "American" never matches "America".
_OFF_MARKET_COUNTRIES = (
    "United States", "United States of America", "USA", "America",
    "United Kingdom", "Great Britain", "England", "Scotland", "Wales",
    "Northern Ireland",
    "Portugal", "Spain", "France", "Italy", "Germany", "Netherlands",
    "Belgium", "Switzerland", "Austria", "Greece", "Ireland", "Poland",
    "Sweden", "Norway", "Denmark", "Finland", "Iceland", "Croatia",
    "Czech Republic",
    "Canada", "Mexico", "Brazil", "Argentina", "Chile", "Colombia",
    "Peru", "Costa Rica", "Panama",
    "Japan", "China", "India", "Thailand", "Vietnam", "Indonesia",
    "Malaysia", "Singapore", "Philippines", "South Korea", "Pakistan",
    "Australia", "New Zealand",
    "South Africa", "Egypt", "Morocco", "Kenya", "Nigeria",
    "Israel", "Saudi Arabia", "United Arab Emirates", "Qatar",
    "Russia", "Ukraine",
)

_COUNTRY_BY_NORM = {_norm_text(cn): cn for cn in _OFF_MARKET_COUNTRIES}
_COUNTRY_RE = re.compile(r"\b(?:" + "|".join(
    re.escape(n) for n in sorted(_COUNTRY_BY_NORM, key=len, reverse=True)) + r")\b")


def _find_countries(text: str) -> list[str]:
    """Countries named in text, as written in the gazetteer, in order, deduped."""
    out = []
    for m in _COUNTRY_RE.finditer(_norm_text(text)):
        name = _COUNTRY_BY_NORM[m.group(0)]
        if name not in out:
            out.append(name)
    return out


def _is_blog_page(url: str) -> bool:
    return any(seg in BLOG_PATH_MARKERS for seg in urlsplit(url or "").path.lower().split("/"))


def _prominent_texts(page: dict) -> list[str]:
    """Text a visitor actually reads in a prominent place: title, meta
    description, og title/description, H1s and main-zone headings, footer
    text. Body copy is not stored by the crawl, so it is never seen here."""
    texts = [page.get("title") or "", page.get("meta_description") or "",
             (page.get("og") or {}).get("og:title") or "",
             (page.get("og") or {}).get("og:description") or ""]
    texts += [h for h in (page.get("h1") or [])]
    texts += [h.get("t") or "" for h in (page.get("heads") or []) if h.get("z") == "main"]
    texts += [f.get("text") or "" for f in (page.get("footers") or [])]
    return [t for t in texts if t]


def _declared_brands(page: dict) -> list[str]:
    """Brand strings the page states as its own identity: og:site_name
    and schema organisation names. Title suffixes are NOT used here (see
    the B-N23 note above)."""
    out: list[str] = []

    def add(s):
        s = (s or "").strip()
        if s and s not in out:
            out.append(s)

    add((page.get("og") or {}).get("og:site_name"))
    for n in ((page.get("nap") or {}).get("schema") or {}).get("names") or []:
        add(n)
    return out


def _main_and_foreign_brands(c: Ctx) -> tuple[str, list[str]]:
    """The site's own brand and the foreign brands declared on it.

    Counted from declared brands only (og:site_name + schema names),
    most common wins. A brand is foreign only when it is declared on
    fewer pages than the main brand and is neither the same brand, a
    short form of it, nor a spelling variant of it. An evenly split site
    is B-N16's within-site inconsistency, not a leftover, and a site
    with no declared brand at all has no own brand to judge against.
    Returns ("", []) when nothing is declared anywhere."""
    counts: Counter = Counter()
    display: dict[str, str] = {}
    for p in c.html:
        for s in _declared_brands(p):
            n = _norm_brand(s)
            if not n:
                continue
            counts[n] += 1
            display.setdefault(n, s.strip())
    if not counts:
        return "", []
    main_norm, main_count = counts.most_common(1)[0]
    main = display[main_norm]
    foreign = []
    for norm, count in counts.items():
        if count >= main_count:
            continue
        s = display[norm]
        if not _same_brand(s, main) and not _is_variant(s, main):
            foreign.append(s)
    return main, foreign


def _site_own_cities(c: Ctx) -> set[str]:
    """Cities that are the site's own, by structure, not by claim: slug
    segments on any page, the town of the most common NAP address, and
    address-form cities on the homepage. Headings are not a source (see
    the B-N23 note above)."""
    own: set[str] = set()
    for p in c.html:
        for seg in urlsplit(p.get("url") or "").path.split("/"):
            own.update(_find_cities(seg.replace("-", " ")))
    own.update(_find_cities(_site_nap(c)["address"]))
    for p in c.html:
        if (urlsplit(p.get("url") or "").path or "/") == "/":
            for city in ((p.get("nap") or {}).get("cities") or []):
                own.update(_find_cities(city.split(",")[0]))
    return own


def _template_signals(page: dict, *, foreign_brands: list[str],
                      own_cities: set[str], site_domain: str) -> list[str]:
    """Evidence phrases for template demo content on this page, or []."""
    nap = page.get("nap") or {}
    signals: list[str] = []

    # Foreign brand: declared on the page (og:site_name, schema name, or
    # a title suffix matching a foreign brand declared elsewhere), or
    # named in a heading/title/meta/footer.
    brand_hits: list[str] = []
    title_suffix = ""
    parts = _TITLE_SEP.split(page.get("title") or "")
    if len(parts) > 1:
        title_suffix = parts[-1].strip()
    for s in _declared_brands(page) + ([title_suffix] if title_suffix else []):
        for fb in foreign_brands:
            if _same_brand(s, fb) and fb not in brand_hits:
                brand_hits.append(fb)
    for fb in foreign_brands:
        if fb in brand_hits:
            continue
        if any(re.search(r"\b" + re.escape(_norm_text(fb)) + r"\b", _norm_text(t))
               for t in _prominent_texts(page)):
            brand_hits.append(fb)
    for fb in brand_hits:
        signals.append(f"names another business: {fb}")

    # Foreign email domain: corroboration only, never a flag on its own.
    foreign_email = ""
    for e in (nap.get("emails") or []) + (nap.get("emails_text") or []):
        e = (e or "").strip().lower()
        if "@" not in e:
            continue
        domain = bare_host(e.split("@", 1)[1])
        if domain and not _is_own(domain, site_domain) and domain not in _FREEMAIL_DOMAINS:
            foreign_email = e
            break

    if own_cities:
        # Foreign city in address form: a postal address is not a
        # passing mention, so it counts on its own.
        address_cities: list[str] = []
        for city in (nap.get("cities") or []):
            address_cities += _find_cities(city.split(",")[0])
        for a in (nap.get("addresses") or []):
            address_cities += _find_cities(a)
        for city in dict.fromkeys(address_cities):
            if city not in own_cities:
                signals.append(f"address names {city}")

        # Foreign city in a heading/title/meta: only when the page is
        # about a different city (its slug names another gazetteer city)
        # or the page carries another foreign signal; never on a blog
        # page, which legitimately discusses other cities.
        if not _is_blog_page(page.get("url") or ""):
            slug_cities: set[str] = set()
            for seg in urlsplit(page.get("url") or "").path.split("/"):
                slug_cities.update(_find_cities(seg.replace("-", " ")))
            heading_cities: list[str] = []
            for t in _prominent_texts(page):
                heading_cities += _find_cities(t)
            other_signal = bool(signals) or bool(foreign_email)
            for city in dict.fromkeys(heading_cities):
                if city in own_cities:
                    continue
                if slug_cities - {city} or other_signal:
                    signals.append(f"heading names {city}")
                    break

    if signals and foreign_email:
        signals.append(f"email {foreign_email} is on another domain")
    return signals


def _template_demo_content_check(c: Ctx):
    _, foreign_brands = _main_and_foreign_brands(c)
    own_cities = _site_own_cities(c)
    if not foreign_brands and not own_cities:
        return  # nothing to judge foreign against
    site_domain = _site_domain(c)
    flagged = []
    for p in c.html:
        signals = _template_signals(p, foreign_brands=foreign_brands,
                                    own_cities=own_cities, site_domain=site_domain)
        if signals:
            flagged.append((p, signals))
    if not flagged:
        return
    c.add(key="template-demo-content", module="Content",
          title=f"{len(flagged)} page{'s' if len(flagged) != 1 else ''} still show another business's template content",
          detail=("These pages still carry content from the template or demo the site was built from — "
                  "another business's name, city or email address — instead of this business's own. "
                  "Visitors and Google both read the wrong business in the wrong city, so enquiries go "
                  "elsewhere and the pages cannot rank for this business's own services. "
                  "Only positive evidence is flagged: a brand the site itself declares that is not this "
                  "business, a postal address in another city, or a major city in a heading on a page "
                  "about a different city or alongside another foreign detail. The site's own brand and "
                  "service cities, and ordinary city mentions in blog posts, are never flagged."),
          fix=("Open each page below and replace the other business's content with this business's own: "
               "brand name in the title, headings and footer, the city the page is actually about, and "
               "contact details on this site's own domain. Delete demo pages that have no real equivalent "
               "(for example a template's quote or booking form) or redirect them to the matching real page. "
               "Then re-crawl to confirm no foreign brand, city or email remains."),
          impact=3, effort=2,
          pages=[p["url"] for p, _ in flagged],
          evidence={p["url"]: "; ".join(s[:160] for s in signals[:4]) for p, signals in flagged[:20]})


# ---------- Business city, shared by B-N31 and B-N35 (audit RO-01, RO-06) ----------
# rightonappliance.com is a Tucson appliance-repair business, and two
# of its problems are city problems: the city misspelled "tucosn" in
# headings (RO-01) and an image named Dryer-Repair-in-Largo-FL, a
# Florida city, on a Tucson site (RO-06). Both checks need the same
# input — the business's home city — determined once, here, so the two
# checks can never disagree about it. If no city can be determined,
# both stay quiet: a guessed city would flag the site's own content.
#
# Sources, in order. NAP/GBP first: the town of the site's most common
# NAP address, then the most common "City, ST" the crawl recorded, then
# the city in the Google listing's formatted address (ctx.nap_listing).
# Fallback: the most common gazetteer city in URL slug segments and
# headings — the city the site itself writes about most. The fallback
# needs at least two mentions: a single slug or heading naming a city
# is a claim about one page, not the business's home city. Headings are
# a fallback source only — a heading is a claim, and B-N23 already
# established that a claim alone never defines the site's own city —
# but with no NAP and no listing at all, the site's own repeated
# headings and slugs are the only evidence there is.

_US_STATE_ZIP = re.compile(r"^[A-Z]{2}\s+\d{5}(?:-\d{4})?$")


def _city_from_address(addr: str) -> str:
    """City from a comma-separated address, or "" when it has none.

    US: the segment before "ST 12345" ("123 Main St, Tucson, AZ 85701"
    -> "Tucson"). UK: the text before the postcode in its segment
    ("12 High Street, Birmingham B1 1AA" -> "Birmingham").
    International: the last segment, country names skipped ("Shop 12,
    Jumeirah Beach Road, Jumeirah, Dubai" -> "Dubai"). Last resort:
    a gazetteer city named anywhere in the address.
    """
    parts = [p.strip() for p in (addr or "").split(",") if p.strip()]
    for i, seg in enumerate(parts):
        if _US_STATE_ZIP.match(seg) and i > 0:
            return parts[i - 1]
    for i, seg in enumerate(parts):
        m = UK_POSTCODE.search(seg)
        if m:
            town = seg[:m.start()].strip()
            if town:
                return town
            if i > 0:
                return parts[i - 1]
    found = _find_cities(addr or "")
    if found:
        return found[0]
    # No postcode and no gazetteer city: the last segment of a
    # multi-segment address is its city, walking back past a
    # trailing country ("..., Dubai, United Arab Emirates"), past a
    # bare state code ("..., Cupertino, CA") and past a segment with
    # a number (an area such as "Arabian Ranches 2", never a city).
    for seg in reversed(parts):
        if seg.upper() in COUNTRY_NAMES:
            continue
        if re.fullmatch(r"[A-Z]{2}", seg.upper()):
            continue
        if re.search(r"\d", seg):
            continue
        return seg
    return ""


def _canonical_city(name: str) -> str:
    """Gazetteer spelling when the name is a gazetteer city, else as written."""
    return _CITY_BY_NORM.get(_norm_text(name), (name or "").strip())


def business_city(c: Ctx) -> str:
    """The business's home city, or "" when it cannot be determined.

    Never guesses: every source is the site's own statement (its NAP,
    its Google listing) or the city it writes about most, and a lone
    mention is not enough to name the business's city.
    """
    city = _city_from_address(_site_nap(c)["address"])
    if city:
        return _canonical_city(city)
    cities = Counter(city for p in c.html
                     for city in ((p.get("nap") or {}).get("cities") or []))
    if cities:
        return _canonical_city(cities.most_common(1)[0][0].split(",")[0].strip())
    city = _city_from_address((c.nap_listing or {}).get("address") or "")
    if city:
        return _canonical_city(city)
    mentions: Counter = Counter()
    for p in c.html:
        seen: set[str] = set()
        for seg in urlsplit(p.get("url") or "").path.split("/"):
            seen.update(_find_cities(seg.replace("-", " ")))
        for h in (p.get("h1") or []):
            seen.update(_find_cities(h))
        for h in (p.get("heads") or []):
            if h.get("z") == "main":
                seen.update(_find_cities(h.get("t") or ""))
        mentions.update(seen)
    if mentions:
        city, count = mentions.most_common(1)[0]
        if count >= 2:
            return city
    return ""


def _levenshtein(a: str, b: str, cap: int = 2) -> int:
    """Edit distance, capped: returns cap + 1 as soon as it exceeds cap.

    A transposition ("tucosn" for "tucson") costs 2 plain edits, so a
    cap of 2 is what catches a swapped pair of letters. The early exit
    keeps this cheap on the long tokens it will never match.
    """
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _is_city_nearmiss(token: str, city: str) -> bool:
    """Is this token a misspelling of the business city?

    Same technique as the brand-inconsistent check in site_quality
    (SequenceMatcher, same first letter) — but the brand threshold of
    0.85 misses the evidence case ("tucosn" for "tucson" scores 0.833),
    so a token also counts when it is within edit distance 2 and still
    similar (ratio > 0.7). Guards, so ordinary words stay quiet: at
    least 4 letters; a real city name is never a typo of another city;
    a plural ("Baths" for "Bath", "Leed" for "Leeds") is a different
    word, not a misspelling.
    """
    t, g = (token or "").lower(), (city or "").lower()
    if t == g or len(t) < 4 or len(g) < 4:
        return False
    if t[0] != g[0]:
        return False
    if _norm_text(t) in _CITY_BY_NORM:
        return False
    if t.startswith(g) and t[len(g):] in ("s", "es"):
        return False
    if g.startswith(t) and g[len(t):] in ("s", "es"):
        return False
    ratio = SequenceMatcher(None, t, g).ratio()
    if ratio > 0.85:
        return True
    return ratio > 0.7 and _levenshtein(t, g) <= 2


def _city_typos_in_text(text: str, city: str) -> list[str]:
    """Misspellings of the business city in text, as written, deduped.

    Whole-city windows ("New Yrok" for "New York") and, for a
    multi-word city, single tokens against each city word ("Yrok" for
    "York"). Single-word cities are covered by the whole-city pass.
    """
    words = [m.group(0) for m in re.finditer(r"[A-Za-z]+", text or "")]
    if not words:
        return []
    city_words = city.split()
    targets = [(len(city_words), city)]
    if len(city_words) > 1:
        targets += [(1, w) for w in city_words]
    out: list[str] = []
    for size, target in targets:
        for i in range(len(words) - size + 1):
            cand = " ".join(words[i:i + size])
            if _is_city_nearmiss(cand, target) and cand not in out:
                out.append(cand)
    return out


def _city_typos_on_page(page: dict, city: str) -> dict[str, tuple[str, str]]:
    """Distinct city misspellings on this page: {typo: (where, text)}.

    Heading, title and meta positions only — the crawl stores no body
    copy, so a typo that appears only in a paragraph is not visible to
    this check (or to any other check).
    """
    located: list[tuple[str, str]] = (
        [("H1", h) for h in (page.get("h1") or [])]
        + [("title", page.get("title") or ""),
           ("meta description", page.get("meta_description") or ""),
           ("og:title", (page.get("og") or {}).get("og:title") or ""),
           ("og:description", (page.get("og") or {}).get("og:description") or "")]
        + [("heading", h.get("t") or "") for h in (page.get("heads") or [])
           if h.get("z") == "main"])
    out: dict[str, tuple[str, str]] = {}
    for where, text in located:
        for typo in _city_typos_in_text(text, city):
            out.setdefault(typo, (where, text))
    return out


def _city_name_typo_check(c: Ctx):
    """City-name typo (B-N31, audit RO-01): the target city misspelled
    in an H1, title or meta/og text ("tucosn" for Tucson)."""
    city = business_city(c)
    if not city:
        return
    flagged = [(p, _city_typos_on_page(p, city)) for p in c.html]
    flagged = [(p, typos) for p, typos in flagged if typos]
    if not flagged:
        return
    first_typo = next(iter(flagged[0][1]))
    c.add(key="city-name-typo", module="Content",
          title=f"{len(flagged)} page{'s' if len(flagged) != 1 else ''} misspell {city} in a heading, title or meta text",
          detail=(f"These pages write the business's own city as a misspelling — for example \"{first_typo}\" for "
                  f"\"{city}\" (audit RO-01). Google reads the heading, title and description to decide what a page "
                  f"is about, so a page whose H1 never spells {city} correctly cannot rank for \"{city}\" searches, "
                  f"and visitors read the typo as careless. Only near-miss spellings of {city} itself are flagged — "
                  f"other words, and other real city names, are left alone. Body copy is not stored by the crawl, so "
                  f"a typo that appears only in a paragraph is not visible here — check the intro copy on these "
                  f"pages too."),
          fix=f"Replace the misspelling with {city} in the heading, title and meta description on each page below — "
              f"in the page editor for headings, and in the SEO plugin for the title and description. Then re-crawl "
              f"to confirm the city is spelled correctly everywhere.",
          impact=3, effort=1,
          pages=[p["url"] for p, _ in flagged],
          evidence={p["url"]: "; ".join(f"\"{typo}\" in {where} \"{text[:80]}\" — looks like {city}"
                                        for typo, (where, text) in list(typos.items())[:3])
                    for p, typos in flagged[:20]})


# ---------- Off-market content (B-N49, audit SD-07) ----------
# shelbydesigngroup.com, a Palm Desert interior-design business,
# publishes around 20 bathroom posts targeting Beverly Hills (plus one
# Menlo Park), around 19 kitchen posts targeting Los Angeles, and
# several posts chasing celebrity/trivia searches (Kardashian house,
# Justin Bieber house, which hotel owns La Quinta, who lives at
# Madison Club, celebrities in Quinta do Lago, Portugal). The LLM
# review (api/ai_review.py, a separate round-19 worker) judges the
# trivia drift; this is the deterministic half: a post whose title
# names a gazetteer city or country the business does not serve.
#
# The service area is not a third detector: it is the union of the
# machinery already in the tree — business_city(c) above (the home
# city, NAP/listing first, most-mentioned city as fallback) and the
# B-N27 menu/homepage area sets from checks/navigation.py
# (nav_entries + _menu_areas + _homepage_claimed_areas). The import
# is local because navigation imports this module, so a top-level
# import would be circular; by the time a check runs, both modules
# are loaded. Slug cities are deliberately NOT part of the service
# area: a slug is a claim about one page, and the off-market posts'
# own slugs name the off-market cities — counting them as served
# would silence the very posts this check exists to flag. That is
# also why B-N23's _site_own_cities is not reused here.
#
# Guards, all in the safe (quiet) direction:
# - no service area determinable at all (no home city, no menu areas,
#   no homepage claims) -> quiet: every place token would be a guess;
# - the home city and every service-area city never flag;
# - a country that is (or may be) the site's own never flags — see
#   _home_countries;
# - the title is the trigger and the slug only corroborates: a slug
#   naming a place with no place in the title stays quiet, so a
#   targeting slug on an otherwise placeless title is missed here
#   and left to the LLM review;
# - the homepage never flags: its title is the site's identity, and
#   its area claims are B-N27's job, not this check's;
# - only gazetteer places count, matched on word boundaries, so
#   "Los" inside "Close" and "New York" inside "New Yorker" stay
#   quiet, and a place the gazetteer does not know (Quinta do Lago,
#   Madison Club, La Quinta, a small town) is missed here and left
#   to the LLM review.

_HOME_COUNTRIES = {
    "UK": {"United Kingdom", "Great Britain", "England", "Scotland",
           "Wales", "Northern Ireland"},
    "US": {"United States", "United States of America", "USA", "America"},
}


def _service_area_cities(c: Ctx) -> set[str]:
    """Cities the business serves: home city + menu areas + homepage claims."""
    area: set[str] = set()
    home = business_city(c)
    if home:
        area.add(home)
    # Local import: checks/navigation.py imports this module (see above).
    from checks.navigation import (_homepage, _homepage_claimed_areas,
                                   _menu_areas, nav_entries)
    area.update(_menu_areas(nav_entries(c)))
    home_page = _homepage(c)
    if home_page is not None:
        area.update(_homepage_claimed_areas(home_page))
    return area


def _home_countries(c: Ctx) -> set[str]:
    """Country names that are (or may be) the site's own, never flagged.

    From _determinable_country: a UK site never flags England, a US
    site never flags America. When the site's country cannot be
    determined at all, both sets count as home — a post naming
    England on an undetermined site stays quiet rather than being
    flagged on a guess about which side of the Atlantic the site is on.
    """
    country = _determinable_country(c)
    if country in _HOME_COUNTRIES:
        return set(_HOME_COUNTRIES[country])
    return set().union(*_HOME_COUNTRIES.values())


def _title_places(page: dict) -> list[str]:
    """Gazetteer cities and countries named in the page title, in order, deduped."""
    out: list[str] = []
    for place in _find_cities(page.get("title") or "") + _find_countries(page.get("title") or ""):
        if place not in out:
            out.append(place)
    return out


def _slug_places(page: dict) -> list[str]:
    """Gazetteer cities and countries named in the URL slug segments, in order, deduped."""
    out: list[str] = []
    for seg in urlsplit(page.get("url") or "").path.split("/"):
        for place in _find_cities(seg.replace("-", " ")) + _find_countries(seg.replace("-", " ")):
            if place not in out:
                out.append(place)
    return out


def _off_market_content_check(c: Ctx):
    """Off-market content (B-N49, audit SD-07): posts targeting a city
    or country the business does not serve."""
    area = _service_area_cities(c)
    if not area:
        return
    home_countries = _home_countries(c)
    flagged = []
    for p in c.html:
        if (urlsplit(p.get("url") or "").path or "/") == "/":
            continue  # homepage: B-N27 judges its claims, not this check
        places = [pl for pl in _title_places(p)
                  if pl not in area and pl not in home_countries]
        if not places:
            continue
        slug_places = _slug_places(p)
        flagged.append((p, places, [pl for pl in places if pl in slug_places]))
    if not flagged:
        return
    area_list = ", ".join(sorted(area))
    c.add(key="off-market-content", module="Content",
          title=(f"{len(flagged)} page targets a city or country outside the service area"
                   if len(flagged) == 1 else
                   f"{len(flagged)} pages target cities or countries outside the service area"),
          detail=(f"These pages target places this business does not serve — {', '.join(sorted({pl for _, places, _ in flagged for pl in places}))} — "
                  f"while the service area the site itself states is {area_list} (audit SD-07: around 20 bathroom posts "
                  f"target Beverly Hills and around 19 kitchen posts target Los Angeles on a Palm Desert business). A post "
                  f"that targets a city the business does not work in cannot bring a real enquiry, and it spends crawl "
                  f"budget and ranking signals on searches the business cannot serve, while the pages for its own area "
                  f"compete with it. Only gazetteer cities and countries named in the page title are flagged — the "
                  f"business's home city and service-area cities never flag, a post with no place in its title stays "
                  f"quiet, and a place the gazetteer does not know (a small town, a resort, a celebrity address) is "
                  f"left to the AI review."),
          fix=("For each page below, decide whether the business actively takes projects in that place: if it does, "
               "add the place to the service-area list on the homepage and the main menu so the area is stated "
               "consistently; if it does not, noindex the post or remove it and redirect the URL to the matching "
               "service page. Do not just retitle the post — the URL and any internal links targeting that place "
               "need the same decision. Then re-crawl to confirm no off-market titles remain."),
          impact=3, effort=2,
          pages=[p["url"] for p, _, _ in flagged],
          evidence={p["url"]: "title names " + ", ".join(places)
                    + (f"; URL also names {', '.join(slug_places)}" if slug_places else "")
                    for p, places, slug_places in flagged[:20]})


def _unsquash_service(squashed: str) -> tuple[str, ...]:
    """Split a squashed service phrase back into words: "washingmachine"
    -> ("washing", "machine"), "dishwasher" -> ("dish", "washer"), a
    one-word service -> itself. The second words are the B-N32 list."""
    for second in _WS_SECONDS:
        if squashed.endswith(second) and len(squashed) > len(second):
            return (squashed[:-len(second)], second)
    return (squashed,)


def _service_surface_phrases(service: str) -> list[tuple[str, ...]]:
    """Word phrases that name this service in body copy: the canonical
    phrase plus every alias that maps to it ("refrigerator" <- "fridge",
    "fridges", "refrigerators"; "washingmachine" <- "washer", "washers";
    "dishwasher" <- "dishwasher" spelled as two words, "dish washer")."""
    phrases = [_unsquash_service(service)]
    for alias, canon in _WS_ALIASES.items():
        if canon == service:
            phrases.append(_unsquash_service(alias))
    return list(dict.fromkeys(phrases))


def _service_phrase_res(service: str) -> list[re.Pattern]:
    """Word-boundary regexes for the phrases naming a service, each word
    allowing a trailing plural "s" ("refrigerator" also matches
    "refrigerators", "washing machine" also matches "washing machines").
    A word that already ends in "s" gets no extra one, so "fridges"
    cannot match "fridge" with a letter missing."""
    res = []
    for phrase in _service_surface_phrases(service):
        pat = r"\b" + r"\s+".join(re.escape(w) + ("" if w.endswith("s") else "s?")
                                 for w in phrase) + r"\b"
        res.append(re.compile(pat))
    return res


def _services_named_in_block(norm_text: str, service_res: dict) -> list[str]:
    """Services in the site's own vocabulary named in this block's
    normalised text, in vocabulary order."""
    return [s for s, res in service_res.items()
            if any(rx.search(norm_text) for rx in res)]


def _copy_paste_contamination_check(c: Ctx):
    """Copy-paste contamination (B-N33, audit RO-03): text about service
    A on service B's page — the Microwave page's About section mentions
    refrigerator issues, and the Washing Machine intro says "Maching
    Machine Repair".

    The service vocabulary is the site's own, exactly as B-N32 derives
    it: the first content word(s) of every indexable page's last URL
    segment, aliases folded in, so there is no hardcoded service list
    and the check works on any trade site. The shared blocks are the
    "Content block" flags the crawler recorded at parse time
    (crawler/extract.py: content_block_flags): one per distinct
    sentence of at least 8 words / 40 characters in main-zone text, so
    a block is found even when it occurs only once on each page. A
    page is flagged only when a block it shares with another page
    names exactly one service, and that service is not its own:

    - same-service shared block stays quiet: a shared intro on two
      fridge pages names the pages' own service;
    - a block naming no known service stays quiet: generic copy that
      happens to repeat is not contamination;
    - a block naming several services stays quiet: "we repair
      refrigerators, microwaves and dryers" is a cross-sell list, not
      copy about one other service;
    - a block on one page only stays quiet: without a second page
      carrying it, there is no copy-paste to see.

    Limits: only verbatim sentences of at least 8 words / 40
    characters in main-zone text are recorded, and only the first 20
    per page, so a reworded paste, a short pasted line, or a paste
    late on a long page is missed; two different sentences sharing
    their first 200 characters group as one block; a service the site
    never offers on its own page is not in the vocabulary, so text
    about it is out of scope here.
    """
    raw_services = {}
    for p in c.indexable:
        s = _slug_service(p["url"])
        if s:
            raw_services[p["url"]] = s
    vocab = {_norm_service(s, set(raw_services.values())) for s in raw_services.values()}
    if not vocab:
        return
    service_res = {s: _service_phrase_res(s) for s in sorted(vocab)}
    # Shared blocks: normalised block text -> urls carrying it. Every
    # indexable page contributes, even one with no service of its own
    # (/about/, /contact/): sharing with such a page still counts as
    # sharing. Only pages with a slug service can be flagged.
    block_pages: dict[str, list[str]] = {}
    page_blocks: dict[str, list] = {}
    for p in c.indexable:
        seen: set[str] = set()
        blocks = []
        for f in (p.get("flags") or []):
            if f.get("kind") != SHARED_BLOCK_KIND:
                continue
            match = (f.get("match") or "").strip()
            if not match:
                continue
            norm = _norm_sentence(match)
            if not norm or norm in seen:
                continue
            seen.add(norm)
            blocks.append((norm, match))
            block_pages.setdefault(norm, []).append(p["url"])
        page_blocks[p["url"]] = blocks
    flagged = []
    for p in c.indexable:
        slug_svc = raw_services.get(p["url"])
        if not slug_svc:
            continue
        own = _norm_service(slug_svc, vocab)
        hits = []
        for norm, match in page_blocks.get(p["url"], []):
            if len(block_pages.get(norm, [])) < 2:
                continue
            named = _services_named_in_block(norm, service_res)
            if len(named) != 1 or named[0] == own:
                continue
            others = [u for u in block_pages[norm] if u != p["url"]]
            hits.append((match, named[0], others))
        if hits:
            flagged.append((p, hits))
    if not flagged:
        return
    c.add(key="copy-paste-contamination", module="Content",
          title=f"{len(flagged)} page{'s' if len(flagged) != 1 else ''} carry text about a different service than the one their URL names",
          detail=("These pages repeat a sentence from another service's page — word for word, in the main content — "
                  "so the page talks about a service it does not offer (audit RO-03: the Microwave page's About "
                  "section mentions refrigerator issues). A visitor reads about the wrong appliance and cannot tell "
                  "what the page is for, and Google reads a page whose copy belongs to another service, so it "
                  "competes with that service's own page and leaves its own service uncovered. Only verbatim "
                  "sentences shared with another page that name exactly one other service are flagged: shared copy "
                  "about the page's own service, generic repeated copy, and cross-sell lists naming several "
                  "services are left alone."),
          fix=("Open each page below and rewrite the flagged block for the service the page is actually about — a "
               "microwave page should talk about microwaves, not refrigerators — or delete the block if the page "
               "does not need it. Keep shared boilerplate (headers, footers, calls to action) in the template, not "
               "pasted into page copy. Then re-crawl to confirm the other service's text is gone."),
          impact=3, effort=2,
          pages=[p["url"] for p, _ in flagged],
          evidence={p["url"]: "; ".join(
              f"\"{match[:160]}\" names \"{named}\" (also on " +
              ", ".join(others[:2]) + (f" and {len(others) - 2} more" if len(others) > 2 else "") + ")"
              for match, named, others in hits[:3]) for p, hits in flagged[:20]})


def _repeated_content_block_check(c: Ctx):
    """Repeated content block (B-N51 + B-N53, audits SD-14 and AM-04):
    the same sentence or paragraph twice or more within one page.

    One detector serves both items: B-N51 scopes it to thin service
    pages (Shelby's /service/interior-design/, about 110 words with one
    paragraph repeated), B-N53 to any page (Angela Morris's homepage,
    whose Latest Work section repeats the intro sentence "We create
    bespoke designs for residential spaces..."). The signal is read from
    the "Repeated content block" flags the crawler recorded at parse
    time (crawler/extract.py: repeated_block_flags): a verbatim repeat
    of at least 8 words / 40 characters in the main-zone text, so short
    labels such as "Read more" and header/footer/nav text never flag.
    """
    flagged = []
    for p in c.html:
        blocks = [f for f in (p.get("flags") or [])
                  if f.get("kind") == REPEATED_BLOCK_KIND]
        if blocks:
            flagged.append((p, blocks))
    if not flagged:
        return
    c.add(key="repeated-content-block", module="Content",
          title=f"{len(flagged)} page{'s' if len(flagged) != 1 else ''} repeat the same sentence or paragraph within the page",
          detail=("These pages say the same thing twice inside one page — the same sentence or paragraph, word for "
                  "word, in two places (audit SD-14: a thin service page of about 110 words with one paragraph "
                  "repeated; audit AM-04: the same intro sentence twice in different sections). Repeated copy reads "
                  "as unfinished or templated, and on a thin page it wastes the words the page has — the paragraph "
                  "is counted once by a reader but fills the page twice. Only verbatim repeats of at least 8 words "
                  "and 40 characters count, so short labels such as \"Read more\" and text in the header, navigation "
                  "or footer never flag."),
          fix=("Rewrite each repeated block so every section has its own copy: keep the sentence where it belongs "
               "and write a different sentence for the other section — a different detail, example or next step, "
               "not a rewording of the same claim. On a thin service page, replace the repeat with the missing "
               "content (scope, process, real projects, FAQs). Then re-crawl to confirm the repetition is gone."),
          impact=2, effort=2,
          pages=[p["url"] for p, _ in flagged],
          evidence={p["url"]: "; ".join(
              f"\"{(b.get('match') or '')[:160]}\" appears {b.get('count') or 2} times"
              for b in blocks[:3]) for p, blocks in flagged[:20]})


def run(c: Ctx):
    _copy_paste_contamination_check(c)
    _repeated_content_block_check(c)
    _city_name_typo_check(c)
    _off_market_content_check(c)
    _product_price_check(c)
    _template_demo_content_check(c)
    legal = [p for p in c.html if _is_legal_page(p.get("url") or "")]
    if not legal:
        return
    flagged = [(p, _legal_placeholders(p)) for p in legal]
    flagged = [(p, f) for p, f in flagged if f]
    if flagged:
        c.add(key="legal-placeholder", module="Content",
              title=f"{len(flagged)} legal page{'s' if len(flagged) != 1 else ''} still show{'s' if len(flagged) == 1 else ''} template placeholders",
              detail="Privacy, terms and cookie pages still carry the template they were copied from — [Your Company Address], [Company Name] and similar brackets, or leftover lorem ipsum. A visitor cannot tell who holds their data, and search engines read unfinished pages as low quality.",
              fix="Open each page below and replace every bracketed placeholder with the business's real name, address and contact details. Then re-crawl to confirm none remain.",
              impact=3, effort=1,
              pages=[p["url"] for p, _ in flagged],
              evidence={p["url"]: ", ".join(f[:120] for f in found[:5]) for p, found in flagged[:20]})
    main = _site_nap(c)["name"]
    if main:
        mismatched = [(p, _brand_variants(p, main)) for p in legal]
        mismatched = [(p, v) for p, v in mismatched if v]
        if mismatched:
            c.add(key="legal-brand-mismatch", module="Content",
                  title=f"The business name is written differently on {len(mismatched)} legal page{'s' if len(mismatched) != 1 else ''}",
                  detail=f"Most of the site calls the business \"{main}\", but the legal pages below use another spelling. Legal pages are where the business's identity matters most — a different name there reads as a different business, and a privacy policy in another company's name may not cover this one at all.",
                  fix=f"Use \"{main}\" exactly — same spelling, same words — on every legal page: title, headings, body copy and schema. Then re-crawl to confirm the variants are gone.",
                  impact=2, effort=1,
                  pages=[p["url"] for p, _ in mismatched],
                  evidence={p["url"]: f"Site brand: {main}; also written: " + ", ".join(v)
                            for p, v in mismatched[:20]})
