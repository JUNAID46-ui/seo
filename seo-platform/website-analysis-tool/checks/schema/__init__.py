"""Module 5: structured data, validated and checked against page type."""
import re
from urllib.parse import urlsplit

from checks.content_integrity import _find_cities
from checks.context import Ctx
from checks.onpage import _WS_STOP  # onpage imports only checks.context + crawler.parse: no cycle

# (URL path pattern, schema types that satisfy it, label, impact)
PAGE_TYPES = [
    (r"/(blog|news|articles?|posts?|insights|guides?)/", r"Article|BlogPosting|NewsArticle", "Article or BlogPosting", 2),
    (r"/(products?|shop|store|item)/", r"Product", "Product (with Offer)", 3),
    (r"/(services?)/", r"Service|LocalBusiness", "Service", 2),
]


def run(c: Ctx):
    if c.html and not any(t != "INVALID_JSON" for p in c.html for t in p["schema_types"]):
        c.add(key="schema-none-sitewide", module="Schema", title="No structured data anywhere on the site", impact=2, effort=2,
              detail=f"None of the {len(c.html)} HTML pages checked carried any JSON-LD schema: no LocalBusiness, Service, FAQPage or any other type.",
              fix="Add LocalBusiness JSON-LD to the homepage and Service / FAQPage schema to the matching templates.",
              evidence={"pages_checked": len(c.html), "pages_with_schema": 0})
    invalid = [p for p in c.html if "INVALID_JSON" in p["schema_types"]]
    if invalid:
        c.add(key="schema-invalid", module="Schema", title=f"Invalid JSON-LD on {len(invalid)} pages", impact=3, effort=1,
              detail="Google ignores structured data it cannot parse.", fix="Validate at validator.schema.org and fix the syntax in the template.", pages=[p["url"] for p in invalid])
    home = next((p for p in c.html if p["depth"] == 0), None)
    if home and not any(re.search(r"Organization|LocalBusiness|Corporation|Store|WebSite", t, re.I) for t in home["schema_types"]):
        c.add(key="schema-home", module="Schema", title="Homepage has no Organization / LocalBusiness schema", impact=2, effort=1,
              detail="This markup states your business name, logo, contact details and official profiles.",
              fix="Add Organization (or LocalBusiness with address and phone) JSON-LD with sameAs links.", pages=[home["url"]])
    for path_re, want, label, impact in PAGE_TYPES:
        miss = [p for p in c.indexable if re.search(path_re, urlsplit(p["url"]).path, re.I) and len([x for x in urlsplit(p["url"]).path.split("/") if x]) > 1
                and not any(re.search(want, t, re.I) for t in p["schema_types"])
                and not _contradicts_guess(p, want)]
        if miss:
            c.add(key=f"schema-{label.split()[0].lower()}", module="Schema", title=f"{len(miss)} pages missing {label} schema", impact=impact, effort=2, confidence="Likely",
                  detail="Page type is guessed from the URL path. A page is left out when it positively declares a different type itself (its own schema, or og:type), so a blog post living under /services/ is not judged as a service page.",
                  fix=f"Add {label} JSON-LD to this template. Only mark up what is visible on the page.", pages=[p["url"] for p in miss])
    # P3-04: FAQPage / HowTo presence. These fire only on a content signal,
    # never on every page: a page is FAQ-shaped when it lives under a FAQ
    # URL or carries at least two question headings in its main content,
    # and HowTo-shaped when it lives under a how-to URL or carries at least
    # two "Step N" headings. One stray "Need help?" heading is not an FAQ
    # section, and nav/footer headings never count.
    faq = [(p, sig) for p in c.indexable if not any("FAQPage" in t for t in p["schema_types"])
           for sig in [_faq_signal(p)] if sig]
    if faq:
        c.add(key="schema-faqpage", module="Schema", title=f"{len(faq)} FAQ-shaped pages have no FAQPage schema", impact=2, effort=2, confidence="Likely",
              detail="Each flagged page either lives under a FAQ URL or carries at least two question headings in its main content, so it reads as an FAQ section, but it carries no FAQPage markup and cannot win FAQ rich results.",
              fix="Add FAQPage JSON-LD with the questions and answers already visible on the page. Only mark up what is visible on the page.",
              pages=[p["url"] for p, _ in faq], evidence={"signals": {p["url"]: sig for p, sig in faq[:10]}})
    howto = [(p, sig) for p in c.indexable
             if not any(re.search(r"HowTo|Article|BlogPosting|NewsArticle", t, re.I) for t in p["schema_types"])
             for sig in [_howto_signal(p)] if sig]
    if howto:
        c.add(key="schema-howto", module="Schema", title=f"{len(howto)} how-to pages have no HowTo schema", impact=2, effort=2, confidence="Likely",
              detail="Each flagged page either lives under a how-to URL or walks through at least two numbered steps in its main content, but it carries no HowTo markup. Pages that already carry Article / BlogPosting schema are left alone: they have already made their structured-data choice.",
              fix="Add HowTo JSON-LD with the steps already visible on the page. Only mark up what is visible on the page.",
              pages=[p["url"] for p, _ in howto], evidence={"signals": {p["url"]: sig for p, sig in howto[:10]}})
    # P3-04 (round 31): Review presence. Fires only on a real review
    # signal — published reviews, or a review count / star rating in
    # the visible text — and only when the page has no Review JSON-LD
    # anywhere it can be seen. A page whose reviews already live in
    # valid nested Product > Review JSON-LD is not flagged: nap
    # "reviews_json_ld" records exactly that (see
    # crawler/extract.py json_ld_has_review). Visible microdata reviews
    # alone do NOT satisfy the check: microdata is valid markup, but
    # this check asks for Review JSON-LD, the format Google recommends
    # and the one the other schema checks read — the detail says so.
    # A page with no review signal at all never flags, and there is no
    # sitewide rollup. Pages crawled before the extractor change lack
    # the provenance key, so re-crawl before trusting this finding.
    review = [(p, sig) for p in c.indexable if not _has_review_schema(p)
              for sig in [_review_signal(p)] if sig]
    if review:
        c.add(key="schema-review", module="Schema", title=f"{len(review)} pages show reviews but have no Review JSON-LD", impact=2, effort=2, confidence="Likely",
              detail="Each flagged page shows reviews — published review text, or a review count / star rating in the visible text — but carries no Review JSON-LD, top-level or nested, so it cannot win review rich results. Pages whose reviews already live in nested Product > Review JSON-LD are not flagged. Visible microdata reviews count as the signal but do not satisfy the check: JSON-LD is the format Google recommends.",
              fix="Add Review JSON-LD with the reviews already visible on the page. Only mark up what is visible on the page.",
              pages=[p["url"] for p, _ in review], evidence={"signals": {p["url"]: sig for p, sig in review[:10]}})
    crumbs = [p for p in c.indexable if not any("BreadcrumbList" in t for t in p["schema_types"])
              and ((p["depth"] or 0) >= 2 or ((p["depth"] or 0) == 1 and _looks_service_or_city(p["url"])))]
    if len(crumbs) > 5:
        c.add(key="schema-breadcrumb", module="Schema", title=f"{len(crumbs)} pages have no BreadcrumbList schema", impact=1, effort=1,
              detail="Breadcrumb markup shows the site path in results. Depth-1 service and city landing pages (for example /junk-removal/ or /san-francisco/) are included; other depth-1 pages are not.",
              fix="Enable breadcrumbs in the SEO plugin or theme.", pages=[p["url"] for p in crumbs])


# P3-15: the URL-path page-type guess is only a guess. A page that
# positively declares a different type itself contradicts it, and the
# guess is then not trusted for that page. Positive declarations only:
# a schema type wanted by a different PAGE_TYPES entry (Article /
# BlogPosting / NewsArticle, Product, Service / LocalBusiness), or an
# og:type of article / product. Neutral markup (FAQPage, HowTo,
# BreadcrumbList, WebPage, og:type website) contradicts nothing, and no
# new type is ever guessed: a page is only ever removed from a guess,
# never added to one. Title / H1 wording is deliberately not a signal:
# "How to unclog a drain" is a plausible service-page heading too, so
# wording alone cannot positively contradict the guess.
def _contradicts_guess(p: dict, want: str) -> bool:
    types = p.get("schema_types") or []
    for _path_re, other_want, _label, _impact in PAGE_TYPES:
        if other_want == want:
            continue
        if any(re.search(other_want, t, re.I) for t in types):
            return True
    og_type = ((p.get("og") or {}).get("og:type") or "").lower()
    if og_type == "article" and not re.search(r"Article|BlogPosting|NewsArticle", want):
        return True
    if og_type == "product" and not re.search(r"Product", want):
        return True
    return False


# B-N30 (JR-12): job nouns a depth-1 service slug carries that _WS_STOP
# does not cover (junk removal / clearance / moving trades). A depth-1
# page is a service/city landing page when its slug names a gazetteer
# city or carries one of these nouns; /about/, /contact/, /blog/ and the
# like carry none, so they stay out of the breadcrumb check.
_SERVICE_JOB_NOUNS = _WS_STOP | {"removal", "removals", "cleanout", "cleanouts",
                                 "cleanup", "cleanups", "hauling", "haul", "hauls",
                                 "disposal", "demolition", "moving", "movers",
                                 "junk", "rubbish", "waste", "clearance",
                                 "clearances", "collection", "collections"}


# P3-04: content signals for the FAQPage / HowTo presence checks.
_FAQ_SEGMENTS = {"faq", "faqs", "frequently-asked-questions"}
_STEP_RX = re.compile(r"^step\s*\d+\b", re.I)
_HOWTO_RX = re.compile(r"how[-_ ]?to", re.I)


def _main_headings(p: dict) -> list[dict]:
    """Visible headings in the main content zone (nav/header/footer/aside excluded)."""
    return [h for h in (p.get("heads") or []) if h.get("z") == "main" and not h.get("hidden")]


def _faq_signal(p: dict):
    """Why this page reads as an FAQ section, or None. A FAQ URL counts;
    otherwise at least two question headings (h2-h4) in the main content."""
    segs = [s for s in urlsplit(p["url"]).path.lower().split("/") if s]
    if _FAQ_SEGMENTS & set(segs):
        return "faq page URL"
    qs = [h["t"] for h in _main_headings(p)
          if h.get("l") in (2, 3, 4) and (h.get("t") or "").strip().endswith("?")]
    return qs[:5] if len(qs) >= 2 else None


def _howto_signal(p: dict):
    """Why this page reads as a how-to guide, or None. A how-to URL counts;
    otherwise at least two numbered "Step N" headings in the main content."""
    segs = [s for s in urlsplit(p["url"]).path.lower().split("/") if s]
    if any(_HOWTO_RX.search(s) for s in segs):
        return "how-to page URL"
    steps = [h["t"] for h in _main_headings(p) if _STEP_RX.search((h.get("t") or "").strip())]
    return steps[:5] if len(steps) >= 2 else None


# P3-04 (round 31): Review JSON-LD presence and its content signal.
def _has_review_schema(p: dict) -> bool:
    """True when the page carries Review JSON-LD anywhere it can be
    seen: a top-level Review in schema_types, or a nested one recorded
    by the extractor as nap "reviews_json_ld" (Product > review, or a
    Review inside @graph). Microdata Review markup does not count:
    the check asks for JSON-LD specifically."""
    if any(t == "Review" for t in (p.get("schema_types") or [])):
        return True
    return bool((p.get("nap") or {}).get("reviews_json_ld"))


def _review_signal(p: dict):
    """Why this page reads as showing reviews, or None. Published
    reviews in nap["reviews"] count — by the time this runs, JSON-LD
    reviews are already excluded by _has_review_schema, so a
    non-empty list here means visible microdata reviews only — or a
    review count / star rating in the visible text (nap
    "reviews_visible"). A page with neither stays quiet."""
    nap = p.get("nap") or {}
    reviews = nap.get("reviews") or []
    if reviews:
        return f"{len(reviews)} visible review(s) in microdata, no Review JSON-LD"
    if nap.get("reviews_visible"):
        return "review count / star rating shown in the page text"
    return None


def _looks_service_or_city(url: str) -> bool:
    """A depth-1 slug that names a service or a city, e.g. /junk-removal/ or /san-francisco/."""
    seg = urlsplit(url).path.strip("/").split("/")[0].lower()
    if _find_cities(seg.replace("-", " ")):
        return True
    return any(w in _SERVICE_JOB_NOUNS for w in re.split(r"[^a-z0-9]+", seg) if w)
