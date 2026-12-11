"""PostgreSQL schema (SQLAlchemy 2.0). Mirrors section 18 of the blueprint."""
from datetime import datetime

from sqlalchemy import (JSON, Boolean, LargeBinary, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        func)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Site(Base):
    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True)
    start_url: Mapped[str] = mapped_column(Text)
    cms: Mapped[str | None] = mapped_column(String(64))
    client_name: Mapped[str | None] = mapped_column(String(255))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    crawls: Mapped[list["Crawl"]] = relationship(back_populates="site", cascade="all, delete-orphan")


class Crawl(Base):
    __tablename__ = "crawls"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued, running, done, failed, cancelled
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    site: Mapped[Site] = relationship(back_populates="crawls")


class ProgressLog(Base):
    """One append-only progress line per crawl (P3-07).

    log_progress used to read-modify-write the whole Crawl.progress JSON
    list, so two genuinely concurrent writers could lost-update (last
    writer wins, the other line is dropped — proved in round 26: 3 kept
    out of 4). A single INSERT per line cannot lose another line: each
    writer adds its own row and readers assemble the list ordered by id.
    The old Crawl.progress column is kept for crawls written before this
    table existed; readers return the stored list first, then the rows.
    """
    __tablename__ = "progress_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    message: Mapped[str] = mapped_column(Text)


class Template(Base):
    __tablename__ = "templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    pattern: Mapped[str] = mapped_column(String(255))
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    sample_url: Mapped[str] = mapped_column(Text)


# Closed Page.source partition (round 45). See the comment on
# Page.source below for why readers must use INTERNAL_PAGE_SOURCES
# instead of `Page.source != "external"`.
PAGE_SOURCES = ("crawl", "sitemap", "external")
INTERNAL_PAGE_SOURCES = ("crawl", "sitemap")


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    final_url: Mapped[str | None] = mapped_column(Text)
    # Closed Page.source partition (round 45): the only values the crawler
    # ever writes are these three (single producer family in
    # crawler/engine.py — queue seeds "crawl", sitemap orphans "sitemap",
    # external-link probes "external"). The column is a free String(16)
    # with no CHECK constraint, so a row can hold any value; readers must
    # never branch on `Page.source != "external"` — that is fail-open, an
    # unknown value was silently treated as internal (counted in "pages"
    # and "errors", fed to every check) while the `== "crawl"` readers
    # excluded it. Use INTERNAL_PAGE_SOURCES so an unknown value is
    # consistently excluded from every internal bucket instead.
    source: Mapped[str] = mapped_column(String(16), default="crawl")  # crawl, sitemap, external
    status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(128))
    response_ms: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int | None] = mapped_column(Integer)
    depth: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(Text)
    meta_description: Mapped[str | None] = mapped_column(Text)
    h1: Mapped[list] = mapped_column(JSON, default=list)
    headings: Mapped[dict] = mapped_column(JSON, default=dict)
    canonical: Mapped[str | None] = mapped_column(Text)
    meta_robots: Mapped[str | None] = mapped_column(Text)
    x_robots: Mapped[str | None] = mapped_column(Text)
    indexable: Mapped[bool] = mapped_column(Boolean, default=False)
    index_reason: Mapped[str | None] = mapped_column(Text)
    word_count: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str | None] = mapped_column(String(40))
    simhash: Mapped[str | None] = mapped_column(String(16))
    schema_types: Mapped[list] = mapped_column(JSON, default=list)
    images: Mapped[list] = mapped_column(JSON, default=list)
    hreflang: Mapped[list] = mapped_column(JSON, default=list)
    lang: Mapped[str | None] = mapped_column(String(32))
    struct_sig: Mapped[str | None] = mapped_column(String(16))
    template_id: Mapped[int | None] = mapped_column(ForeignKey("templates.id", ondelete="SET NULL"))
    inlinks: Mapped[int] = mapped_column(Integer, default=0)
    outlinks: Mapped[int] = mapped_column(Integer, default=0)
    rendered: Mapped[dict | None] = mapped_column(JSON)
    mobile: Mapped[dict | None] = mapped_column(JSON)
    tech: Mapped[dict | None] = mapped_column(JSON)
    found_from: Mapped[str | None] = mapped_column(Text)
    og: Mapped[dict | None] = mapped_column(JSON)
    heads: Mapped[list | None] = mapped_column(JSON)
    footers: Mapped[list | None] = mapped_column(JSON)
    hidden_blocks: Mapped[list | None] = mapped_column(JSON)
    flags: Mapped[list | None] = mapped_column(JSON)
    res: Mapped[dict | None] = mapped_column(JSON)
    nap: Mapped[dict | None] = mapped_column(JSON)
    headers: Mapped[dict | None] = mapped_column(JSON)


# Pages are unique per (crawl, url), but url is unbounded Text and a plain
# btree unique index cannot hold values over ~2704 bytes (same crash as
# links, see below). md5(url) is always 32 chars. The crawler already
# dedupes URLs in Python; this is the backstop.
Index("uq_pages_crawl_url_md5", Page.crawl_id, func.md5(Page.url), unique=True)


class Link(Base):
    __tablename__ = "links"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    from_url: Mapped[str] = mapped_column(Text)
    to_url: Mapped[str] = mapped_column(Text)
    anchor: Mapped[str | None] = mapped_column(Text)
    internal: Mapped[bool] = mapped_column(Boolean)
    nofollow: Mapped[bool] = mapped_column(Boolean, default=False)
    zone: Mapped[str | None] = mapped_column(String(16))


# DO NOT index raw to_url/from_url: they are unbounded Text and Postgres
# btree refuses index rows over ~2704 bytes (ProgramLimitExceeded on a
# long URL — seen on a packboxes.co.uk crawl). md5() is always 32 chars.
# Queries that filter on an exact URL also filter on md5(url) so these
# indexes are still used (api/main.py, crawler/engine.py).
Index("ix_links_crawl_to", Link.crawl_id, func.md5(Link.to_url))
Index("ix_links_crawl_from", Link.crawl_id, func.md5(Link.from_url))


class PageHtml(Base):
    """zlib-compressed raw HTML, kept for Custom Search and Custom Extraction after the crawl."""
    __tablename__ = "page_html"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    html: Mapped[bytes] = mapped_column(LargeBinary)


class SitemapUrl(Base):
    __tablename__ = "sitemap_urls"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    sitemap: Mapped[str] = mapped_column(Text)


class Issue(Base):
    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(255))
    module: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    fix: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    impact: Mapped[int] = mapped_column(Integer)
    effort: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(128))
    pages: Mapped[list] = mapped_column(JSON, default=list)
    templates: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[float] = mapped_column(Float)
    category: Mapped[str] = mapped_column(String(32))


class RootCause(Base):
    """One underlying problem that explains one or more symptoms (issues)."""
    __tablename__ = "root_causes"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    mechanism: Mapped[str] = mapped_column(Text)
    fix_steps: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    issue_keys: Mapped[list] = mapped_column(JSON, default=list)
    pages_affected: Mapped[int] = mapped_column(Integer, default=0)
    impact: Mapped[int] = mapped_column(Integer)
    effort: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(32))
    rank: Mapped[float] = mapped_column(Float)


# AI-review status values (round 46): the single source of truth for the
# status written by api/ai_review.py and read by reports/pdf.py. Both sides
# import these names from here; a renamed literal on one side used to
# silently break the other (review omitted from the PDF, or a stale review
# re-run). The wire values are pinned by tests/test_ai_review_status_constants.py.
AI_REVIEW_STATUS_READY = "ready"
AI_REVIEW_STATUS_UNAVAILABLE = "unavailable"


class AiReview(Base):
    """One stored LLM audit review per crawl (JSON + model + timestamp).

    The review is an interpretation layer on top of the deterministic
    issues/root causes: every finding stored here passed server-side
    grounding validation (its evidence URL is in this crawl). ``status``
    is AI_REVIEW_STATUS_READY or AI_REVIEW_STATUS_UNAVAILABLE (model down,
    no key, bad reply); an unavailable review is never cached as the
    answer — the next POST tries the model again.
    """
    __tablename__ = "ai_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True, unique=True)
    status: Mapped[str] = mapped_column(String(16), default=AI_REVIEW_STATUS_READY)
    model: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str | None] = mapped_column(Text)
    review: Mapped[dict] = mapped_column(JSON, default=dict)  # {summary, findings, roadmap, dropped_unverified}
    prompt_chars: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PsiResult(Base):
    __tablename__ = "psi_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    strategy: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict] = mapped_column(JSON)


class GscData(Base):
    __tablename__ = "gsc_data"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # summary, rows
    data: Mapped[dict | list] = mapped_column(JSON)


class NapListing(Base):
    """One cached Google listing per site (Knowledge Graph + Places).

    A found/ambiguous listing is fetched once by
    integrations/google_listings.py and reused for 30 days, so a re-crawl
    never pays for the same business twice. "not_found" is never stored
    (P2-22). ``data`` is the listing dict (status, name, address, phone,
    hours, website, sources, matched_business, alternatives) — see that
    module.
    """
    __tablename__ = "nap_listings"
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True)
    domain: Mapped[str] = mapped_column(String(255))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------- round 51
# Settings, users, checklist, alerts, AI fixes and AI visibility. All
# sqlite-compatible (the tests run on in-memory sqlite) and created by
# migration a1f0c9d2e7b4.

class AppSetting(Base):
    """One key/value app setting edited in the dashboard Settings page.

    A value here overrides the same setting from .env (see
    api/appsettings.effective). Secrets (AI key, SMTP password, WhatsApp
    token) are stored as entered and never returned in full by the API:
    the GET endpoint masks them."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


USER_ROLES = ("admin", "team", "client")


class User(Base):
    """Dashboard user. No users = single-user mode (everyone is admin),
    which is how the tool worked before users existed."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="team")
    # Client users only see these sites. Ignored for admin and team.
    site_ids: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password change, role change or deactivation: every
    # session token carries it, so old sessions stop working at once.
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskStatus(Base):
    """A "This week" checklist item the user marked done for one site.

    Keyed by the issue key, which is stable across crawls, so the next
    crawl can tell whether the problem is really gone (verified) or still
    there."""
    __tablename__ = "task_status"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    issue_key: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="done")  # done | open
    marked_crawl_id: Mapped[int | None] = mapped_column(Integer)
    marked_by: Mapped[str | None] = mapped_column(String(255))
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (Index("uq_task_status_site_issue", "site_id", "issue_key", unique=True),)


class AlertLog(Base):
    __tablename__ = "alert_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    crawl_id: Mapped[int | None] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(16))  # email | whatsapp
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiFix(Base):
    """A proposed on-page fix (title, meta description, schema) for one page.

    draft -> approved -> pushed (or failed). Nothing is pushed to the
    live site without an explicit approve."""
    __tablename__ = "ai_fixes"
    id: Mapped[int] = mapped_column(primary_key=True)
    crawl_id: Mapped[int] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))  # title | meta_description | schema
    current: Mapped[str] = mapped_column(Text, default="")
    proposed: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32), default="rules")  # ai | rules
    status: Mapped[str] = mapped_column(String(16), default="draft")
    result: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VisibilityRun(Base):
    """One AI visibility check: does the business show up when people ask
    AI assistants (and Google's AI Overview) about its services?"""
    __tablename__ = "visibility_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    brand: Mapped[str] = mapped_column(String(255), default="")
    queries: Mapped[list] = mapped_column(JSON, default=list)
    results: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
