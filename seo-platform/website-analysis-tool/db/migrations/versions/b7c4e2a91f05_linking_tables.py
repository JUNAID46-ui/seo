"""linking tables (local reasoning + internal linking)

Revision ID: b7c4e2a91f05
Revises: deaac81a81d0
Create Date: 2026-12-04

New tables only; no existing table is altered. The linking CLI writes
to these tables when they exist, and writes CSV/HTML files instead
when this migration has not been applied yet.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7c4e2a91f05'
down_revision: Union[str, None] = '553561ac008f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('url_classifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('crawl_id', sa.Integer(), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('classification', sa.String(length=16), nullable=False),
    sa.Column('reason_code', sa.String(length=64), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_url_classifications_crawl_id'), 'url_classifications', ['crawl_id'], unique=False)
    op.create_table('link_recommendations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('crawl_id', sa.Integer(), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('target_url', sa.Text(), nullable=False),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('similarity', sa.Float(), nullable=False),
    sa.Column('shared_terms', sa.JSON(), nullable=True),
    sa.Column('suggested_anchor', sa.Text(), nullable=True),
    sa.Column('anchor_source', sa.String(length=32), nullable=True),
    sa.Column('reason', sa.String(length=32), nullable=True),
    sa.Column('target_inlinks', sa.Integer(), nullable=True),
    sa.Column('components', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_link_recommendations_crawl_id'), 'link_recommendations', ['crawl_id'], unique=False)
    op.create_table('redirect_recommendations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('crawl_id', sa.Integer(), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('target_url', sa.Text(), nullable=False),
    sa.Column('code', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('evidence', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_redirect_recommendations_crawl_id'), 'redirect_recommendations', ['crawl_id'], unique=False)
    op.create_table('cannibalization_groups',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('crawl_id', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.String(length=32), nullable=False),
    sa.Column('source', sa.String(length=32), nullable=False),
    sa.Column('confidence', sa.String(length=16), nullable=False),
    sa.Column('shared_keyword', sa.Text(), nullable=True),
    sa.Column('winner_url', sa.Text(), nullable=True),
    sa.Column('winner_reason', sa.Text(), nullable=True),
    sa.Column('urls', sa.JSON(), nullable=True),
    sa.Column('losers', sa.JSON(), nullable=True),
    sa.Column('recommendation', sa.Text(), nullable=True),
    sa.Column('evidence', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cannibalization_groups_crawl_id'), 'cannibalization_groups', ['crawl_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_cannibalization_groups_crawl_id'), table_name='cannibalization_groups')
    op.drop_table('cannibalization_groups')
    op.drop_index(op.f('ix_redirect_recommendations_crawl_id'), table_name='redirect_recommendations')
    op.drop_table('redirect_recommendations')
    op.drop_index(op.f('ix_link_recommendations_crawl_id'), table_name='link_recommendations')
    op.drop_table('link_recommendations')
    op.drop_index(op.f('ix_url_classifications_crawl_id'), table_name='url_classifications')
    op.drop_table('url_classifications')
