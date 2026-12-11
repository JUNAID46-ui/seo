"""Duplicate slug sets: URLs that differ only by a numbered suffix (-2, -3, ...).

WordPress (and other CMSs) create /slug-2/, /slug-3/ when a slug already
exists, so a crawl that finds several of these is usually several pages
competing for the same topic — keyword cannibalisation. The on-page
module already catches identical and near-duplicate CONTENT (SimHash);
this check catches the URL pattern itself, because two numbered copies
can be rewrites with different words and still split ranking signals.
Real example (desertwaterservices.com, Johna's audit, 2026-12-03): 12
sets such as plumbers-charge-install, how-long-systems-last (x3) and
salt-vs-salt-free — in some sets only the -2/-3 copy is indexed, in
others none is, so index status decides which URL to keep.

A second issue in this module, same-topic-cluster, catches the same
problem one level up: pages with DIFFERENT slugs whose titles/slugs
share most of their content words (Jaccard >= 0.6 on normalised
title+slug word sets). Real example (same audit, DW-03): whole-house
cost x4, Costco cost x2, Sanitizer vs Reionator x2 — different slugs,
same topic, competing with each other. These are CANDIDATES to review,
not confirmed duplicates: title/slug similarity is a signal, not
proof — two pages can share a topic and serve different intent.
Pages already in a duplicate-slug-set are never flagged here as well.

Evidence per set lists every URL with its HTTP status and indexable
state, plus a content verdict from the SimHash signal where available:
"exact copies", "near-duplicates (up to N% similar)" or — when the
content differs materially — "check content first — may be rewrites".
The fix never says "301 the rest" on its own: the content has to be
compared first (some numbered copies are rewrites, not copies), and
the indexed URL — if only one side is indexed — is the one to keep.

B-N3 (index-status-aware winner): when GSC URL Inspection data is
available, the set/cluster evidence names the one page to keep — the
member with the strongest index signal (indexed > indexable with
unknown status > not indexed) — and the detail says why that page
wins. The indexable flag alone never names a winner: without any
GSC inspection data the finding falls back to the generic "keep the
indexed one" fix above.

A third issue in this module, tag-page-cannibalisation (B-N5),
catches a tag/category/topic archive competing with a real content
page for the same topic (e.g. /tag/water-softener/ vs
/water-softener-guide/): same Jaccard test as the clusters, but one
side must be an archive and the other a regular page. Tag-vs-tag
pairs belong to the clusters above; page-vs-page pairs are not this
issue.

A fourth issue, links-to-duplicate-urls (B-N39), catches internal
links that point at a duplicate / canonicalised URL instead of the
canonical one. Real example (Belle Femme, BF-04): the main menu
links to /belle-femme-home-2/, a second copy of the home page whose
canonical points to the main URL. Detection of the -2 set itself is
the duplicate-slug-set issue above — this issue only fires when a
link actually points at a non-canonical member of a set, and it
never flags a link to a member that IS the canonical (for example
when the -2 copy is the indexed one and the base page canonicalises
to it). It also flags www vs non-www home duplication: both
https://example.com/ and https://www.example.com/ live in the
crawl, splitting the home page. The canonical for a set member is
named by the canonical tags where they exist (a member's own
canonical, or another member's canonical pointing at it); without
any canonical signal the un-suffixed base member is the canonical,
and a numbered copy with no base member and no canonical signal has
no canonical to name, so links to it stay quiet rather than guessed.

A fifth issue, url-pattern-inconsistency (B-N38), catches a family
of pages — same parent section, same final slug word, e.g. every
/...-repair/ page under / — that does not follow one URL pattern:
some members carry a trailing -in-<city> suffix and others do not,
or one service word appears in two hyphenations (dish-washer vs
dishwasher). Real example (rightonappliance.com, RO-10, 2026-12-03):
six service URLs end in -in-tucson but /cooktop-repair/ and
/washing-machine-repair/ do not, and the dishwasher URL uses
dish-washer. A family where every member carries the suffix, or
none does, stays quiet, and a single page with no family to compare
against stays quiet too — this is a group-consistency signal, not a
per-URL complaint. The fix never renames a live URL: renaming
breaks rankings and inbound links, so a change needs a 301.
"""
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from checks.context import Ctx
from checks.index_bloat import ARCHIVE_SEGMENTS as _BLOAT_ARCHIVE_SEGMENTS
from crawler.parse import hamming
from scoring.priority import normalize_url

# Trailing -2, -3, ... -100 on the last path segment. -1 is intentional
# (part 1 of a series), so it is never stripped.
SUFFIX = re.compile(r"-(\d+)$")

# Words that carry no topic meaning in a title/slug: articles,
# prepositions, question words, and generic qualifiers ("best",
# "guide") that appear on half the site and would glue unrelated
# pages together.
STOP_WORDS = frozenset({
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "at",
    "by", "with", "from", "vs", "versus", "how", "much", "does", "do",
    "is", "are", "it", "its", "your", "our", "their", "this", "that",
    "what", "when", "why", "which", "can", "should", "best", "guide", "us",
})

WORD = re.compile(r"[a-z0-9]+")

# Two pages are a same-topic cluster when the Jaccard similarity of
# their normalised title+slug word sets is at least this. 0.6 means
# the pages share most of their topic words while still allowing one
# or two extra words (e.g. "system" added to a 5-word topic).
TOPIC_JACCARD = 0.6

# B-N5 archives: the same tag/category segments as index bloat, plus
# /topic/ archives, which compete with real pages the same way.
ARCHIVE_SEGMENTS = _BLOAT_ARCHIVE_SEGMENTS | {"topic", "topics"}


def _is_archive(url: str) -> bool:
    """True when the URL is a tag/category/topic archive page.

    Only the first path segment counts, so a real post such as
    /blog/tagging-tips/ or /water-softener-tag/ stays quiet.
    """
    segs = [s for s in urlsplit(url).path.strip("/").split("/") if s]
    return bool(segs) and segs[0].lower() in ARCHIVE_SEGMENTS


# Index-signal tiers for the B-N3 winner (strongest first):
#   2 = indexed — GSC URL Inspection verdict PASS
#   1 = indexable, index status unknown — no GSC inspection for the URL
#   0 = not indexed — GSC verdict anything but PASS, or the page itself
#       is not indexable (noindex, foreign canonical, redirect, error)
def _index_verdicts(c: Ctx) -> dict[str, str | None]:
    """GSC inspection verdict per normalised URL (PASS = indexed)."""
    verdicts = {}
    for i in (c.gsc or {}).get("inspections", []) or []:
        if i.get("url"):
            verdicts[normalize_url(i["url"])] = i.get("verdict")
    return verdicts


def _index_tier(page: dict, verdicts: dict) -> tuple[int, str]:
    """A page's index signal: (tier, why) — see the tier table above."""
    v = verdicts.get(normalize_url(page["url"]))
    if v == "PASS":
        return 2, "indexed by Google (GSC inspection: PASS)"
    if v:
        return 0, f"not indexed according to Google (GSC inspection: {v})"
    if page.get("indexable"):
        return 1, "indexable, but its Google index status is unknown (not inspected)"
    return 0, "not indexable (noindex, foreign canonical, redirect or error)"


def _index_winner(members: list[dict], verdicts: dict) -> dict | None:
    """The one page to keep, picked by index status — or None.

    Exactly one member must hold the strictly strongest signal
    (indexed > indexable-unknown > not-indexed), and at least one
    member must have real GSC inspection data: the indexable flag
    alone never names a winner. Without either, the caller falls
    back to its existing behaviour and no winner is named. The
    reason names why that page wins over the rest.
    """
    if not any(verdicts.get(normalize_url(p["url"])) for p in members):
        return None
    ranked = sorted(members, key=lambda p: _index_tier(p, verdicts)[0], reverse=True)
    if len(ranked) < 2 or _index_tier(ranked[0], verdicts)[0] == _index_tier(ranked[1], verdicts)[0]:
        return None
    tier, _ = _index_tier(ranked[0], verdicts)
    if tier == 2:
        reason = "the only page Google has indexed (GSC inspection: PASS)"
    else:  # tier 1: every other member is tier 0, so this is the only
        # page that even allows indexing
        reason = "the only page that allows indexing — the rest are confirmed not indexed by Google, or are themselves not indexable"
    return {"url": ranked[0]["url"], "reason": reason}


def base_slug(url: str) -> str | None:
    """The slug a URL would have without its numbered-copy suffix.

    Returns None for URLs with no slug (homepage, bare directory). The
    parent path is kept, so /blog/slug-2/ groups with /blog/slug/ but
    never with /other/slug-2/. The trailing slash is normalised away,
    so /slug and /slug/ share a group.
    """
    path = urlsplit(url).path.rstrip("/").lower()
    if not path or "/" not in path:
        return None
    parent, _, last = path.rpartition("/")
    m = SUFFIX.search(last)
    if m and int(m.group(1)) >= 2:
        last = last[:m.start()]
        if not last:
            return None
    return f"{parent}/{last}/" if parent else f"/{last}/"


def _series_map(c: Ctx) -> dict[str, str]:
    """URL -> series stem for pages that are parts of a numbered series.

    /post-1/, /post-2/, /post-3/ with no plain /post/ page are parts of a
    series (posts, chapters, tips), not CMS -2/-3 copies of one slug, so
    they must not be grouped as a duplicate-slug set, collapsed into one
    node, or flagged as cannibalising each other. A plain /slug/ page next
    to /slug-2/ is still a copy set, even when a /slug-1/ also exists.
    """
    paths = {urlsplit(p["url"]).path.rstrip("/").lower() for p in c.html}
    out = {}
    for p in c.html:
        path = urlsplit(p["url"]).path.rstrip("/").lower()
        parent, _, last = path.rpartition("/")
        m = SUFFIX.search(last)
        if not m or not last[:m.start()]:
            continue
        stem = f"{parent}/{last[:m.start()]}"
        if stem not in paths and f"{stem}-1" in paths:
            out[p["url"]] = stem + "/"
    return out


def _node_key(url: str, series: dict) -> str | None:
    """De-duplication key: the base slug, except for series parts, which
    stay separate pages."""
    if url in series:
        return urlsplit(url).path.rstrip("/").lower() + "/"
    return base_slug(url)


def _has_numbered_suffix(url: str) -> bool:
    """True when the URL's last segment ends in -2, -3, ... (never -1)."""
    last = urlsplit(url).path.rstrip("/").lower().rpartition("/")[2]
    m = SUFFIX.search(last)
    return bool(m and int(m.group(1)) >= 2)


def _suffix_number(url: str) -> int:
    """The numbered-copy suffix of a URL (0 for the base slug itself)."""
    last = urlsplit(url).path.rstrip("/").lower().rpartition("/")[2]
    m = SUFFIX.search(last)
    return int(m.group(1)) if m and int(m.group(1)) >= 2 else 0


def _content_verdict(members: list[dict]) -> str:
    """What the pages' content says about the set, from the SimHash signal.

    Exact copies: any pair shares a content_hash. Near-duplicates: any
    pair at SimHash Hamming distance <= 3 — the same threshold as the
    on-page duplicate-near check. Otherwise, when at least one pair
    could be compared and none was close, the pages differ materially
    and may be rewrites. When no pair has a hash to compare, say so.
    """
    pairs = [(a, b) for i, a in enumerate(members) for b in members[i + 1:]]
    compared = False
    best = None  # highest similarity among near-duplicate pairs
    for a, b in pairs:
        if a.get("content_hash") and a["content_hash"] == b.get("content_hash"):
            return "exact copies"
        if a.get("simhash") and b.get("simhash"):
            compared = True
            d = hamming(a["simhash"], b["simhash"])
            if d <= 3:
                sim = round((1 - d / 64) * 100)
                best = sim if best is None else max(best, sim)
    if best is not None:
        return f"near-duplicates (up to {best}% similar)"
    if compared:
        return "check content first — may be rewrites (content differs materially)"
    return "check content first — content not compared"


def _stem(word: str) -> str:
    """Light plural stemming so "costs" and "cost" count as one word."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _topic_words(text: str) -> set[str]:
    """Content words of a title or slug: lowercased, stop-words out, plurals stemmed."""
    return {_stem(w) for w in WORD.findall((text or "").lower()) if w not in STOP_WORDS}


def _page_words(p: dict) -> set[str]:
    """A page's topic words: its title words plus its (suffix-stripped) slug words.

    The title alone is often enough, but the slug adds words when the
    title is missing or branded ("Acme | Whole House Cost"), and the
    title adds words when the slug is terse. Only the last path
    segment is used, so a shared parent (/blog/) never links pages.
    """
    words = _topic_words(p.get("title") or "")
    base = base_slug(p["url"])
    if base:
        words |= _topic_words(base.strip("/").rpartition("/")[2])
    return words


def _same_topic_clusters(c: Ctx, excluded_urls: set[str], verdicts: dict) -> list[dict]:
    """Groups of 2+ pages whose title/slug word sets mostly overlap.

    Pages already in a duplicate-slug-set are excluded, so a set is
    never flagged twice. Archive-vs-page pairs are excluded too: one
    side an archive and the other a regular page belongs to
    tag-page-cannibalisation only (P2-27). Tag-vs-tag and page-vs-page
    pairs still cluster here. Pages sharing a base slug (trailing-slash
    variants of one URL) are de-duplicated to one node. Pages with
    fewer than two topic words cannot form a meaningful cluster.
    Pairs link at Jaccard >= TOPIC_JACCARD and clusters are the
    connected components, so a 4-page topic chains together even when
    two members only overlap through a third. Each cluster's topic is
    the words shared by at least half its pages.
    """
    nodes = []  # (page, word set)
    seen_bases = set()
    series = _series_map(c)
    for p in c.html:
        if p["url"] in excluded_urls:
            continue
        base = _node_key(p["url"], series)
        if not base or base in seen_bases:
            continue
        seen_bases.add(base)
        words = _page_words(p)
        if len(words) < 2:
            continue
        nodes.append((p, words))
    parent = list(range(len(nodes)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if _is_archive(nodes[i][0]["url"]) != _is_archive(nodes[j][0]["url"]):
                continue  # archive-vs-page pairs belong to tag-page-cannibalisation only
            si, sj = series.get(nodes[i][0]["url"]), series.get(nodes[j][0]["url"])
            if si and si == sj:
                continue  # part 1 and part 2 of one series are meant to be separate pages
            a, b = nodes[i][1], nodes[j][1]
            shared = len(a & b)
            if shared and shared / len(a | b) >= TOPIC_JACCARD:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    groups = defaultdict(list)
    for i, (p, words) in enumerate(nodes):
        groups[find(i)].append((p, words))
    clusters = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda m: m[0]["url"])
        need = max(2, len(members) // 2)
        counts = Counter(w for _, ws in members for w in ws)
        topic = sorted((w for w, n in counts.items() if n >= need),
                       key=lambda w: (-counts[w], w))
        clusters.append({
            "topic": topic,
            "pages": [{"url": p["url"], "title": p.get("title") or "",
                       "indexable": bool(p["indexable"])} for p, _ in members],
            "winner": _index_winner([{"url": p["url"], "indexable": bool(p["indexable"])} for p, _ in members], verdicts),
        })
    clusters.sort(key=lambda cl: cl["pages"][0]["url"])
    return clusters


def _duplicate_slug_sets(c: Ctx, verdicts: dict) -> list[dict]:
    """Numbered-copy slug sets (-2/-3 on the same slug). See module docstring."""
    groups = defaultdict(list)
    series = _series_map(c)
    for p in c.html:
        if p["url"] in series:
            continue  # part of a numbered series, not a copy
        base = base_slug(p["url"])
        if base:
            groups[base].append(p)
    sets = []
    for base, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        if not any(_has_numbered_suffix(p["url"]) for p in members):
            continue  # /slug vs /slug/ is a trailing-slash variant, not a numbered copy
        members = sorted(members, key=lambda p: (_suffix_number(p["url"]), p["url"]))  # base first, then -2, -3, -10 ...
        sets.append({
            "base": base,
            "urls": [{"url": p["url"], "status": p["status"], "indexable": bool(p["indexable"])} for p in members],
            "indexed": [p["url"] for p in members if p["indexable"]],
            "content": _content_verdict(members),
            "winner": _index_winner(members, verdicts),
        })
    return sets


def _tag_page_pairs(c: Ctx) -> list[dict]:
    """Archive-vs-content-page pairs competing for the same topic.

    One side is a tag/category/topic archive, the other a regular
    page; their normalised title+slug word sets overlap at Jaccard
    >= TOPIC_JACCARD — the same B-N2 test, reused, not reimplemented.
    Tag-vs-tag pairs belong to the same-topic clusters above and
    page-vs-page pairs are not this issue, so neither is listed
    here. Pages sharing a base slug (trailing-slash variants of one
    URL) are de-duplicated to one node, as in the clusters.
    """
    archives = []  # (page, word set)
    pages = []
    seen_bases: set[str] = set()
    series = _series_map(c)
    for p in c.html:
        base = _node_key(p["url"], series)
        if not base or base in seen_bases:
            continue
        seen_bases.add(base)
        words = _page_words(p)
        if len(words) < 2:
            continue
        (archives if _is_archive(p["url"]) else pages).append((p, words))
    pairs = []
    for ap, aw in archives:
        for pp, pw in pages:
            shared = aw & pw
            if shared and len(shared) / len(aw | pw) >= TOPIC_JACCARD:
                pairs.append({
                    "archive": ap["url"],
                    "page": pp["url"],
                    "shared_words": sorted(shared),
                })
    pairs.sort(key=lambda pr: (pr["archive"], pr["page"]))
    return pairs


def _set_canonicals(members: list[dict]) -> dict[str, str]:
    """The canonical URL for each member of a duplicate-slug set.

    Returns {normalised member URL: canonical URL} for members whose
    canonical can be named; members it cannot name are left out, so
    links to them are never flagged on a guess. A member is its own
    canonical when it is self-canonical, when another member's
    canonical points at it, or when it is the base (un-suffixed)
    member with no canonical saying otherwise. A member whose
    canonical points elsewhere canonicalises to that URL — inside
    the set or outside it (e.g. a -2 home copy canonicalising to /).
    A numbered copy with no canonical falls back to the base member;
    with no base member and no canonical signal there is nothing to
    name. Canonical chains are followed, and a canonical loop stops
    at the member it looped on rather than spinning.
    """
    by_norm = {normalize_url(p["url"]): p for p in members}
    canon_of = {n: (normalize_url(p["canonical"]) if p.get("canonical") else None)
                for n, p in by_norm.items()}
    base_norm = next((n for n, p in by_norm.items() if _suffix_number(p["url"]) == 0), None)

    def resolve(start: str) -> str | None:
        seen: set[str] = set()
        cur, followed = start, False
        while True:
            if cur in seen:
                return cur  # canonical loop: stop at the member we looped on
            seen.add(cur)
            own = canon_of.get(cur)
            if own == cur:
                return cur
            if own and own in by_norm:
                cur, followed = own, True
                continue
            if own:
                return own  # canonical points outside the set: that URL is canonical
            # cur has no canonical tag
            if followed:
                return cur  # reached because a sibling named it canonical
            if cur == base_norm:
                return cur
            if base_norm is not None:
                cur = base_norm  # numbered copy, no canonical: the base is canonical
                continue
            return None  # numbered copy, no base, no canonical: cannot name one

    return {n: c for n, c in ((n, resolve(n)) for n in by_norm) if c is not None}


def _links_to_duplicates(c: Ctx, sets: list[dict]) -> list[dict]:
    """Internal links pointing at a non-canonical member of a duplicate-slug set.

    One entry per duplicate URL that is actually linked to, with the
    linking pages (each once, with the zone and anchor of the first
    link found — a nav-zone link is the menu case from BF-04) and
    the canonical URL the links should point at. Members that ARE
    the canonical are never listed, and a set whose canonical cannot
    be named contributes nothing.
    """
    targets = []
    # Crawled URLs in their stored form, so evidence shows the
    # canonical the way the crawler saw it — including a canonical
    # target outside the set, such as the site home /.
    crawled = {normalize_url(u): u for u in c.by_url}
    for s in sets:
        members = [c.by_url[u["url"]] for u in s["urls"] if u["url"] in c.by_url]
        canon = _set_canonicals(members)
        for dup_norm, can_url in sorted(canon.items()):
            if can_url == dup_norm:
                continue  # links to the canonical member are fine
            linking, seen_from = [], set()
            for l in c.links:
                if not l.get("internal"):
                    continue
                if normalize_url(l.get("to_url") or "") != dup_norm:
                    continue
                if l["from_url"] in seen_from:
                    continue
                seen_from.add(l["from_url"])
                linking.append({"from_url": l["from_url"], "zone": l.get("zone") or "",
                                "anchor": l.get("anchor") or ""})
            if linking:
                targets.append({"duplicate_url": crawled.get(dup_norm, dup_norm),
                                "canonical_url": crawled.get(can_url, can_url),
                                "set": s["base"], "linking_pages": linking})
    return targets


def _www_home_pairs(c: Ctx) -> list[dict]:
    """Home pages that exist on both www and the bare domain.

    One entry per bare host with both variants live in the crawl
    (status-200 HTML pages only — a www home that 301s to the bare
    domain is the correct setup and stays quiet). The canonical is
    named only when a canonical tag says so: a home page whose
    canonical points at the other home URL names that one canonical.
    When both pages are self-canonical, or the tags disagree, the
    canonical is unknown and reported as None.
    """
    by_host: dict[str, dict[str, dict]] = {}
    for p in c.html:
        u = urlsplit(p["url"])
        if u.path not in ("", "/"):
            continue
        host = (u.hostname or "").lower()
        bare = host[4:] if host.startswith("www.") else host
        by_host.setdefault(bare, {})["www" if host.startswith("www.") else "non_www"] = p
    pairs = []
    for bare, variants in sorted(by_host.items()):
        if "www" not in variants or "non_www" not in variants:
            continue
        www_url = normalize_url(variants["www"]["url"])
        bare_url = normalize_url(variants["non_www"]["url"])
        original = {www_url: variants["www"]["url"], bare_url: variants["non_www"]["url"]}
        named = set()
        for p in variants.values():
            can = normalize_url(p["canonical"]) if p.get("canonical") else None
            if can in original:
                named.add(original[can])
        pairs.append({"www": variants["www"]["url"], "non_www": variants["non_www"]["url"],
                      "canonical": named.pop() if len(named) == 1 else None})
    return pairs


# B-N38: a trailing -in-<city> location suffix on a slug's last
# segment, e.g. -in-tucson, -in-new-york. The city part may be
# several hyphenated words; a bare trailing "-in" never matches.
LOCATION_SUFFIX = re.compile(r"-in-([a-z0-9]+(?:-[a-z0-9]+)*)$")


def _location_suffix(last: str) -> str | None:
    """The -in-<city> suffix of a slug's last segment ("in-tucson"), or None."""
    m = LOCATION_SUFFIX.search(last)
    return m.group(0)[1:] if m else None


def _base_form(last: str) -> tuple[str, str | None]:
    """A slug's last segment with any trailing -in-<city> removed,
    plus the removed suffix (or None)."""
    suffix = _location_suffix(last)
    if suffix:
        return last[: -len(suffix) - 1], suffix
    return last, None


def _normalised_form(base: str) -> str:
    """A base slug with hyphens removed and each word lightly stemmed,
    so dish-washer and dishwasher (and dish-washers) compare equal.
    Two different services can only collide here if their letters
    coincide once hyphens go — which is exactly a hyphenation variant.
    """
    return "".join(_stem(w) for w in base.split("-") if w)


def _url_pattern_groups(c: Ctx, excluded_urls: set[str]) -> list[dict]:
    """Service-URL families whose pattern is inconsistent (B-N38).

    A family is pages sharing a parent section and the final word of
    their (location-stripped) slug — e.g. every /...-repair/ page
    under /. One node per base slug, so trailing-slash variants and
    -2 copies collapse; archives and pages already in a
    duplicate-slug set are excluded, so nothing is double-flagged.
    A member's base slug needs at least two hyphen-words, so a lone
    hub page such as /repair/ never forms a family on its own. A
    family flags when (a) some members carry a -in-<city> suffix and
    others do not, or (b) one service word appears in two hyphenations
    (same normalised form, different hyphenated form). A family where
    every member carries the suffix, or none does, and with one
    spelling per word, stays quiet.
    """
    families: dict[tuple[str, str], list[dict]] = defaultdict(list)
    seen_bases: set[str] = set()
    for p in c.html:
        if p["url"] in excluded_urls:
            continue
        base = base_slug(p["url"])
        if not base or base in seen_bases:
            continue
        seen_bases.add(base)
        if _is_archive(p["url"]):
            continue
        parent, _, last = base.strip("/").rpartition("/")
        parent = f"/{parent}/" if parent else "/"
        form, location = _base_form(last)
        tokens = [t for t in form.split("-") if t]
        if len(tokens) < 2:
            continue
        families[(parent, tokens[-1])].append({
            "url": p["url"], "form": form, "location": location,
            "normalised": _normalised_form(form),
        })
    groups = []
    for (parent, word), members in sorted(families.items()):
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda m: m["url"])
        with_loc = [m for m in members if m["location"]]
        without_loc = [m for m in members if not m["location"]]
        mixed_location = bool(with_loc and without_loc)
        by_norm: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for m in members:
            by_norm[m["normalised"]][m["form"]].append(m["url"])
        variants = []
        for norm, forms in sorted(by_norm.items()):
            if len(forms) > 1:
                variants.append({
                    "normalised": norm,
                    "variants": [{"form": f, "urls": sorted(urls)}
                                 for f, urls in sorted(forms.items())],
                })
        if not (mixed_location or variants):
            continue
        groups.append({
            "parent": parent,
            "service_word": word,
            "with_location": [m["url"] for m in with_loc],
            "without_location": [m["url"] for m in without_loc],
            "locations": sorted({m["location"] for m in with_loc if m["location"]}),
            "spelling_variants": variants,
        })
    return groups


def _winner_detail(named: list[dict], label_for) -> str:
    """One sentence naming the index-status winner of each group."""
    return (" Index status names the winner where it can: " + "; ".join(
        f"for {label_for(n)} keep {n['winner']['url']} — {n['winner']['reason']}"
        for n in named) + ".")


def run(c: Ctx):
    # GSC inspection verdicts, for the B-N3 winner: verdict PASS means
    # Google has the page indexed. Without any inspection data no
    # winner is named anywhere below.
    verdicts = _index_verdicts(c)
    # Status-200 HTML pages, indexed or not: index state decides the
    # winner, so a set where only the -2 copy is indexed still matters.
    sets = _duplicate_slug_sets(c, verdicts)
    if sets:
        total = sum(len(s["urls"]) for s in sets)
        detail = ("These URLs differ only by a numbered suffix (-2, -3, ...) on the same slug, so several pages compete for one topic. "
                  "Some numbered copies are rewrites, not copies — check the content of each set before consolidating.")
        named = [s for s in sets if s.get("winner")]
        if named:
            detail += _winner_detail(named, lambda s: f"the {s['base']} set")
        c.add(key="duplicate-slug-set", module="Cannibalisation",
              title=f"{total} pages in {len(sets)} duplicate slug sets (-2/-3 copies)",
              impact=3, effort=3,
              detail=detail,
              fix="Compare the pages in each set first. Keep the strongest version — if only one is indexed, keep that one — then 301 the rest to it. Do not redirect before checking: a rewrite may deserve its own angle instead.",
              pages=[u["url"] for s in sets for u in s["urls"]],
              evidence={"sets": sets})
    # B-N39: links pointing at a duplicate / canonicalised URL, plus
    # www vs non-www home duplication. The set itself is the issue
    # above — this one only fires when a link actually points at a
    # non-canonical member, or when both home variants are live.
    link_targets = _links_to_duplicates(c, sets)
    www_pairs = _www_home_pairs(c)
    if link_targets or www_pairs:
        titles = []
        if link_targets:
            n_links = sum(len(t["linking_pages"]) for t in link_targets)
            titles.append(f"{n_links} internal links point at duplicate URLs instead of the canonical")
        if www_pairs:
            titles.append("home page exists on both www and non-www")
        detail = ("Internal links should point at the canonical URL of a page, not at a duplicate copy that "
                  "canonicalises away from it: every such link splits ranking signals and wastes crawl budget, "
                  "and a menu link does it on every page of the site. "
                  "A home page live on both www and the bare domain is the same problem for the site's most "
                  "important URL — one version must win.")
        fix = ("Point the links at the canonical URL — fix the menu/template the links come from, not just one "
               "page — then 301 each duplicate to it. For www vs non-www, pick one version, 301 the other to it "
               "site-wide, and make the canonical tags agree with the choice.")
        pages = [t["duplicate_url"] for t in link_targets]
        pages += [u for pr in www_pairs for u in (pr["www"], pr["non_www"])]
        evidence = {}
        if link_targets:
            evidence["link_targets"] = link_targets
        if www_pairs:
            evidence["www_home"] = www_pairs
        c.add(key="links-to-duplicate-urls", module="Cannibalisation",
              title="; ".join(titles), impact=3, effort=2,
              detail=detail, fix=fix, pages=pages, evidence=evidence)
    # Same-topic clusters: different slugs, same topic. Pages already
    # in a duplicate-slug-set are excluded so nothing is double-flagged.
    excluded = {u["url"] for s in sets for u in s["urls"]}
    clusters = _same_topic_clusters(c, excluded, verdicts)
    if clusters:
        total = sum(len(cl["pages"]) for cl in clusters)
        detail = ("These pages have different slugs but their titles/slugs share most of their topic words, so they are likely competing for the same search intent. "
                  "These are CANDIDATES to review, not confirmed duplicates — title/slug similarity is a signal, not proof: two pages can share a topic and serve different intent, so check the content and the intent behind each cluster before consolidating.")
        named = [cl for cl in clusters if cl.get("winner")]
        if named:
            detail += _winner_detail(named, lambda cl: f"the '{' '.join(cl['topic'])}' cluster")
        c.add(key="same-topic-cluster", module="Cannibalisation",
              title=f"{total} pages in {len(clusters)} same-topic clusters (cannibalisation candidates)",
              impact=3, effort=3,
              detail=detail,
              fix="Review each cluster and verify the pages really target the same intent. If they do, merge them into one strong page and 301 the rest to it (keep the indexed one if only one is indexed). If a page serves a genuinely different angle, keep it but sharpen its title and focus so it stops competing.",
              pages=[p["url"] for cl in clusters for p in cl["pages"]],
              evidence={"clusters": clusters})
    # Tag/category/topic archive vs real page: the archive is a thin
    # listing page, so when it targets the same topic as a content
    # page the two compete — and Google may rank the archive.
    pairs = _tag_page_pairs(c)
    if pairs:
        c.add(key="tag-page-cannibalisation", module="Cannibalisation",
              title=f"{len(pairs)} tag/category archives competing with a real page for the same topic",
              impact=3, effort=2,
              detail="Each pair is a tag, category or topic archive and a real content page whose titles/slugs share most of their topic words, so the archive and the page compete for the same search intent — and Google may rank the thin listing page instead of the content page.",
              fix="Pick one URL to rank for the topic — usually the real page. Noindex the archive (or consolidate its posts into the page); 301 the archive only if it has links or traffic worth keeping, otherwise leave it noindexed and out of the sitemap.",
              pages=[u for pr in pairs for u in (pr["archive"], pr["page"])],
              evidence={"pairs": pairs})
    # B-N38: service-URL pattern consistency — one family, mixed
    # -in-<city> suffix or two hyphenations of one service word.
    # Pages already in a duplicate-slug set are excluded above, so a
    # -2 copy never creates an inconsistency on its own.
    groups = _url_pattern_groups(c, excluded)
    if groups:
        total = sum(len(g["with_location"]) + len(g["without_location"]) for g in groups)
        parts = []
        for g in groups:
            n = len(g["with_location"]) + len(g["without_location"])
            s = (f"In the {g['parent']} '{g['service_word']}' group ({n} pages): ")
            if g["with_location"] and g["without_location"]:
                s += (f"{len(g['with_location'])} carry a -in-<city> suffix "
                      f"({', '.join(g['locations'])}) and {len(g['without_location'])} do not "
                      f"({', '.join('/' + u.rstrip('/').rsplit('/', 1)[-1] + '/' for u in g['without_location'])}); ")
            for v in g["spelling_variants"]:
                forms = " / ".join(f"'{x['form']}'" for x in v["variants"])
                s += f"one service word appears in two spellings: {forms}; "
            parts.append(s.rstrip("; "))
        detail = ("Service pages in one family should follow one URL pattern, so visitors and search engines can tell the pages belong together. "
                  + " ".join(parts) + ".")
        c.add(key="url-pattern-inconsistency", module="Cannibalisation",
              title=f"{total} pages in {len(groups)} service URL groups use inconsistent URL patterns",
              impact=2, effort=2,
              detail=detail,
              fix="Review each group and pick one URL pattern — whether service URLs carry the -in-<city> suffix, and one spelling per service word — then use it for new pages. Do NOT rename live URLs just for consistency: renaming breaks rankings and inbound links. If a URL ever has to change, 301 redirect the old URL to the new one and update internal links.",
              pages=[u for g in groups for u in g["with_location"] + g["without_location"]],
              evidence={"groups": groups})
