"""Everything a check needs about one crawl, loaded once."""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from sqlalchemy import select

from db.models import Crawl, Link, Page, Site, SitemapUrl, Template, INTERNAL_PAGE_SOURCES


# Closed confidence set (round 41): every issue confidence must be one of
# these three values. Writers pass any spelling; Ctx.add normalises it, so
# a renamed label can no longer silently change behaviour downstream
# (health() discounts "Needs manual check", rounds 39-40).
CONFIDENCES = ("Confirmed", "Likely", "Needs manual check")
_CONFIDENCE_BY_LOWER = {c.lower(): c for c in CONFIDENCES}


def normalize_confidence(value):
    """Return the canonical spelling of a confidence label.

    Matching is case-insensitive and ignores surrounding whitespace, so
    "confirmed", "  Likely " and "NEEDS MANUAL CHECK" all land canonical.
    Anything outside the closed set (an unknown label, an empty string,
    None, a non-string) falls back to "Confirmed": a single misspelled
    label must never break a whole audit run, and silently keeping the
    unknown string would defeat the enum. "Confirmed" takes full cost in
    health(), so the fallback preserves the old behaviour for a missing
    label (round 40 pins None -> full cost, same as Confirmed).
    """
    if isinstance(value, str):
        canonical = _CONFIDENCE_BY_LOWER.get(value.strip().lower())
        if canonical is not None:
            return canonical
    return "Confirmed"


@dataclass
class Ctx:
    crawl: Crawl
    site: Site
    pages: list[dict]
    by_url: dict
    html: list[dict]
    indexable: list[dict]
    sitemap: set
    sitemap_files: dict
    templates: list[Template]
    links: list[dict]
    verification: dict = field(default_factory=dict)
    gsc: dict | None = None
    psi: list = field(default_factory=list)
    nap_listing: dict | None = None  # Google listing for the site (KG + Places), or a status dict
    issues: list = field(default_factory=list)

    @property
    def stats(self) -> dict:
        return self.crawl.stats or {}

    def inlink_sources(self, url: str, n: int = 3) -> list[str]:
        out = []
        for l in self._links_to.get(url, []):
            if l not in out:
                out.append(l)
            if len(out) >= n:
                break
        return out

    def add(self, **kw):
        base = {"confidence": "Confirmed", "source": "Crawler", "effort": 2, "pages": [], "evidence": {}}
        issue = {**base, **kw}
        issue["confidence"] = normalize_confidence(issue.get("confidence"))
        self.issues.append(issue)

    def path(self, url: str) -> str:
        return urlsplit(url).path


def load(s, crawl_id: int, **extra) -> Ctx:
    crawl = s.get(Crawl, crawl_id)
    site = s.get(Site, crawl.site_id)
    cols = [c.name for c in Page.__table__.columns]
    pages = [{c: getattr(p, c) for c in cols} for p in s.scalars(select(Page).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES)))]
    for p in pages:
        p["h1"] = p["h1"] or []
        p["images"] = p["images"] or []
        p["schema_types"] = p["schema_types"] or []
        p["hreflang"] = p["hreflang"] or []
        p["headings"] = p["headings"] or {}
        p["footers"] = p["footers"] or []
        p["hidden_blocks"] = p["hidden_blocks"] or []
        p["tech"] = p["tech"] or {}
    html = [p for p in pages if p["status"] == 200 and "html" in (p["content_type"] or "")]
    links = [{"from_url": l.from_url, "to_url": l.to_url, "anchor": l.anchor, "internal": l.internal, "nofollow": l.nofollow, "zone": l.zone}
             for l in s.scalars(select(Link).where(Link.crawl_id == crawl_id))]
    ctx = Ctx(crawl=crawl, site=site, pages=pages, by_url={p["url"]: p for p in pages}, html=html,
              indexable=[p for p in html if p["indexable"]],
              sitemap=set(s.scalars(select(SitemapUrl.url).where(SitemapUrl.crawl_id == crawl_id))),
              sitemap_files=dict(s.execute(select(SitemapUrl.url, SitemapUrl.sitemap).where(SitemapUrl.crawl_id == crawl_id)).all()),
              templates=list(s.scalars(select(Template).where(Template.crawl_id == crawl_id))), links=links, **extra)
    ctx._links_to = {}
    for l in links:
        ctx._links_to.setdefault(l["to_url"], []).append(l["from_url"])
    return ctx
