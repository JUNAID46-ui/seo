"""ai_reviews table: one stored LLM audit review per crawl

Revision ID: b7c3e9a1f4d2
Revises: e5a1c8d3f7b2
Create Date: 2026-12-03

Stores the review JSON (summary, findings, roadmap, dropped_unverified
count) plus the model name and the packed-prompt size, so a review is
generated once per crawl and read back from the dashboard. Requires the
footer migration e5a1c8d3f7b2 already applied (it is the current head).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7c3e9a1f4d2'
down_revision: Union[str, None] = 'e5a1c8d3f7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ai_reviews',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('crawl_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='ready'),
        sa.Column('model', sa.String(length=64), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('review', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('prompt_chars', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('crawl_id'),
    )
    op.create_index('ix_ai_reviews_crawl_id', 'ai_reviews', ['crawl_id'])


def downgrade() -> None:
    op.drop_index('ix_ai_reviews_crawl_id', table_name='ai_reviews')
    op.drop_table('ai_reviews')
