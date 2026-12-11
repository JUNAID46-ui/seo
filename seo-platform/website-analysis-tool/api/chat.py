"""Analysis chatbot: ask questions about one crawl in plain language (English or Roman Urdu).

Two answer paths, and the reply always says which one ran:

* ``ai``: an OpenAI-compatible chat model (Gemini by default) when ``AI_API_KEY`` is set. The model
  gets a compact JSON digest of the crawl plus rows retrieved for the question, and is told to answer
  only from that data.
* ``rules``: no key, or the model call failed. A small intent engine answers the common questions
  straight from the database (status codes, missing tags, duplicates, indexability, speed, root
  causes, priorities, a single URL, a named problem). It never invents numbers.

One-line statements: when the user asks for a one-line statement (English or Roman Urdu),
statement mode makes the model read the data and answer in exactly one sentence of its own
words — never a pasted chunk of the data — with a retry and a deterministic one-line fallback.
See ``is_statement_request`` / ``enforce_one_sentence`` / ``rule_one_line``.

Every answer is built from rows of this crawl, so a figure in a reply can be traced back to the
URLs listed under it.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from api.appsettings import eff
from api.grounding import data_numbers, ungrounded
from api.linking import is_linking_request, linking_chat_answer
from api.content_export import content_export_chat_answer, is_content_export_request
from config import settings
from db.models import Crawl, Issue, Page, PsiResult, RootCause, Site, SitemapUrl, INTERNAL_PAGE_SOURCES
from db.session import SessionLocal

router = APIRouter(tags=["Analysis chat"])

CATEGORY_ORDER = {"Critical": 0, "Quick win": 1, "Strategic": 2, "Nice to have": 3}


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class Msg(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., max_length=4000)


class ChatIn(BaseModel):
    messages: list[Msg] = Field(..., min_length=1, max_length=30)


# ---------------------------------------------------------------- data access
class CrawlData:
    """Loads one crawl once per request and answers small questions about it.

    Lazy by design (P2-20): constructing it loads only the crawl row and its
    site. Page rows are never loaded up front: digests and counts come from
    SQL aggregates, and each question fetches only the capped rows it needs
    (top-10 lists, one page by URL, duplicate groups, single-column scans
    for the JSON-column intents). The ``pages`` / ``html`` / ``by_url``
    attributes still exist as a legacy full-load path for direct attribute
    access (and for the fake objects the digest tests build with
    ``CrawlData.__new__``), but no chat or review code path touches them:
    every consumer below branches on ``_use_db()`` and uses the aggregate /
    capped-query helpers instead. Issues, root causes, PSI rows and sitemap
    URLs are small tables, so they load lazily in full on first access and
    are cached; only the Page table is large.
    """

    def __init__(self, s: Session, crawl_id: int):
        self._s = s
        self.crawl = s.get(Crawl, crawl_id)
        if not self.crawl:
            raise HTTPException(404, "Crawl not found")
        self.id = crawl_id
        self.site = s.get(Site, self.crawl.site_id)
        self._pages = None
        self._html = None
        self._by_url = None
        self._issues = None
        self._causes = None
        self._psi = None
        self._sitemap = None

    # -- lazy attributes. Small tables load in full on first access and are
    #    cached; ``pages`` is the legacy full-load escape hatch only. ------
    @property
    def pages(self):
        if getattr(self, "_pages", None) is None:
            s = getattr(self, "_s", None)
            if s is None:
                return []
            self._pages = list(s.scalars(select(Page).where(Page.crawl_id == self.id, Page.source.in_(INTERNAL_PAGE_SOURCES))))
        return self._pages

    @pages.setter
    def pages(self, value):
        self._pages = list(value) if value is not None else None

    @property
    def html(self):
        if getattr(self, "_html", None) is not None:
            return self._html
        return [p for p in self.pages if p.status == 200 and "html" in (p.content_type or "html")]

    @html.setter
    def html(self, value):
        self._html = list(value) if value is not None else None

    @property
    def by_url(self):
        if getattr(self, "_by_url", None) is None:
            self._by_url = {p.url: p for p in self.pages}
        return self._by_url

    @by_url.setter
    def by_url(self, value):
        self._by_url = dict(value) if value is not None else None

    @property
    def issues(self):
        if getattr(self, "_issues", None) is None:
            s = getattr(self, "_s", None)
            if s is None:
                return []
            rows = list(s.scalars(select(Issue).where(Issue.crawl_id == self.id)))
            rows.sort(key=lambda i: (CATEGORY_ORDER.get(i.category, 9), -(i.priority or 0)))
            self._issues = rows
        return self._issues

    @issues.setter
    def issues(self, value):
        self._issues = list(value) if value is not None else None

    @property
    def causes(self):
        if getattr(self, "_causes", None) is None:
            s = getattr(self, "_s", None)
            if s is None:
                return []
            self._causes = list(s.scalars(select(RootCause).where(RootCause.crawl_id == self.id).order_by(RootCause.rank.desc(), RootCause.id)))
        return self._causes

    @causes.setter
    def causes(self, value):
        self._causes = list(value) if value is not None else None

    @property
    def psi(self):
        if getattr(self, "_psi", None) is None:
            s = getattr(self, "_s", None)
            if s is None:
                return []
            self._psi = [r.data for r in s.scalars(select(PsiResult).where(PsiResult.crawl_id == self.id).order_by(PsiResult.id))]
        return self._psi

    @psi.setter
    def psi(self, value):
        self._psi = list(value) if value is not None else None

    @property
    def sitemap(self):
        if getattr(self, "_sitemap", None) is None:
            s = getattr(self, "_s", None)
            if s is None:
                return set()
            self._sitemap = {u for (u,) in s.execute(select(SitemapUrl.url).where(SitemapUrl.crawl_id == self.id))}
        return self._sitemap

    @sitemap.setter
    def sitemap(self, value):
        self._sitemap = set(value) if value is not None else None

    # -- aggregate / capped-query access (P2-20). No helper here loads a
    #    full Page row set: counts are SQL aggregates, lists are LIMITed,
    #    and the column scans fetch one or two columns only. ----------------
    def _use_db(self) -> bool:
        """True when this object wraps a live session and no full page list
        was ever loaded into it. Fake ``__new__`` objects have no session,
        so they keep the old in-memory path."""
        return getattr(self, "_s", None) is not None and getattr(self, "_pages", None) is None

    def _page_where(self):
        return [Page.crawl_id == self.id, Page.source.in_(INTERNAL_PAGE_SOURCES)]

    def _html_where(self):
        return self._page_where() + [Page.status == 200,
                                     or_(Page.content_type.is_(None), Page.content_type.like("%html%"))]

    def _page_q(self):
        return select(Page).where(*self._page_where())

    def _count_pages(self, *extra, html: bool = False) -> int:
        where = self._html_where() if html else self._page_where()
        return self._s.scalar(select(func.count(Page.id)).where(*where, *extra)) or 0

    def _list_pages(self, *extra, html: bool = False, order_by=(), limit: int = 10):
        q = select(Page).where(*(self._html_where() if html else self._page_where()), *extra)
        return list(self._s.scalars(q.order_by(*(order_by or (Page.id,))).limit(limit)))

    def _html_columns(self, *cols):
        """(col, ...) tuples for HTML pages, id order: the h1 / schema / alt
        intents need one JSON column per page, not full Page rows."""
        return list(self._s.execute(select(*cols).where(*self._html_where()).order_by(Page.id)))

    def _page_columns(self, *cols):
        return list(self._s.execute(select(*cols).where(*self._page_where()).order_by(Page.id)))

    def _nap_images_scan(self):
        """One lightweight pass over the crawl: (url, status, content_type,
        nap, images) per page. The review digest needs NAP counters, hours
        claims and image totals, which live in JSON columns with no portable
        SQL aggregate; this fetches five columns, never a full Page row."""
        return list(self._s.execute(
            select(Page.url, Page.status, Page.content_type, Page.nap, Page.images)
            .where(*self._page_where()).order_by(Page.id)))

    def _ordered_rows(self, *cols, limit: int):
        """First ``limit`` HTML pages by id, homepage (the crawl's start
        URL) first — the same order pack_review_data builds its page_titles
        / stats_claims from. ``cols[0]`` must be the URL. One extra lookup
        only when the start page is not already among the first rows."""
        rows = list(self._s.execute(select(*cols).where(*self._html_where()).order_by(Page.id).limit(limit)))
        home_url = (self.site.start_url or "") if getattr(self, "site", None) else ""
        if home_url and not any((urlsplit(u).path or "/") == "/" for u, *_rest in rows):
            home = None
            for cand in (home_url, home_url.rstrip("/"), home_url.rstrip("/") + "/"):
                home = self._s.execute(select(*cols).where(*self._html_where(), Page.url == cand).limit(1)).first()
                if home is not None:
                    break
            if home is not None:
                rows = [home] + rows[:limit - 1]
        rows.sort(key=lambda r: 0 if (urlsplit(r[0]).path or "/") == "/" else 1)
        return rows

    def aggregate_counts(self, reasons_limit: int = 8) -> dict:
        """Crawl totals from SQL aggregates only; loads no Page rows."""
        s = self._s
        pw, hw = self._page_where(), self._html_where()
        codes = Counter()
        for status, n in s.execute(select(Page.status, func.count(Page.id)).where(*pw).group_by(Page.status)):
            codes[_code_class(status)] += n
        reasons = Counter()
        for reason, n in s.execute(
                select(Page.index_reason, func.count(Page.id))
                .where(*pw, Page.indexable.is_(False), Page.index_reason.is_not(None))
                .group_by(Page.index_reason).order_by(func.count(Page.id).desc(), func.min(Page.id)).limit(reasons_limit)):
            reasons[reason] = n
        return {
            "urls_crawled": s.scalar(select(func.count(Page.id)).where(*pw)) or 0,
            "html_pages_200": s.scalar(select(func.count(Page.id)).where(*hw)) or 0,
            "indexable": s.scalar(select(func.count(Page.id)).where(*pw, Page.indexable.is_(True))) or 0,
            "status_classes": dict(codes),
            "not_indexable_reasons": dict(reasons.most_common(reasons_limit)),
            "in_sitemap": s.scalar(select(func.count(SitemapUrl.id)).where(SitemapUrl.crawl_id == self.id)) or 0,
        }

    def _top_issues(self, limit: int):
        cat = case((Issue.category == "Critical", 0), (Issue.category == "Quick win", 1),
                   (Issue.category == "Strategic", 2), (Issue.category == "Nice to have", 3), else_=9)
        return list(self._s.scalars(select(Issue).where(Issue.crawl_id == self.id)
                                    .order_by(cat, func.coalesce(Issue.priority, 0).desc(), Issue.id).limit(limit)))

    def _count_issues(self) -> int:
        return self._s.scalar(select(func.count(Issue.id)).where(Issue.crawl_id == self.id)) or 0

    def _top_causes(self, limit: int):
        return list(self._s.scalars(select(RootCause).where(RootCause.crawl_id == self.id)
                                    .order_by(RootCause.rank.desc(), RootCause.id).limit(limit)))

    def _psi_data(self, limit: int):
        return [r.data for r in self._s.scalars(select(PsiResult).where(PsiResult.crawl_id == self.id)
                                                .order_by(PsiResult.id).limit(limit))]

    def _issue_by_key(self, key: str):
        return self._s.scalar(select(Issue).where(Issue.crawl_id == self.id, Issue.key == key).limit(1))

    def _dup_groups(self, column, limit_groups: int = 6, per_group: int = 4):
        """Duplicate (title | meta description) groups among indexable HTML
        pages. Returns (total_groups, [(key, size, [example pages])]) with
        groups largest first: the grouping and the sizes run in SQL, only
        the example pages of the largest groups are fetched, so a title
        shared by 20 pages still reports 20, not the 4 examples shown."""
        key = func.lower(func.trim(column))
        where = list(self._html_where()) + [Page.indexable.is_(True), key.is_not(None), key != ""]
        grouped = select(key, func.count()).where(*where).group_by(key).having(func.count() > 1)
        total_groups = self._s.scalar(select(func.count()).select_from(grouped.subquery())) or 0
        rows = self._s.execute(grouped.order_by(func.count().desc(), func.min(Page.id)).limit(limit_groups))
        groups = []
        for k, size in rows:
            pages = self._list_pages(key == k, Page.indexable.is_(True), html=True,
                                     order_by=(Page.id,), limit=per_group)
            if len(pages) > 1:
                groups.append((k, size, pages))
        return total_groups, groups

    def _in_sitemap(self, url: str) -> bool:
        return self._s.scalar(select(SitemapUrl.id).where(SitemapUrl.crawl_id == self.id, SitemapUrl.url == url).limit(1)) is not None

    def url_in_crawl(self, u: str) -> bool:
        """Grounding check for one URL/path: indexed lookups only, never a
        full page load (used by ai_review.validate_review)."""
        if not u:
            return False
        u = u.strip().rstrip(".,;:!?")
        if u.startswith(("http://", "https://")):
            cands = [u, u.rstrip("/"), u.rstrip("/") + "/"]
            row = self._s.execute(
                select(Page.id).where(Page.crawl_id == self.id, Page.source.in_(INTERNAL_PAGE_SOURCES),
                                      or_(Page.url.in_(cands), Page.final_url.in_(cands))).limit(1)).first()
            return row is not None
        if u.startswith("/"):
            want = urlsplit(u).path or "/"
            esc = want.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            # Match on a / boundary or the end of the URL, so "/p10" does not
            # also match "/p100/" (that cost 11 rows for one lookup).
            cond = or_(Page.url.like("%" + esc + "/%", escape="\\"),
                       Page.url.like("%" + esc, escape="\\"))
            for (url,) in self._s.execute(
                    select(Page.url).where(Page.crawl_id == self.id, Page.source.in_(INTERNAL_PAGE_SOURCES), cond)
                    .order_by(Page.id).limit(50)):
                if (urlsplit(url).path or "/").rstrip("/") == want.rstrip("/"):
                    return True
            return False
        return False

    @property
    def domain(self) -> str:
        return self.site.domain if self.site else ""

    def path(self, url: str) -> str:
        sp = urlsplit(url)
        return (sp.path or "/") + (f"?{sp.query}" if sp.query else "")

    def find_page(self, text: str) -> Page | None:
        """A URL or a /path mentioned in the question."""
        if self._use_db():
            return self._find_page_db(text)
        for m in re.finditer(r"https?://[^\s'\"<>)]+|(?<![\w.])/[\w\-./%?=&]*", text):
            frag = m.group(0).rstrip(".,;:!?")
            if frag in self.by_url:
                return self.by_url[frag]
            want = frag if frag.startswith("/") else self.path(frag)
            for p in self.pages:
                if self.path(p.url).rstrip("/") == want.rstrip("/"):
                    return p
        return None

    def _find_page_db(self, text: str) -> Page | None:
        """One indexed lookup per candidate URL/path; never scans the crawl."""
        for m in re.finditer(r"https?://[^\s'\"<>)]+|(?<![\w.])/[\w\-./%?=&]*", text):
            frag = m.group(0).rstrip(".,;:!?")
            for cand in (frag, frag.rstrip("/"), frag.rstrip("/") + "/"):
                row = self._s.scalar(self._page_q().where(Page.url == cand).limit(1))
                if row is not None:
                    return row
            want = frag if frag.startswith("/") else self.path(frag)
            want = want.rstrip("/") or "/"
            esc = want.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            # Match on a / boundary or the end of the URL, so "/p10" does not
            # also match "/p100/" (that cost 11 rows for one lookup).
            cond = or_(Page.url.like("%" + esc + "/%", escape="\\"),
                       Page.url.like("%" + esc, escape="\\"))
            for p in self._s.scalars(self._page_q().where(cond).order_by(Page.id).limit(50)):
                if self.path(p.url).rstrip("/") == want:
                    return p
        return None

    def digest(self) -> dict:
        """Compact, factual summary sent to the model. Lists are capped to keep the prompt small."""
        if self._use_db():
            return self._digest_db()
        codes = Counter(_code_class(p.status) for p in self.pages)
        stats = self.crawl.stats or {}
        return {
            "site": self.domain, "crawl_id": self.id, "status": self.crawl.status,
            "health_score": stats.get("health"),
            "urls_crawled": len(self.pages), "html_pages_200": len(self.html),
            "indexable": sum(1 for p in self.pages if p.indexable),
            "status_classes": dict(codes),
            "not_indexable_reasons": dict(Counter(p.index_reason for p in self.pages if not p.indexable and p.index_reason).most_common(8)),
            "in_sitemap": len(self.sitemap),
            "root_causes": [{"rank": n + 1, "title": c.title, "summary": c.summary, "pages_affected": c.pages_affected,
                             "confidence": c.confidence, "fix_steps": (c.fix_steps or [])[:4]} for n, c in enumerate(self.causes[:8])],
            "problems": [{"title": i.title, "category": i.category, "pages": len(i.pages or []), "confidence": i.confidence,
                          "fix": (i.fix or "")[:300], "example_urls": (i.pages or [])[:3]} for i in self.issues[:30]],
            "pagespeed": [{"url": r.get("url"), "strategy": r.get("strategy"), "lab_score": (r.get("lab") or {}).get("score"),
                           "lab_metrics": (r.get("lab") or {}).get("metrics"), "field_overall": (r.get("field") or {}).get("overall")} for r in self.psi[:6]],
        }

    def _digest_db(self) -> dict:
        """Same digest shape as digest(), from SQL aggregates + capped
        issue / cause / PSI lists. Loads no Page rows."""
        counts = self.aggregate_counts(reasons_limit=8)
        stats = self.crawl.stats or {}
        return {
            "site": self.domain, "crawl_id": self.id, "status": self.crawl.status,
            "health_score": stats.get("health"),
            "urls_crawled": counts["urls_crawled"], "html_pages_200": counts["html_pages_200"],
            "indexable": counts["indexable"],
            "status_classes": counts["status_classes"],
            "not_indexable_reasons": counts["not_indexable_reasons"],
            "in_sitemap": counts["in_sitemap"],
            "root_causes": [{"rank": n + 1, "title": c.title, "summary": c.summary, "pages_affected": c.pages_affected,
                             "confidence": c.confidence, "fix_steps": (c.fix_steps or [])[:4]} for n, c in enumerate(self._top_causes(8))],
            "problems": [{"title": i.title, "category": i.category, "pages": len(i.pages or []), "confidence": i.confidence,
                          "fix": (i.fix or "")[:300], "example_urls": (i.pages or [])[:3]} for i in self._top_issues(30)],
            "pagespeed": [{"url": r.get("url"), "strategy": r.get("strategy"), "lab_score": (r.get("lab") or {}).get("score"),
                           "lab_metrics": (r.get("lab") or {}).get("metrics"), "field_overall": (r.get("field") or {}).get("overall")} for r in self._psi_data(6)],
        }

    def page_facts(self, p: Page) -> dict:
        issues = [i.title for i in self.issues if p.url in (i.pages or [])]
        in_sitemap = self._in_sitemap(p.url) if self._use_db() else p.url in self.sitemap
        return {"url": p.url, "status": p.status, "indexable": p.indexable, "index_reason": p.index_reason, "title": p.title,
                "title_length": len(p.title or ""), "meta_description": p.meta_description, "h1": p.h1, "canonical": p.canonical,
                "depth": p.depth, "inlinks": p.inlinks, "words": p.word_count, "response_ms": p.response_ms,
                "schema": p.schema_types, "in_sitemap": in_sitemap, "problems": issues[:15]}


def _code_class(code: int | None) -> str:
    if not code:
        return "no response"
    return f"{code // 100}xx"


# ---------------------------------------------------------------- rule engine
def _urls(d: CrawlData, pages, limit=10, total=None) -> str:
    """List up to ``limit`` page paths, with an "and N more" note when the
    full list is longer. ``total`` is the full count when the caller only
    fetched the first ``limit`` rows (the lazy DB path); it defaults to the
    length of the list given, as the in-memory path does."""
    rows = [f"- `{d.path(p.url)}`" + (f" ({extra})" if (extra := _extra(p)) else "") for p in pages[:limit]]
    more = (len(pages) if total is None else total) - limit
    return "\n".join(rows) + (f"\n- and {more} more (full list in the URLs view or CSV export)" if more > 0 else "")


def _extra(p: Page) -> str:
    if p.status and 300 <= p.status < 400 and p.final_url:
        return f"{p.status} to {p.final_url}"
    return str(p.status) if p.status and p.status >= 400 else ""


def _scope(i: Issue) -> str:
    n = len(i.pages or [])
    return "site-wide" if n == 0 else f"{n} page{'s' if n != 1 else ''}"


def _issue_block(i: Issue, d: CrawlData) -> str:
    out = f"**{i.title}** ({i.category}, {_scope(i)}, confidence: {i.confidence})\n\n{i.detail}\n\n**Fix:** {i.fix}"
    if i.pages:
        out += "\n\nExamples:\n" + "\n".join(f"- `{d.path(u)}`" for u in i.pages[:5])
    return out


INTENTS = [
    ("help", r"^\s*(hi|hello|hey|salam|assalam|aoa|help|madad)\b|what can you|kya kar sakte"),
    # P2-10: a broken-image question must reach the img-broken issue, not the
    # ``broken`` (4xx pages) or ``alt`` (any "image") intents below, so this
    # sits first. ``alt`` is unchanged: "images without alt" still answers
    # about missing alt text.
    ("img_broken", r"broken.{0,20}images?|images?.{0,25}(broken|fails?|error|not load|don.t load|doesn.t load|won.t load|can.t load|missing|\b404\b)|fail.{0,10}to load"),
    ("broken", r"\b404\b|\b4xx\b|broken|not found|toot|tooti|dead link"),
    ("server", r"\b5\d\d\b|\b5xx\b|server error|timeout"),
    ("redirect", r"redirect|\b30[1278]\b|\b3xx\b"),
    ("missing_title", r"(missing|no|without|baghair|nahi).{0,20}title|title.{0,20}(missing|nahi|empty)"),
    ("dup_title", r"duplicate.{0,12}title|title.{0,12}(duplicate|same|ek jaise)"),
    ("missing_meta", r"(missing|no|without|nahi).{0,20}(meta|description)|(meta|description).{0,20}(missing|nahi|empty)"),
    ("dup_meta", r"duplicate.{0,12}(meta|description)"),
    ("h1", r"\bh1\b"),
    ("index", r"index|noindex|google.{0,15}(show|dikh)"),
    ("speed", r"slow|speed|fast|response time|ttfb|pagespeed|lcp|core web|load"),
    ("schema", r"schema|structured data|json-?ld|rich result"),
    ("alt", r"\balt\b|image"),
    ("sitemap", r"sitemap|orphan"),
    ("causes", r"root cause|cause|wajah|why|kyun|kyon|main (problem|issue)|bara masla|biggest"),
    ("plan", r"fix first|priority|prioriti|plan|start|pehle|kya karun|what should|next step|roadmap|quick win"),
    ("pdf", r"\bpdf\b|report"),
    # P2-10: contact / footer / NAP intents. They sit after ``pdf`` so "email
    # me the report" still offers the report instead of answering about
    # foreign emails, and before ``overview`` so "how is our phone number"
    # answers from the phone check, not the crawl summary. ``nap`` sits
    # before ``phone`` so "does our phone match Google" answers from the
    # listing comparison, and ``whatsapp`` before ``phone`` so "does our
    # WhatsApp match our phone" answers from the WhatsApp check.
    ("foreign_emails", r"e-?mails?\b"),
    ("nap", r"\bnap\b|google.{0,20}(listing|match|mismatch|profile|different)|match.{0,20}google|business profile|google business|\blisting\b|listed on google"),
    ("whatsapp", r"whatsapp|wa\.me"),
    ("phone", r"\bphone\b|telephone|\btel\b|mobile.{0,10}number|cell ?phone"),
    ("footer", r"\bfooters?\b|hidden.{0,15}(footer|content)|content.{0,15}hidden"),
    ("overview", r"summary|overview|health|score|kaisi|how (is|bad|good)|status of"),
]


NAP_KEYS = ("nap-name-mismatch", "nap-address-mismatch", "nap-phone-mismatch",
            "nap-hours-mismatch", "nap-website-mismatch")

# Intents answered from one of the newest checks' issues (P2-10). They are
# listed here so the generic named-issue shortcut in rule_answer does not
# answer first: the handlers below add the evidence rows (the broken image
# URLs, the foreign addresses, the site-vs-Google values) that _issue_block
# does not show.
_INTENT_ISSUE_HANDLERS = ("img_broken", "foreign_emails", "phone", "whatsapp", "footer", "nap")


def _issues_by_keys(d, keys):
    """Issues with one of ``keys``, in key order. One indexed lookup per key
    on the DB path; a scan of the small issue list on the local path."""
    if isinstance(d, CrawlData) and d._use_db():
        return [i for k in keys if (i := d._issue_by_key(k)) is not None]
    return [i for k in keys for i in d.issues if i.key == k]


def _evidence_rows(i, key):
    """Dict rows of one evidence table of an issue, or [] when it has none."""
    rows = (i.evidence or {}).get(key) or []
    return [r for r in rows if isinstance(r, dict)]


def _more_note(rows, shown=10):
    return f"\n- and {len(rows) - shown} more (full list in the issue evidence)" if len(rows) > shown else ""


def _union_pages(issues, limit=5):
    """Issue pages in order, de-duplicated: several issues often share a page."""
    seen = []
    for i in issues:
        for u in (i.pages or []):
            if u not in seen:
                seen.append(u)
    return seen[:limit]


def _answer_img_broken(d):
    found = _issues_by_keys(d, ("img-broken",))
    if not found:
        return "No broken images were found in this crawl.", []
    i = found[0]
    out = _issue_block(i, d)
    rows = _evidence_rows(i, "images")
    if rows:
        out += "\n\nBroken images:\n" + "\n".join(
            f"- `{r.get('Image')}` ({r.get('Problem')}, on {r.get('Pages') or 1} page{'s' if (r.get('Pages') or 1) != 1 else ''})"
            for r in rows[:10]) + _more_note(rows)
    return out, (i.pages or [])[:5]


def _answer_foreign_emails(d):
    found = _issues_by_keys(d, ("foreign-emails",))
    if not found:
        return "No email addresses from another domain were found in this crawl.", []
    i = found[0]
    out = _issue_block(i, d)
    rows = _evidence_rows(i, "emails")
    if rows:
        out += "\n\nForeign addresses:\n" + "\n".join(
            f"- `{r.get('Email')}` (domain {r.get('Domain')}, on {r.get('Pages') or 1} page{'s' if (r.get('Pages') or 1) != 1 else ''})"
            for r in rows[:10]) + _more_note(rows)
    return out, (i.pages or [])[:5]


def _answer_phone(d):
    # All three phone keys, not just phone-invalid: the "phone" intent
    # used to answer only the invalid-number issue, so a site whose only
    # phone finding was an area-code mismatch or multi-number routing
    # was told "No invalid phone numbers" and the real finding was
    # never mentioned. phone-invalid stays first and keeps its evidence
    # rows; the other two are appended as plain issue blocks, in the
    # _answer_footer pattern.
    found = _issues_by_keys(d, ("phone-invalid", "phone-area-code-city", "multi-number-routing"))
    if not found:
        return "No invalid phone numbers were found in this crawl.", []
    parts = []
    for i in found:
        block = _issue_block(i, d)
        if i.key == "phone-invalid":
            rows = _evidence_rows(i, "phones")
            if rows:
                block += "\n\nInvalid numbers:\n" + "\n".join(
                    f"- `{r.get('Number')}` ({r.get('Problem')}, on {r.get('Pages') or 1} page{'s' if (r.get('Pages') or 1) != 1 else ''}"
                    + (", in a tel: link" if r.get("In a tel: link") == "yes" else "") + ")"
                    for r in rows[:10]) + _more_note(rows)
        parts.append(block)
    return "\n\n".join(parts), _union_pages(found)


def _answer_whatsapp(d):
    found = _issues_by_keys(d, ("whatsapp-mismatch",))
    if not found:
        return ("No WhatsApp mismatch was found in this crawl. If the site has no WhatsApp button, "
                "there is nothing to compare."), []
    i = found[0]
    out = _issue_block(i, d)
    rows = _evidence_rows(i, "numbers")
    if rows:
        out += "\n\nWhatsApp numbers:\n" + "\n".join(
            f"- `{r.get('WhatsApp number')}`: {r.get('Problem')}. Main phone: {r.get('Main phone') or 'none found'}. Pages: {r.get('Pages') or 1}"
            for r in rows[:10]) + _more_note(rows)
    return out, (i.pages or [])[:5]


def _answer_footer(d, q):
    keys = ("duplicate-footer", "hidden-footer")
    if "hidden" in q:
        keys += ("hidden-content",)
    found = _issues_by_keys(d, keys)
    if not found:
        return "No duplicate or hidden footers were found in this crawl.", []
    return "\n\n".join(_issue_block(i, d) for i in found), _union_pages(found)


def _answer_nap(d):
    found = _issues_by_keys(d, NAP_KEYS)
    not_found = _issues_by_keys(d, ("nap-not-on-google",))
    if not found and not not_found:
        return ("No name, address, phone, hours or website mismatches against Google were found in this crawl. "
                "Note: the comparison only runs when a Google listing was fetched, so if no listing was found "
                "or no API key is set, nothing was compared.", [])
    parts = []
    for i in found:
        ev = i.evidence or {}
        lines = [f"**{i.title}** ({i.category}, confidence: {i.confidence})",
                 f"- Site: {ev.get('Site') or 'not shown on the site'}",
                 f"- Google: {ev.get('Google') or 'not shown on Google'}"]
        if ev.get("Matched business"):
            lines.append(f"- Matched business: {ev['Matched business']}")
        if ev.get("Other listings found"):
            lines.append(f"- Other listings found: {ev['Other listings found']}")
        lines.append(f"**Fix:** {i.fix}")
        parts.append("\n".join(lines))
    parts += [_issue_block(i, d) for i in not_found]
    return "\n\n".join(parts), _union_pages(found + not_found)


def rule_answer(d: CrawlData, question: str) -> tuple[str, list[str]]:
    """Answer one question from the crawl. With a live session the DB path
    below runs (aggregates + capped lookups, never a full page load); plain
    fake data keeps the old in-memory path, and both give the same answers."""
    if isinstance(d, CrawlData) and d._use_db():
        return _rule_answer_db(d, question)
    return _rule_answer_local(d, question)


def _rule_answer_local(d: CrawlData, question: str) -> tuple[str, list[str]]:
    q = question.lower()
    page = d.find_page(question)
    if page:
        f = d.page_facts(page)
        lines = [f"**`{d.path(page.url)}`**", "",
                 f"- Status: {f['status']}, {'indexable' if f['indexable'] else 'not indexable (' + (f['index_reason'] or 'unknown') + ')'}",
                 f"- Title: {f['title'] or 'missing'} ({f['title_length']} characters)",
                 f"- Meta description: {(f['meta_description'] or 'missing')[:160]}",
                 f"- H1: {' | '.join(f['h1'] or []) or 'missing'}",
                 f"- Canonical: {f['canonical'] or 'none'}",
                 f"- Click depth {f['depth']}, {f['inlinks']} internal links in, {f['words']} words, {f['response_ms']} ms",
                 f"- In sitemap: {'yes' if f['in_sitemap'] else 'no'}",
                 f"- Schema: {', '.join(t for t in (f['schema'] or []) if t != 'INVALID_JSON') or 'none'}"]
        lines += ["", f"**Problems on this URL ({len(f['problems'])}):**"] + ([f"- {t}" for t in f["problems"]] or ["- none found"])
        return "\n".join(lines), [page.url]

    # A problem named in the question ("explain duplicate title", "what is h2-repeated")
    words = {w for w in re.findall(r"[a-z0-9]{4,}", q)} - {"what", "this", "that", "with", "page", "pages", "explain", "about", "kya", "batao", "mean"}
    best, score = None, 0
    for i in d.issues:
        hit = len(words & set(re.findall(r"[a-z0-9]{4,}", (i.title + " " + i.key).lower())))
        if hit > score:
            best, score = i, hit
    intent = next((name for name, rx in INTENTS if re.search(rx, q)), None)
    if best and score >= 2 and intent not in ("plan", "causes", "overview", *_INTENT_ISSUE_HANDLERS):
        return _issue_block(best, d), (best.pages or [])[:5]

    html = d.html
    if intent == "help" or intent is None:
        head = "" if intent == "help" else "I could not match that question to the crawl data. "
        return (head + f"I answer from crawl #{d.id} of **{d.domain}**. Try:\n"
                "- What should I fix first?\n- What are the root causes?\n- Which pages return 404?\n- Pages with missing or duplicate titles\n"
                "- Which pages are not indexable and why?\n- Slowest pages\n- Tell me about /contact-us/\n"
                "- Broken images, foreign emails, invalid phone numbers, footers or Google listing mismatches\n"
                "\nWith an AI key set (`AI_API_KEY` in the tool's .env) I can also answer free-form questions."), []

    if intent == "overview":
        dg = d.digest()
        top = d.causes[0].title if d.causes else "none found"
        return (f"**{d.domain}**, crawl #{d.id}\n\n- Health score: {dg['health_score']}/100\n- URLs crawled: {dg['urls_crawled']}, "
                f"indexable: {dg['indexable']}\n- Status classes: " + ", ".join(f"{k} {v}" for k, v in sorted(dg["status_classes"].items())) +
                f"\n- Problems: {len(d.issues)}, root causes: {len(d.causes)}\n- Biggest root cause: {top}"), []

    if intent == "img_broken":
        return _answer_img_broken(d)
    if intent == "foreign_emails":
        return _answer_foreign_emails(d)
    if intent == "nap":
        return _answer_nap(d)
    if intent == "whatsapp":
        return _answer_whatsapp(d)
    if intent == "phone":
        return _answer_phone(d)
    if intent == "footer":
        return _answer_footer(d, q)

    if intent == "broken":
        rows = [p for p in d.pages if p.status and 400 <= p.status < 500]
        if not rows:
            return "No URL in this crawl returned a 4xx status.", []
        inl = {p.url: p.inlinks for p in rows}
        rows.sort(key=lambda p: -(inl.get(p.url) or 0))
        return f"**{len(rows)} URL{'s' if len(rows) != 1 else ''} returned 4xx** (most linked first):\n\n" + _urls(d, rows), [p.url for p in rows[:10]]
    if intent == "server":
        rows = [p for p in d.pages if not p.status or p.status >= 500]
        if not rows:
            return "No 5xx errors or timeouts in this crawl.", []
        return f"**{len(rows)} URLs returned 5xx or no response:**\n\n" + _urls(d, rows), [p.url for p in rows[:10]]
    if intent == "redirect":
        rows = [p for p in d.pages if p.status and 300 <= p.status < 400]
        if not rows:
            return "No redirects found in this crawl.", []
        linked = [p for p in rows if (p.inlinks or 0) > 0]
        note = f"\n\n{len(linked)} of them are still linked internally. Point those links straight at the final URL." if linked else ""
        return f"**{len(rows)} redirecting URLs:**\n\n" + _urls(d, rows) + note, [p.url for p in rows[:10]]
    if intent == "missing_title":
        rows = [p for p in html if not (p.title or "").strip()]
        return (f"**{len(rows)} HTML pages have no title.**\n\n" + _urls(d, rows)) if rows else "Every HTML page has a title.", [p.url for p in rows[:10]]
    if intent == "dup_title":
        groups = _dups(html, lambda p: (p.title or "").strip().lower())
        if not groups:
            return "No duplicate titles among indexable HTML pages.", []
        out = [f"**{len(groups)} titles are used on more than one page:**"]
        for t, ps in groups[:6]:
            out.append(f"\n\"{ps[0].title}\" on {len(ps)} pages:\n" + _urls(d, ps, 4))
        return "\n".join(out), [p.url for _, ps in groups[:3] for p in ps[:2]]
    if intent == "missing_meta":
        rows = [p for p in html if not (p.meta_description or "").strip()]
        return (f"**{len(rows)} HTML pages have no meta description.**\n\n" + _urls(d, rows)) if rows else "Every HTML page has a meta description.", [p.url for p in rows[:10]]
    if intent == "dup_meta":
        groups = _dups(html, lambda p: (p.meta_description or "").strip().lower())
        if not groups:
            return "No duplicate meta descriptions.", []
        return f"**{len(groups)} meta descriptions repeat across pages.** Largest group: {len(groups[0][1])} pages.\n\n" + _urls(d, groups[0][1], 6), [p.url for p in groups[0][1][:6]]
    if intent == "h1":
        none = [p for p in html if not p.h1]
        many = [p for p in html if len(p.h1 or []) > 1]
        out = f"- No H1: {len(none)} pages\n- More than one H1: {len(many)} pages"
        if none:
            out += "\n\nPages without H1:\n" + _urls(d, none, 8)
        return out, [p.url for p in none[:8]]
    if intent == "index":
        bad = [p for p in d.pages if not p.indexable]
        reasons = Counter(p.index_reason or "unknown" for p in bad)
        out = [f"**{len(d.pages) - len(bad)} of {len(d.pages)} URLs are indexable.**", "", "Not indexable, by reason:"]
        out += [f"- {r}: {n}" for r, n in reasons.most_common(8)]
        noidx = [p for p in bad if "noindex" in (p.index_reason or "").lower()]
        if noidx:
            out += ["", "Pages with noindex:", _urls(d, noidx, 8)]
        return "\n".join(out), [p.url for p in noidx[:8]]
    if intent == "speed":
        timed = sorted([p for p in html if p.response_ms is not None], key=lambda p: -p.response_ms)
        out = []
        if timed:
            med = sorted(p.response_ms for p in timed)[len(timed) // 2]
            out.append(f"Median server response: **{med} ms** over {len(timed)} pages. Slowest:")
            out += [f"- `{d.path(p.url)}` {p.response_ms} ms" for p in timed[:8]]
        if d.psi:
            out += ["", "PageSpeed Insights:"] + [f"- {r.get('url')} ({r.get('strategy')}): lab score {(r.get('lab') or {}).get('score', 'n/a')}, field data {(r.get('field') or {}).get('overall') or 'not available'}" for r in d.psi[:6]]
        else:
            out += ["", "No PageSpeed data in this crawl. Add `PSI_API_KEY` for Core Web Vitals; server response time alone does not measure page load."]
        return "\n".join(out), [p.url for p in timed[:8]]
    if intent == "schema":
        none = [p for p in html if not [t for t in (p.schema_types or []) if t != "INVALID_JSON"]]
        broken = [p for p in html if "INVALID_JSON" in (p.schema_types or [])]
        types = Counter(t for p in html for t in (p.schema_types or []) if t != "INVALID_JSON")
        out = f"- Types found: {', '.join(f'{t} ({n})' for t, n in types.most_common(8)) or 'none'}\n- Pages without schema: {len(none)}\n- Pages with invalid JSON-LD: {len(broken)}"
        if broken:
            out += "\n\n" + _urls(d, broken, 6)
        return out, [p.url for p in broken[:6]]
    if intent == "alt":
        rows = [(p, sum(1 for i in (p.images or []) if i.get("alt") is None)) for p in html]
        rows = sorted([r for r in rows if r[1]], key=lambda r: -r[1])
        if not rows:
            return "Every image found has an alt attribute (empty alt on decorative images is fine).", []
        return (f"**{sum(n for _, n in rows)} images on {len(rows)} pages have no alt attribute.**\n\n" +
                "\n".join(f"- `{d.path(p.url)}` {n} images" for p, n in rows[:10])), [p.url for p, _ in rows[:10]]
    if intent == "sitemap":
        crawled = {p.url for p in d.pages if p.source == "crawl"}
        orphan = sorted(d.sitemap - crawled)
        missing = [p for p in html if p.indexable and p.url not in d.sitemap]
        out = f"- URLs in sitemaps: {len(d.sitemap)}\n- In sitemap but not linked from the site (orphans): {len(orphan)}\n- Indexable pages missing from the sitemap: {len(missing)}"
        if orphan:
            out += "\n\nOrphans:\n" + "\n".join(f"- `{d.path(u)}`" for u in orphan[:8])
        return out, orphan[:8]
    if intent == "causes":
        if not d.causes:
            return "No root causes were found for this crawl.", []
        out = [f"**Top root causes for {d.domain}** (ranked by impact, pages affected and effort):"]
        for n, c in enumerate(d.causes[:3], 1):
            steps = "\n".join(f"   {k}. {s}" for k, s in enumerate((c.fix_steps or [])[:3], 1))
            out.append(f"\n{n}. **{c.title}** ({c.pages_affected} pages, confidence: {c.confidence})\n   {c.summary}\n{steps}")
        if len(d.causes) > 3:
            out.append(f"\n{len(d.causes) - 3} more in the Root causes view.")
        return "\n".join(out), []
    if intent == "plan":
        first = [i for i in d.issues if i.category in ("Critical", "Quick win")][:6] or d.issues[:6]
        if not first:
            return "No problems were found in this crawl.", []
        out = ["**Fix in this order** (critical first, then quick wins with the most pages):"]
        out += [f"{n}. **{i.title}** ({i.category}, {_scope(i)}). {(i.fix or '').split('. ')[0].rstrip('.')}." for n, i in enumerate(first, 1)]
        if d.causes:
            out.append(f"\nSeveral of these share one cause: **{d.causes[0].title}**. Fixing that clears {d.causes[0].pages_affected} pages at once.")
        return "\n".join(out), []
    if intent == "pdf":
        return ("Two reports are available for this crawl:\n- **PDF**: the audit report with root causes, evidence and appendix.\n"
                "- **Designed PDF**: PDF Studio layout with cover, charts and your branding.\n\nUse the buttons under this answer."), []
    return "I could not match that question to the crawl data.", []


def _lite(url: str, status: int | None = 200):
    """A Page-shaped row for _urls(), built from a column scan (url only)."""
    return SimpleNamespace(url=url, status=status, final_url=None, inlinks=0)


def _rule_answer_db(d: CrawlData, question: str) -> tuple[str, list[str]]:
    """Same answers as _rule_answer_local, from aggregates + capped queries.

    Per-intent Page-row budget (a 5,000-page crawl still answers each of
    these with a handful of rows): broken / server / redirect / missing
    title / missing meta / index-noindex / speed-top-8 fetch at most 10
    Page rows; duplicate groups fetch at most 6 groups x 4-6 example pages;
    h1 / schema / alt scan one or two columns (url + one JSON column) and
    materialise no Page rows; sitemap scans url strings only; overview /
    causes / plan / pdf / help / named-issue read the small issue and cause
    tables plus the aggregate digest. img_broken / foreign_emails / nap /
    whatsapp / phone / footer read the small issue table only (one indexed
    lookup per key, no Page rows). ``find_page`` is one indexed lookup
    per candidate URL/path."""
    q = question.lower()
    page = d.find_page(question)
    if page:
        f = d.page_facts(page)
        lines = [f"**`{d.path(page.url)}`**", "",
                 f"- Status: {f['status']}, {'indexable' if f['indexable'] else 'not indexable (' + (f['index_reason'] or 'unknown') + ')'}",
                 f"- Title: {f['title'] or 'missing'} ({f['title_length']} characters)",
                 f"- Meta description: {(f['meta_description'] or 'missing')[:160]}",
                 f"- H1: {' | '.join(f['h1'] or []) or 'missing'}",
                 f"- Canonical: {f['canonical'] or 'none'}",
                 f"- Click depth {f['depth']}, {f['inlinks']} internal links in, {f['words']} words, {f['response_ms']} ms",
                 f"- In sitemap: {'yes' if f['in_sitemap'] else 'no'}",
                 f"- Schema: {', '.join(t for t in (f['schema'] or []) if t != 'INVALID_JSON') or 'none'}"]
        lines += ["", f"**Problems on this URL ({len(f['problems'])}):**"] + ([f"- {t}" for t in f["problems"]] or ["- none found"])
        return "\n".join(lines), [page.url]

    # A problem named in the question ("explain duplicate title", "what is h2-repeated")
    words = {w for w in re.findall(r"[a-z0-9]{4,}", q)} - {"what", "this", "that", "with", "page", "pages", "explain", "about", "kya", "batao", "mean"}
    best, score = None, 0
    for i in d.issues:
        hit = len(words & set(re.findall(r"[a-z0-9]{4,}", (i.title + " " + i.key).lower())))
        if hit > score:
            best, score = i, hit
    intent = next((name for name, rx in INTENTS if re.search(rx, q)), None)
    if best and score >= 2 and intent not in ("plan", "causes", "overview", *_INTENT_ISSUE_HANDLERS):
        return _issue_block(best, d), (best.pages or [])[:5]

    if intent == "help" or intent is None:
        head = "" if intent == "help" else "I could not match that question to the crawl data. "
        return (head + f"I answer from crawl #{d.id} of **{d.domain}**. Try:\n"
                "- What should I fix first?\n- What are the root causes?\n- Which pages return 404?\n- Pages with missing or duplicate titles\n"
                "- Which pages are not indexable and why?\n- Slowest pages\n- Tell me about /contact-us/\n"
                "- Broken images, foreign emails, invalid phone numbers, footers or Google listing mismatches\n"
                "\nWith an AI key set (`AI_API_KEY` in the tool's .env) I can also answer free-form questions."), []

    if intent == "overview":
        dg = d.digest()
        top = d.causes[0].title if d.causes else "none found"
        return (f"**{d.domain}**, crawl #{d.id}\n\n- Health score: {dg['health_score']}/100\n- URLs crawled: {dg['urls_crawled']}, "
                f"indexable: {dg['indexable']}\n- Status classes: " + ", ".join(f"{k} {v}" for k, v in sorted(dg["status_classes"].items())) +
                f"\n- Problems: {len(d.issues)}, root causes: {len(d.causes)}\n- Biggest root cause: {top}"), []

    if intent == "img_broken":
        return _answer_img_broken(d)
    if intent == "foreign_emails":
        return _answer_foreign_emails(d)
    if intent == "nap":
        return _answer_nap(d)
    if intent == "whatsapp":
        return _answer_whatsapp(d)
    if intent == "phone":
        return _answer_phone(d)
    if intent == "footer":
        return _answer_footer(d, q)

    if intent == "broken":
        n = d._count_pages(Page.status >= 400, Page.status < 500)
        if not n:
            return "No URL in this crawl returned a 4xx status.", []
        rows = d._list_pages(Page.status >= 400, Page.status < 500,
                             order_by=(func.coalesce(Page.inlinks, 0).desc(), Page.id), limit=10)
        return f"**{n} URL{'s' if n != 1 else ''} returned 4xx** (most linked first):\n\n" + _urls(d, rows, total=n), [p.url for p in rows]
    if intent == "server":
        bad = or_(Page.status.is_(None), Page.status == 0, Page.status >= 500)
        n = d._count_pages(bad)
        if not n:
            return "No 5xx errors or timeouts in this crawl.", []
        rows = d._list_pages(bad, limit=10)
        return f"**{n} URLs returned 5xx or no response:**\n\n" + _urls(d, rows, total=n), [p.url for p in rows]
    if intent == "redirect":
        redir = (Page.status >= 300, Page.status < 400)
        n = d._count_pages(*redir)
        if not n:
            return "No redirects found in this crawl.", []
        rows = d._list_pages(*redir, limit=10)
        linked = d._count_pages(*redir, Page.inlinks > 0)
        note = f"\n\n{linked} of them are still linked internally. Point those links straight at the final URL." if linked else ""
        return f"**{n} redirecting URLs:**\n\n" + _urls(d, rows, total=n) + note, [p.url for p in rows]
    if intent == "missing_title":
        cond = or_(Page.title.is_(None), func.trim(Page.title) == "")
        n = d._count_pages(cond, html=True)
        rows = d._list_pages(cond, html=True, limit=10)
        return (f"**{n} HTML pages have no title.**\n\n" + _urls(d, rows, total=n)) if rows else "Every HTML page has a title.", [p.url for p in rows]
    if intent == "dup_title":
        total, groups = d._dup_groups(Page.title, limit_groups=6, per_group=4)
        if not groups:
            return "No duplicate titles among indexable HTML pages.", []
        out = [f"**{total} titles are used on more than one page:**"]
        for t, size, ps in groups[:6]:
            out.append(f"\n\"{ps[0].title}\" on {size} pages:\n" + _urls(d, ps, 4, total=size))
        return "\n".join(out), [p.url for _, _, ps in groups[:3] for p in ps[:2]]
    if intent == "missing_meta":
        cond = or_(Page.meta_description.is_(None), func.trim(Page.meta_description) == "")
        n = d._count_pages(cond, html=True)
        rows = d._list_pages(cond, html=True, limit=10)
        return (f"**{n} HTML pages have no meta description.**\n\n" + _urls(d, rows, total=n)) if rows else "Every HTML page has a meta description.", [p.url for p in rows]
    if intent == "dup_meta":
        total, groups = d._dup_groups(Page.meta_description, limit_groups=1, per_group=6)
        if not groups:
            return "No duplicate meta descriptions.", []
        return f"**{total} meta descriptions repeat across pages.** Largest group: {groups[0][1]} pages.\n\n" + _urls(d, groups[0][2], 6, total=groups[0][1]), [p.url for p in groups[0][2][:6]]
    if intent == "h1":
        scan = d._html_columns(Page.url, Page.h1)
        none = [_lite(u) for u, h in scan if not h]
        many = [_lite(u) for u, h in scan if len(h or []) > 1]
        out = f"- No H1: {len(none)} pages\n- More than one H1: {len(many)} pages"
        if none:
            out += "\n\nPages without H1:\n" + _urls(d, none, 8)
        return out, [p.url for p in none[:8]]
    if intent == "index":
        counts = d.aggregate_counts(reasons_limit=8)
        total, indexable = counts["urls_crawled"], counts["indexable"]
        bad = total - indexable
        reasons = counts["not_indexable_reasons"]
        out = [f"**{indexable} of {total} URLs are indexable.**", "", "Not indexable, by reason:"]
        out += [f"- {r}: {n}" for r, n in sorted(reasons.items(), key=lambda kv: -kv[1])[:8]]
        noidx_total = d._count_pages(func.lower(Page.index_reason).like("%noindex%"), Page.indexable.is_(False))
        noidx = d._list_pages(func.lower(Page.index_reason).like("%noindex%"), Page.indexable.is_(False), limit=8)
        if noidx:
            out += ["", "Pages with noindex:", _urls(d, noidx, 8, total=noidx_total)]
        return "\n".join(out), [p.url for p in noidx[:8]]
    if intent == "speed":
        timed = d._list_pages(Page.response_ms.is_not(None), html=True,
                              order_by=(Page.response_ms.desc(), Page.id), limit=8)
        ms_vals = sorted(ms for (ms,) in d._html_columns(Page.response_ms) if ms is not None)
        out = []
        if timed:
            med = ms_vals[len(ms_vals) // 2]
            out.append(f"Median server response: **{med} ms** over {len(ms_vals)} pages. Slowest:")
            out += [f"- `{d.path(p.url)}` {p.response_ms} ms" for p in timed[:8]]
        if d.psi:
            out += ["", "PageSpeed Insights:"] + [f"- {r.get('url')} ({r.get('strategy')}): lab score {(r.get('lab') or {}).get('score', 'n/a')}, field data {(r.get('field') or {}).get('overall') or 'not available'}" for r in d.psi[:6]]
        else:
            out += ["", "No PageSpeed data in this crawl. Add `PSI_API_KEY` for Core Web Vitals; server response time alone does not measure page load."]
        return "\n".join(out), [p.url for p in timed[:8]]
    if intent == "schema":
        scan = d._html_columns(Page.url, Page.schema_types)
        none = [_lite(u) for u, t in scan if not [x for x in (t or []) if x != "INVALID_JSON"]]
        broken = [_lite(u) for u, t in scan if "INVALID_JSON" in (t or [])]
        types = Counter(t for _, t in scan for t in (t or []) if t != "INVALID_JSON")
        out = f"- Types found: {', '.join(f'{t} ({n})' for t, n in types.most_common(8)) or 'none'}\n- Pages without schema: {len(none)}\n- Pages with invalid JSON-LD: {len(broken)}"
        if broken:
            out += "\n\n" + _urls(d, broken, 6)
        return out, [p.url for p in broken[:6]]
    if intent == "alt":
        scan = d._html_columns(Page.url, Page.images)
        rows = sorted([(_lite(u), sum(1 for i in (imgs or []) if i.get("alt") is None))
                       for u, imgs in scan if any(i.get("alt") is None for i in (imgs or []))],
                      key=lambda r: -r[1])
        if not rows:
            return "Every image found has an alt attribute (empty alt on decorative images is fine).", []
        return (f"**{sum(n for _, n in rows)} images on {len(rows)} pages have no alt attribute.**\n\n" +
                "\n".join(f"- `{d.path(p.url)}` {n} images" for p, n in rows[:10])), [p.url for p, _ in rows[:10]]
    if intent == "sitemap":
        sm = d.sitemap
        crawled = {u for u, src in d._page_columns(Page.url, Page.source) if src == "crawl"}
        orphan = sorted(sm - crawled)
        missing = [u for u, idx in d._html_columns(Page.url, Page.indexable) if idx and u not in sm]
        out = f"- URLs in sitemaps: {len(sm)}\n- In sitemap but not linked from the site (orphans): {len(orphan)}\n- Indexable pages missing from the sitemap: {len(missing)}"
        if orphan:
            out += "\n\nOrphans:\n" + "\n".join(f"- `{d.path(u)}`" for u in orphan[:8])
        return out, orphan[:8]
    if intent == "causes":
        if not d.causes:
            return "No root causes were found for this crawl.", []
        out = [f"**Top root causes for {d.domain}** (ranked by impact, pages affected and effort):"]
        for n, c in enumerate(d.causes[:3], 1):
            steps = "\n".join(f"   {k}. {s}" for k, s in enumerate((c.fix_steps or [])[:3], 1))
            out.append(f"\n{n}. **{c.title}** ({c.pages_affected} pages, confidence: {c.confidence})\n   {c.summary}\n{steps}")
        if len(d.causes) > 3:
            out.append(f"\n{len(d.causes) - 3} more in the Root causes view.")
        return "\n".join(out), []
    if intent == "plan":
        first = [i for i in d.issues if i.category in ("Critical", "Quick win")][:6] or d.issues[:6]
        if not first:
            return "No problems were found in this crawl.", []
        out = ["**Fix in this order** (critical first, then quick wins with the most pages):"]
        out += [f"{n}. **{i.title}** ({i.category}, {_scope(i)}). {(i.fix or '').split('. ')[0].rstrip('.')}." for n, i in enumerate(first, 1)]
        if d.causes:
            out.append(f"\nSeveral of these share one cause: **{d.causes[0].title}**. Fixing that clears {d.causes[0].pages_affected} pages at once.")
        return "\n".join(out), []
    if intent == "pdf":
        return ("Two reports are available for this crawl:\n- **PDF**: the audit report with root causes, evidence and appendix.\n"
                "- **Designed PDF**: PDF Studio layout with cover, charts and your branding.\n\nUse the buttons under this answer."), []
    return "I could not match that question to the crawl data.", []


def _dups(pages, key):
    groups: dict[str, list] = {}
    for p in pages:
        if p.indexable and (k := key(p)):
            groups.setdefault(k, []).append(p)
    return sorted([(k, ps) for k, ps in groups.items() if len(ps) > 1], key=lambda g: -len(g[1]))


# ---------------------------------------------------------------- digest packing
# The chat digest sent to the model is capped at CHAT_DIGEST_BUDGET characters.
# Same rule as api.ai_review.packed_json (P2-17): whole list entries are
# dropped — lowest-priority problems first — never a mid-string slice, and a
# ``truncation`` note inside the digest records what was omitted, so the JSON
# always parses and the model knows the lists are not the whole crawl.
# (The helpers mirror ai_review's rather than importing them: ai_review
# imports from this module, so importing back would be circular.)
CHAT_DIGEST_BUDGET = 60000  # characters of packed chat digest JSON sent to the model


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


def _json_len(data: dict) -> int:
    return len(json.dumps(data, default=str))


# Capped lists the budget trim may drop whole entries from, in trim order:
# the least-valuable tail first. Root causes go last: only eight, and they
# carry the most condensed value. Problems are trimmed separately (see
# _trim_chat_digest) because they are priority-sorted and go first.
_CHAT_TRIM_ORDER = ("pagespeed", "root_causes")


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


def _trim_chat_digest(data: dict, dropped: dict, budget: int) -> None:
    """Drop whole list entries until the packed JSON fits the budget.

    Lowest-priority problems first (the list is priority-sorted, so from the
    end), keeping at least eight while the other lists still have entries to
    give; then the tail of the other capped lists; then the remaining
    problems. The JSON is never sliced, so it always parses. ``dropped``
    counts, per list, how many entries were removed."""
    while len(data.get("problems") or []) > 8 and _json_len(data) > budget:
        data["problems"].pop()
        dropped["problems"] = dropped.get("problems", 0) + 1
    for key in _CHAT_TRIM_ORDER:
        while data.get(key) and _json_len(data) > budget:
            data[key].pop()
            dropped[key] = dropped.get(key, 0) + 1
    while data.get("problems") and _json_len(data) > budget:
        data["problems"].pop()
        dropped["problems"] = dropped.get("problems", 0) + 1
    while _json_len(data) > budget and _shrink_strings(data):
        pass


def _attach_chat_truncation_note(data: dict, d, dropped: dict, budget: int) -> None:
    """Record, inside the digest itself, what was omitted so the model knows
    the chat digest shown is incomplete instead of assuming the lists are the
    whole crawl. The problem count is the full accounting (the 30-problem cap
    plus the budget trim); the other lists count only what the budget trim
    removed beyond their normal "top N" caps."""
    total_problems = len(getattr(d, "issues", None) or [])
    dropped_problems = total_problems - len(data.get("problems") or [])
    parts = []
    if dropped_problems:
        parts.append(f"{dropped_problems} of {total_problems} problems")
    for key in _CHAT_TRIM_ORDER:
        if dropped.get(key):
            parts.append(f"{dropped[key]} {key.replace('_', ' ')}")
    omitted = ", ".join(parts) if parts else "some items"
    data["truncation"] = {
        "dropped_problems": dropped_problems,
        "dropped_lists": {k: v for k, v in dropped.items() if k != "problems" and v},
        "note": (f"Chat digest truncated to fit the {budget}-character budget; omitted "
                 f"({omitted}). Lowest-priority items were dropped first. Counts in this "
                 f"digest are totals for the whole crawl; the lists show only the "
                 f"highest-priority items, so do not treat them as the complete audit."),
    }


def packed_chat_json(d, page=None, budget: int = CHAT_DIGEST_BUDGET) -> str:
    """Pack the chat digest to fit ``budget`` chars, dropping whole list
    entries — never slicing the string, so the JSON always parses and no
    title, fix, or URL is ever cut mid-word or mid-URL.

    Lowest-priority problems go first, then the tail of the other capped
    lists. When anything is dropped, a ``truncation`` note is added to the
    digest itself (dropped counts + a plain-language warning) so the model
    knows data was omitted. The note costs characters too, so the digest is
    re-trimmed after it is attached until it fits."""
    data = d.digest()
    if page is not None:
        data["page_asked_about"] = d.page_facts(page)
    if _json_len(data) <= budget:
        return json.dumps(data, default=str)
    dropped: dict[str, int] = {}
    _trim_chat_digest(data, dropped, budget)
    for _ in range(50):  # attach the note, re-trim if it pushed the digest over
        _attach_chat_truncation_note(data, d, dropped, budget)
        if _json_len(data) <= budget:
            return json.dumps(data, default=str)
        before = _json_len(data)
        _trim_chat_digest(data, dropped, budget)
        if _json_len(data) >= before and not _shrink_strings(data):
            break
    # Absolute last resort: a short fixed note, then shrink strings to fit.
    data["truncation"] = {"dropped_problems": len(getattr(d, "issues", None) or []) - len(data.get("problems") or []),
                          "dropped_lists": {k: v for k, v in dropped.items() if k != "problems" and v},
                          "note": "Chat digest truncated to fit the budget; some lower-priority items were omitted."}
    while _json_len(data) > budget and _shrink_strings(data):
        pass
    return json.dumps(data, default=str)


# ---------------------------------------------------------------- LLM path
SYSTEM = """You are the analysis assistant inside a website audit tool. You answer questions about ONE crawl of {site}.
Rules:
- Use ONLY the DATA below. If the answer is not in the data, say it is not in this crawl and suggest which view or setting would show it. Never invent numbers, URLs, rankings, traffic or causes.
- If the DATA carries a "truncation" note, some lower-priority items were omitted to fit the budget: never claim the listed items are the whole audit, and say coverage is partial if you mention it.
- Quote figures exactly as given and name example URLs (as paths) so the reader can check them.
- Confidence labels in the data (Confirmed, Likely, Possible) must be kept; do not upgrade them.
- Be direct and practical, like a senior technical SEO talking to a developer. Use short paragraphs or lists. Markdown is fine.
- Reply in the user's language. If they write Roman Urdu, reply in Roman Urdu.
- Do not use em dashes or en dashes.

DATA (JSON):
{data}"""


def ai_configured() -> bool:
    return bool(str(eff.ai_api_key or "").strip())


def default_model_for(url: str) -> str:
    return "gemini-3.6-flash" if "generativelanguage.googleapis.com" in (url or "") else "gpt-4o-mini"


def ai_model() -> str:
    model = str(eff.ai_api_model or "").strip()
    return model or default_model_for(str(eff.ai_api_url or ""))


# ---------------------------------------------------------------- one-line statements
# A "one-line statement" request in English or Roman Urdu. "statement" alone is NOT
# enough — it must ask for one line / one sentence, otherwise normal questions that
# happen to mention a statement would be squeezed into a sentence.
STATEMENT_PATTERNS = [
    r"\bone[- ]line\b",
    r"\bsingle[- ]line\b",
    r"\bone[- ]sentence\b",
    r"\bsingle[- ]sentence\b",
    r"\bone[- ]liner\b",
    r"\b(aik|ik|ek)\s+line\b",
    r"\b(aik|ik|ek)\s+sentence\b",
]

STATEMENT_RULE = """ONE-LINE STATEMENT: the user asked for a one-line statement. Read the DATA, think about what matters most, and answer in EXACTLY ONE sentence, in your own words. Do NOT paste or quote any fragment of the DATA: no JSON, no key:value pairs, no tables, no lists, no bullet points, no headings. One sentence only, ending with a single full stop."""

STATEMENT_RETRY = "That was not one sentence. Answer again in exactly one sentence, in your own words, without quoting any part of the data."


def is_statement_request(question: str) -> bool:
    """True when the user asks for a one-line statement, in English or Roman Urdu."""
    q = (question or "").lower()
    return any(re.search(rx, q) for rx in STATEMENT_PATTERNS)


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_KEY_VALUE_LINE = re.compile(r"^[\w][\w .()/-]{0,30}:\s+\S", re.M)


def looks_like_data_dump(text: str) -> bool:
    """True when the text is a pasted chunk of raw data, not a sentence."""
    t = _collapse(text)
    if not t:
        return True
    if t.startswith(("{", "[")):
        return True
    if "```" in t:
        return True
    if re.search(r'"[a-zA-Z_][a-zA-Z0-9_ ]*"\s*:', t):  # "key": JSON fragment
        return True
    if t.count("|") >= 2:  # markdown table row
        return True
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    kv = sum(1 for ln in lines if _KEY_VALUE_LINE.match(ln.strip()))
    if len(lines) >= 2 and kv >= 2:
        return True
    return False


def _sentence_parts(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", _collapse(text)) if p.strip()]


def classify_statement(text: str) -> tuple[str, str | None]:
    """Classify a reply in statement mode: ("ok", sentence) for exactly one sentence,
    ("multi", first sentence) for prose with more than one, ("dump", None) for a raw
    data dump or an empty reply."""
    t = _collapse(text)
    if not t or looks_like_data_dump(t):
        return "dump", None
    parts = _sentence_parts(t)
    if len(parts) == 1:
        return "ok", parts[0]
    return "multi", parts[0]


def enforce_one_sentence(text: str) -> str | None:
    """Return the reply as exactly one sentence, or None when it is a raw data dump.
    A multi-sentence prose reply is reduced to its first sentence."""
    status, first = classify_statement(text)
    return first if status in ("ok", "multi") else None


def rule_one_line(d: CrawlData) -> str:
    """Deterministic one-sentence summary of the crawl, used when the model cannot
    produce one (data dump even after a retry, or the AI call failed)."""
    dg = d.digest()
    health = dg.get("health_score")
    n = len(d.issues)
    top = ""
    if d.causes:
        top = d.causes[0].title or ""
    elif d.issues:
        top = d.issues[0].title or ""
    top = re.split(r"[.!?]\s", _collapse(top))[0].strip().rstrip(".!?")
    if not d.issues and not d.causes:
        return f"{d.domain} looks healthy in this crawl: no problems were found."
    score = f"a health score of {health}/100, " if health is not None else ""
    main = f"{d.domain} has {score}{n} problem{'s' if n != 1 else ''} across {dg.get('urls_crawled')} pages"
    if top:
        main += f", and the biggest issue is {top}"
    return main + "."


# Model-call budgets (P3-06). One call may take up to 45 s; the
# statement-mode retry shares a 60 s total budget with the first call, so
# one chat request never spends more than 60 s waiting on the model
# (45 + 45 = 90 before). A retry is skipped when under 5 s of the budget
# is left: the deterministic one-liner is a better answer than a call
# that is about to time out.
MODEL_CALL_TIMEOUT = 45
MODEL_CONNECT_TIMEOUT = 10
CHAT_TOTAL_TIMEOUT = 60
MIN_RETRY_TIMEOUT = 5


def _retry_timeout(elapsed: float) -> float | None:
    """Seconds left for the statement-mode retry under the total chat
    budget, or None when too little is left to be worth a call."""
    left = CHAT_TOTAL_TIMEOUT - elapsed
    return min(MODEL_CALL_TIMEOUT, left) if left >= MIN_RETRY_TIMEOUT else None


log = logging.getLogger("wat.chat")

# Why the last model call in this thread failed, so the chat reply can tell the
# user the real reason (bad key, wrong model, quota) instead of a bare
# "AI call failed". Sync FastAPI endpoints run each request in one worker
# thread, so a thread-local keeps concurrent requests apart.
_ai_state = threading.local()


def last_ai_error() -> str | None:
    return getattr(_ai_state, "error", None)


def _provider_message(r) -> str:
    """Short provider error text from a failed response, never the key."""
    try:
        data = r.json()
        err = data[0] if isinstance(data, list) and data else data
        err = err.get("error", err) if isinstance(err, dict) else err
        msg = err.get("message") if isinstance(err, dict) else str(err)
    except Exception:  # noqa: BLE001
        msg = r.text
    msg = _collapse(str(msg or ""))
    key = str(eff.ai_api_key or "")
    if len(key) >= 8:  # real keys are long; masking a 1-letter test key would mangle words
        msg = msg.replace(key, "***")
    return msg[:200]


def _describe_ai_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        msg = _provider_message(exc.response)
        hint = {
            400: "the request was rejected, check AI_API_MODEL and AI_API_URL",
            401: "the AI key was rejected, check AI_API_KEY",
            403: "the AI key has no access to this model or API, check AI_API_KEY",
            404: f"model '{ai_model()}' or the AI_API_URL path was not found",
            429: "rate limit or quota reached on the AI account, try again later",
        }.get(code, "the AI provider returned an error" if code < 500 else "the AI provider is having problems")
        return f"{hint} (HTTP {code}{': ' + msg if msg else ''})"
    if isinstance(exc, httpx.TimeoutException):
        return "the AI provider did not answer in time"
    if isinstance(exc, httpx.ConnectError):
        return "could not connect to AI_API_URL"
    if isinstance(exc, (KeyError, IndexError, TypeError, ValueError)):
        return "the AI provider sent a reply in an unexpected format"
    return f"{type(exc).__name__}"


def _call_model_raw(url: str, body: dict, post=None, timeout: float = MODEL_CALL_TIMEOUT, key: str | None = None) -> dict | None:
    """One model call. Returns the assistant message dict, or None on any
    failure. The reason is logged and kept for last_ai_error(); the HTTP
    status of a rejected request is kept in _ai_state.status.

    ``timeout`` bounds the read (the model generating); the connect phase
    is capped at 10 s, because a scalar httpx timeout applies the same
    value to every phase, so a slow connect could otherwise eat the whole
    budget before the model even starts answering."""
    _ai_state.error = None
    _ai_state.status = None
    try:
        if post is None:
            r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {key or eff.ai_api_key}"},
                           timeout=httpx.Timeout(timeout, connect=MODEL_CONNECT_TIMEOUT))
            r.raise_for_status()
            payload = r.json()
        else:
            payload = post(url, body)
        msg = payload["choices"][0]["message"]
        if not isinstance(msg, dict):
            raise TypeError("message is not an object")
        return msg
    except Exception as exc:  # noqa: BLE001  any provider failure falls back to the rule engine
        if isinstance(exc, httpx.HTTPStatusError):
            _ai_state.status = exc.response.status_code
        _ai_state.error = _describe_ai_error(exc)
        log.warning("AI chat call to %s failed: %s", urlsplit(url).netloc, _ai_state.error)
        return None


def _call_model(url: str, body: dict, post=None, timeout: float = MODEL_CALL_TIMEOUT, key: str | None = None) -> str | None:
    """One model call. Returns the reply text, or None on any failure.
    The reason for a failure is logged and kept for last_ai_error()."""
    msg = _call_model_raw(url, body, post, timeout=timeout, key=key)
    if msg is None:
        return None
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    content = (content or "").strip()
    if not content:
        _ai_state.error = "the AI provider sent an empty reply"
    return content or None


def tools_enabled() -> bool:
    v = eff.ai_tools
    return v if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "off", "no", "")


def ai_answer(d: CrawlData, messages: list[Msg], post=None) -> str | None:
    """Ask the model. Returns the reply text, or None on any failure so the rule engine takes over.

    In statement mode the reply must be exactly one sentence: a data dump or a
    multi-sentence reply is retried once with a stricter instruction; if it is
    still not one line, the first sentence is returned (or a deterministic
    one-line summary when even that is not possible)."""
    _ai_state.error = None
    _ai_state.packed = None
    _ai_state.sources = None
    if not ai_configured():
        return None
    question = messages[-1].content
    statement = is_statement_request(question)
    url = str(eff.ai_api_url or "").rstrip("/")
    url = url if url.endswith("/chat/completions") else url + "/chat/completions"
    if not statement and tools_enabled() and getattr(d, "_use_db", lambda: False)():
        from api.chat_tools import tool_answer

        history = [{"role": m.role, "content": m.content} for m in messages[-12:]]
        res = tool_answer(d, history, url, ai_model(), lambda u, b: _call_model_raw(u, b, post))
        if res:
            _ai_state.packed = res["evidence"]
            _ai_state.sources = res["sources"]
            return res["text"]
        # A provider that does not support tools answers 400/422: use the
        # packed digest instead. Any other failure (key, quota, timeout)
        # would fail the same way again, so go straight to the rule engine.
        if getattr(_ai_state, "status", None) not in (400, 422):
            return None
    page = d.find_page(question)
    packed = packed_chat_json(d, page=page, budget=CHAT_DIGEST_BUDGET)
    _ai_state.packed = packed
    system = SYSTEM.format(site=d.domain, data=packed)
    if statement:
        system += "\n\n" + STATEMENT_RULE
    history = [{"role": m.role, "content": m.content} for m in messages[-12:]]
    body = {
        "model": ai_model(),
        "temperature": 0.2,
        "messages": [{"role": "system", "content": system}] + history,
    }
    started = monotonic()
    text = _call_model(url, body, post)
    if not text:
        return None
    if not statement:
        return text
    status, first = classify_statement(text)
    if status == "ok":
        return first
    # One retry with a stricter instruction, then the first sentence, then a
    # deterministic line. The guard enforces SHAPE (one sentence, no data
    # dump), not quality — the model can still write a weak sentence.
    retry_body = {
        "model": ai_model(),
        "temperature": 0.2,
        "messages": [{"role": "system", "content": system}] + history
        + [{"role": "assistant", "content": text},
           {"role": "user", "content": STATEMENT_RETRY}],
    }
    # The retry shares the total chat budget with the first call (P3-06):
    # when the first call already ate the budget, skip it and fall back to
    # the deterministic line instead of doubling the worst case.
    retry_timeout = _retry_timeout(monotonic() - started)
    text2 = _call_model(url, retry_body, post, timeout=retry_timeout) if retry_timeout is not None else None
    if text2:
        status2, first2 = classify_statement(text2)
        if status2 in ("ok", "multi"):
            return first2
    return rule_one_line(d)


def actions_for(d: CrawlData, question: str) -> list[dict]:
    q = question.lower()
    out = []
    if re.search(r"\bpdf\b|report", q):
        out += [{"label": "Download PDF", "href": f"/api/crawls/{d.id}/report.pdf"},
                {"label": "Designed PDF", "href": f"/api/crawls/{d.id}/report-designed.pdf"}]
    if re.search(r"csv|task|developer|jira|export", q):
        out.append({"label": "Developer task CSV", "href": f"/api/crawls/{d.id}/tasks.csv"})
    return out


@router.get("/api/ai/status")
def ai_status():
    return {"configured": ai_configured(), "model": ai_model() if ai_configured() else None,
            "provider": "Gemini" if "generativelanguage.googleapis.com" in str(eff.ai_api_url or "") else "OpenAI-compatible"}


def _fallback_note() -> str | None:
    if not ai_configured():
        return None
    reason = last_ai_error()
    return (f"AI call failed: {reason}. Answered from the crawl data instead." if reason
            else "AI call failed, answered from the crawl data instead.")


@router.post("/api/crawls/{crawl_id}/chat")
def chat(crawl_id: int, body: ChatIn, s: Session = Depends(db)):
    if body.messages[-1].role != "user":
        raise HTTPException(400, "The last message must be from the user")
    d = CrawlData(s, crawl_id)
    if d.crawl.status != "done":
        return {"answer": f"Crawl #{crawl_id} is {d.crawl.status}. Ask again when it finishes.", "mode": "rules", "model": None, "sources": [], "actions": []}
    question = body.messages[-1].content
    if is_linking_request(question):
        # On-demand only: the linking analysis runs here, when the user
        # asks for it in chat. It is checked before ai_answer so a
        # configured AI cannot answer a linking question from memory.
        return linking_chat_answer(crawl_id, s, d.domain)
    if is_content_export_request(question):
        # On-demand only: the content export runs here, when the user
        # asks for it in chat. It is checked before ai_answer so a
        # configured AI cannot answer a content-export question from memory.
        return content_export_chat_answer(crawl_id, s, d.domain)
    statement = is_statement_request(question)
    text = ai_answer(d, body.messages)
    if text:
        # ai_answer falls back to the deterministic one-liner itself when the model
        # cannot produce a sentence; label that as the rules path, not AI.
        mode = "rules" if statement and text == rule_one_line(d) else "ai"
        tool_sources = getattr(_ai_state, "sources", None) if mode == "ai" else None
        out = {"answer": text, "mode": mode, "model": ai_model() if mode == "ai" else None,
               "sources": sorted({x["ref"] for x in tool_sources if x["ref"].startswith("http")}) if tool_sources else [],
               "actions": actions_for(d, question)}
        if tool_sources:
            out["tool_calls"] = tool_sources
        packed = getattr(_ai_state, "packed", None)
        if mode == "ai" and packed:
            # The model is told to use only the DATA; check it did. Figures it
            # wrote that the digest does not hold are named, so the user knows
            # which numbers to verify instead of trusting a made-up metric.
            bad = ungrounded(text, data_numbers(packed))
            if bad:
                out["unverified_numbers"] = bad
                out["note"] = ("Not found in the crawl data: " + ", ".join(bad[:8]) + ". These may be general "
                               "advice or an AI mistake, so check them in the dashboard before using them.")
        return out
    if statement:
        return {"answer": rule_one_line(d), "mode": "rules", "model": None, "sources": [],
                "actions": actions_for(d, question),
                "note": _fallback_note()}
    answer, sources = rule_answer(d, question)
    return {"answer": answer, "mode": "rules", "model": None, "sources": sources, "actions": actions_for(d, question),
            "note": _fallback_note()}
