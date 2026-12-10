"""footer columns on pages: footers + hidden_blocks

Revision ID: e5a1c8d3f7b2
Revises: f3a8b2c7d1e5
Create Date: 2026-12-03

parse_page() now extracts the footers on each page (tag, hook, text
snippet, link count, hiding mechanism) and any hidden main content
block, so the footer checks can run without re-parsing stored HTML.
Both columns are JSON and nullable: crawls made before this migration
simply have no footer data, and the checks stay quiet for them.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5a1c8d3f7b2'
down_revision: Union[str, None] = 'f3a8b2c7d1e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('pages', sa.Column('footers', sa.JSON(), nullable=True))
    op.add_column('pages', sa.Column('hidden_blocks', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('pages', 'hidden_blocks')
    op.drop_column('pages', 'footers')
