"""Local TF-IDF similarity over stored crawl text. Pure Python stdlib.

Weights (documented): title terms x3, H1 terms x3, heading terms x2,
body (visible text) terms x1. Tokenisation: lowercase, split on
non-alphanumerics, drop a short built-in English stopword list, drop
tokens shorter than 3 characters. Cosine similarity on sparse,
L2-normalised TF-IDF vectors.

``SIMILARITY_THRESHOLD`` (0.25) is the single threshold shared by
grouping and recommendations. A +0.05 bonus applies when two pages share
the same first URL path segment; it is never the only signal (a pair
with zero term overlap still scores 0.05 at most and stays below the
threshold unless its cosine is already >= 0.20).
"""
import math
import re
from collections import Counter
from urllib.parse import urlsplit

SIMILARITY_THRESHOLD = 0.25
FIRST_SEGMENT_BONUS = 0.05
MAX_FULL_PAIRWISE = 2000

STOPWORDS = frozenset(
    "a an the and or of to in on for with by at from is are was were be been being "
    "it its this that these those as we you your our their they he she him her "
    "not no do does did have has had can could will would should about into over "
    "after before between through per via more most other some any all each "
    # URL artefacts, not words: example.com / www.example.org tokenise to
    # "example"+"com", and "com"/"www" would otherwise pollute shared
    # terms, anchors and cluster labels.
    "com www org http https".split()
)

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text):
    """Lowercase tokens, stopwords and tokens shorter than 3 chars dropped."""
    return [t for t in _TOKEN.findall((text or "").lower()) if len(t) >= 3 and t not in STOPWORDS]


def first_path_segment(url):
    parts = [p for p in urlsplit(url or "").path.split("/") if p]
    return parts[0].lower() if parts else ""


def _field_tokens(value):
    if value is None:
        return []
    if isinstance(value, str):
        return tokenize(value)
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_field_tokens(item))
        return out
    if isinstance(value, dict):
        # Stored Page.headings is {"levels": [...], "skip": bool}: no words.
        return []
    return tokenize(str(value))


def build_tfidf_index(docs):
    """Build the index. ``docs``: list of {url, title, h1, headings, text}.

    Returns {"vectors": {url: {term: weight}}, "idf": {term: idf},
    "segments": {url: first_path_segment}, "urls": [url, ...]}.
    Vectors are L2-normalised, so cosine is a plain dot product.
    """
    docs = list(docs)
    n = len(docs)
    weighted, doc_freq = {}, Counter()
    for d in docs:
        counts = Counter()
        for tokens, weight in (
            (_field_tokens(d.get("title")), 3),
            (_field_tokens(d.get("h1")), 3),
            (_field_tokens(d.get("headings")), 2),
            (_field_tokens(d.get("text")), 1),
        ):
            for t in tokens:
                counts[t] += weight
        weighted[d["url"]] = counts
        for t in counts:
            doc_freq[t] += 1
    idf = {t: math.log((n + 1) / (df + 1)) + 1.0 for t, df in doc_freq.items()}
    vectors = {}
    for url, counts in weighted.items():
        total = sum(counts.values()) or 1
        vec = {t: (c / total) * idf[t] for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors[url] = {t: v / norm for t, v in vec.items()}
    return {
        "vectors": vectors,
        "idf": idf,
        "segments": {d["url"]: first_path_segment(d["url"]) for d in docs},
        "urls": [d["url"] for d in docs],
    }


def cosine(vec_a, vec_b):
    """Cosine similarity of two L2-normalised sparse vectors (0..1)."""
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    return sum(w * vec_b[t] for t, w in vec_a.items() if t in vec_b)


def _with_bonus(raw, seg_a, seg_b):
    if seg_a and seg_a == seg_b:
        return min(1.0, raw + FIRST_SEGMENT_BONUS)
    return raw


def pairwise_similarities(index, threshold=SIMILARITY_THRESHOLD):
    """[(url_a, url_b, similarity)] for pairs at or above ``threshold``.

    Full pairwise comparison on valid pages (O(n^2), documented in
    ``analyze_crawl``). When valid pages exceed ``MAX_FULL_PAIRWISE``
    (2000), each page is only compared against candidates sharing a rare
    term (document frequency <= max(5, n // 20)), which keeps the common
    topical pairs while bounding the work.
    """
    urls = index["urls"]
    vectors = index["vectors"]
    segments = index["segments"]
    n = len(urls)
    pairs = set()
    if n <= MAX_FULL_PAIRWISE:
        for i in range(n):
            for j in range(i + 1, n):
                pairs.add((urls[i], urls[j]))
    else:
        rare_df = max(5, n // 20)
        df = Counter()
        for vec in vectors.values():
            for t in vec:
                df[t] += 1
        posting = {}
        for url in urls:
            for t in vectors[url]:
                if df[t] <= rare_df:
                    posting.setdefault(t, []).append(url)
        for lst in posting.values():
            for i in range(len(lst)):
                for j in range(i + 1, len(lst)):
                    a, b = sorted((lst[i], lst[j]))
                    pairs.add((a, b))
    out = []
    for a, b in sorted(pairs):
        sim = _with_bonus(cosine(vectors[a], vectors[b]), segments.get(a, ""), segments.get(b, ""))
        if sim >= threshold:
            out.append((a, b, round(sim, 4)))
    out.sort(key=lambda x: (-x[2], x[0], x[1]))
    return out


def shared_terms(index, url_a, url_b, top_n=5):
    """Top shared terms between two pages, ranked by summed TF-IDF weight."""
    va, vb = index["vectors"].get(url_a, {}), index["vectors"].get(url_b, {})
    common = [(t, va[t] + vb[t]) for t in va if t in vb]
    common.sort(key=lambda x: (-x[1], x[0]))
    return [t for t, _ in common[:top_n]]
