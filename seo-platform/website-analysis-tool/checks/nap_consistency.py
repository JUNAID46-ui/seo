"""NAP consistency: the website's name, address and phone against Google.

WAT already checks NAP consistency across the site's own pages. This
module checks it against the outside world: the business's Google
listings (Knowledge Graph + Places, fetched once per site by
integrations/google_listings.py and handed in as ctx.nap_listing).
Google is the source search engines trust for the business, so when the
site spells the name, address or phone differently from Google, the two
disagree about which business this is — and local rankings suffer.

One issue per mismatched field, showing BOTH values (site vs Google) and
the listing it came from. Matching fields stay quiet. No key means the
check is skipped silently (the pipeline logs the reason); no Google
match is an informational finding, never a false mismatch.

The branch check (B-N46) needs no listing at all: it takes the branch
list from the site's own NAP addresses and flags each branch with no
dedicated location page.
"""
import re
from collections import Counter
from difflib import SequenceMatcher
from urllib.parse import parse_qs, unquote, urlsplit

from checks.contact import _main_phone, any_nsn, digits_of
from checks.context import Ctx
from crawler.extract import COUNTRY_NAMES
from crawler.parse import bare_host
from integrations.google_listings import _norm_name, listing_source_name

UK_POSTCODE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b", re.I)
DAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
        "mon": 0, "tue": 1, "tues": 1, "wed": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4, "sat": 5, "sun": 6}
_TIME = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)

_MISSING = "not shown on the site"


def _site_nap(c: Ctx) -> dict:
    """The site's own NAP, as the crawl saw it: most common value wins."""
    names = Counter((p.get("og") or {}).get("og:site_name") or "" for p in c.html)
    names.pop("", None)
    if not names:
        # Brand from title segments ("Page | Brand", or "Brand | tagline" on
        # the homepage). A segment scores one per title that carries it as
        # its first or last part, plus one per page whose footer names it:
        # the brand sits in the footer of every page, a tagline does not.
        # (Taking the last segment alone named "Northwind Plumbing | Leeds
        # Plumbers" as "Leeds Plumbers".)
        segs = Counter()
        for p in c.html:
            parts = [x.strip() for x in re.split(r"\s[|\-–—:]\s", p.get("title") or "")]
            if len(parts) > 1:
                for seg in {parts[0], parts[-1]}:
                    if seg:
                        segs[seg] += 1
        if segs:
            footers = [" ".join((f.get("text") or "") for f in (p.get("footers") or [])).lower() for p in c.html]
            for seg in list(segs):
                low = seg.lower()
                segs[seg] += sum(1 for t in footers if low in t)
            last = Counter()
            for p in c.html:
                parts = re.split(r"\s[|\-–—:]\s", p.get("title") or "")
                if len(parts) > 1 and parts[-1].strip():
                    last[parts[-1].strip()] += 1
            # most_common keeps insertion order on ties; break ties toward the
            # old rule (the last segment) so sites without footers keep it.
            names = Counter({k: (v, last.get(k, 0)) for k, v in segs.items()})
    if not names:
        for p in c.html:
            for n in ((p.get("nap") or {}).get("schema") or {}).get("names") or []:
                names[n] += 1
    addresses = Counter(a for p in c.html for a in ((p.get("nap") or {}).get("addresses") or []))
    hours = [h for p in c.html for h in ((p.get("nap") or {}).get("hours") or [])]
    return {"name": names.most_common(1)[0][0] if names else "",
            "address": addresses.most_common(1)[0][0] if addresses else "",
            "phone": _main_phone(c) or "",
            "hours": hours}


def _pages_with(c: Ctx, pred, limit: int = 5) -> list[str]:
    return [p["url"] for p in c.html if pred(p)][:limit]


def names_match(a: str, b: str) -> bool:
    na, nb = _norm_name(a), _norm_name(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    return SequenceMatcher(None, na, nb).ratio() >= 0.85


def _norm_address(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()


def _postcode(s: str) -> str:
    m = UK_POSTCODE.search(s or "")
    return re.sub(r"\s+", "", m.group(1).upper()) if m else ""


def addresses_match(site: str, google: str) -> bool | None:
    """None when there is not enough to compare (one side empty)."""
    if not site or not google:
        return None
    ps, pg = _postcode(site), _postcode(google)
    if ps and pg:
        return ps == pg  # a UK postcode already pins the building
    ts, tg = set(_norm_address(site).split()), set(_norm_address(google).split())
    if not ts or not tg:
        return None
    return len(ts & tg) / min(len(ts), len(tg)) >= 0.6


def phones_match(site: str, google: str) -> bool | None:
    da, db = digits_of(site), digits_of(google)
    if not da or not db:
        return None

    def nsn(d: str) -> str:
        if d.startswith("44") and len(d) >= 11:
            return d[2:]
        if d.startswith("1") and len(d) == 11:
            return d[1:]
        if d.startswith("0"):
            return d[1:]
        return d

    na, nb = nsn(da), nsn(db)
    if len(na) >= 10 and len(nb) >= 10:
        return na[-10:] == nb[-10:]
    return na == nb


def websites_match(site_domain: str, google_url: str | None) -> bool | None:
    if not google_url:
        return None
    host = urlsplit(google_url).netloc or urlsplit("//" + google_url).netloc
    return bare_host(host) == bare_host(site_domain)


def _to_minutes(hour: str, minute: str | None, ampm: str | None) -> int:
    h = int(hour)
    if ampm:
        # Genuine 12-hour clock: 12am is midnight, 12pm is noon.
        h %= 12
        if ampm.lower() == "pm":
            h += 12
    # No am/pm means the hour is already 24-hour ("17:00" is 5pm).
    return h * 60 + int(minute or 0)


def _parse_day_hours(text: str) -> dict[int, tuple[int, int] | None]:
    """{"Monday: 9:00 AM – 5:00 PM"} or {"Mon-Fri 9am-5pm"} -> {0: (540, 1020)}.

    Days with no parseable time are skipped; "Closed" maps to None.
    Returns {} when nothing parses, so the caller can skip the field
    instead of guessing.
    """
    out: dict[int, tuple[int, int] | None] = {}
    for part in re.split(r"[;\n]", text or ""):
        days = re.findall(r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b", part, re.I)
        if not days:
            continue
        first, last = DAYS[days[0].lower()], DAYS[days[-1].lower()]
        span = list(range(first, last + 1)) if last >= first else list(range(first, 7)) + list(range(0, last + 1))
        if re.search(r"\bclosed\b", part, re.I):
            for d in span:
                out[d] = None
            continue
        times = _TIME.findall(part)
        if len(times) >= 2:
            start = _to_minutes(*times[0])
            end = _to_minutes(*times[1])
            for d in span:
                out[d] = (start, end)
    return out


def _fmt_minutes(m: int) -> str:
    return f"{m // 60}:{m % 60:02d}"


def hours_mismatch_days(site_hours: list[str], google_hours: list[str]) -> list[str] | None:
    """Days where the two sides state different hours, or None when the
    site's free-text hours cannot be parsed at all."""
    google = {}
    for line in google_hours or []:
        google.update(_parse_day_hours(line))
    site = {}
    for line in site_hours or []:
        site.update(_parse_day_hours(line))
    if not site or not google:
        return None
    diff = []
    for d in sorted(set(site) & set(google)):
        if site[d] != google[d]:
            day = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][d]
            g = "Closed" if google[d] is None else f"{_fmt_minutes(google[d][0])}–{_fmt_minutes(google[d][1])}"
            s = "Closed" if site[d] is None else f"{_fmt_minutes(site[d][0])}–{_fmt_minutes(site[d][1])}"
            diff.append(f"{day}: site {s}, Google {g}")
    return diff


def _norm_entity(s: str) -> str:
    """Case/punctuation/whitespace-insensitive form. "Co", "UK" and "Ltd"
    are KEPT: they are what makes "Pack Boxes Co UK" a different entity
    from "Pack Boxes UK" (the NAP normaliser _norm_name drops them, so it
    cannot see it). Same rule as content_integrity._norm_brand."""
    return " ".join(re.findall(r"[A-Za-z0-9]+", (s or "").lower()))


def _page_brand_strings(page: dict) -> list[str]:
    """Brand strings stated as a whole on this page: the page's own
    og:site_name, or the title suffix when the page states no site name
    (the same precedence _site_nap uses), plus schema organisation names."""
    out: list[str] = []

    def add(s):
        s = (s or "").strip()
        if s and s not in out:
            out.append(s)

    og = (page.get("og") or {}).get("og:site_name")
    if og:
        add(og)
    else:
        parts = re.split(r"\s[|\-–—:]\s", page.get("title") or "")
        if len(parts) > 1:
            add(parts[-1])
    for n in ((page.get("nap") or {}).get("schema") or {}).get("names") or []:
        add(n)
    return out


def _group_brand_variants(items: list[tuple[str, str, str]]) -> list[dict]:
    """(normalised, as-written, page url) -> variant groups. Two spellings
    are one group when they are the same once case and punctuation are
    ignored, or one is a short form of the other ("Pack Boxes" for
    "Pack Boxes UK") — the same rule as content_integrity._same_brand.
    Longest first, so a short form collapses into the full spelling."""
    groups: list[dict] = []
    for norm, display, url in sorted(items, key=lambda t: -len(t[0])):
        for g in groups:
            if norm in g["norm"] or g["norm"] in norm:
                g["display"][display] += 1
                g["pages"].add(url)
                break
        else:
            groups.append({"norm": norm, "display": Counter({display: 1}), "pages": {url}})
    return groups


def _address_variant(addr: str) -> str:
    """What pins one address: the postcode when there is one (a UK
    postcode already pins the building), else the town — the last word
    of the normalised address, which for a US address is the ZIP."""
    pc = _postcode(addr)
    if pc:
        return pc
    s = _norm_address(addr)
    return "town:" + s.split()[-1] if s else ""


def _collect_entity_variants(c: Ctx) -> list[tuple[str, list[dict]]]:
    """(field label, variant groups) for every entity field found across
    the site's pages. A group is {"display": most common spelling as
    written, "pages": pages showing it}. NAP data (addresses, phones,
    emails) is extracted from full page text, footers included, so a
    variant that only appears in a footer is still seen."""
    brands: list[tuple[str, str, str]] = []
    addresses: dict[str, dict] = {}
    phones: dict[str, dict] = {}
    emails: dict[str, dict] = {}
    for p in c.html:
        url = p.get("url") or ""
        nap = p.get("nap") or {}
        for s in _page_brand_strings(p):
            if _norm_entity(s):
                brands.append((_norm_entity(s), s.strip(), url))
        for a in nap.get("addresses") or []:
            key = _address_variant(a)
            if not key:
                continue
            slot = addresses.setdefault(key, {"display": Counter(), "pages": set()})
            slot["display"][a.strip()] += 1
            slot["pages"].add(url)
        for raw in (nap.get("phones") or []) + (nap.get("tel_links") or []) + (nap.get("phones_uk") or []):
            nsn = any_nsn(digits_of(raw))
            if not nsn:
                continue  # not a valid number: phone-invalid judges it
            slot = phones.setdefault(nsn, {"display": Counter(), "pages": set()})
            slot["display"][raw.strip()] += 1
            slot["pages"].add(url)
        for e in (nap.get("emails") or []) + (nap.get("emails_text") or []):
            if "@" not in (e or ""):
                continue
            domain = bare_host(e.split("@", 1)[1].strip().lower())
            if not domain:
                continue
            slot = emails.setdefault(domain, {"display": Counter(), "pages": set()})
            slot["display"][domain] += 1
            slot["pages"].add(url)
    out = []
    brand_groups = _group_brand_variants(brands)
    if brand_groups:
        out.append(("Brand name", [{"display": g["display"].most_common(1)[0][0], "pages": g["pages"]} for g in brand_groups]))
    for label, slots in (("Address", addresses), ("Phone", phones), ("Email domain", emails)):
        if slots:
            out.append((label, [{"display": v["display"].most_common(1)[0][0], "pages": v["pages"]} for v in slots.values()]))
    return out


def _entity_confusion(c: Ctx):
    """One site, one business — but the site itself presents two or more.
    NAP consistency checks the site against Google; this checks the site
    against itself: 2+ materially different brand names, towns/postcodes,
    phone numbers or email domains across its own pages. Runs with no
    Google key, because no listing is needed to see it."""
    try:
        fields = [(label, groups) for label, groups in _collect_entity_variants(c) if len(groups) > 1]
    except Exception:  # noqa: BLE001 - an entity check must never break the audit
        return
    if not fields:
        return
    nouns = {"Brand name": "business names", "Address": "addresses",
             "Phone": "phone numbers", "Email domain": "email domains"}
    if len(fields) == 1:
        label, groups = fields[0]
        title = f"The site uses {len(groups)} different {nouns[label]} in different places"
    else:
        joined = ", ".join(nouns[label] for label, _ in fields[:-1]) + f" and {nouns[fields[-1][0]]}"
        title = f"The site uses different {joined} in different places"
    detail = ("Search engines match a business across the web by one consistent name, address and "
              "phone number. This site presents the business in more than one way at once, so "
              "search engines — and visitors — cannot tell which name, address or number is the "
              "real one, and the business's identity is split across its variants. "
              + " ".join(f"{label}: " + "; ".join(f"{g['display']} ({len(g['pages'])} page{'s' if len(g['pages']) != 1 else ''})" for g in groups) + "."
                         for label, groups in fields))
    variant_pages = set()
    for _, groups in fields:
        biggest = max(groups, key=lambda g: len(g["pages"]))
        for g in groups:
            if g is not biggest:
                variant_pages |= g["pages"]
    c.add(key="entity-confusion", module="Local SEO", title=title, detail=detail,
          fix="Pick one canonical business name, address, phone number and email domain and use exactly those everywhere: header, footer, contact page and LocalBusiness schema. Then re-crawl to confirm the other variants are gone.",
          impact=2, effort=1, pages=sorted(variant_pages)[:20],
          evidence={label: "; ".join(f"{g['display']} — {len(g['pages'])} page{'s' if len(g['pages']) != 1 else ''}"
                                     for g in groups) for label, groups in fields})


# ---------- Review badge target (B-N25) ----------
# JR-02: every 4.9 Google reviews badge on junkreliefsquad.com links to
# the Google Maps listing for "Joy of Cleaning" in Florida — a different
# business — and the badges disagree about the count (30+ homepage, 25
# city pages, 480 reviews page). The linked business name comes from the
# link itself: the Maps URL path/query, or the badge text. A link that
# names no business stays quiet — the Maps page is never fetched and
# nothing is guessed. Needs no Google key.
_MAPS_PLACE = re.compile(r"^/maps/(?:place|search)/([^/?#]+)", re.I)
_REVIEW_SIGNAL = re.compile(r"review|star|rating|★|☆|⭐|\b[1-5]\.\d\b", re.I)
_COUNT_IN_ANCHOR = re.compile(r"(\d[\d,]*)\+?\s*(?:google\s+)?reviews?\b", re.I)
_BADGE_STRIP = re.compile(r"\b(reviews?|stars?|ratings?|rated|google|maps|on|our|us|verified|based|badge)\b", re.I)
_ANCHOR_VERBS = {"check", "click", "view", "visit", "find", "leave", "write", "see", "read", "get", "here", "out", "more", "all"}


def _is_maps_link(to_url: str) -> bool:
    """A link to Google Maps: google.com/maps (any locale host), or a
    maps.app.goo.gl short link, which carries no place name."""
    try:
        parts = urlsplit(to_url or "")
    except ValueError:
        return False
    host = (parts.netloc or "").lower().split("@")[-1].split(":")[0]
    if host == "maps.app.goo.gl":
        return True
    if (host == "google.com" or host.endswith(".google.com")
            or host == "google.co.uk" or host.endswith(".google.co.uk")):
        return (parts.path or "").lower().startswith("/maps")
    return False


def _clean_place_name(raw: str) -> str | None:
    """A place name as written, or None when it is not a name at all
    (coordinates, "Google Maps", empty). A street address appended
    after a comma is dropped; anything else after the comma is kept,
    because it may be part of the name."""
    s = re.sub(r"\s+", " ", (raw or "").replace("+", " ")).strip(" ,-")
    if "," in s:
        head, _, tail = s.partition(",")
        if head.strip() and re.match(r"\d", tail.strip()):
            s = head.strip()
    if not s or len(s) > 100:
        return None
    if re.fullmatch(r"[\d.,\s°'\-]+", s):
        return None
    if _norm_name(s) in ("google maps", "maps", "google"):
        return None
    return s


def _business_name_from_maps_url(to_url: str) -> str | None:
    """Place name carried by the Maps URL itself: /maps/place/<Name>/,
    /maps/search/<Name>, or a q=/query= parameter. Short links carry
    no name, so they return None."""
    try:
        parts = urlsplit(to_url or "")
    except ValueError:
        return None
    m = _MAPS_PLACE.match(parts.path or "")
    if m:
        return _clean_place_name(unquote(m.group(1)))
    for key in ("q", "query"):
        for v in parse_qs(parts.query or {}).get(key, []):
            name = _clean_place_name(v)
            if name:
                return name
    return None


def _business_name_from_anchor(anchor: str) -> str | None:
    """What is left of the badge text once the badge words are stripped:
    ratings ("4.9"), stars, counts ("30+"), "reviews", "Google", "Maps".
    "Joy of Cleaning on Google" -> "Joy of Cleaning"; "4.9 Google
    reviews" -> nothing. Needs 2+ words, and rejects imperative text
    ("Check out our reviews" -> "Check out" is a sentence, not a
    business), so a stray label is never treated as a name."""
    s = re.sub(r"[★☆⭐]", " ", anchor or "")
    s = re.sub(r"\b[1-5]\.\d\b", " ", s)  # the rating
    s = re.sub(r"\b\d[\d,]*\+?\b", " ", s)  # the review count
    s = _BADGE_STRIP.sub(" ", s)
    s = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 &.'-]+", " ", s)).strip(" -&.,")
    words = s.split()
    if len(words) < 2:
        return None
    if any(w.lower() in _ANCHOR_VERBS for w in words):
        return None
    return s[:100] or None


def _review_count_from_anchor(anchor: str) -> tuple[int, str] | None:
    """("30+ Google reviews" -> (30, "30+")). The rating ("4.9") is
    never a count: the number must sit next to the word "reviews"."""
    m = _COUNT_IN_ANCHOR.search(anchor or "")
    if not m:
        return None
    try:
        n = int(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return n, m.group(1) + ("+" if m.group(0).split()[0].endswith("+") else "")


def _review_badge_target(c: Ctx):
    """Review badges that link to a different business's Maps listing.
    One issue for the site, grouping every wrong-business badge by the
    business it names. Runs with no Google key, because the link itself
    is the evidence. Never raises: a badge check must not break the
    audit."""
    try:
        site_name = _site_nap(c)["name"]
    except Exception:  # noqa: BLE001 - no site name, nothing to compare
        return
    if not site_name:
        return
    badges: list[tuple[str, str]] = []  # (page url, linked business name)
    counts: dict[int, str] = {}  # review count -> as written, across badge links
    try:
        links = c.links or []
    except Exception:  # noqa: BLE001 - no links, nothing to check
        return
    for l in links:
        if l.get("internal"):
            continue
        to_url = l.get("to_url") or ""
        if not _is_maps_link(to_url):
            continue
        anchor = l.get("anchor") or ""
        if not _REVIEW_SIGNAL.search(anchor):
            continue  # a plain "Find us on Google Maps" link is not a review badge
        count = _review_count_from_anchor(anchor)
        if count:
            counts.setdefault(count[0], count[1])
        name = _business_name_from_maps_url(to_url) or _business_name_from_anchor(anchor)
        if not name:
            continue  # the link names no business: stay quiet, never fetch it
        if names_match(name, site_name):
            continue  # the site's own business, or a variant / short form
        badges.append((l.get("from_url") or "", name))
    if not badges:
        return
    by_business: dict[str, list[str]] = {}
    for page, name in badges:
        by_business.setdefault(name, []).append(page)
    pages = sorted({p for p, _ in badges if p})[:20]
    linked = "; ".join(f"{name} ({len(set(ps))} page{'s' if len(set(ps)) != 1 else ''})"
                         for name, ps in sorted(by_business.items()))
    detail = (f"Review badges on this site link to the Google Maps listing for {linked} — a different "
              f"business from \"{site_name}\", the business this site presents. Visitors who click a "
              f"star-rating badge expecting {site_name} reviews land on another business's reviews "
              f"instead, and search engines see the site endorsing a listing that is not its own.")
    if len(counts) > 1:
        shown = ", ".join(counts[n] for n in sorted(counts))
        detail += (f" The badges also show different review counts on different pages ({shown}), "
                   f"so the count itself cannot be trusted either.")
    c.add(key="review-badge-wrong-business", module="Local SEO",
          title="Review badges link to a different business on Google Maps",
          detail=detail,
          fix="Point every review badge at the business's own Google Business Profile listing, and use one accurate review count everywhere the badge appears. If the business has no Profile yet, create and verify one first — do not borrow another business's listing.",
          impact=2, effort=1, pages=pages,
          evidence={"Site business": site_name, "Linked business": linked,
                    "Badge links": f"{len(badges)} badge link{'s' if len(badges) != 1 else ''} on {len(pages)} page{'s' if len(pages) != 1 else ''}"})


# ---------- Branch location pages (B-N46) ----------
# BF-02: Belle Femme lists four or five branches (Jumeirah, Bay Square,
# Arabian Ranches 2, SLS Business Bay, Bel Homme) but has a dedicated
# page for none of them. The branch list is the site's own NAP
# addresses, already extracted per page (nap["addresses"]) — no second
# extractor is built. A branch is one distinct address: the same
# postcode is the same branch, so a formatting variant is not a second
# branch. The Google listing's address joins the list only when the
# site already lists 2+ branches and Google names a different place,
# so a plain NAP mismatch is never reframed as a missing branch page.
# A branch has a location page when a crawled page's slug, title, H1
# or main-zone heading names the branch's area (the B-N27 area logic):
# a generic locations list, a page about a different branch's area,
# the homepage, or a blog post does not count. Footer text never
# counts either — it repeats on every page, so it would "cover" every
# branch at once. Areas outside the gazetteer (Jumeirah, Bay Square)
# match as a normalised phrase, so the check works where the
# gazetteer has no city to find.


def _branch_areas(addr: str) -> list[str]:
    """Area names for one branch address, most specific first.

    The town _city_from_address finds (US/UK/gazetteer/international),
    unless it is the address's last segment — the top-level city every
    branch shares — then the comma segments after the street, postcode
    stripped, with the last segment dropped when there is more than
    one — the last segment is the top-level city ("Dubai"), which every
    branch shares, so a page about it is not a page about this branch.
    "Shop 12, Jumeirah Beach Road, Jumeirah, Dubai" -> ["Jumeirah Beach Road",
    "Jumeirah"]; "12 High Street, Birmingham B1 1AA" ->
    ["Birmingham"]. Empty when no area can be read.
    """
    # Deferred: checks.content_integrity imports _site_nap from this
    # module, so a top-level import would be circular.
    from checks.content_integrity import _canonical_city, _city_from_address, _norm_text

    out: list[str] = []

    def add(name):
        name = _canonical_city(name)
        if name and name not in out:
            out.append(name)

    parts = [p.strip() for p in (addr or "").split(",") if p.strip()]
    # A trailing country is not an area: drop it before deriving
    # areas, so "Dubai" stays the city of "..., Dubai, United Arab
    # Emirates" instead of becoming an area.
    while len(parts) > 1 and parts[-1].upper() in COUNTRY_NAMES:
        parts.pop()
    # The top-level city is shared by every branch, so it is not a
    # branch area: skip it when it is the last segment (an
    # international address ends in its city, "Dubai").
    city = _city_from_address(addr)
    if city and not (len(parts) > 1 and _norm_text(city) == _norm_text(parts[-1])):
        add(city)
    segs = parts[1:]
    if len(segs) > 1:
        segs = segs[:-1]  # top-level city: shared by every branch
    for seg in segs:
        m = UK_POSTCODE.search(seg)
        if m:
            seg = seg[:m.start()].strip()
        seg = re.sub(r"\s+", " ", seg).strip(" -")
        if seg and not re.fullmatch(r"[\d\s]+", seg):
            add(seg)
    if not out and len(parts) == 1 and not re.search(r"\d", parts[0]):
        add(parts[0])
    return out


def _display_area(areas: list[str]) -> str:
    """The area to show for a branch: the shortest candidate, earliest
    on a tie — "Jumeirah" over "Jumeirah Beach Road", "Bay Square"
    over "Business Bay"."""
    return min(areas, key=lambda s: (len(s.split()), areas.index(s)))


def _branch_key(addr: str) -> str:
    """What makes two address spellings one branch: the postcode when
    there is one (a UK postcode already pins the building), else the
    whole address normalised."""
    pc = _postcode(addr)
    if pc:
        return "pc:" + pc
    return "addr:" + _norm_address(addr)


def _branch_list(c: Ctx) -> list[dict]:
    """Distinct branches from the site's own NAP addresses.

    Each branch carries its most common spelling, the pages that list
    it, and its area names. The Google listing's address joins only
    when the site already lists 2+ branches and Google names a
    different place (a different postcode, else a different area) —
    a plain NAP mismatch is not a branch. A branch with no readable
    area is dropped: with no area there is nothing a location page
    could be checked against.
    """
    by_key: dict[str, dict] = {}
    for p in c.html:
        url = p.get("url") or ""
        for a in ((p.get("nap") or {}).get("addresses") or []):
            a = (a or "").strip()
            if not a:
                continue
            slot = by_key.setdefault(_branch_key(a), {"spellings": Counter(), "pages": set()})
            slot["spellings"][a] += 1
            slot["pages"].add(url)
    branches = []
    for slot in by_key.values():
        display = slot["spellings"].most_common(1)[0][0]
        areas = _branch_areas(display)
        if not areas:
            continue
        branches.append({"address": display, "area": _display_area(areas), "areas": areas,
                         "pages": sorted(slot["pages"]), "source": "site"})
    if len(branches) >= 2:
        gaddr = ((getattr(c, "nap_listing", None) or {}).get("address") or "").strip()
        gareas = _branch_areas(gaddr) if gaddr else []
        if gareas:
            gpc = _postcode(gaddr)
            distinct = True
            for b in branches:
                if gpc and gpc == _postcode(b["address"]):
                    distinct = False
                    break
                if set(gareas) & set(b["areas"]):
                    distinct = False
                    break
            if distinct:
                branches.append({"address": gaddr, "area": _display_area(gareas), "areas": gareas,
                                 "pages": [], "source": "Google listing"})
    return branches


def _location_page_for(c: Ctx, areas: list[str]) -> str | None:
    """URL of a crawled page about one of these areas, or None.

    A page whose URL slug, title, H1 or main-zone heading names the
    area — the B-N27 area logic. The homepage is the business's main
    page, not a branch page, and a blog post about an area is not a
    location page for it, so both are skipped. Footer text is never a
    source: it repeats on every page, so it would "cover" every branch
    at once. Gazetteer cities match through _find_cities; other areas
    (Jumeirah, Bay Square) match as a normalised phrase.
    """
    # Deferred: checks.content_integrity imports _site_nap from this
    # module, so a top-level import would be circular.
    from checks.content_integrity import _CITY_BY_NORM, _find_cities, _is_blog_page, _norm_text

    matchers = []
    for area in areas:
        gazetteer = _CITY_BY_NORM.get(_norm_text(area))
        if gazetteer:
            matchers.append(lambda t, g=gazetteer: g in _find_cities(t))
        else:
            phrase = re.compile(r"\b" + re.escape(_norm_text(area)) + r"\b")
            matchers.append(lambda t, p=phrase: bool(p.search(_norm_text(t))))
    for p in c.html:
        url = p.get("url") or ""
        if (urlsplit(url).path or "/") == "/":
            continue
        if _is_blog_page(url):
            continue
        texts = [" ".join(seg.replace("-", " ") for seg in urlsplit(url).path.split("/")),
                 p.get("title") or ""]
        texts += [h for h in (p.get("h1") or [])]
        texts += [h.get("t") or "" for h in (p.get("heads") or []) if h.get("z") == "main"]
        if any(m(t) for m in matchers for t in texts if t):
            return url
    return None


def _listed_where(b: dict) -> str:
    if b["source"] != "site":
        return "listed on Google"
    n = len(b["pages"])
    if n == 0:
        return "listed on the site"
    return f"listed on {n} page{'s' if n != 1 else ''}"


def _branch_location_pages(c: Ctx):
    """Branches with no dedicated location page (B-N46, audit BF-02).

    One issue for the site, naming each missing branch and where it
    was listed. A single-branch business stays quiet (nothing to
    compare), a branch that has a location page stays quiet, and a
    site with no branch list anywhere stays quiet. Runs with no
    Google key: the branch list comes from the site itself.
    """
    branches = _branch_list(c)
    if len(branches) < 2:
        return
    missing = []
    covered = []
    for b in branches:
        if _location_page_for(c, b["areas"]):
            covered.append(b["area"])
        else:
            missing.append(b)
    if not missing:
        return
    plural = len(missing) != 1
    rows = []
    pages: set[str] = set()
    for b in missing:
        pages.update(b["pages"])
        rows.append({"branch": b["address"], "area": b["area"], "source": b["source"],
                     "listed_on": b["pages"][:3], "listed_on_pages": len(b["pages"])})
    detail = (f"The site lists {len(branches)} branches — " + ", ".join(b["area"] for b in branches)
              + f" — but {len(missing)} of them " + ("has" if not plural else "have")
              + " no dedicated location page: "
              + "; ".join(f"{b['address']} ({b['area']}; {_listed_where(b)})" for b in missing) + ". "
              + "A visitor who finds a branch in the footer or on Google and looks for its page finds no page "
                "with that branch's address, hours, phone and services, and Google has no branch page to match "
                "the listing to. A generic locations list, or a page about a different branch's area, does not "
                "count: each branch needs its own page."
              + (f" Branches with a page: {', '.join(covered)}." if covered else ""))
    c.add(key="branch-no-location-page", module="Local SEO",
          title=(f"{len(missing)} of {len(branches)} branches "
                 + ("has" if not plural else "have") + " no dedicated location page"),
          detail=detail,
          fix=("Build one page per missing branch — for example /locations/<area>/ — with that branch's address, "
               "map, opening hours, phone, team, services and LocalBusiness schema, and link it from the branch "
               "list in the footer and from the contact page. Do not just add the branch to a generic locations "
               "list: each branch needs its own page."),
          impact=2, effort=2, pages=sorted(pages)[:20],
          evidence={"branches_listed": len(branches),
                    "branches_with_pages": covered,
                    "missing": rows})


def _evidence(listing: dict, site_value: str, google_value: str) -> dict:
    ev = {"Site": site_value or _MISSING, "Google": google_value or _MISSING,
          "Source": listing_source_name(listing)}
    matched = (listing.get("matched_business") or {}).get("name")
    if matched:
        ev["Matched business"] = matched
    alts = [a.get("name") for a in (listing.get("alternatives") or []) if a.get("name")]
    if alts:
        ev["Other listings found"] = ", ".join(alts[:5])
    return ev


def _mismatch(c: Ctx, listing: dict, field: str, site_value: str, google_value: str, pages: list[str], detail_extra: str = ""):
    titles = {"name": "Business name on the site does not match Google",
              "address": "Business address on the site does not match Google",
              "phone": "Phone number on the site does not match Google",
              "hours": "Opening hours on the site do not match Google",
              "website": "Google lists a different website for this business"}
    fixes = {"name": "Use the exact name from the Google Business Profile everywhere: header, footer, contact page and LocalBusiness schema — or correct the Profile if the site is right.",
             "address": "Use the exact address from the Google Business Profile everywhere it appears, including the footer and LocalBusiness schema — or correct the Profile if the site is right.",
             "phone": "Use the phone number from the Google Business Profile everywhere: header, footer, contact page and LocalBusiness schema — or correct the Profile if the site is right.",
             "hours": "Use the opening hours from the Google Business Profile on the contact page, footer and LocalBusiness schema — or correct the Profile if the site is right.",
             "website": "Check the website link on the Google Business Profile: it should point at this site. A wrong link sends Google's traffic to another business."}
    details = {"name": "Search engines match a business across the web by its exact name. A different spelling on the site and on Google reads as two different businesses.",
               "address": "Search engines match a business across the web by its exact address. A different address on the site and on Google weakens the local listing.",
               "phone": "Customers ring the number on the site, but Google shows another one. A mismatch also weakens the local listing, which is matched by name, address and phone together.",
               "hours": "Customers plan visits and calls from the hours they see. Different hours on the site and on Google send people at the wrong time.",
               "website": "The website Google associates with this business is not this site, so local search traffic goes elsewhere."}
    c.add(key=f"nap-{field}-mismatch", module="Local SEO", title=titles[field],
          detail=details[field] + (f" {detail_extra}" if detail_extra else ""), fix=fixes[field], impact=2, effort=1,
          pages=pages, evidence=_evidence(listing, site_value, google_value))


def run(c: Ctx):
    """One issue per NAP field that disagrees with Google, plus one for a
    site that disagrees with itself. The entity check needs no Google
    listing, so it runs first and stays quiet on its own when the site
    is consistent. Never raises: a comparison failure must not break
    the audit."""
    try:
        _entity_confusion(c)
    except Exception:  # noqa: BLE001 - an entity check must never break the audit
        pass
    try:
        _review_badge_target(c)
    except Exception:  # noqa: BLE001 - a badge check must never break the audit
        pass
    try:
        _branch_location_pages(c)
    except Exception:  # noqa: BLE001 - a branch check must never break the audit
        pass
    listing = getattr(c, "nap_listing", None) or {}
    status = listing.get("status")
    if status in (None, "skipped_no_key", "unavailable"):
        return  # no key / API down: quiet, the pipeline logs the reason
    if status == "not_found":
        c.add(key="nap-not-on-google", module="Local SEO",
              title="Business not found on Google listings",
              detail=f"Google was searched for \"{listing.get('searched', '')}\" (Knowledge Graph and Places) and no matching business was found. The site cannot be checked against a listing that does not exist.",
              fix="Create and verify a Google Business Profile for the business, using exactly the name, address and phone shown on the website. Then re-crawl to check the details match.",
              impact=1, effort=2, confidence="Needs manual check")
        return
    site = _site_nap(c)
    google = listing
    domain = (c.site.domain or "").strip()
    try:
        if not names_match(site["name"], google.get("name") or ""):
            _mismatch(c, listing, "name", site["name"], google.get("name") or "",
                      _pages_with(c, lambda p: ((p.get("og") or {}).get("og:site_name") or "") == site["name"]))
        addr = addresses_match(site["address"], google.get("address") or "")
        if addr is False or (addr is None and google.get("address") and not site["address"]):
            _mismatch(c, listing, "address", site["address"], google.get("address") or "",
                      _pages_with(c, lambda p: site["address"] in ((p.get("nap") or {}).get("addresses") or [])))
        ph = phones_match(site["phone"], google.get("phone") or "")
        if ph is False or (ph is None and google.get("phone") and not site["phone"]):
            _mismatch(c, listing, "phone", site["phone"], google.get("phone") or "",
                      _pages_with(c, lambda p: site["phone"] in [any_nsn(digits_of(x)) for x in ((p.get("nap") or {}).get("phones") or []) + ((p.get("nap") or {}).get("phones_uk") or []) + ((p.get("nap") or {}).get("tel_links") or [])]))
        ws = websites_match(domain, google.get("website"))
        if ws is False:
            _mismatch(c, listing, "website", domain, google.get("website") or "", [c.site.start_url])
        diff = hours_mismatch_days(site["hours"], google.get("hours") or [])
        if diff:
            _mismatch(c, listing, "hours", "; ".join(site["hours"][:2]), "; ".join((google.get("hours") or [])[:3]),
                      _pages_with(c, lambda p: bool((p.get("nap") or {}).get("hours"))),
                      detail_extra="Differing days: " + "; ".join(diff) + ".")
    except Exception:  # noqa: BLE001 - a NAP check must never break the audit
        return
