"""Tests for near-duplicate detection performance (P2-04). Run: pytest -q

The old code compared every pair of up to 2,000 candidates (O(n^2), ~2M
hamming calls). The fix buckets 64-bit SimHashes into 4 blocks of 16 bits
and only compares pages sharing a block. These tests prove the bucketed
version flags exactly the same pairs as the old double loop on small sets
(including pairs whose differing bits sit in different blocks), and that
2,000 pages finish quickly with only a few hundred comparisons.
"""
import hashlib
import random
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import checks.onpage as onpage  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import hamming, parse_page, simhash  # noqa: E402
from checks.onpage import _near_duplicate_pairs, run as onpage_run  # noqa: E402


def _brute_force(cand):
    """The old O(n^2) double loop, kept here as the reference behaviour."""
    near = []
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            if cand[i]["content_hash"] == cand[j]["content_hash"]:
                continue
            d = hamming(cand[i]["simhash"], cand[j]["simhash"])
            if d <= 3:
                near.append((cand[i]["url"], cand[j]["url"], round((1 - d / 64) * 100)))
    return near


def _cand(url, words, content_hash=None):
    text = " ".join(words)
    return {"url": url, "simhash": simhash(words),
            "content_hash": content_hash if content_hash is not None else hashlib.sha1(text.encode()).hexdigest()}


BASE = ("custom printed boxes for every brand shipped fast with quality material " * 30).split()


def _cluster_pages():
    """Small set with known near-duplicate clusters, exact duplicates and noise."""
    pages = []
    # Cluster 1: same base text, one word differs (city name) -> near-duplicates
    for city in ("dallas", "austin", "houston"):
        pages.append(_cand(f"https://e.com/{city}", BASE + [city]))
    # Cluster 2: different base text, one word differs
    base2 = ("handmade leather wallets stitched by local craftsmen in small batches " * 30).split()
    for city in ("dallas", "austin"):
        pages.append(_cand(f"https://e.com/wallets-{city}", base2 + [city]))
    # Exact duplicates: identical words -> same content_hash, skipped by both
    pages.append(_cand("https://e.com/copy-a", BASE + ["dallas"], content_hash="same"))
    pages.append(_cand("https://e.com/copy-b", BASE + ["dallas"], content_hash="same"))
    # Noise: unrelated pages, far apart
    for i in range(20):
        pages.append(_cand(f"https://e.com/noise-{i}",
                           f"completely different article number {i} about gardening tools and soil".split() * 30))
    return pages


def test_bucketed_matches_brute_force_on_small_set():
    pages = _cluster_pages()
    assert _near_duplicate_pairs(pages) == _brute_force(pages)
    # The clusters really are detected, not just trivially empty on both sides
    found = _near_duplicate_pairs(pages)
    assert len(found) >= 4  # 3 pairs in cluster 1 + 1 pair in cluster 2
    assert ("https://e.com/dallas", "https://e.com/austin", 95) in found or \
        any(a.endswith("/dallas") and b.endswith("/austin") for a, b, _ in found)


def test_boundary_pairs_spread_across_blocks():
    """Differing bits in 3 different 16-bit blocks still share the 4th block."""
    base = int("0123456789abcdef", 16)
    assert hamming(f"{base:016x}", f"{base:016x}") == 0
    # Flip 1 bit in each of blocks 0, 1 and 2 (distance 3) -> must be found
    flip3 = base ^ (1 << 0) ^ (1 << 20) ^ (1 << 40)
    assert hamming(f"{base:016x}", f"{flip3:016x}") == 3
    # Flip 3 bits all inside block 0 (distance 3) -> shares blocks 1-3
    flip3_same = base ^ (1 << 0) ^ (1 << 1) ^ (1 << 2)
    assert hamming(f"{base:016x}", f"{flip3_same:016x}") == 3
    # Flip 1 bit in each of all 4 blocks (distance 4) -> must NOT be found
    flip4 = base ^ (1 << 0) ^ (1 << 16) ^ (1 << 32) ^ (1 << 48)
    assert hamming(f"{base:016x}", f"{flip4:016x}") == 4
    pages = [
        _cand("https://e.com/base", [], content_hash="h0") | {"simhash": f"{base:016x}"},
        _cand("https://e.com/spread", [], content_hash="h1") | {"simhash": f"{flip3:016x}"},
        _cand("https://e.com/same-block", [], content_hash="h2") | {"simhash": f"{flip3_same:016x}"},
        _cand("https://e.com/too-far", [], content_hash="h3") | {"simhash": f"{flip4:016x}"},
    ]
    assert _near_duplicate_pairs(pages) == _brute_force(pages)
    urls = {(a, b) for a, b, _ in _near_duplicate_pairs(pages)}
    assert ("https://e.com/base", "https://e.com/spread") in urls
    assert ("https://e.com/base", "https://e.com/same-block") in urls
    assert ("https://e.com/base", "https://e.com/too-far") not in urls


def test_empty_and_single_page_are_quiet():
    assert _near_duplicate_pairs([]) == []
    assert _near_duplicate_pairs([_cand("https://e.com/only", BASE)]) == []


# ---------- full run() through a fake crawl context ----------
def _page(url, city, base_sentence):
    body = (base_sentence + " ") * 30 + city
    html = (f"<html><head><title>{city} boxes</title>"
            f'<meta name="description" content="Buy {city} boxes"></head>'
            f"<body><h1>{city}</h1><p>{body}</p></body></html>")
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}, "inlinks": 2, "source": "crawl"})
    return p


def _ctx(pages, domain="e.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def test_run_reports_same_pairs_as_brute_force():
    pages = [
        _page("https://e.com/dallas", "dallas", "Custom printed boxes for every brand shipped fast with quality material."),
        _page("https://e.com/austin", "austin", "Custom printed boxes for every brand shipped fast with quality material."),
        _page("https://e.com/houston", "houston", "Custom printed boxes for every brand shipped fast with quality material."),
        _page("https://e.com/garden", "garden", "Completely different article about gardening tools and rich soil care."),
    ]
    c = _ctx(pages)
    onpage_run(c)
    cand = [p for p in pages if p["simhash"] and (p["word_count"] or 0) > 150][:2000]
    expected = _brute_force(cand)
    issue = next(i for i in c.issues if i["key"] == "duplicate-near")
    assert issue["title"] == f"{len(expected)} pairs of near duplicate pages"
    assert issue["evidence"]["pairs"] == [f"{a}  ~  {b} ({s}% similar)" for a, b, s in expected[:30]]
    assert issue["pages"] == list(dict.fromkeys(x for a, b, _ in expected for x in (a, b)))
    assert len(expected) >= 3  # dallas/austin, dallas/houston, austin/houston


def test_run_quiet_when_no_near_duplicates():
    pages = [
        _page("https://e.com/garden", "garden", "Completely different article about gardening tools and rich soil care."),
        _page("https://e.com/wallets", "wallets", "Handmade leather wallets stitched by local craftsmen in small batches."),
    ]
    c = _ctx(pages)
    onpage_run(c)
    assert "duplicate-near" not in {i["key"] for i in c.issues}


# ---------- performance ----------
def test_2000_pages_completes_quickly_with_few_comparisons(monkeypatch):
    rng = random.Random(20261203)
    vocab = [f"word{i}" for i in range(500)]
    pages = []
    for i in range(2000):
        words = [rng.choice(vocab) for _ in range(200)]
        pages.append(_cand(f"https://e.com/p{i}", words))
    calls = {"n": 0}
    real_hamming = onpage.hamming

    def counting(a, b):
        calls["n"] += 1
        return real_hamming(a, b)

    monkeypatch.setattr(onpage, "hamming", counting)
    start = time.monotonic()
    found = _near_duplicate_pairs(pages)
    elapsed = time.monotonic() - start
    assert found == []  # random pages are not near-duplicates
    assert elapsed < 5, f"2,000 pages took {elapsed:.2f}s"
    # Old code would make ~2M comparisons; bucketing should make hundreds.
    assert calls["n"] < 100_000, f"{calls['n']} hamming comparisons on 2,000 pages"
