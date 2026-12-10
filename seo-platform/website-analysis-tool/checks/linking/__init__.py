"""Local reasoning + internal linking for a finished crawl.

Single entry point: :func:`analyze_crawl`. It reads Pages, Links,
PageHtml and GscData for a finished crawl (read-only, no re-crawl, no
network, no AI key) and runs, in order: classification -> pagination
-> TF-IDF grouping -> cannibalization -> recommendations. Redirects
from pagination and from cannibalization losers are merged, then
checked so a cannibalization winner is never redirected to a loser.

Pairwise TF-IDF similarity is O(n^2) over valid pages only; above
2000 valid pages only rare-term candidate pairs are compared (see
``tfidf.pairwise_similarities``).
"""
from sqlalchemy import select

from db.models import GscData, Link, Page, PageHtml

try:
    from db.models import INTERNAL_PAGE_SOURCES
except ImportError:  # trees predating the round-45 closed source partition
    INTERNAL_PAGE_SOURCES = ("crawl", "sitemap")

from .cannibalization import detect_cannibalization
from .classify import _get, classify_pages
from .grouping import group_valid_pages
from .pagination import (detect_pagination, generate_server_rules, parse_pagination,
                         resolve_redirect_conflicts)
from .recommend import recommend_links
from .textutil import page_text
from .tfidf import build_tfidf_index, pairwise_similarities


def analyze_crawl(session, crawl_id):
    """Analyse a finished crawl. Returns a plain dict:

    {classifications, redirects, server_rules, clusters,
     recommendations, cannibalization, summary}
    """
    pages = list(session.scalars(
        select(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES))
        .order_by(Page.url)))
    by_url = {_get(p, "url"): p for p in pages}
    links = [{"from_url": l.from_url, "to_url": l.to_url, "anchor": l.anchor,
              "internal": l.internal, "nofollow": l.nofollow, "zone": l.zone}
             for l in session.scalars(select(Link).where(Link.crawl_id == crawl_id))]
    html_by_url = dict(session.execute(
        select(PageHtml.url, PageHtml.html).where(PageHtml.crawl_id == crawl_id)).all())
    gsc_row = session.scalar(select(GscData).where(
        GscData.crawl_id == crawl_id, GscData.kind == "summary"))
    gsc_rows = (gsc_row.data or {}).get("rows", []) if gsc_row and gsc_row.data else []

    # Stored visible text, once per page (metadata fallback recorded).
    texts, text_sources, visible_texts = {}, {}, {}
    for p in pages:
        url = _get(p, "url")
        text, source = page_text(url, html_by_url)
        texts[url] = text
        text_sources[url] = source
        if source == "stored_html":
            visible_texts[url] = text

    # 1. Classification (invalid first, then spam, then valid).
    classifications = classify_pages(pages, visible_texts=visible_texts, pages_by_url=by_url)
    valid_urls = {c["url"] for c in classifications if c["classification"] == "valid"}
    valid_pages = [p for p in pages if _get(p, "url") in valid_urls]
    excluded = {
        "invalid": [c for c in classifications if c["classification"] == "invalid"],
        "spam": [c for c in classifications if c["classification"] == "spam"],
    }

    # 2. Pagination duplicates -> redirects (301 default, 302 only for
    # a paginated page that itself returns 302).
    redirects = detect_pagination(pages)

    # 3. TF-IDF grouping over valid URLs only.
    docs = []
    for p in pages:
        url = _get(p, "url")
        if url not in valid_urls:
            continue
        heads = _get(p, "heads") or []
        headings = [h.get("t", "") for h in heads if isinstance(h, dict)]
        docs.append({
            "url": url, "title": _get(p, "title") or "", "h1": _get(p, "h1") or [],
            "headings": headings,
            "text": texts[url] if text_sources[url] == "stored_html" else (_get(p, "meta_description") or ""),
        })
    index = build_tfidf_index(docs)
    similarities = pairwise_similarities(index)
    grouping = group_valid_pages(index, similarities)
    for cluster in grouping["clusters"]:
        cluster["text_sources"] = {u: text_sources.get(u, "metadata_only") for u in cluster["urls"]}

    # 4. Cannibalization (GSC-confirmed wins; crawl-only is Likely).
    # Same-intent pairs are excluded from mutual linking; different
    # intent pairs (service vs blog) stay linkable.
    cannibalization = detect_cannibalization(valid_pages, similarities, gsc_rows, by_url)

    # 5. Recommendations, excluding cannibalization pairs.
    recommendations, rec_summary = recommend_links(
        valid_pages, index, similarities, links, grouping["cluster_of"], texts,
        cannibal_pairs=cannibalization["excluded_pairs"])

    # Redirects: pagination + cannibalization losers (301, near-duplicate
    # losers only), then drop any winner -> loser contradiction.
    for group in cannibalization["groups"]:
        winner_info = parse_pagination(group["winner_url"])
        winner_paginated = winner_info is not None and winner_info["number"] > 1
        for loser in group["losers"]:
            if not loser.get("redirect_to_winner"):
                continue
            if winner_paginated:
                # The winner is itself a duplicate paginated page, so a
                # loser -> winner redirect would chain: the winner is
                # already redirected to the main listing by the
                # pagination detector (or has no base page at all).
                # Downgrade the loser instead, so the group and the
                # redirect map never disagree.
                loser["redirect_to_winner"] = False
                loser["redirect_code"] = None
                loser["redirect_reason"] = None
                loser["action"] = ("re-focus or merge; do not redirect "
                                   "(winner is itself a paginated page)")
                continue
            redirects.append({
                "source_url": loser["url"], "target_url": group["winner_url"], "code": 301,
                "reason": (f"Cannibalization ({group['source']}, {group['confidence']}): loser in group "
                           f"{group['group_id']} for '{group['shared_keyword']}' is an exact/near duplicate "
                           f"of the winner ({loser.get('redirect_reason')}); 301 to the winner."),
                "evidence": {"group_id": group["group_id"], "shared_keyword": group["shared_keyword"],
                             "redirect_reason": loser.get("redirect_reason")},
            })
    redirects, dropped = resolve_redirect_conflicts(redirects, cannibalization["groups"])
    # Pagination and cannibalization can recommend the same redirect:
    # a duplicate paginated page that is also a cannibalization loser
    # (same content_hash/simhash as the winner). Keep the first entry
    # (the pagination reason is the more specific one) so the map, the
    # CSV and the generated server rules never list it twice.
    seen_redirects, deduped = set(), []
    for r in redirects:
        key = ((r.get("source_url") or "").rstrip("/"),
               (r.get("target_url") or "").rstrip("/"), r.get("code"))
        if key not in seen_redirects:
            seen_redirects.add(key)
            deduped.append(r)
    redirects = deduped

    by_class = {}
    for c in classifications:
        by_class[c["classification"]] = by_class.get(c["classification"], 0) + 1
    summary = {
        "crawl_id": crawl_id,
        "total_pages": len(pages),
        "classifications": by_class,
        "valid_pages": len(valid_pages),
        "excluded_invalid": [c["url"] for c in excluded["invalid"]],
        "excluded_spam": [c["url"] for c in excluded["spam"]],
        "redirects_total": len(redirects),
        "redirects_301": sum(1 for r in redirects if r["code"] == 301),
        "redirects_302": sum(1 for r in redirects if r["code"] == 302),
        "dropped_conflicting_redirects": dropped,
        "clusters": len(grouping["clusters"]),
        "unclustered_valid_pages": grouping["unclustered"],
        "text_sources": {u: text_sources[u] for u in valid_urls},
        "cannibalization_groups": len(cannibalization["groups"]),
        "cannibalization_gsc_groups": len(cannibalization["gsc_groups"]),
        "cannibalization_crawl_groups": len(cannibalization["crawl_groups"]),
        "different_intent_pairs": len(cannibalization["different_intent_pairs"]),
        "excluded_cannibal_pairs": len(cannibalization["excluded_pairs"]),
        "total_recommendations": rec_summary["total_recommendations"],
        "orphan_pages": rec_summary["orphan_pages"],
        "pages_with_no_recommendations": rec_summary["pages_with_no_recommendations"],
    }
    return {
        "classifications": classifications,
        "redirects": redirects,
        "server_rules": generate_server_rules(redirects),
        "clusters": grouping["clusters"],
        "recommendations": recommendations,
        "cannibalization": cannibalization,
        "summary": summary,
    }
