"""Pagination duplicates and redirect recommendations.

Recognises /page/N/, ?page=N, ?paged=N and numeric-suffix (/2/) listing
pages, compares each against page 1 and its siblings, and recommends a
301 by default. A 302 is recommended ONLY when the paginated page itself
currently returns HTTP 302 (temporary redirect); a canonical pointing
elsewhere is not evidence of temporariness, so it never triggers a 302.
Page 1 itself is never a redirect source.
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .classify import _get, hamming

_PAGE_SEGMENT = re.compile(r"^(.*?)/page/(\d+)/?$")
_NUMERIC_SUFFIX = re.compile(r"^(.*?)/(\d+)/?$")


def _strip_trailing(url):
    return (url or "").rstrip("/")


def parse_pagination(url):
    """Parse a paginated URL. Returns {kind, number, base_url} or None.

    Kinds: "page_segment" (/page/N/), "query" (?page=N / ?paged=N),
    "numeric_suffix" (/N/). Number 1 is page 1 itself, not pagination.
    """
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return None
    path = parts.path or "/"
    m = _PAGE_SEGMENT.match(path)
    if m:
        base_path = m.group(1) or "/"
        base = urlunsplit((parts.scheme, parts.netloc, base_path, parts.query, ""))
        return {"kind": "page_segment", "number": int(m.group(2)), "base_url": base}
    qs = parse_qsl(parts.query, keep_blank_values=True)
    for key in ("page", "paged"):
        for k, v in qs:
            if k == key and v.isdigit():
                rest = [(a, b) for a, b in qs if a != key]
                base = urlunsplit((parts.scheme, parts.netloc, path, urlencode(rest), ""))
                return {"kind": "query", "number": int(v), "base_url": base}
    m = _NUMERIC_SUFFIX.match(path)
    if m and m.group(2).isdigit():
        base_path = m.group(1) or "/"
        base = urlunsplit((parts.scheme, parts.netloc, base_path, parts.query, ""))
        return {"kind": "numeric_suffix", "number": int(m.group(2)), "base_url": base}
    return None


def _word_count_within(a, b, pct=0.10):
    if a is None or b is None:
        return False
    if max(a, b) == 0:
        return a == b
    return abs(a - b) / max(a, b) <= pct


def _duplicate_signals(page, other):
    """Which duplicate signals fire between two pages (list of names)."""
    signals = []
    h1, h2 = _get(page, "content_hash"), _get(other, "content_hash")
    if h1 and h1 == h2:
        signals.append("content_hash_exact")
    s1, s2 = _get(page, "simhash"), _get(other, "simhash")
    if s1 and s2 and hamming(s1, s2) <= 3:
        signals.append("simhash_near_duplicate")
    t1, t2 = (_get(page, "title") or "").strip().lower(), (_get(other, "title") or "").strip().lower()
    if t1 and t1 == t2 and _word_count_within(_get(page, "word_count"), _get(other, "word_count")):
        signals.append("title_and_word_count_match")
    return signals


def detect_pagination(pages, existing_redirects=None):
    """Recommend redirects for duplicate paginated pages.

    ``existing_redirects`` are redirect dicts already found (e.g. by the
    indexability module: redirect chains/loops); they are merged in and
    win on a source-URL conflict, they are not re-detected here.
    Returns a list of {source_url, target_url, code, reason, evidence}.
    """
    pages = list(pages)
    by_url = {_get(p, "url"): p for p in pages}
    by_stripped = {_strip_trailing(u): p for u, p in by_url.items()}
    parsed = {}
    for p in pages:
        info = parse_pagination(_get(p, "url"))
        if info and info["number"] > 1:
            parsed[_get(p, "url")] = info
    by_base = {}
    for url, info in parsed.items():
        by_base.setdefault(_strip_trailing(info["base_url"]), []).append(url)

    redirects = []
    for url, info in sorted(parsed.items()):
        page = by_url[url]
        base_page = by_stripped.get(_strip_trailing(info["base_url"]))
        if base_page is None:
            # No page 1 in this crawl: cannot confirm the main listing.
            continue
        base_url = _get(base_page, "url")
        compared, signals = [], []
        for sig in _duplicate_signals(page, base_page):
            signals.append(sig)
        compared.append(base_url)
        if not signals:
            for sib_url in by_base.get(_strip_trailing(info["base_url"]), []):
                if sib_url == url:
                    continue
                sib_signals = _duplicate_signals(page, by_url[sib_url])
                if sib_signals:
                    signals.extend(f"sibling:{s}" for s in sib_signals)
                    compared.append(sib_url)
        if not signals:
            continue
        if _get(page, "status") == 302:
            code = 302
            reason = (f"Duplicate of the main listing page {base_url} ({', '.join(sorted(set(signals)))}), "
                      "but this paginated page itself currently returns 302, so the redirect is "
                      "temporary (302). Re-check whether the pagination is temporary before making it permanent.")
        else:
            code = 301
            reason = (f"Duplicate of the main listing page {base_url} ({', '.join(sorted(set(signals)))}); "
                      "permanent duplicate content, 301 to the main listing page.")
        redirects.append({
            "source_url": url, "target_url": base_url, "code": code, "reason": reason,
            "evidence": {
                "kind": info["kind"], "page_number": info["number"], "base_url": base_url,
                "signals": sorted(set(signals)), "compared_with": compared,
                "source_status": _get(page, "status"),
                "source_word_count": _get(page, "word_count"),
                "base_word_count": _get(base_page, "word_count"),
            },
        })
    return merge_existing_redirects(redirects, existing_redirects)


def merge_existing_redirects(redirects, existing_redirects=None):
    """Merge already-known redirects (chains/loops) into the list.

    Existing entries win on a source-URL conflict; new ones are added.
    Existing entries must carry source_url/target_url/code/reason.
    """
    merged = list(redirects or [])
    seen = {_strip_trailing(r["source_url"]) for r in merged}
    for r in existing_redirects or []:
        if _strip_trailing(r.get("source_url", "")) not in seen:
            merged.append(r)
            seen.add(_strip_trailing(r.get("source_url", "")))
    return merged


def resolve_redirect_conflicts(redirects, cannibal_groups):
    """Drop redirects that contradict a cannibalization winner.

    A winner must never redirect to one of its group's losers. Returns
    (kept, dropped). Loser -> winner redirects are consistent and kept.
    """
    bad = set()
    for g in cannibal_groups or []:
        winner = g.get("winner_url")
        for loser in g.get("losers", []):
            lurl = loser.get("url") if isinstance(loser, dict) else loser
            bad.add((_strip_trailing(winner), _strip_trailing(lurl)))
    kept, dropped = [], []
    for r in redirects or []:
        key = (_strip_trailing(r.get("source_url", "")), _strip_trailing(r.get("target_url", "")))
        if key in bad:
            dropped.append(r)
        else:
            kept.append(r)
    return kept, dropped


def generate_server_rules(redirects):
    """Apache (.htaccess) and nginx rules for the recommended redirects.

    Header comment on both: generated rules, review before applying,
    never auto-applied. Query-string paginated URLs use a RewriteCond /
    $arg_ test because Redirect/RedirectMatch cannot match a query.
    """
    header = "# Generated rules, review before applying, never auto-applied."
    apache, nginx = [header], [header]
    for r in redirects or []:
        code = r.get("code", 301)
        src = urlsplit(r.get("source_url", ""))
        tgt = r.get("target_url", "")
        path = src.path or "/"
        if src.query:
            qs = dict(parse_qsl(src.query))
            param = next((k for k in ("page", "paged") if k in qs), None)
            if param:
                apache.append(f"RewriteCond %{{QUERY_STRING}} ^{param}={re.escape(qs[param])}$")
                apache.append(f"RewriteRule ^{re.escape(path.lstrip('/'))}$ {tgt} [R={code},L]")
                nginx.append(f"if ($arg_{param} = \"{qs[param]}\") {{ return {code} {tgt}; }}  # {path}")
                continue
        apache.append(f"Redirect {code} {path} {tgt}")
        nginx.append(f"location = {path} {{ return {code} {tgt}; }}")
    return {"apache": "\n".join(apache) + "\n", "nginx": "\n".join(nginx) + "\n"}
