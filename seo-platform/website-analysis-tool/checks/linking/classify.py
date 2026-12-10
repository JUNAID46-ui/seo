"""URL classification: valid / invalid / spam.

Local, explainable, stdlib only (plus the existing ``crawler.extract``
``text_flags`` helper, which is itself pure stdlib, used for evidence).
No network, no AI key, no re-crawl: everything is measured from the
stored crawl (``Page`` rows, simhash clusters, title/meta counts).

Check order is fixed: invalid first, then spam, then valid.
Reason codes are stable strings.
"""
import re

from crawler.extract import text_flags

from .tfidf import STOPWORDS

_WORD = re.compile(r"[a-z0-9]+")
_BLOCKED_WORDS = ("blocked", "noindex", "empty", "robots", "disallow")


def _get(page, name, default=None):
    if isinstance(page, dict):
        return page.get(name, default)
    return getattr(page, name, default)


def _norm(text):
    return (text or "").strip().lower()


def hamming(a, b):
    """Hamming distance between two hex simhash strings (pure Python)."""
    if not a or not b:
        return 64
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 64


def build_simhash_clusters(pages):
    """Group pages whose simhash is within hamming <= 3 (near-duplicates).

    Union-find over pages with a simhash; returns a list of clusters,
    each a list of page-like objects. Singletons are returned too.
    """
    items = [p for p in pages if _get(p, "simhash")]
    parent = {i: i for i in range(len(items))}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if hamming(_get(items[i], "simhash"), _get(items[j], "simhash")) <= 3:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    groups = {}
    for i, p in enumerate(items):
        groups.setdefault(find(i), []).append(p)
    out = list(groups.values())
    # Pages without a simhash form no cluster; they are not near-duplicates.
    return out


def _cluster_info(page, clusters):
    """(cluster_size, hamming_to_exemplar, exemplar_url) for a page."""
    url = _get(page, "url")
    for cluster in clusters or []:
        urls = [_get(p, "url") for p in cluster]
        if url in urls:
            exemplar = cluster[0]
            return len(cluster), hamming(_get(page, "simhash"), _get(exemplar, "simhash")), _get(exemplar, "url")
    return 0, None, None


def _top_term_share(text):
    """(top_term, count, total, share) over non-stopword tokens, or None."""
    tokens = [t for t in _WORD.findall((text or "").lower()) if t not in STOPWORDS]
    if not tokens:
        return None
    from collections import Counter

    top, count = Counter(tokens).most_common(1)[0]
    return top, count, len(tokens), count / len(tokens)


def _redirect_state(page, pages_by_url):
    """Follow final_url hops. Returns (kind, hops) where kind is one of
    "loop", "clean" (ends at a 200 page), "no_final", "unknown"."""
    seen, hops, cur = set(), [], page
    for _ in range(10):
        final = _get(cur, "final_url")
        if not final:
            return "no_final", hops
        if final in seen or final == _get(page, "url") and hops:
            return "loop", hops + [final]
        if final == _get(cur, "url"):
            return "loop", hops + [final]
        seen.add(final)
        hops.append(final)
        nxt = (pages_by_url or {}).get(final)
        if nxt is None:
            return "unknown", hops
        if _get(nxt, "status") == 200:
            return "clean", hops
        if not (_get(nxt, "status") and 300 <= _get(nxt, "status") < 400):
            return "no_final", hops
        cur = nxt
    return "loop", hops


def classify_page(page, links_to_it=None, simhash_clusters=None, title_counts=None,
                  meta_counts=None, canonical_lookup=None, pages_by_url=None,
                  visible_text=None):
    """Classify one stored page.

    ``links_to_it`` is an int or a list of linking URLs (evidence only).
    ``simhash_clusters`` is the output of :func:`build_simhash_clusters`.
    ``title_counts`` / ``meta_counts`` map normalised title/meta text to
    the number of pages sharing it. ``canonical_lookup`` / ``pages_by_url``
    map URL -> page-like, for canonical and redirect resolution.
    ``visible_text`` is the stored visible text when available; it feeds
    the keyword-stuffing check (fallback: title + H1 + meta description).
    """
    url = _get(page, "url")
    status = _get(page, "status")
    indexable = _get(page, "indexable")
    index_reason = _get(page, "index_reason") or ""
    word_count = _get(page, "word_count")
    title = _get(page, "title") or ""
    meta = _get(page, "meta_description") or ""
    canonical = _get(page, "canonical")
    inlinks = len(links_to_it) if isinstance(links_to_it, (list, tuple, set)) else (links_to_it or _get(page, "inlinks") or 0)
    cluster_size, cluster_hamming, exemplar_url = _cluster_info(page, simhash_clusters)
    title_dup = (title_counts or {}).get(_norm(title), 0) if title.strip() else 0
    meta_dup = (meta_counts or {}).get(_norm(meta), 0) if meta.strip() else 0

    evidence = {
        "status": status,
        "indexable": indexable,
        "index_reason": index_reason or None,
        "word_count": word_count,
        "inlinks": inlinks,
        "canonical": canonical,
        "title_duplicate_count": title_dup,
        "meta_duplicate_count": meta_dup,
        "simhash_cluster_size": cluster_size,
        "simhash_hamming_to_exemplar": cluster_hamming,
        "simhash_exemplar_url": exemplar_url,
    }

    def invalid(code):
        return {"url": url, "classification": "invalid", "reason_code": code, "evidence": evidence}

    def spam(code, extra=None):
        if extra:
            evidence.update(extra)
        return {"url": url, "classification": "spam", "reason_code": code, "evidence": evidence}

    # ---- invalid first ----
    if status is None:
        return invalid("status_missing")
    if status >= 400:
        return invalid(f"status_{status}")
    if 300 <= status < 400:
        reason = (index_reason or "").lower()
        if "loop" in reason:
            return invalid("redirect_loop")
        kind, hops = _redirect_state(page, pages_by_url)
        evidence["redirect_hops"] = hops
        if kind == "loop":
            return invalid("redirect_loop")
        if kind in ("no_final",):
            return invalid("redirect_no_final")
        # A clean single redirect to a 200 page is still not a content
        # page: valid requires status 200, so it cannot be "valid".
        return invalid("redirect")
    if status != 200:
        return invalid(f"status_{status}")
    if canonical and canonical_lookup:
        target = canonical_lookup.get(canonical)
        if target is not None and canonical.rstrip("/") != (url or "").rstrip("/"):
            t_status = _get(target, "status")
            t_robots = (_get(target, "meta_robots") or "").lower()
            t_indexable = _get(target, "indexable")
            if t_status != 200 or "noindex" in t_robots or t_indexable is False:
                evidence["canonical_target_status"] = t_status
                evidence["canonical_target_indexable"] = t_indexable
                return invalid("canonical_to_broken")
    if indexable is False:
        low = index_reason.lower()
        if any(w in low for w in _BLOCKED_WORDS):
            return invalid("blocked_noindex")
        return invalid("not_indexable")
    if word_count is None or word_count == 0:
        return invalid("empty_page")

    # ---- spam ----
    if cluster_size >= 5 and cluster_hamming is not None and cluster_hamming <= 3:
        return spam("near_duplicate_cluster")
    if title_dup >= 5 and meta_dup >= 5:
        return spam("duplicate_title_meta")
    if (word_count or 0) < 50 and cluster_size >= 3:
        return spam("thin_doorway", {"doorway_cluster_size": cluster_size})
    # Keyword stuffing: one term > 25% of visible words, page >= 100 words.
    # Stored text when available, else title + H1 + meta description.
    # The fallback sample is only used when it has at least 20 tokens:
    # a ratio over a handful of title words proves nothing.
    stuff_text = visible_text
    if stuff_text is None:
        h1 = _get(page, "h1") or []
        stuff_text = " ".join([title] + (h1 if isinstance(h1, list) else [h1]) + [meta])
    if (word_count or 0) >= 100:
        top = _top_term_share(stuff_text)
        # A ratio over a handful of words proves nothing: a corrupt or
        # near-empty stored-HTML fragment can be one-third one term
        # while the page claims hundreds of words. Require >= 20 tokens
        # on both paths (stored text and the title/H1/meta fallback).
        if top and top[2] >= 20 and top[3] > 0.25:
            evidence["top_term"] = top[0]
            evidence["top_term_count"] = top[1]
            evidence["top_term_words"] = top[2]
            evidence["top_term_share"] = round(top[3], 3)
            if visible_text is not None:
                evidence["text_flags"] = [f["kind"] for f in text_flags(visible_text)]
            return spam("keyword_stuffed")
    if visible_text is not None:
        flags = text_flags(visible_text)
        if flags:
            evidence["text_flags"] = [f["kind"] for f in flags]

    return {"url": url, "classification": "valid", "reason_code": "ok", "evidence": evidence}


def classify_pages(pages, visible_texts=None, pages_by_url=None):
    """Classify every page in a finished crawl. Builds the simhash
    clusters and title/meta duplicate counts from the page list itself."""
    pages = list(pages)
    by_url = pages_by_url or { _get(p, "url"): p for p in pages }
    clusters = build_simhash_clusters(pages)
    title_counts, meta_counts = {}, {}
    for p in pages:
        t, m = _norm(_get(p, "title")), _norm(_get(p, "meta_description"))
        if t:
            title_counts[t] = title_counts.get(t, 0) + 1
        if m:
            meta_counts[m] = meta_counts.get(m, 0) + 1
    out = []
    for p in pages:
        out.append(classify_page(
            p, links_to_it=_get(p, "inlinks") or 0, simhash_clusters=clusters,
            title_counts=title_counts, meta_counts=meta_counts,
            canonical_lookup=by_url, pages_by_url=by_url,
            visible_text=(visible_texts or {}).get(_get(p, "url"))))
    return out
