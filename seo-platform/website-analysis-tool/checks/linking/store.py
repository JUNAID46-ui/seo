"""Storage for linking results: four new tables, nothing else.

These tables live in their own ``MetaData`` (not ``db.models``) so no
existing file is touched; the matching alembic migration creates them.
The ``crawl_id`` columns carry no ``ForeignKey`` object here on
purpose: this ``MetaData`` does not contain the ``crawls`` table, and a
foreign key to a table outside the metadata breaks ``create_all``.
The foreign key itself is enforced by the migration DDL (which does
declare it); the runtime writer below only inserts/deletes rows and
does not need the constraint object.
"""
from sqlalchemy import JSON, Column, Float, Integer, MetaData, String, Table, Text, inspect

LINKING_METADATA = MetaData()

url_classifications = Table(
    "url_classifications", LINKING_METADATA,
    Column("id", Integer, primary_key=True),
    Column("crawl_id", Integer, index=True, nullable=False),
    Column("url", Text, nullable=False),
    Column("classification", String(16), nullable=False),
    Column("reason_code", String(64), nullable=False),
    Column("evidence", JSON, default=dict),
)

link_recommendations = Table(
    "link_recommendations", LINKING_METADATA,
    Column("id", Integer, primary_key=True),
    Column("crawl_id", Integer, index=True, nullable=False),
    Column("source_url", Text, nullable=False),
    Column("target_url", Text, nullable=False),
    Column("score", Float, nullable=False),
    Column("similarity", Float, nullable=False),
    Column("shared_terms", JSON, default=list),
    Column("suggested_anchor", Text),
    Column("anchor_source", String(32)),
    Column("reason", String(32)),
    Column("target_inlinks", Integer, default=0),
    Column("components", JSON, default=dict),
)

redirect_recommendations = Table(
    "redirect_recommendations", LINKING_METADATA,
    Column("id", Integer, primary_key=True),
    Column("crawl_id", Integer, index=True, nullable=False),
    Column("source_url", Text, nullable=False),
    Column("target_url", Text, nullable=False),
    Column("code", Integer, nullable=False),
    Column("reason", Text),
    Column("evidence", JSON, default=dict),
)

cannibalization_groups = Table(
    "cannibalization_groups", LINKING_METADATA,
    Column("id", Integer, primary_key=True),
    Column("crawl_id", Integer, index=True, nullable=False),
    Column("group_id", String(32), nullable=False),
    Column("source", String(32), nullable=False),
    Column("confidence", String(16), nullable=False),
    Column("shared_keyword", Text),
    Column("winner_url", Text),
    Column("winner_reason", Text),
    Column("urls", JSON, default=list),
    Column("losers", JSON, default=list),
    Column("recommendation", Text),
    Column("evidence", JSON, default=dict),
)

TABLES = (url_classifications, link_recommendations, redirect_recommendations, cannibalization_groups)


def tables_exist(engine_or_session):
    """True only when all four linking tables exist in the database."""
    try:
        insp = inspect(engine_or_session if hasattr(engine_or_session, "dialect") else engine_or_session.get_bind())
        names = set(insp.get_table_names())
    except Exception:  # noqa: BLE001 - any inspection failure means "not present"
        return False
    return all(t.name in names for t in TABLES)


def write_results(session, crawl_id, result):
    """Replace this crawl's linking rows with ``result``. Returns counts.

    Callers must check :func:`tables_exist` first. Only the four new
    tables are written; nothing else is modified.
    """
    counts = {}
    for table, rows in (
        (url_classifications, [
            {"crawl_id": crawl_id, "url": c["url"], "classification": c["classification"],
             "reason_code": c["reason_code"], "evidence": c["evidence"]}
            for c in result["classifications"]]),
        (link_recommendations, [
            {"crawl_id": crawl_id, "source_url": r["source_url"], "target_url": r["target_url"],
             "score": r["score"], "similarity": r["similarity"], "shared_terms": r["shared_terms"],
             "suggested_anchor": r["suggested_anchor"], "anchor_source": r["anchor_source"],
             "reason": r["reason"], "target_inlinks": r["target_inlinks"], "components": r["components"]}
            for r in result["recommendations"]]),
        (redirect_recommendations, [
            {"crawl_id": crawl_id, "source_url": r["source_url"], "target_url": r["target_url"],
             "code": r["code"], "reason": r["reason"], "evidence": r["evidence"]}
            for r in result["redirects"]]),
        (cannibalization_groups, [
            {"crawl_id": crawl_id, "group_id": g["group_id"], "source": g["source"],
             "confidence": g["confidence"], "shared_keyword": g["shared_keyword"],
             "winner_url": g["winner_url"], "winner_reason": g["winner_reason"],
             "urls": g["urls"], "losers": g["losers"],
             "recommendation": g["recommendation"], "evidence": g["evidence"]}
            for g in result["cannibalization"]["groups"]]),
    ):
        session.execute(table.delete().where(table.c.crawl_id == crawl_id))
        if rows:
            session.execute(table.insert(), rows)
        counts[table.name] = len(rows)
    return counts
