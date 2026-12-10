"""TF-IDF similarity grouping of valid URLs. Pure Python stdlib.

Greedy connected components over pairs at or above
``SIMILARITY_THRESHOLD`` (0.25, from tfidf.py), strongest edges first,
with a size cap of ``MAX_CLUSTER_SIZE`` (25) pages per cluster: an edge
that would merge two components past the cap is skipped. Each cluster
gets a topic label from its top 3 shared terms (highest summed TF-IDF
among terms present in at least half the cluster pages).
"""
from collections import Counter

from .tfidf import SIMILARITY_THRESHOLD

MAX_CLUSTER_SIZE = 25


def _label_cluster(urls, vectors):
    """(label, top_terms): top 3 shared terms by summed TF-IDF weight."""
    if not urls:
        return "", []
    summed = Counter()
    present = Counter()
    for url in urls:
        for term, weight in vectors.get(url, {}).items():
            summed[term] += weight
            present[term] += 1
    half = len(urls) / 2
    shared = [(t, w) for t, w in summed.items() if present[t] >= half]
    if not shared:
        shared = [(t, w) for t, w in summed.items() if present[t] >= 2]
    if not shared:
        shared = list(summed.items())
    shared.sort(key=lambda x: (-x[1], x[0]))
    top = [t for t, _ in shared[:3]]
    return " + ".join(top), top


def group_valid_pages(index, similarities):
    """Cluster valid URLs.

    Returns {"clusters": [...], "unclustered": [...], "cluster_of": {...}}.
    A cluster is {cluster_id, label, urls, top_terms}. Only clusters of
    2 or more pages are returned; the rest are listed as unclustered.
    """
    urls = list(index["urls"])
    vectors = index["vectors"]
    parent = {u: u for u in urls}
    size = {u: 1 for u in urls}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    edges = sorted(similarities, key=lambda e: (-e[2], e[0], e[1]))
    for a, b, _sim in edges:
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        if size[ra] + size[rb] > MAX_CLUSTER_SIZE:
            continue
        parent[rb] = ra
        size[ra] += size[rb]
    groups = {}
    for u in urls:
        groups.setdefault(find(u), []).append(u)
    clusters, unclustered, cluster_of = [], [], {}
    multi = [sorted(m) for m in groups.values() if len(m) >= 2]
    multi.sort(key=lambda m: (-len(m), m[0]))
    for i, members in enumerate(multi, 1):
        label, top_terms = _label_cluster(members, vectors)
        cid = f"cluster-{i}"
        clusters.append({"cluster_id": cid, "label": label, "urls": members, "top_terms": top_terms})
        for u in members:
            cluster_of[u] = cid
    for members in groups.values():
        if len(members) == 1:
            unclustered.extend(members)
    unclustered.sort()
    return {"clusters": clusters, "unclustered": unclustered, "cluster_of": cluster_of}
