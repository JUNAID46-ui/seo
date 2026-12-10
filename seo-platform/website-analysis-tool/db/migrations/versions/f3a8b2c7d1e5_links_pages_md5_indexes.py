"""links + pages indexes: md5() of URLs instead of raw Text

Revision ID: f3a8b2c7d1e5
Revises: deaac81a81d0
Create Date: 2026-12-03

Postgres btree cannot index a value over ~2704 bytes. links.to_url /
from_url and pages.url are unbounded Text, so one long URL breaks the
whole INSERT with:

    psycopg.errors.ProgramLimitExceeded: index row size 3056 exceeds
    btree version 4 maximum 2704 for index "ix_links_crawl_to"

(seen on a packboxes.co.uk crawl, crawl_id 1). md5() is always 32 hex
chars, so expression indexes on md5(url) can never overflow. Queries
that filter on an exact URL also filter on md5(url), so the indexes
are still used (api/main.py inspect_url, crawler/engine.py inlink
counts). No data is lost or truncated: the full URLs stay in the
columns, only the index key is a hash.

SQLite note: env.py registers a deterministic md5() on SQLite
connections, so the expression indexes below run unchanged there.
The two ALTER TABLE ... CONSTRAINT statements are Postgres-only
(SQLite has no DROP/ADD CONSTRAINT) and are skipped on SQLite, where
the original (crawl_id, url) unique index simply stays in place:
SQLite has no 2704-byte btree limit, so it cannot break inserts, and
the new md5 unique index enforces the same uniqueness on top of it.
The downgrade likewise skips re-adding a constraint that was never
dropped, leaving the schema exactly as it was before the upgrade.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a8b2c7d1e5'
down_revision: Union[str, None] = 'deaac81a81d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index('ix_links_crawl_to', table_name='links')
    op.drop_index('ix_links_crawl_from', table_name='links')
    op.create_index('ix_links_crawl_to', 'links', ['crawl_id', sa.text('md5(to_url)')], unique=False)
    op.create_index('ix_links_crawl_from', 'links', ['crawl_id', sa.text('md5(from_url)')], unique=False)
    # pages(crawl_id, url) had the same flaw: a unique btree on unbounded
    # Text. Postgres auto-named it pages_crawl_id_url_key; drop it if
    # present and replace it with a unique index on md5(url).
    if op.get_bind().dialect.name != 'sqlite':
        op.execute("ALTER TABLE pages DROP CONSTRAINT IF EXISTS pages_crawl_id_url_key")
    op.create_index('uq_pages_crawl_url_md5', 'pages', ['crawl_id', sa.text('md5(url)')], unique=True)


def downgrade() -> None:
    op.drop_index('uq_pages_crawl_url_md5', table_name='pages')
    if op.get_bind().dialect.name != 'sqlite':
        op.execute("ALTER TABLE pages ADD CONSTRAINT pages_crawl_id_url_key UNIQUE (crawl_id, url)")
    op.drop_index('ix_links_crawl_to', table_name='links')
    op.drop_index('ix_links_crawl_from', table_name='links')
    op.create_index('ix_links_crawl_to', 'links', ['crawl_id', 'to_url'], unique=False)
    op.create_index('ix_links_crawl_from', 'links', ['crawl_id', 'from_url'], unique=False)
