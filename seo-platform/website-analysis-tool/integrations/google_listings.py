"""Business listings from Google: Knowledge Graph + Places (New API).

Official Google APIs only — never search-result scraping — reusing the
same request shapes as the Paperform backend's CompanyResearch
(kgsearch.googleapis.com/v1/entities:search with types=Organization,
and places.googleapis.com/v1/places:searchText with a field mask).

One lookup per site: a found/ambiguous listing is cached in the
nap_listings table for 30 days, so a re-crawl never pays for the same
business twice. A "not_found" result is never cached (P2-22): it holds
no reusable data and costs only two Google calls to re-check, so
caching it would only risk a month of stale "not on Google" findings
for a business that creates a profile the day after a crawl. The
lookup returns a plain dict; the comparison itself lives in
checks/nap_consistency.py.

Statuses: "found" | "ambiguous" (several different businesses match the
name — the top result is still used, and the alternatives are listed so
the user can confirm) | "not_found" | "skipped_no_key" |
"unavailable" (API error, e.g. the key's project has Places disabled —
never cached, never a false mismatch).
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

from config import settings
from db.models import NapListing

CACHE_TTL = timedelta(days=30)

KG_URL = "https://kgsearch.googleapis.com/v1/entities:search"
PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
# Same field list as the Paperform backend: everything the comparison needs,
# in a single searchText call (no separate Place Details call).
PLACES_FIELDS = "id,displayName,formattedAddress,internationalPhoneNumber,websiteUri,regularOpeningHours,types,googleMapsUri"

# Words that carry no identity in a business name ("PackBoxes Ltd" is the
# same business as "PackBoxes").
_LEGAL_SUFFIXES = {"ltd", "limited", "plc", "llp", "co", "company", "inc", "llc", "uk", "group", "the"}


def google_key() -> str:
    """The Google key for KG + Places. Falls back to the PageSpeed key:
    the same Google Cloud key works for all three APIs when they are
    enabled on the project."""
    return settings.google_api_key or settings.kg_api_key or settings.psi_api_key or ""


def _default_fetch(method, url, headers=None, params=None, json_body=None, timeout=20):
    """fn(method, url, headers, params, json_body) -> (status, data)."""
    r = httpx.request(method, url, headers=headers or {}, params=params, json=json_body, timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        data = {}
    return r.status_code, data


def _norm_name(name: str) -> str:
    words = [w for w in re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split() if w not in _LEGAL_SUFFIXES]
    return " ".join(words)


def _domain_name(domain: str) -> str:
    """A readable name from the domain when the site states none:
    packboxes.co.uk -> "Packboxes"."""
    host = (domain or "").lower().removeprefix("www.")
    label = host.split(".")[0] if host else ""
    return re.sub(r"[-_]+", " ", label).strip().title()


def identity_from_ctx(ctx) -> tuple[str, str]:
    """Business name + city, taken from the crawl itself.

    Name: most common og:site_name, else the most common title suffix
    (the " | PackBoxes" brand), else a LocalBusiness schema name, else
    the domain. City: most common city in the crawled NAP.
    """
    from collections import Counter

    names = Counter((p.get("og") or {}).get("og:site_name") or "" for p in ctx.html)
    names.pop("", None)
    if not names:
        suffixes = Counter()
        for p in ctx.html:
            parts = re.split(r"\s[|\-–—:]\s", p.get("title") or "")
            if len(parts) > 1 and parts[-1].strip():
                suffixes[parts[-1].strip()] += 1
        names = suffixes
    if not names:
        schema_names = Counter()
        for p in ctx.html:
            for n in ((p.get("nap") or {}).get("schema") or {}).get("names") or []:
                schema_names[n] += 1
        names = schema_names
    name = names.most_common(1)[0][0] if names else ""
    if not name:
        name = _domain_name(ctx.site.domain if ctx.site else "")
    cities = Counter(c for p in ctx.html for c in ((p.get("nap") or {}).get("cities") or []))
    city = cities.most_common(1)[0][0].split(",")[0].strip() if cities else ""
    return name, city


def _kg_search(query: str, key: str, fetch) -> tuple[dict | None, list[str]]:
    status, data = fetch("GET", KG_URL, params={"query": query, "key": key, "types": "Organization", "limit": 5})
    if status != 200:
        raise RuntimeError(f"Knowledge Graph API {status}: {(data or {}).get('error', {}).get('message', '')[:200]}")
    items = (data or {}).get("itemListElement") or []
    if not items:
        return None, []
    entity = items[0].get("result") or {}
    alternatives = []
    for it in items[1:]:
        n = (it.get("result") or {}).get("name")
        if n and _norm_name(n) != _norm_name(entity.get("name")):
            alternatives.append(n)
    return entity, alternatives


def _places_search(query: str, key: str, fetch) -> tuple[dict | None, list[dict]]:
    status, data = fetch("POST", PLACES_SEARCH_URL,
                         headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": PLACES_FIELDS},
                         json_body={"textQuery": query, "maxResultCount": 5, "languageCode": "en"})
    if status != 200:
        raise RuntimeError(f"Places API {status}: {(data or {}).get('error', {}).get('message', '')[:200]}")
    places = (data or {}).get("places") or []
    if not places:
        return None, []
    alternatives = []
    for p in places[1:]:
        alternatives.append({"name": (p.get("displayName") or {}).get("text"),
                             "address": p.get("formattedAddress"),
                             "place_id": p.get("id")})
    return places[0], alternatives


def _store(s, site_id: int, domain: str, data: dict) -> None:
    row = s.get(NapListing, site_id)
    now = datetime.now(timezone.utc)
    if row is None:
        s.add(NapListing(site_id=site_id, domain=domain, data=data, fetched_at=now))
    else:
        row.domain = domain
        row.data = data
        row.fetched_at = now


def get_listing(s, ctx, key: str | None = None, fetcher=None, log=None, force: bool = False) -> dict:
    """Google listing for the crawled site.

    ``s`` is an open SQLAlchemy session (the pipeline's); ``ctx`` supplies
    the site and the crawled NAP for the business name/city. Never raises
    for an API problem: those come back as status "unavailable".

    Caching: a found/ambiguous listing is cached per site for 30 days;
    "not_found" and "unavailable" are never stored, and a cached
    "not_found" row left by an older version is ignored (re-checked).
    ``force=True`` skips the cache read and refreshes the stored row on
    success — the dashboard triggers it by starting a crawl with
    ``force_nap_refresh`` (see api/main.py CrawlIn, pipeline.py).
    """
    key = key or google_key()
    if not key:
        if log:
            log("NAP consistency skipped: no Google key — set GOOGLE_API_KEY in the WAT .env (the PageSpeed key is reused when set)")
        return {"status": "skipped_no_key"}
    site_id = ctx.site.id
    domain = (ctx.site.domain or "").strip()
    if not force:
        row = s.get(NapListing, site_id)
        if row is not None and row.fetched_at:
            fetched = row.fetched_at
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - fetched < CACHE_TTL:
                # P2-22: a cached "not_found" (stored by an older version)
                # is never a hit — fall through and re-check Google.
                if (row.data or {}).get("status") != "not_found":
                    return dict(row.data or {})
    name, city = identity_from_ctx(ctx)
    searched = " ".join(x for x in (name, city) if x).strip() or domain
    fetch = fetcher or _default_fetch
    try:
        entity, kg_alts = _kg_search(searched, key, fetch)
        place, pl_alts = _places_search(", ".join(x for x in (name, city) if x) or domain, key, fetch)
    except Exception as e:  # noqa: BLE001 - an API failure must never break the audit
        if log:
            log(f"NAP listings unavailable: {e}")
        return {"status": "unavailable", "error": str(e)[:200], "searched": searched}
    if not place and not entity:
        # P2-22: never cached — a not_found holds no reusable data and
        # costs only two Google calls to re-check, so caching it would
        # only risk a month of stale "not on Google" findings.
        return {"status": "not_found", "searched": searched, "sources": []}
    display = (place or {}).get("displayName") or {}
    hours = ((place or {}).get("regularOpeningHours") or {}).get("weekdayDescriptions") or []
    matched = {
        "name": display.get("text") or (entity or {}).get("name"),
        "address": (place or {}).get("formattedAddress"),
        "phone": (place or {}).get("internationalPhoneNumber"),
        "website": (place or {}).get("websiteUri") or (entity or {}).get("url"),
        "hours": hours,
        "maps_url": (place or {}).get("googleMapsUri"),
        "place_id": (place or {}).get("id"),
    }
    sources = []
    if place:
        sources.append("google_places")
    if entity:
        sources.append("knowledge_graph")
    alternatives = pl_alts + [{"name": n} for n in kg_alts]
    # Several genuinely different businesses matched the name: keep the
    # top result for the comparison, but say so — the user can confirm it.
    ambiguous = bool(alternatives) and any(
        _norm_name(a.get("name")) and _norm_name(a.get("name")) != _norm_name(matched["name"]) for a in alternatives)
    data = {"status": "ambiguous" if ambiguous else "found", "searched": searched, "sources": sources,
            "matched_business": matched, "alternatives": alternatives[:5],
            "fetched_at": datetime.now(timezone.utc).isoformat(), **matched}
    _store(s, site_id, domain, data)
    return data


def listing_source_name(listing: dict) -> str:
    """Human-readable source label for an issue's evidence."""
    sources = listing.get("sources") or []
    if "google_places" in sources:
        return "Google Places"
    if "knowledge_graph" in sources:
        return "Google Knowledge Graph"
    return "Google"
