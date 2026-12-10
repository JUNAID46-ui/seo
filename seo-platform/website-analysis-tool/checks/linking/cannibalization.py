"""Keyword cannibalization: GSC-confirmed wins, crawl-only is Likely.

Two buckets, never mixed up:
- same topic, DIFFERENT intent (e.g. a service page vs a blog post
  explaining it): gets an internal link recommendation, not a finding.
- same topic AND same intent: gets a cannibalization finding and NO
  mutual link recommendation between the pages in the group.

GSC thresholds follow ``checks/search_console/__init__.py`` exactly:
total impressions >= 50, each competing page impressions >= 10 AND
share >= 20% AND position <= 30, 2 or more competing pages. (The >= 10
floor never changes an outcome: share >= 20% of a total >= 50 already
implies >= 10 impressions.) GSC groups are labelled Confirmed.

Crawl-only signals (no GSC data): title+slug word Jaccard >= 0.6, or
TF-IDF similarity >= 0.5, or simhash near-duplicate (hamming <= 3),
AND the same target keyword phrase in both titles (a shared 2-3 word
phrase, or one term in both titles and both H1s). Labelled Likely,
never Confirmed, with the measured evidence shown.

Winner: with GSC, best position, then most clicks, then most
impressions. Without GSC, most inlinks, then shallowest depth, then
most word count (URL breaks ties). Losers: point internal links with
the shared anchor to the winner only, re-focus or merge the losers;
301 a loser to the winner ONLY when it is an exact or near duplicate
(simhash 95% or more, i.e. hamming <= 3, or identical content hash),
otherwise no redirect is recommended.
"""
import re
from urllib.parse import urlsplit

from .classify import _get, hamming
from .tfidf import tokenize

# GSC thresholds, copied from checks/search_console/__init__.py.
GSC_TOTAL_IMPRESSIONS_MIN = 50
GSC_PAGE_IMPRESSIONS_MIN = 10
GSC_SHARE_MIN = 0.2
GSC_POSITION_MAX = 30

# Crawl-only thresholds (backlog B-N2 Jaccard >= 0.6 on title+slug sets).
CRAWL_JACCARD_THRESHOLD = 0.6
CRAWL_TFIDF_THRESHOLD = 0.5

# A cannibalization group is pages competing for ONE query, so it is
# small (GSC groups are naturally <= 5: each page needs >= 20% share).
# Union-find chaining would otherwise merge a whole topic into one
# mega-group and exclude every pair inside it from linking, which
# kills the feature's recommendations on topical sites. Merges that
# would grow a group past this cap are skipped, like the cluster cap
# in grouping.py.
MAX_CRAWL_GROUP_SIZE = 8

_BLOG_PATH = ("blog", "news", "post", "posts", "article", "articles")
_ARCHIVE_PATH = ("tag", "tags", "category", "categories", "author")
_SERVICE_PATH = ("service", "services", "product", "products", "shop", "pricing", "price")
_BLOG_TITLE = ("how to", "guide", "tips", "explained", "what is", "why ", "ideas", "tutorial")
_SERVICE_TITLE = ("service", "services", "hire", "buy", "price", "pricing", "book", "near me", "agency", "company")


def _slug_words(url):
    parts = [p for p in urlsplit(url or "").path.split("/") if p]
    words = []
    for part in parts:
        words.extend(tokenize(part.replace("-", " ").replace("_", " ")))
    return set(words)


def title_slug_words(page):
    """Word set of title + slug, for the Jaccard check."""
    return set(tokenize(_get(page, "title") or "")) | _slug_words(_get(page, "url"))


def jaccard(a, b):
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def _title_tokens(page):
    return tokenize(_get(page, "title") or "")


def _h1_tokens(page):
    h1 = _get(page, "h1") or []
    if isinstance(h1, str):
        h1 = [h1]
    out = []
    for h in h1:
        out.extend(tokenize(h))
    return out


def same_target_keyword(a, b):
    """Shared target keyword phrase between two pages, or None.

    A shared 2-3 word phrase in both titles, else a single term present
    in both titles and both H1s.
    """
    ta, tb = _title_tokens(a), _title_tokens(b)
    for n in (3, 2):
        grams_a = {" ".join(ta[i:i + n]) for i in range(len(ta) - n + 1)}
        grams_b = {" ".join(tb[i:i + n]) for i in range(len(tb) - n + 1)}
        common = sorted(grams_a & grams_b)
        if common:
            return common[0]
    h1a, h1b = set(_h1_tokens(a)), set(_h1_tokens(b))
    common = sorted((set(ta) & set(tb)) & h1a & h1b)
    return common[0] if common else None


def classify_intent(page):
    """Page intent: "blog", "service", "archive" or "other".

    Archive (tag/category/author) first, then blog markers (path or
    title), then service markers. A tag archive vs a regular page is
    the same intent (backlog B-N5: tag-page cannibalisation).
    """
    path = urlsplit(_get(page, "url") or "").path.lower()
    segments = [p for p in path.split("/") if p]
    title = (_get(page, "title") or "").lower()
    if any(s in _ARCHIVE_PATH for s in segments):
        return "archive"
    if any(s in _BLOG_PATH for s in segments) or any(m in title for m in _BLOG_TITLE):
        return "blog"
    if any(s in _SERVICE_PATH for s in segments) or any(m in title for m in _SERVICE_TITLE):
        return "service"
    return "other"


def pair_intent(a, b):
    """'different' only for blog vs service (a service page vs a blog
    post explaining it); every other combination is 'same' intent."""
    ia, ib = classify_intent(a), classify_intent(b)
    if {ia, ib} == {"blog", "service"}:
        return "different"
    return "same"


def pick_winner_gsc(rows):
    """Best position, then most clicks, then most impressions, then URL."""
    def key(r):
        return (r.get("position", 99), -r.get("clicks", 0),
                -r.get("impressions", 0), r.get("page", ""))
    return sorted(rows, key=key)[0]


def pick_winner_crawl(pages):
    """Most inlinks, then shallowest depth, then most word count, then URL."""
    def key(p):
        return (-(_get(p, "inlinks") or 0), _get(p, "depth") if _get(p, "depth") is not None else 99,
                -(_get(p, "word_count") or 0), _get(p, "url") or "")
    return sorted(pages, key=key)[0]


def _loser_redirect(loser, winner):
    """301 only for an exact or near duplicate loser, else no redirect."""
    h1, h2 = _get(loser, "content_hash"), _get(winner, "content_hash")
    if h1 and h1 == h2:
        return True, "identical content_hash"
    s1, s2 = _get(loser, "simhash"), _get(winner, "simhash")
    if s1 and s2 and hamming(s1, s2) <= 3:
        return True, "simhash near-duplicate (95% or more similar)"
    return False, None


def _losers(pages, winner_url, by_url):
    out = []
    winner = (by_url or {}).get(winner_url)
    for p in pages:
        url = _get(p, "url")
        if url == winner_url:
            continue
        # Winner row missing (e.g. a GSC-only page): never guess a
        # redirect, every loser is re-focus/merge.
        if winner is None:
            redirect, why = False, None
        else:
            redirect, why = _loser_redirect(p, winner)
        out.append({
            "url": url, "redirect_to_winner": redirect,
            "redirect_code": 301 if redirect else None,
            "redirect_reason": why,
            "action": ("301 redirect to the winner" if redirect else "re-focus or merge; do not redirect"),
        })
    return out


def detect_gsc_cannibalization(gsc_rows, pages_by_url=None):
    """GSC-confirmed groups. Thresholds copied from search_console."""
    by_q = {}
    for r in gsc_rows or []:
        if not r.get("query") or not r.get("page"):
            continue
        by_q.setdefault(r["query"], []).append(r)
    groups = []
    for query, rs in sorted(by_q.items()):
        total = sum(r.get("impressions", 0) for r in rs)
        comp = [r for r in rs
                if r.get("impressions", 0) >= GSC_PAGE_IMPRESSIONS_MIN
                and total and r.get("impressions", 0) / total >= GSC_SHARE_MIN
                and r.get("position", 99) <= GSC_POSITION_MAX]
        if total >= GSC_TOTAL_IMPRESSIONS_MIN and len(comp) >= 2:
            winner = pick_winner_gsc(comp)
            urls = [r.get("page") for r in comp]
            by_url = pages_by_url or {}
            known = [by_url[u] for u in urls if u in by_url]
            # The winner may be a page GSC reports but the crawl never
            # stored (not in the sitemap, blocked, URL form differs).
            # _losers needs the winner row for the duplicate check, so
            # only use it when the winner is known; otherwise every
            # loser is re-focus/merge with no redirect.
            winner_known = winner.get("page") in by_url
            groups.append({
                "group_id": f"gsc-{len(groups) + 1}", "source": "gsc", "confidence": "Confirmed",
                "query": query, "shared_keyword": query, "urls": urls,
                "winner_url": winner.get("page"),
                "winner_reason": (f"best position ({winner.get('position', 99)}), then most clicks "
                                  f"({winner.get('clicks', 0)}) and impressions ({winner.get('impressions', 0)})"),
                "pages": [{"page": r.get("page"), "impressions": r.get("impressions", 0),
                           "position": round(r.get("position", 99), 1), "clicks": r.get("clicks", 0)} for r in comp],
                "losers": _losers(known, winner.get("page"), by_url) if known and winner_known else [
                    {"url": u, "redirect_to_winner": False, "redirect_code": None,
                     "redirect_reason": None, "action": "re-focus or merge; do not redirect"}
                    for u in urls if u != winner.get("page")],
                "recommendation": (f"Point internal links with the anchor '{query}' to the winner only "
                                   f"({winner.get('page')}); re-focus or merge the losers."),
                "evidence": {
                    "total_impressions": total, "thresholds": {
                        "total_impressions_min": GSC_TOTAL_IMPRESSIONS_MIN,
                        "page_impressions_min": GSC_PAGE_IMPRESSIONS_MIN,
                        "share_min": GSC_SHARE_MIN, "position_max": GSC_POSITION_MAX},
                },
            })
    groups.sort(key=lambda g: -g["evidence"]["total_impressions"])
    for i, g in enumerate(groups, 1):
        g["group_id"] = f"gsc-{i}"
    return groups


def detect_crawl_cannibalization(pages, similarities):
    """Crawl-only groups plus different-intent pairs.

    Returns {"groups": [...], "different_intent_pairs": [...]}.
    A candidate pair needs a same-intent signal (Jaccard >= 0.6, TF-IDF
    >= 0.5, or simhash near-duplicate) AND the same target keyword
    phrase. Same-intent pairs are union-find grouped; different-intent
    pairs (blog vs service) are returned separately for linking.
    """
    pages = list(pages)
    by_url = {_get(p, "url"): p for p in pages}
    sim_map = {}
    for a, b, sim in similarities or []:
        sim_map[(a, b)] = sim
        sim_map[(b, a)] = sim
    signals = {}
    for i in range(len(pages)):
        for j in range(i + 1, len(pages)):
            a, b = pages[i], pages[j]
            ua, ub = _get(a, "url"), _get(b, "url")
            jac = jaccard(title_slug_words(a), title_slug_words(b))
            tfidf_sim = sim_map.get((ua, ub), 0.0)
            s1, s2 = _get(a, "simhash"), _get(b, "simhash")
            near = bool(s1 and s2 and hamming(s1, s2) <= 3)
            keyword = same_target_keyword(a, b)
            hit = []
            if jac >= CRAWL_JACCARD_THRESHOLD:
                hit.append(f"jaccard {jac:.2f}")
            if tfidf_sim >= CRAWL_TFIDF_THRESHOLD:
                hit.append(f"tfidf {tfidf_sim:.2f}")
            if near:
                hit.append("simhash near-duplicate")
            if hit and keyword:
                signals[(ua, ub)] = {"signals": hit, "keyword": keyword,
                                     "jaccard": round(jac, 3), "tfidf": round(tfidf_sim, 3)}
    different, same_pairs = [], []
    for (ua, ub), info in sorted(signals.items()):
        entry = {"page_a": ua, "page_b": ub, "shared_keyword": info["keyword"],
                 "evidence": {"signals": info["signals"], "jaccard": info["jaccard"], "tfidf": info["tfidf"]}}
        if pair_intent(by_url[ua], by_url[ub]) == "different":
            entry["reason"] = "same topic, different intent (service vs blog): link them, do not treat as cannibalization"
            different.append(entry)
        else:
            same_pairs.append((ua, ub, info))
    parent = {u: u for u in by_url}
    size = {u: 1 for u in by_url}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for ua, ub, _info in same_pairs:
        ra, rb = find(ua), find(ub)
        if ra == rb:
            continue
        if size[ra] + size[rb] > MAX_CRAWL_GROUP_SIZE:
            continue
        parent[ra] = rb
        size[rb] += size[ra]
    grouped = {}
    for ua, ub, info in same_pairs:
        # Pairs whose merge the size cap skipped are NOT in one group:
        # without this check the skipped pair's far endpoint leaks into
        # this group, so groups overlap and grow past the cap.
        if find(ua) != find(ub):
            continue
        grouped.setdefault(find(ua), []).append((ua, ub, info))
    groups = []
    for root in sorted(grouped, key=lambda r: sorted({u for pair in grouped[r] for u in pair[:2]})[0]):
        pairs = grouped[root]
        urls = sorted({u for pair in pairs for u in pair[:2]})
        keyword = pairs[0][2]["keyword"]
        members = [by_url[u] for u in urls]
        winner = pick_winner_crawl(members)
        wurl = _get(winner, "url")
        groups.append({
            "group_id": f"crawl-{len(groups) + 1}", "source": "crawl-only", "confidence": "Likely",
            "query": None, "shared_keyword": keyword, "urls": urls,
            "winner_url": wurl,
            "winner_reason": (f"most inlinks ({_get(winner, 'inlinks') or 0}), shallowest depth "
                              f"({_get(winner, 'depth')}), most words ({_get(winner, 'word_count') or 0})"),
            "pages": [{"page": u, "inlinks": _get(by_url[u], "inlinks") or 0,
                       "depth": _get(by_url[u], "depth"), "word_count": _get(by_url[u], "word_count") or 0}
                      for u in urls],
            "losers": _losers(members, wurl, by_url),
            "recommendation": (f"Point internal links with the anchor '{keyword}' to the winner only "
                               f"({wurl}); re-focus or merge the losers."),
            "evidence": {
                "pairs": [{"page_a": a, "page_b": b, "signals": info["signals"],
                           "jaccard": info["jaccard"], "tfidf": info["tfidf"]} for a, b, info in pairs],
                "thresholds": {"jaccard_min": CRAWL_JACCARD_THRESHOLD, "tfidf_min": CRAWL_TFIDF_THRESHOLD},
            },
        })
    return {"groups": groups, "different_intent_pairs": different}


def detect_cannibalization(pages, similarities, gsc_rows=None, pages_by_url=None):
    """Combined detection. GSC-confirmed groups win: a crawl-only pair
    whose URLs are already inside one GSC group is not duplicated.

    Returns {"groups", "gsc_groups", "crawl_groups",
    "different_intent_pairs", "excluded_pairs"} where excluded_pairs is
    a list of [url_a, url_b] same-intent pairs the link ranker must
    never link to each other.
    """
    pages = list(pages)
    by_url = pages_by_url or {_get(p, "url"): p for p in pages}
    gsc_groups = detect_gsc_cannibalization(gsc_rows, by_url)
    gsc_sets = [set(g["urls"]) for g in gsc_groups]
    crawl = detect_crawl_cannibalization(pages, similarities)
    crawl_groups = []
    for g in crawl["groups"]:
        if any(set(g["urls"]) <= s for s in gsc_sets):
            continue
        crawl_groups.append(g)
    for i, g in enumerate(crawl_groups, 1):
        g["group_id"] = f"crawl-{i}"
    excluded = []
    for g in gsc_groups + crawl_groups:
        urls = g["urls"]
        for i in range(len(urls)):
            for j in range(i + 1, len(urls)):
                excluded.append([urls[i], urls[j]])
    return {
        "groups": gsc_groups + crawl_groups,
        "gsc_groups": gsc_groups,
        "crawl_groups": crawl_groups,
        "different_intent_pairs": crawl["different_intent_pairs"],
        "excluded_pairs": excluded,
    }
