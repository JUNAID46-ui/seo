"""Navigation checks: what the main menu itself links to (B-N40, B-N52, B-N27).

Both issues share one nav data source: the nav-zone internal links
already stored per Link row. crawler.parse.link_zone records the zone
of every link at parse time (a link inside <nav>, role=navigation, or
a menu/navbar class hook is zone "nav") and db.models.Link.zone stores
it, so nothing new has to be captured at parse time and no new column
is needed. nav_entries() groups those links by target URL, in
first-appearance order — the menu order as the crawler met it, since
the menu is shared chrome that appears on every page — with the
menu-item label (anchor text) and how many pages carry the link.

B-N40 (Belle Femme BF-05): a page linked from the main menu errors
or is blocked while still linked. The existing broken-link
verification already re-checks error URLs, so this check does not
re-check anything: it only reframes the dead URLs the crawl and
verification already know about, keeping the menu position and label
with each one. A dead menu link is worse than a dead footer link —
it sits on every page, so every visitor who clicks it hits a dead
end. A menu link to a URL the crawl never reached (robots-blocked,
or beyond the crawl limit) stays quiet: it is not provably dead.

B-N52 (Shelby SD-17): two nav entries point at the same section
under different paths (/services/ vs /our-services/, /projects/ vs
/projects). The new angle vs the same-topic clusters (B-N2) is the
nav duplication itself: both paths appear in navigation for one
section. The comparison is on paths only — same parent, last segment
equal after stripping a trailing slash and a generic leading word
(our-/the-/my-) — so a parent and its child (/services/ vs
/services/web-design/) and genuinely different sections (/services/
vs /products/) stay quiet. The check is about the navigation, so a
pair is flagged whether or not both sides were crawled; the evidence
carries each side's crawl status so a redirect or a dead side is
visible instead of guessed.

B-N27 (junkreliefsquad JR-10): the menu areas and the homepage's
claimed areas differ — the menu lists Berkeley, Oakland, Walnut
Creek, Alameda, San Francisco while the homepage claims San Jose,
Concord, Hayward, Palo Alto, and those city pages are not in the
menu. Menu areas come from nav_entries() (labels + target slugs);
homepage claims come from the homepage's prominent text (title, meta
description, og tags, H1s, main-zone headings), matched against the
same gazetteer as the other city checks (checks.content_integrity:
_find_cities), so only real city names count and nothing is guessed.
Decisions, made explicit: a claimed area whose service page exists
but is not in the menu still flags — the JR-10 fix is "give those
pages internal links", and the evidence says the page exists rather
than claiming it is missing; the business's home city never flags
(the homepage itself is that city's landing page), taken only from a
strong source (NAP address town, then the Google listing's address),
never from the slug/heading frequency fallback; menu-only areas
never flag (the menu is the canonical list, the homepage does not
have to repeat every area). Body copy is not stored by the crawl, so
a city named only in a paragraph — for example inside an "Areas
Served" list in the body — is not visible to this check; headings
are what it can see.
"""
from collections import Counter
from urllib.parse import urlsplit

from checks.content_integrity import (_canonical_city, _city_from_address,
                                      _find_cities, _is_blog_page)
from checks.context import Ctx
from checks.nap_consistency import _site_nap

NAV_ZONE = "nav"

# Generic leading words on a section slug that do not make it a
# different section: /our-services/ is the /services/ section, not a
# second one. Deliberately small — a wider list would start merging
# genuinely different pages.
GENERIC_PREFIXES = ("our-", "the-", "my-")

PAIRS_CAP = 25  # pairs kept in the evidence; the count itself is uncapped


def nav_entries(c: Ctx) -> list[dict]:
    """One entry per distinct internal URL linked from the nav zone.

    Entries are in first-appearance order (menu order). "label" is
    the most common anchor text of the nav links to the URL, "" when
    the links have no text. "pages" counts the distinct pages that
    carry the link; "sources" names up to 3 of them.
    """
    by_url: dict[str, dict] = {}
    order: list[dict] = []
    labels: dict[str, Counter] = {}
    seen_from: dict[str, set] = {}
    for l in c.links:
        if not l.get("internal") or (l.get("zone") or "") != NAV_ZONE:
            continue
        to = l.get("to_url") or ""
        if not to:
            continue
        e = by_url.get(to)
        if e is None:
            e = {"url": to, "label": "", "position": len(order) + 1,
                 "pages": 0, "sources": []}
            by_url[to] = e
            order.append(e)
            labels[to] = Counter()
            seen_from[to] = set()
        anchor = (l.get("anchor") or "").strip()
        if anchor:
            labels[to][anchor] += 1
        if l["from_url"] not in seen_from[to]:
            seen_from[to].add(l["from_url"])
            if len(e["sources"]) < 3:
                e["sources"].append(l["from_url"])
            e["pages"] += 1
    for e in order:
        common = labels[e["url"]].most_common(1)
        e["label"] = common[0][0] if common else ""
    return order


def _dead_menu_targets(c: Ctx, entries: list[dict]) -> list[dict]:
    """Menu entries whose target is dead, as the crawl + verification know it.

    Mirrors the dead definitions in checks/indexability: a 4xx page is
    dead (its re-check can only confirm it or leave it unverified —
    a recovery rewrites the Page row, so a 4xx row is never a
    recovered page); a 5xx/timeout page is dead when verification says
    it persisted, or when it was never re-checked (Likely), and quiet
    when it recovered; a bot-protection page is dead. Each entry
    carries "confirmed" so the issue confidence follows the weakest
    target. A target with no Page row was never crawled, so it is not
    provably dead and stays quiet.
    """
    v = c.verification
    out = []
    for e in entries:
        p = c.by_url.get(e["url"])
        if p is None:
            continue
        status = p.get("status")
        if (p.get("index_reason") or "").lower().startswith("bot protection"):
            state, confirmed = f"Blocked: {p['index_reason']}", True
        elif status and 400 <= status < 500:
            state = f"HTTP {status}"
            confirmed = v.get(e["url"], {}).get("persistent") is True
        elif status is not None and (status >= 500 or status == 0):
            ver = v.get(e["url"], {})
            if ver.get("persistent") is False:
                continue  # recovered on re-check (intermittent-errors owns it)
            state = f"HTTP {status}" if status else "Timed out / unreachable"
            confirmed = ver.get("persistent") is True
        else:
            continue
        out.append({"url": e["url"], "label": e["label"], "position": e["position"],
                    "state": state, "confirmed": confirmed,
                    "pages_with_link": e["pages"], "linked_from": e["sources"],
                    "recheck": v.get(e["url"], {}).get("statuses")})
    return out


def _section_key(url: str) -> str | None:
    """Comparable form of a nav path, or None when it names no section.

    The path is lowercased with the trailing slash stripped, and a
    generic leading word is stripped from the last segment. The home
    page ("/") has no section, and a query string never makes a
    section different — only the path is compared.
    """
    path = urlsplit(url).path.strip("/").lower()
    if not path:
        return None
    segs = path.split("/")
    last = segs[-1]
    for prefix in GENERIC_PREFIXES:
        if last.startswith(prefix) and len(last) > len(prefix):
            last = last[len(prefix):]
            break
    return "/".join(segs[:-1] + [last])


def _duplicate_nav_pairs(entries: list[dict], c: Ctx) -> list[dict]:
    """Pairs of distinct nav entries pointing at the same section.

    Two entries pair up when their section keys match but their URLs
    differ — the same URL spelled twice in the menu is one entry, not
    a pair, and entries with no section (the home page) never pair.
    "status" is the crawled status of each side when known, else
    "not crawled": the check is about the navigation, so an uncrawled
    side does not silence the pair.
    """
    by_key: dict[str, list[dict]] = {}
    for e in entries:
        key = _section_key(e["url"])
        if key is None:
            continue
        by_key.setdefault(key, []).append(e)
    pairs = []
    for section, group in sorted(by_key.items()):
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a["url"] == b["url"]:
                    continue
                def side(e):
                    p = c.by_url.get(e["url"])
                    return {"url": e["url"], "label": e["label"],
                            "status": p.get("status") if p is not None else "not crawled"}
                pairs.append({"section": section, "a": side(a), "b": side(b)})
                if len(pairs) >= PAIRS_CAP:
                    return pairs
    return pairs


def _menu_areas(entries: list[dict]) -> list[str]:
    """Cities the menu names, in first-appearance order, deduped.

    From the menu-item label and from the entry's URL slug, so a menu
    item labelled "Service Areas" that points at /san-jose/ still
    names San Jose. A label that names no gazetteer city contributes
    nothing.
    """
    out: list[str] = []
    for e in entries:
        found = _find_cities(e.get("label") or "")
        for seg in urlsplit(e.get("url") or "").path.split("/"):
            found += _find_cities(seg.replace("-", " "))
        for city in found:
            if city not in out:
                out.append(city)
    return out


def _homepage(c: Ctx) -> dict | None:
    """The crawled homepage (path "/"), or None when it was not crawled."""
    for p in c.html:
        if (urlsplit(p.get("url") or "").path or "/") == "/":
            return p
    return None


def _homepage_claimed_areas(home: dict) -> list[str]:
    """Cities the homepage claims, in first-appearance order, deduped.

    Title, meta description, og title/description, H1s and main-zone
    headings — the prominent text the crawl stores. Footer text is
    not used: it is site-wide chrome, repeated on every page, and the
    claim this check judges is the homepage's own.
    """
    texts = [home.get("title") or "", home.get("meta_description") or "",
             (home.get("og") or {}).get("og:title") or "",
             (home.get("og") or {}).get("og:description") or ""]
    texts += [h for h in (home.get("h1") or [])]
    texts += [h.get("t") or "" for h in (home.get("heads") or []) if h.get("z") == "main"]
    out: list[str] = []
    for t in texts:
        for city in _find_cities(t):
            if city not in out:
                out.append(city)
    return out


def _home_city(c: Ctx) -> str:
    """The business's home city from a strong source only, or "".

    The town of the site's most common NAP address, then the town of
    the Google listing's formatted address. The slug/heading frequency
    fallback (business_city) is deliberately not used here: it would
    guess which claimed city is home, and a wrong guess would silence
    a real missing area.
    """
    city = _city_from_address(_site_nap(c)["address"])
    if city:
        return _canonical_city(city)
    return _canonical_city(_city_from_address((c.nap_listing or {}).get("address") or ""))


def _service_page_for(c: Ctx, city: str) -> str | None:
    """URL of a crawled page about this city, or None when there is none.

    A page whose URL slug names the city, excluding the homepage
    itself and blog pages: a blog post about a city is not a service
    page for it.
    """
    for p in c.html:
        url = p.get("url") or ""
        if (urlsplit(url).path or "/") == "/":
            continue
        if _is_blog_page(url):
            continue
        for seg in urlsplit(url).path.split("/"):
            if city in _find_cities(seg.replace("-", " ")):
                return url
    return None


def _areas_served_mismatch_check(c: Ctx, entries: list[dict]):
    """Areas Served mismatch (B-N27, audit JR-10): the homepage claims
    service areas the main menu does not list.

    Any missing area flags: one claimed city with no menu entry is
    already a real inconsistency, not noise. Menu-only areas stay
    quiet, and so does a site with no area claims anywhere. Each
    missing area carries whether a service page exists for it: a page
    that exists but is not in the menu is still flagged (the fix is
    to link it), with the evidence saying so instead of claiming the
    page is missing.
    """
    home = _homepage(c)
    if home is None:
        return
    menu = _menu_areas(entries)
    claimed = _homepage_claimed_areas(home)
    home_city = _home_city(c)
    missing = [city for city in claimed if city not in menu and city != home_city]
    if not missing:
        return
    rows = []
    for city in missing:
        page = _service_page_for(c, city)
        rows.append({"city": city, "service_page": page,
                     "status": ("page exists but is not in the menu" if page
                                else "no service page found")})
    plural = len(missing) != 1
    c.add(key="areas-served-mismatch", module="Navigation",
          title=f"Homepage claims {len(missing)} service area{'s' if plural else ''} that {'are' if plural else 'is'} not in the main menu",
          impact=2, effort=2,
          detail=("The homepage names these service areas — " + ", ".join(missing) + " — but the main menu "
                  + ("lists only " + ", ".join(menu) if menu else "lists no areas at all")
                  + ". A visitor who reads the homepage and then looks for the area in the menu finds no way in, "
                    "and Google sees a claimed service area with no linked page behind it. "
                  + ("For " + ", ".join(r["city"] for r in rows if r["service_page"])
                     + " a page already exists — it is just not linked from the menu. " if any(r["service_page"] for r in rows) else "")
                  + ("For " + ", ".join(r["city"] for r in rows if not r["service_page"])
                     + " no service page was found at all. " if any(not r["service_page"] for r in rows) else "")
                  + "Only the homepage's headings, title and meta text are checked — a city named only in body "
                    "copy is not visible to this check, so the homepage may claim more areas than are listed here."),
          fix=("Decide one service-area list and use it everywhere: add each missing area to the main menu, "
               "linking to its city/service page — creating the page first where none exists — and keep the same "
               "list on the homepage. Do not just delete the claim from the homepage: the area is served, it needs "
               "a way in."),
          pages=[home["url"]] + [r["service_page"] for r in rows if r["service_page"]],
          evidence={"menu_areas": menu, "homepage_claims": claimed, "missing": rows})


def run(c: Ctx):
    entries = nav_entries(c)
    if not entries:
        return
    # B-N40: dead menu links, with the menu position and label.
    dead = _dead_menu_targets(c, entries)
    if dead:
        confirmed = all(d["confirmed"] for d in dead)
        c.add(key="menu-broken-link", module="Navigation",
              title=f"{len(dead)} menu links point to pages that error or are blocked",
              impact=4, effort=1,
              detail=("These links sit in the main menu, so they are on every page: every visitor who clicks one "
                      "hits a dead end, and crawlers meet the same error from every page. A dead footer link is "
                      "easy to miss; a dead menu link is the site's main navigation pointing nowhere."
                      + ("" if confirmed else " Some targets were never re-checked, so they are reported as likely dead, not confirmed — re-crawl to confirm them.")),
              fix="Fix the page itself (server error, missing page, firewall rule) or point the menu item at the live URL. Do not just remove the menu item: the section it named still needs a way in.",
              pages=[d["url"] for d in dead],
              evidence={"targets": [{k: d[k] for k in ("url", "label", "position", "state", "pages_with_link", "linked_from", "recheck")} for d in dead]},
              confidence="Confirmed" if confirmed else "Likely",
              source="Crawler (re-checked)" if confirmed else "Crawler")
    # B-N52: two nav entries for the same section under different paths.
    pairs = _duplicate_nav_pairs(entries, c)
    if pairs:
        c.add(key="duplicate-nav-paths", module="Navigation",
              title=f"{len(pairs)} navigation link pairs point at the same section under different paths",
              impact=2, effort=2,
              detail=("Both paths appear in the navigation for one section, so visitors and crawlers meet two URLs "
                      "for the same thing and ranking signals split between them. The fix is one path per section, "
                      "not two spellings of it."),
              fix="Pick one path per section and redirect the other to it, then update the menu so every item points at the chosen path. Do not change live URLs without the 301 — the old path may have links or traffic.",
              pages=sorted({s["url"] for pr in pairs for s in (pr["a"], pr["b"])}),
              evidence={"pairs": pairs})
    # B-N27: homepage-claimed areas missing from the menu.
    _areas_served_mismatch_check(c, entries)
