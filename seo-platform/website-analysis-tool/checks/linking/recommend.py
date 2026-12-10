"""Internal link recommendations, local RAG-style. Pure Python stdlib.

For each valid source page, retrieve the top-k (k=10) most similar valid
pages from the TF-IDF index, then rank with the exact formula

    score = 0.5*similarity + 0.2*authority + 0.15*orphan_boost
            + 0.15*cluster_coherence

similarity is cosine 0..1, authority = min(inlinks, 20)/20 * depth_factor
(depth 0-1 => 1.0, depth 2 => 0.7, depth 3+ => 0.4; unknown depth => 0.7),
orphan_boost = 1.0 if target inlinks == 0, 0.5 if inlinks <= 2, else 0.0,
cluster_coherence = 1.0 if source and target share a cluster, else 0.0.
Score is 0..1. Only pairs with similarity >= 0.25 are recommended.
"""
import re
from urllib.parse import urlsplit

from .classify import _get, hamming
from .tfidf import SIMILARITY_THRESHOLD, shared_terms, tokenize

MAX_RECOMMENDATIONS_PER_PAGE = 5
TOP_K = 10


def _depth_factor(depth):
    if depth is None:
        return 0.7
    if depth <= 1:
        return 1.0
    if depth == 2:
        return 0.7
    return 0.4


def _norm_url(url):
    return (url or "").rstrip("/")


def authority(inlinks, depth):
    return min(inlinks or 0, 20) / 20 * _depth_factor(depth)


def orphan_boost(inlinks):
    if (inlinks or 0) == 0:
        return 1.0
    if inlinks <= 2:
        return 0.5
    return 0.0


def _is_near_duplicate(a, b):
    h1, h2 = _get(a, "content_hash"), _get(b, "content_hash")
    if h1 and h1 == h2:
        return True
    s1, s2 = _get(a, "simhash"), _get(b, "simhash")
    return bool(s1 and s2 and hamming(s1, s2) <= 3)


def suggest_anchor(source_text, target):
    """Anchor text for a link to ``target`` from ``source_text``.

    Prefers a 2-4 word phrase actually present in the source text that
    matches target title/H1 keywords (anchor_source "in-source-text");
    otherwise falls back to the target H1 (or title) words
    (anchor_source "target-title").
    """
    title = _get(target, "title") or ""
    h1 = _get(target, "h1") or []
    if isinstance(h1, str):
        h1 = [h1]
    keywords = list(dict.fromkeys(tokenize(title) + tokenize(" ".join(h1))))
    keywords_set = set(keywords)
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']*", source_text or "")
    lower = [w.lower() for w in words]
    for size in (4, 3, 2):
        for i in range(len(words) - size + 1):
            window = lower[i:i + size]
            # Distinct keywords: "example com and example" only matches
            # one keyword ("example" twice) and is not a useful anchor.
            if len({w for w in window if w in keywords_set}) >= 2:
                return " ".join(words[i:i + size]), "in-source-text"
    fallback = (h1[0] if h1 else title).strip()
    if fallback:
        return fallback, "target-title"
    # Last non-empty path segment only: for the site root the old code
    # took the hostname ("Example.Com" as anchor text).
    segments = [seg for seg in urlsplit(_get(target, "url") or "").path.split("/") if seg]
    slug = segments[-1] if segments else ""
    return slug.replace("-", " ").replace("_", " ").strip().title() or _get(target, "url"), "target-title"


def recommend_links(pages, index, similarities, links, cluster_of, page_texts,
                    cannibal_pairs=None, top_k=TOP_K):
    """Rank recommendations for every valid source page.

    ``pages`` are the valid pages, ``links`` are {from_url, to_url, zone}
    dicts, ``cluster_of`` maps URL -> cluster id, ``page_texts`` maps URL
    -> visible text, ``cannibal_pairs`` is a set of frozensets of two
    URLs that must never link to each other (same-intent cannibalization).

    Returns (recommendations, summary). Each recommendation carries
    source_url, target_url, score (3dp), similarity (percent, 1dp),
    shared_terms (top 5), suggested_anchor, anchor_source, reason,
    target_inlinks and components {similarity, authority, orphan_boost,
    cluster_coherence}.
    """
    pages = list(pages)
    by_url = {_get(p, "url"): p for p in pages}
    adjacency = {u: [] for u in by_url}
    for a, b, sim in similarities or []:
        if a in adjacency and b in adjacency:
            adjacency[a].append((b, sim))
            adjacency[b].append((a, sim))
    for u in adjacency:
        adjacency[u].sort(key=lambda x: (-x[1], x[0]))
    linked = set()
    for l in links or []:
        linked.add((_norm_url(_get(l, "from_url")), _norm_url(_get(l, "to_url"))))
    cannibal = set()
    for pair in cannibal_pairs or []:
        pair = sorted(pair)
        if len(pair) == 2:
            cannibal.add(frozenset((_norm_url(pair[0]), _norm_url(pair[1]))))

    recommendations = []
    no_rec = {}
    for source in sorted(pages, key=lambda p: _get(p, "url") or ""):
        src_url = _get(source, "url")
        src_norm = _norm_url(src_url)
        candidates = adjacency.get(src_url, [])[:top_k]
        blocked = {"linked": 0, "near_duplicate": 0, "cannibal": 0, "below_threshold": 0}
        scored = []
        for target_url, sim in candidates:
            if sim < SIMILARITY_THRESHOLD:
                blocked["below_threshold"] += 1
                continue
            tgt_norm = _norm_url(target_url)
            if tgt_norm == src_norm:
                continue
            if (src_norm, tgt_norm) in linked:
                blocked["linked"] += 1
                continue
            target = by_url[target_url]
            if _is_near_duplicate(source, target):
                blocked["near_duplicate"] += 1
                continue
            if frozenset((src_norm, tgt_norm)) in cannibal:
                blocked["cannibal"] += 1
                continue
            t_inlinks = _get(target, "inlinks") or 0
            auth = authority(t_inlinks, _get(target, "depth"))
            ob = orphan_boost(t_inlinks)
            coh = 1.0 if cluster_of.get(src_url) and cluster_of.get(src_url) == cluster_of.get(target_url) else 0.0
            score = 0.5 * sim + 0.2 * auth + 0.15 * ob + 0.15 * coh
            scored.append((score, sim, target, auth, ob, coh))
        scored.sort(key=lambda x: (-x[0], -x[1], _get(x[2], "url") or ""))
        for score, sim, target, auth, ob, coh in scored[:MAX_RECOMMENDATIONS_PER_PAGE]:
            tgt_url = _get(target, "url")
            t_inlinks = _get(target, "inlinks") or 0
            anchor, anchor_source = suggest_anchor(page_texts.get(src_url, ""), target)
            if t_inlinks <= 2:
                reason = "orphan"
            elif t_inlinks >= 10:
                reason = "pillar"
            elif cluster_of.get(src_url) and cluster_of.get(src_url) == cluster_of.get(tgt_url):
                reason = "same_cluster"
            else:
                reason = "topical"
            recommendations.append({
                "source_url": src_url, "target_url": tgt_url,
                "score": round(score, 3), "similarity": round(sim * 100, 1),
                "shared_terms": shared_terms(index, src_url, tgt_url, 5),
                "suggested_anchor": anchor, "anchor_source": anchor_source,
                "reason": reason, "target_inlinks": t_inlinks,
                "components": {
                    "similarity": round(sim, 4), "authority": round(auth, 4),
                    "orphan_boost": ob, "cluster_coherence": coh,
                },
            })
        if not any(r["source_url"] == src_url for r in recommendations):
            if not candidates:
                why = "no similar valid pages above threshold"
            elif blocked["linked"] and not (blocked["near_duplicate"] or blocked["cannibal"]):
                why = "all similar pages already linked"
            elif blocked["near_duplicate"] or blocked["cannibal"]:
                why = "all candidates excluded as near-duplicates or cannibalization pairs"
            else:
                why = "no recommendations after ranking"
            no_rec[src_url] = why
    summary = {
        "total_recommendations": len(recommendations),
        "orphan_pages": sorted(u for u, p in by_url.items() if (_get(p, "inlinks") or 0) == 0),
        "pages_with_no_recommendations": no_rec,
    }
    return recommendations, summary
