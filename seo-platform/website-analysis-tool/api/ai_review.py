"""LLM audit review: a post-crawl AI pass over the full audit.

Claude-style review, built on the deterministic rule checks, not instead of them:

* The model gets a compact, structured digest of the crawl (counts, issue titles, example
  URLs, root causes, speed, contact and footer signals, page titles, the opening-hours
  claims found on the pages, stats-block numbers with their headline claim, and the
  service-area cities found in NAP data) — never raw HTML — capped at
  ``PACK_BUDGET`` characters so a big crawl does not eat the free-tier quota in one call.
  When the digest has to be trimmed to fit, whole list entries are dropped — lowest-priority
  issues first — never a mid-string slice, and a ``truncation`` note inside the digest
  itself records what was omitted, so the model knows the lists are not the whole audit.
* It is asked to (a) find problems the rules likely missed, (b) rank by BUSINESS impact
  (lost sales, enquiries, trust), (c) explain WHY each finding matters in plain language,
  (d) give one SPECIFIC fix per finding, and (e) write an executive summary + fix-first roadmap.
  It is explicitly asked to flag unsubstantiated claims, off-topic pages, contradictory
  claims across pages (B-N13/B-N14/B-N19), leftover template or demo content from
  another business (B-N23), E-E-A-T gaps (B-N37), unsubstantiated stats blocks (B-N47),
  and off-market content aimed outside the service area (B-N49), using only what the
  digest shows: page titles carry the claim and topic evidence, the hours claims carry
  the opening-hours evidence, stats_claims carries headline claims with their numbers,
  and nap_sample.cities carries the service area. Body text is not in the digest, so
  claims that only appear in page copy cannot be seen.
* Grounding validation runs server-side before anything is stored: a finding whose evidence
  URL is not in this crawl, or which mentions any other URL that is not in this crawl, is
  DROPPED (counted as ``dropped_unverified``), never stored as verified.
* Synthesis rule: the summary and roadmap are prose written from the findings, never verbatim
  fragments copied from the packed digest. A summary that is a raw digest fragment is
  regenerated from the validated findings list; a roadmap step that is a fragment is dropped.
  (The guard enforces SHAPE — prose, not a data dump — not the quality of the wording.)
* One review per crawl_id, cached: a second POST returns the stored review unless
  ``{"refresh": true}`` is passed. An "unavailable" review is not cached — the next POST
  tries the model again.
* When the model is unavailable (no key, 503 overload, timeout, bad JSON) the review is
  "unavailable" with a clear message and the rules-based report is completely unaffected.
  Nothing here ever touches issues, root causes or the crawl itself.

The stored review JSON is shaped so it can later be exported as fine-tuning examples
(finding -> explanation -> fix); the exporter is not built here.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.appsettings import eff
from api.grounding import data_numbers, ungrounded
from api.chat import CATEGORY_ORDER, CrawlData, ai_configured, ai_model
from config import settings
from db.models import AiReview, Crawl, Page, AI_REVIEW_STATUS_READY, AI_REVIEW_STATUS_UNAVAILABLE
from db.session import SessionLocal

# isinstance target for the lazy-loading branch below. Tests monkeypatch
# ai_review.CrawlData itself, so the check must not use that name.
_REAL_CRAWL_DATA = CrawlData

log = logging.getLogger(__name__)
router = APIRouter(tags=["AI review"])

PACK_BUDGET = 11000  # characters of packed audit JSON sent to the model

# Model-call budget (P3-06). One review call may take up to 90 s and there
# is no retry, so 90 s is already the worst case for the endpoint. The
# connect phase is capped at 10 s: a scalar httpx timeout applies the same
# value to every phase, so a slow connect could otherwise eat the whole
# budget before the model even starts answering.
REVIEW_MODEL_TIMEOUT = 90
REVIEW_MODEL_CONNECT_TIMEOUT = 10
MAX_FINDINGS = 8
PRIORITIES = {"critical", "high", "medium", "low"}
CONTACT_KEYS = {"foreign-emails", "phone-invalid", "whatsapp-mismatch", "multi-number-routing", "phone-area-code-city"}
FOOTER_KEYS = {"duplicate-footer", "hidden-footer", "hidden-content", "hidden-headings"}
_NUM_RE = re.compile(r"\d[\d,]*\+?")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class ReviewIn(BaseModel):
    refresh: bool = False


# ---------------------------------------------------------------- packing
def _cut_at_boundary(s: str, n: int) -> str:
    """Shorten s to at most n chars, cutting at a word boundary, never mid-word.

    A cut at a space can never split a URL (URLs contain no spaces). A lone
    unbroken token longer than the cap (e.g. one very long URL) is cut at its
    last / - _ separator inside the limit; only a token with no separator at
    all is cut at the cap itself, which no word boundary can avoid."""
    if len(s) <= n:
        return s
    cut = s.rfind(" ", 0, n)
    if cut > 0:
        return s[:cut]
    cut = max(s.rfind("/", 0, n), s.rfind("-", 0, n), s.rfind("_", 0, n))
    return s[:cut] if cut > 0 else s[:n]


def _text(v, n: int = 200) -> str:
    """Plain-text snippet: strip any HTML tags, collapse whitespace, truncate
    at a word boundary (see _cut_at_boundary)."""
    if v is None:
        return ""
    s = re.sub(r"<[^>]*>", " ", str(v))
    s = re.sub(r"\s+", " ", s).strip()
    return _cut_at_boundary(s, n)


def _issue_rank(i):
    """Highest-priority issue first: the tool's own ordering (CrawlData sorts
    the same way), so a digest built from unsorted rows still keeps the most
    important issues when it has to drop some. Missing fields rank as lowest."""
    return (CATEGORY_ORDER.get(getattr(i, "category", None), 9),
            -(getattr(i, "priority", 0) or 0))


def _issue_row(i, examples: int = 3) -> dict:
    return {"key": i.key, "title": _text(i.title, 160), "category": i.category,
            "pages": len(i.pages or []), "confidence": i.confidence,
            "fix": _text(i.fix, 200), "examples": list(i.pages or [])[:examples]}


def pack_review_data(d, max_issues: int = 25) -> dict:
    """Compact structured digest of one crawl. No raw HTML anywhere."""
    if isinstance(d, _REAL_CRAWL_DATA) and getattr(d, "_s", None) is not None and getattr(d, "_pages", None) is None:
        return _pack_review_data_db(d, max_issues)
    pages = d.pages
    html = [p for p in pages if p.status == 200 and "html" in (p.content_type or "html")]
    stats = d.crawl.stats or {}
    codes = Counter(f"{p.status // 100}xx" if p.status else "no response" for p in pages)
    timed = sorted([p for p in html if p.response_ms is not None], key=lambda p: -p.response_ms)
    broken = sorted([p for p in pages if p.status and 400 <= p.status < 500], key=lambda p: -(p.inlinks or 0))

    img_issue = next((i for i in d.issues if i.key == "img-broken"), None)
    if img_issue and isinstance(img_issue.evidence, dict):
        images = {"broken": img_issue.evidence.get("broken"), "checked": img_issue.evidence.get("checked"),
                  "examples": [r.get("Image") for r in (img_issue.evidence.get("images") or [])[:5]]}
    else:
        all_imgs = [i for p in html for i in (p.images or [])]
        images = {"total_images": len(all_imgs), "missing_alt": sum(1 for i in all_imgs if i.get("alt") is None)}

    phones, emails, cities = Counter(), Counter(), Counter()
    for p in pages:
        nap = p.nap or {}
        for k in ("phones", "phones_uk", "tel_links"):
            for v in nap.get(k) or []:
                phones[str(v)] += 1
        for k in ("emails", "emails_text"):
            for v in nap.get(k) or []:
                emails[str(v)] += 1
        for v in nap.get("cities") or []:
            cities[str(v)] += 1

    # Issues highest-priority first (see _issue_rank): when the digest has to
    # drop issues to fit the budget, the tail — the lowest-priority ones — goes.
    issues = sorted(d.issues, key=_issue_rank)
    # model uses to judge unsubstantiated claims in titles (B-N13) and pages
    # drifting off the site's core topic (B-N14). Body text is not packed.
    ordered = sorted(html, key=lambda p: 0 if (urlsplit(p.url).path or "/") == "/" else 1)
    page_titles = [{"url": p.url, "title": _text(p.title, 80)} for p in ordered[:15]]

    # Opening-hours claims as found on the pages (B-N19): distinct hour strings
    # with up to 2 example pages each, so "24/7" on one page versus fixed hours
    # on another is visible without packing any page copy.
    hours_seen: dict[str, list] = {}
    for p in html:
        for h in ((p.nap or {}).get("hours") or []):
            h = _text(h, 80)
            if not h:
                continue
            urls = hours_seen.setdefault(h, [])
            if p.url not in urls and len(urls) < 2:
                urls.append(p.url)
    hours_claims = [{"hours": h, "pages": urls} for h, urls in list(hours_seen.items())[:6]]

    # Stats-block numbers next to a headline claim (B-N47): the homepage H1
    # carries the claim ("International Award Winning Designers") and any
    # numbers in H1s or heading text carry the stats ("1 project", "1 award").
    # Body copy is not packed, so stats that only appear in body text are
    # invisible here; the prompt says so, and the model must not invent them.
    # Headline is included even with no numbers, so a big claim with nothing
    # next to it is still visible. Capped at 3 pages, 4 numbers each.
    stats_claims = []
    for p in ordered[:10]:
        h1s = [_text(h, 80) for h in (getattr(p, "h1", None) or [])]
        heading_texts = [_text(h.get("t"), 80) for h in (getattr(p, "heads", None) or [])
                         if isinstance(h, dict) and h.get("t")]
        numbered = [t for t in h1s + heading_texts if _NUM_RE.search(t)][:4]
        headline = h1s[0] if h1s else ""
        if headline or numbered:
            stats_claims.append({"url": p.url, "headline": headline, "numbers": numbered})
        if len(stats_claims) >= 3:
            break

    return {
        "site": d.domain, "crawl_id": d.id, "status": d.crawl.status,
        "health_score": stats.get("health"),
        "urls_crawled": len(pages), "html_pages_200": len(html),
        "indexable": sum(1 for p in pages if p.indexable),
        "status_classes": dict(codes),
        "not_indexable_reasons": dict(Counter(p.index_reason for p in pages if not p.indexable and p.index_reason).most_common(6)),
        "issues": [_issue_row(i) for i in issues[:max_issues]],
        "issue_count": len(d.issues),
        "root_causes": [{"rank": n + 1, "title": _text(c.title, 160), "summary": _text(c.summary, 300),
                         "pages_affected": c.pages_affected, "fix_steps": [_text(s, 160) for s in (c.fix_steps or [])[:3]]}
                        for n, c in enumerate(d.causes[:5])],
        "slowest_pages": [{"url": p.url, "response_ms": p.response_ms} for p in timed[:5]],
        "broken_pages": [{"url": p.url, "status": p.status, "inlinks": p.inlinks or 0} for p in broken[:5]],
        "images": images,
        "contact": [{"key": i.key, "title": _text(i.title, 160), "pages": len(i.pages or []), "detail": _text(i.detail, 200)}
                    for i in d.issues if i.key in CONTACT_KEYS],
        "nap_sample": {"phones": [p for p, _ in phones.most_common(5)], "emails": [e for e, _ in emails.most_common(5)],
                       "cities": [c for c, _ in cities.most_common(5)]},
        "page_titles": page_titles,
        "hours_claims": hours_claims,
        "stats_claims": stats_claims,
        "footers": [{"key": i.key, "title": _text(i.title, 160), "pages": len(i.pages or []), "detail": _text(i.detail, 200)}
                    for i in d.issues if i.key in FOOTER_KEYS],
        "pagespeed": [{"url": r.get("url"), "strategy": r.get("strategy"), "lab_score": (r.get("lab") or {}).get("score")}
                      for r in d.psi[:4]],
    }


def _pack_review_data_db(d, max_issues: int = 25) -> dict:
    """Same digest shape as pack_review_data(), from SQL aggregates + capped
    issue / cause / PSI lists + one five-column scan (see
    CrawlData._nap_images_scan) for the NAP counters, hours claims and image
    totals. Loads no Page rows; the budget and the packed JSON format are
    unchanged (see packed_json)."""
    counts = d.aggregate_counts(reasons_limit=6)
    stats = d.crawl.stats or {}
    issues = sorted(d._top_issues(max_issues), key=_issue_rank)
    timed = d._s.execute(select(Page.url, Page.response_ms).where(*d._html_where(), Page.response_ms.is_not(None))
                         .order_by(Page.response_ms.desc(), Page.id).limit(5))
    broken = d._s.execute(select(Page.url, Page.status, Page.inlinks)
                          .where(*d._page_where(), Page.status >= 400, Page.status < 500)
                          .order_by(func.coalesce(Page.inlinks, 0).desc(), Page.id).limit(5))

    img_issue = d._issue_by_key("img-broken")
    scan = d._nap_images_scan()
    html_scan = [(u, st, ct, nap, imgs) for u, st, ct, nap, imgs in scan
                 if st == 200 and "html" in (ct or "html")]
    if img_issue and isinstance(img_issue.evidence, dict):
        images = {"broken": img_issue.evidence.get("broken"), "checked": img_issue.evidence.get("checked"),
                  "examples": [r.get("Image") for r in (img_issue.evidence.get("images") or [])[:5]]}
    else:
        all_imgs = [i for _u, _st, _ct, _nap, imgs in html_scan for i in (imgs or [])]
        images = {"total_images": len(all_imgs), "missing_alt": sum(1 for i in all_imgs if i.get("alt") is None)}

    phones, emails, cities = Counter(), Counter(), Counter()
    for _u, _st, _ct, nap, _imgs in scan:
        nap = nap or {}
        for k in ("phones", "phones_uk", "tel_links"):
            for v in nap.get(k) or []:
                phones[str(v)] += 1
        for k in ("emails", "emails_text"):
            for v in nap.get(k) or []:
                emails[str(v)] += 1
        for v in nap.get("cities") or []:
            cities[str(v)] += 1

    page_titles = [{"url": u, "title": _text(t, 80)}
                   for u, t in d._ordered_rows(Page.url, Page.title, limit=15)]

    hours_seen: dict[str, list] = {}
    for u, _st, _ct, nap, _imgs in html_scan:
        for h in ((nap or {}).get("hours") or []):
            h = _text(h, 80)
            if not h:
                continue
            urls = hours_seen.setdefault(h, [])
            if u not in urls and len(urls) < 2:
                urls.append(u)
    hours_claims = [{"hours": h, "pages": urls} for h, urls in list(hours_seen.items())[:6]]

    stats_claims = []
    for u, h1s_raw, heads_raw in d._ordered_rows(Page.url, Page.h1, Page.heads, limit=10):
        h1s = [_text(h, 80) for h in (h1s_raw or [])]
        heading_texts = [_text(h.get("t"), 80) for h in (heads_raw or [])
                         if isinstance(h, dict) and h.get("t")]
        numbered = [t for t in h1s + heading_texts if _NUM_RE.search(t)][:4]
        headline = h1s[0] if h1s else ""
        if headline or numbered:
            stats_claims.append({"url": u, "headline": headline, "numbers": numbered})
        if len(stats_claims) >= 3:
            break

    return {
        "site": d.domain, "crawl_id": d.id, "status": d.crawl.status,
        "health_score": stats.get("health"),
        "urls_crawled": counts["urls_crawled"], "html_pages_200": counts["html_pages_200"],
        "indexable": counts["indexable"],
        "status_classes": counts["status_classes"],
        "not_indexable_reasons": counts["not_indexable_reasons"],
        "issues": [_issue_row(i) for i in issues],
        "issue_count": d._count_issues(),
        "root_causes": [{"rank": n + 1, "title": _text(c.title, 160), "summary": _text(c.summary, 300),
                         "pages_affected": c.pages_affected, "fix_steps": [_text(s, 160) for s in (c.fix_steps or [])[:3]]}
                        for n, c in enumerate(d._top_causes(5))],
        "slowest_pages": [{"url": u, "response_ms": ms} for u, ms in timed],
        "broken_pages": [{"url": u, "status": st, "inlinks": inl or 0} for u, st, inl in broken],
        "images": images,
        "contact": [{"key": i.key, "title": _text(i.title, 160), "pages": len(i.pages or []), "detail": _text(i.detail, 200)}
                    for i in d.issues if i.key in CONTACT_KEYS],
        "nap_sample": {"phones": [p for p, _ in phones.most_common(5)], "emails": [e for e, _ in emails.most_common(5)],
                       "cities": [c for c, _ in cities.most_common(5)]},
        "page_titles": page_titles,
        "hours_claims": hours_claims,
        "stats_claims": stats_claims,
        "footers": [{"key": i.key, "title": _text(i.title, 160), "pages": len(i.pages or []), "detail": _text(i.detail, 200)}
                    for i in d.issues if i.key in FOOTER_KEYS],
        "pagespeed": [{"url": r.get("url"), "strategy": r.get("strategy"), "lab_score": (r.get("lab") or {}).get("score")}
                      for r in d._psi_data(4)],
    }


def _json_len(data: dict) -> int:
    return len(json.dumps(data, default=str))


# Capped lists the budget trim may drop whole entries from, in trim order:
# the least-valuable tail first. Root causes go last: only five, and they
# carry the most condensed value. Issues are trimmed separately (see
# _trim_to_budget) because they are priority-sorted and go first.
_TRIM_ORDER = ("page_titles", "hours_claims", "stats_claims", "slowest_pages", "broken_pages",
               "pagespeed", "contact", "footers", "root_causes")


def _shrink_strings(data: dict) -> bool:
    """Shorten the single longest string value in the digest at a word
    boundary (see _cut_at_boundary). Last resort only: returns False when
    nothing is left that can shrink. Used to guarantee the budget when even
    an empty-list digest would still be over it."""
    best = [None, None, 0]  # parent container, key/index, length

    def walk(node):
        if isinstance(node, dict):
            items = node.items()
        elif isinstance(node, list):
            items = enumerate(node)
        else:
            return
        for k, v in items:
            if isinstance(v, str) and len(v) > best[2]:
                best[0], best[1], best[2] = node, k, len(v)
            elif isinstance(v, (dict, list)):
                walk(v)

    walk(data)
    parent, key, size = best
    if parent is None or size <= 1:
        return False
    s = parent[key]
    parent[key] = _cut_at_boundary(s, max(1, (3 * size) // 4))
    return True


def _trim_to_budget(data: dict, dropped: dict, budget: int = PACK_BUDGET) -> None:
    """Drop whole list entries until the packed JSON fits the budget.

    Lowest-priority issues first (the list is priority-sorted, so from the
    end), keeping at least eight while the other lists still have entries to
    give; then the tail of the other capped lists; then the remaining issues.
    The JSON is never sliced, so it always parses. ``dropped`` counts, per
    list, how many entries were removed."""
    while len(data.get("issues") or []) > 8 and _json_len(data) > budget:
        data["issues"].pop()
        dropped["issues"] = dropped.get("issues", 0) + 1
    for key in _TRIM_ORDER:
        while data.get(key) and _json_len(data) > budget:
            data[key].pop()
            dropped[key] = dropped.get(key, 0) + 1
    while data.get("issues") and _json_len(data) > budget:
        data["issues"].pop()
        dropped["issues"] = dropped.get("issues", 0) + 1
    while _json_len(data) > budget and _shrink_strings(data):
        pass


def _attach_truncation_note(data: dict, d, dropped: dict) -> None:
    """Record, inside the digest itself, what was omitted so the model knows
    the audit shown is incomplete instead of assuming the lists are the whole
    crawl. The issue count is the full accounting (the 25-issue cap plus the
    budget trim); the other lists count only what the budget trim removed
    beyond their normal "top N" caps."""
    total_issues = len(getattr(d, "issues", None) or [])
    dropped_issues = total_issues - len(data.get("issues") or [])
    parts = []
    if dropped_issues:
        parts.append(f"{dropped_issues} of {total_issues} issues")
    for key in _TRIM_ORDER:
        if dropped.get(key):
            parts.append(f"{dropped[key]} {key.replace('_', ' ')}")
    omitted = ", ".join(parts) if parts else "some items"
    data["truncation"] = {
        "dropped_issues": dropped_issues,
        "dropped_lists": {k: v for k, v in dropped.items() if k != "issues" and v},
        "note": (f"Digest truncated to fit the {PACK_BUDGET}-character budget; omitted "
                 f"({omitted}). Lowest-priority items were dropped first. Counts in this "
                 f"digest are totals for the whole crawl; the lists show only the "
                 f"highest-priority items, so do not treat them as the complete audit."),
    }


def packed_json(d) -> str:
    """Pack the crawl and fit it in PACK_BUDGET chars, dropping whole list
    entries — never slicing the string, so the JSON always parses and no
    title, fix, or URL is ever cut mid-word or mid-URL.

    Lowest-priority issues go first, then the tail of the other capped lists.
    When anything is dropped, a ``truncation`` note is added to the digest
    itself (dropped counts + a plain-language warning) so the model knows data
    was omitted. The note costs characters too, so the digest is re-trimmed
    after it is attached until it fits."""
    data = pack_review_data(d, max_issues=25)
    if _json_len(data) <= PACK_BUDGET:
        return json.dumps(data, default=str)
    dropped: dict[str, int] = {}
    _trim_to_budget(data, dropped)
    for _ in range(50):  # attach the note, re-trim if it pushed the digest over
        _attach_truncation_note(data, d, dropped)
        if _json_len(data) <= PACK_BUDGET:
            return json.dumps(data, default=str)
        before = _json_len(data)
        _trim_to_budget(data, dropped)
        if _json_len(data) >= before and not _shrink_strings(data):
            break
    # Absolute last resort: a short fixed note, then shrink strings to fit.
    data["truncation"] = {"dropped_issues": len(getattr(d, "issues", None) or []) - len(data.get("issues") or []),
                          "dropped_lists": {k: v for k, v in dropped.items() if k != "issues" and v},
                          "note": "Digest truncated to fit the budget; some lower-priority items were omitted."}
    while _json_len(data) > PACK_BUDGET and _shrink_strings(data):
        pass
    return json.dumps(data, default=str)


# ---------------------------------------------------------------- prompt
REVIEW_SYSTEM = """You are a senior technical SEO auditor reviewing ONE website crawl for {site} (crawl #{crawl_id}). A rule engine already checked the site; your job is the expert layer on top: find what the rules likely missed, rank by business impact, and explain in plain language.

DATA (JSON, compact audit facts: counts, issue titles, example URLs, root causes, speed, contact and footer signals, page titles, opening-hours claims, stats claims with headline and numbers, and service-area cities):
{data}

Rules:
- Use ONLY the DATA above. Every finding must cite evidence from it: evidence_url must be a URL that appears in the DATA, and evidence_fact must be a number or fact from the DATA. Never invent pages, URLs, numbers, rankings, traffic or issues.
- If the DATA carries a "truncation" note, some lower-priority items were omitted to fit the budget: never claim the listed items are the whole audit, and say coverage is partial if you mention it.
- If the evidence for something is thin, say so in the finding ("evidence is thin") rather than overstating it.
- Rank by BUSINESS impact (lost sales, lost enquiries, lost trust, conversions), not by technical severity. A broken product image matters more than a missing meta description on a tag page.
- Plain language: explain WHY each finding matters to the business owner, not just what is wrong.
- Each fix must be ONE specific action (where to change it, what to change it to), not generic advice like "improve SEO".

Check these seven things in particular, using only what the DATA shows:
- Unsubstantiated claims: flag superlatives and numbers stated as fact with no supporting evidence in the DATA, for example "best in the UK", "no.1", "guaranteed", "trusted by 10,000 companies", or a market-size figure with no source. Name the exact claim and the page it appears on (evidence_url), and say what evidence would back it up or that the claim should be removed or rewritten. Do not flag ordinary product descriptions.
- Off-topic pages: compare the titles in page_titles with the site's core topic (homepage title and domain). Flag pages whose topic drifts away from it, for example health or skincare posts on a packaging site. Name each drifting page (evidence_url) and recommend prune, merge, or noindex.
- Contradictory claims: compare claims across pages, for example different minimum orders ("Starting from 50 boxes" on one page, "No Minimum Order Required" on another), different opening hours ("24/7" on one page, fixed hours on another), or different prices or contact details. Name BOTH sides, each with its page: the first page is evidence_url and the second page's URL goes in evidence_fact or why_it_matters so it can be checked. Say which side is likely right, or that the site must pick one.
- Leftover template or demo content: flag pages that still show another business's content — a different brand name, city, or email domain than the site's own (for example a house-cleaning template's brand, city or email on a junk-removal site, or a demo page such as coming soon, my-account, or a theme sample page). Name the page (evidence_url) and quote the foreign brand, city or email from the DATA (page_titles, nap_sample, contact or issues). Do not flag the site's own brand or its own service cities, and do not flag an ordinary city mention in a blog post title.
- E-E-A-T gaps: check the DATA for trust evidence: a named owner or team, business hours, and any license or insurance mention. The DATA shows the business name in page_titles, contact details in nap_sample, and hours in hours_claims; it carries no license or insurance information, and no owner name, unless one appears in a title. Flag each piece that is missing, with evidence_url the homepage (or the about or contact page when the DATA shows one) and evidence_fact stating what the DATA shows and what it does not, for example "hours_claims lists hours on only 1 page; no owner name, license or insurance appears anywhere in the digest". Recommend adding the missing piece to the site (an owner or technician profile, hours on the contact page and footer, license and insurance numbers). Do not claim to have read pages beyond the DATA, and do not flag a gap the DATA itself shows is covered.
- Unsubstantiated stats block: look at stats_claims, the headline claim for each page (usually the homepage H1) and the numbers next to it. Flag when the numbers are tiny next to a big claim, for example "1 project completed, 1 award" next to an "award-winning" headline; when a number has no supporting evidence in the DATA, for example an award is claimed but none is named; or when the numbers contradict the headline. Name the page (evidence_url) and quote the headline and the numbers from stats_claims in evidence_fact. The DATA only carries numbers that appear in headings, so stats that live only in body copy are not visible: if stats_claims shows no numbers for a page, say so, and judge the headline on its own evidence rather than inventing a stats block. Do not flag an ordinary homepage headline just because no numbers sit next to it.
- Off-market content: compare the place names in page_titles with the service-area cities in nap_sample.cities (and the home city in the homepage title or domain). Flag pages whose title targets a city or country outside that service area, for example bathroom posts targeting Beverly Hills when the business serves Palm Springs, or trivia posts about celebrities and places the business has nothing to do with. This is location-flavoured off-topic drift: a post can be on-topic for the trade and still off-market. Name each page (evidence_url) and quote the place from the title and the service-area cities from nap_sample in evidence_fact, and recommend checking whether the business serves there, then noindexing or removing the post if it does not. Do not flag the site's own service cities, and do not flag a place named once in passing on a page about the business's own area.
- Write the summary and roadmap in your own words, as prose derived from the findings. Never copy a fragment of the DATA JSON verbatim into the summary or a roadmap step: no pasted counts line, no key:value chunk, no issue title used as the whole summary.
- Do not use em dashes or en dashes.
- Reply with JSON ONLY, no prose outside the JSON. Use exactly this shape:
{{
  "summary": "2-4 sentence executive summary in plain language (markdown bold allowed). Say what kind of shape the site is in and what matters most.",
  "findings": [ at most 8, each {{"title": "short title", "evidence_url": "a URL from the DATA", "evidence_fact": "the number or fact from the DATA, e.g. '40 of 94 images return 404'", "business_impact": "what this costs the business", "why_it_matters": "plain-language explanation", "fix": "one specific fix", "priority": "critical | high | medium | low"}} ],
  "roadmap": [ exactly 5 steps, or fewer if there are fewer findings, each {{"action": "what to do", "why_first": "why this step comes now"}} ]
}}"""


def call_review_model(packed: str, site: str, crawl_id: int, post=None) -> dict | None:
    """Ask the model for the review JSON. Returns the parsed dict, or None on any failure."""
    body = {
        "model": ai_model(),
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": REVIEW_SYSTEM.format(site=site, crawl_id=crawl_id, data=packed)},
            {"role": "user", "content": "Write the review as JSON only, following the schema in the system prompt."},
        ],
    }
    url = str(eff.ai_api_url or "").rstrip("/")
    url = url if url.endswith("/chat/completions") else url + "/chat/completions"
    try:
        if post is None:
            r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {eff.ai_api_key}"},
                           timeout=httpx.Timeout(REVIEW_MODEL_TIMEOUT, connect=REVIEW_MODEL_CONNECT_TIMEOUT))
            r.raise_for_status()
            payload = r.json()
        else:
            payload = post(url, body)
        content = payload["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        content = (content or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
        data = json.loads(content)
        return data if isinstance(data, dict) else None
    except Exception as e:  # noqa: BLE001  any provider failure makes the review "unavailable"
        log.warning("AI review call failed for crawl %s: %s", crawl_id, e)
        return None


# ---------------------------------------------------------------- grounding
_URL_RE = re.compile(r"https?://[^\s'\"<>)\]]+")


def _crawl_urls(d) -> tuple[set, set]:
    urls, paths = set(), set()
    for p in d.pages:
        for u in (p.url, getattr(p, "final_url", None)):
            if u:
                urls.add(u)
                urls.add(u.rstrip("/"))
                paths.add(urlsplit(u).path or "/")
    return urls, paths


def _url_in_crawl(u: str, urls: set, paths: set) -> bool:
    if not u:
        return False
    u = u.strip().rstrip(".,;:!?")
    if u.startswith(("http://", "https://")):
        return u in urls or u.rstrip("/") in urls
    if u.startswith("/"):
        return u in paths or (u.rstrip("/") or "/") in paths
    return False


def _url_checker(d):
    """Predicate: True when a URL/path is part of this crawl. A real
    CrawlData answers by indexed lookup (one row per check, never a full
    page load); plain fake data builds the URL/path sets from its page
    list, as before."""
    if isinstance(d, _REAL_CRAWL_DATA) and getattr(d, "_s", None) is not None and getattr(d, "_pages", None) is None:
        return d.url_in_crawl
    urls, paths = _crawl_urls(d)
    return lambda u: _url_in_crawl(u, urls, paths)


def validate_review(raw, d, packed: str = "") -> tuple[dict, int]:
    """Drop any finding that cites evidence outside this crawl. Returns (cleaned, dropped).

    Also enforces the synthesis rule: a summary that is a raw fragment of the packed
    digest is regenerated from the validated findings, and a roadmap step that is a
    fragment is dropped."""
    in_crawl = _url_checker(d)
    # Numbers must come from the digest too, not only URLs: a finding whose
    # title, evidence or business impact states a figure the digest does not
    # hold is a hallucination and is dropped. (fix / why_it_matters may carry
    # general advice such as "120 to 155 characters", so they are not checked.)
    nums = data_numbers(packed) if packed else None
    cleaned = {"summary": _text(raw.get("summary"), 1500) if isinstance(raw, dict) else "",
               "findings": [], "roadmap": [], "dropped_numbers": []}
    dropped = 0
    if not isinstance(raw, dict):
        return cleaned, dropped
    for f in (raw.get("findings") or [])[:MAX_FINDINGS]:
        if not isinstance(f, dict):
            dropped += 1
            continue
        title = _text(f.get("title"), 200)
        ev_url = (f.get("evidence_url") or "").strip()
        ev_fact = _text(f.get("evidence_fact"), 300)
        why = _text(f.get("why_it_matters"), 600)
        fix = _text(f.get("fix"), 600)
        impact = _text(f.get("business_impact"), 600)
        prio = str(f.get("priority") or "medium").lower()
        if prio not in PRIORITIES:
            prio = "medium"
        if not title or not ev_url or not ev_fact or not why or not fix:
            dropped += 1
            continue
        if not in_crawl(ev_url):
            dropped += 1
            continue
        mentioned = set()
        for v in (title, ev_fact, why, fix, impact):
            mentioned.update(_URL_RE.findall(v))
        if any(not in_crawl(u) for u in mentioned):
            dropped += 1
            continue
        if nums is not None:
            bad = [n for v in (title, ev_fact, impact) for n in ungrounded(v, nums)]
            if bad:
                dropped += 1
                cleaned["dropped_numbers"].append({"title": title, "numbers": sorted(set(bad))})
                continue
        cleaned["findings"].append({"title": title, "evidence_url": ev_url, "evidence_fact": ev_fact,
                                    "business_impact": impact, "why_it_matters": why, "fix": fix,
                                    "priority": prio})
    for step in (raw.get("roadmap") or [])[:5]:
        if not isinstance(step, dict):
            continue
        action = _text(step.get("action"), 300)
        why_first = _text(step.get("why_first"), 300)
        if nums is not None and (ungrounded(action, nums) or ungrounded(why_first, nums)):
            continue
        if action and not _is_digest_fragment(action, packed) and not _is_digest_fragment(why_first, packed):
            cleaned["roadmap"].append({"action": action, "why_first": why_first})
    if _is_digest_fragment(cleaned["summary"], packed) or (nums is not None and ungrounded(cleaned["summary"], nums)):
        cleaned["summary"] = _synthesize_summary(cleaned["findings"])
    return cleaned, dropped


def _is_digest_fragment(text: str, packed: str) -> bool:
    """True when the text is a pasted chunk of the packed digest JSON, not prose.

    JSON braces or "key": pairs in the text are a fragment by construction; otherwise a
    long stretch copied verbatim from the digest counts. Short facts quoted inside a
    sentence ("40 of 94 images return 404") are not fragments — they are the evidence
    a summary is supposed to carry."""
    t = re.sub(r"\s+", " ", (text or "")).strip()
    if not t:
        return False
    if "{" in t or "}" in t:
        return True
    if re.search(r'"[a-zA-Z_][a-zA-Z0-9_ ]*"\s*:', t):
        return True
    if packed:
        p = re.sub(r"\s+", " ", packed).strip().lower()
        return len(t) > 60 and t.lower() in p
    return False


def _synthesize_summary(findings: list) -> str:
    """Prose summary written from the validated findings, never copied from the digest."""
    if not findings:
        return "The audit found nothing the rules or the AI review could flag as a problem."
    top = findings[0]
    s = f"The biggest problem is {top['title']}: {top['evidence_fact']}."
    if top.get("business_impact"):
        s += f" {top['business_impact']}"
    if len(findings) > 1:
        s += f" The review found {len(findings)} findings in total."
    return s


# ---------------------------------------------------------------- storage
def get_review(s: Session, crawl_id: int) -> AiReview | None:
    return s.scalar(select(AiReview).where(AiReview.crawl_id == crawl_id))


def store_review(s: Session, crawl_id: int, *, status: str, model: str | None, summary: str,
                 review: dict, prompt_chars: int, error: str | None) -> AiReview:
    row = get_review(s, crawl_id)
    if row is None:
        row = AiReview(crawl_id=crawl_id)
        s.add(row)
    row.status = status
    row.model = model
    row.summary = summary
    row.review = review
    row.prompt_chars = prompt_chars
    row.error = error
    s.commit()
    s.refresh(row)  # load the server-set created_at
    return row


def review_payload(row: AiReview) -> dict:
    review = row.review or {}
    return {"crawl_id": row.crawl_id, "status": row.status, "model": row.model,
            "summary": row.summary or "", "findings": review.get("findings", []),
            "roadmap": review.get("roadmap", []),
            "dropped_unverified": review.get("dropped_unverified", 0),
            "dropped_numbers": review.get("dropped_numbers", []),
            "prompt_chars": row.prompt_chars, "error": row.error,
            "created_at": row.created_at.isoformat() if row.created_at else None}


def generate_review(s: Session, crawl_id: int, post=None, refresh: bool = False) -> dict:
    """Build (or return the stored) review for one crawl. Never raises for AI failures."""
    crawl = s.get(Crawl, crawl_id)
    if not crawl:
        raise HTTPException(404, "Crawl not found")
    if crawl.status != "done":
        raise HTTPException(409, f"Crawl #{crawl_id} is {crawl.status}. Run the review when it finishes.")
    existing = get_review(s, crawl_id)
    if existing and existing.status == AI_REVIEW_STATUS_READY and not refresh:
        return review_payload(existing)
    if not ai_configured():
        row = store_review(s, crawl_id, status=AI_REVIEW_STATUS_UNAVAILABLE, model=None, summary="", review={"findings": [], "roadmap": [], "dropped_unverified": 0},
                           prompt_chars=0,
                           error="No AI key is set (AI_API_KEY in the tool's .env). Set it and run the review again. The rules-based report is unaffected.")
        return review_payload(row)
    d = CrawlData(s, crawl_id)
    packed = packed_json(d)
    raw = call_review_model(packed, d.domain, crawl_id, post=post)
    if raw is None:
        row = store_review(s, crawl_id, status=AI_REVIEW_STATUS_UNAVAILABLE, model=None, summary="", review={"findings": [], "roadmap": [], "dropped_unverified": 0},
                           prompt_chars=len(packed),
                           error="The AI service did not return a usable review (overloaded, timed out, or a bad reply). Try again later. The rules-based report is unaffected.")
        return review_payload(row)
    cleaned, dropped = validate_review(raw, d, packed)
    cleaned["dropped_unverified"] = dropped
    row = store_review(s, crawl_id, status=AI_REVIEW_STATUS_READY, model=ai_model(), summary=cleaned["summary"],
                       review=cleaned, prompt_chars=len(packed), error=None)
    return review_payload(row)


# ---------------------------------------------------------------- endpoints
@router.get("/api/ai/review/{crawl_id}")
def get_ai_review(crawl_id: int, s: Session = Depends(db)):
    if not s.get(Crawl, crawl_id):
        raise HTTPException(404, "Crawl not found")
    row = get_review(s, crawl_id)
    if row is None:
        return {"crawl_id": crawl_id, "status": "none", "model": None, "summary": "",
                "findings": [], "roadmap": [], "dropped_unverified": 0, "prompt_chars": 0,
                "error": None, "created_at": None}
    return review_payload(row)


@router.post("/api/ai/review/{crawl_id}")
def post_ai_review(crawl_id: int, body: ReviewIn, s: Session = Depends(db)):
    return generate_review(s, crawl_id, refresh=body.refresh)
