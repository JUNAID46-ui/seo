"""progress_logs table: append-only crawl progress lines

Revision ID: 553561ac008f
Revises: 9f2c41a7b8d0
Create Date: 2026-12-03

P3-07: log_progress read-modify-wrote the whole Crawl.progress JSON
list, so two concurrent writers could lost-update (last writer wins).
Each line is now one INSERT into this table, which cannot drop another
writer's line; readers assemble the list ordered by id. The old
Crawl.progress column is NOT dropped — crawls written before this table
keep their stored list, and readers fall back to it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '553561ac008f'
down_revision: Union[str, None] = '9f2c41a7b8d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'progress_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('crawl_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['crawl_id'], ['crawls.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_progress_logs_crawl_id', 'progress_logs', ['crawl_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_progress_logs_crawl_id', table_name='progress_logs')
    op.drop_table('progress_logs')
