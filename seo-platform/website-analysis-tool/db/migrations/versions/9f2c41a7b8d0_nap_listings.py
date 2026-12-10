"""nap_listings table: one cached Google listing per site

Revision ID: 9f2c41a7b8d0
Revises: b7c3e9a1f4d2
Create Date: 2026-12-03

Caches the Knowledge Graph + Places result for a site (name, address,
phone, hours, website, sources, matched business, alternatives) for 30
days, so a re-crawl never calls Google for the same business twice.
Requires the ai-review migration b7c3e9a1f4d2 already applied (it is the
current head).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9f2c41a7b8d0'
down_revision: Union[str, None] = 'b7c3e9a1f4d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'nap_listings',
        sa.Column('site_id', sa.Integer(), nullable=False),
        sa.Column('domain', sa.String(length=255), nullable=False),
        sa.Column('data', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('site_id'),
    )


def downgrade() -> None:
    op.drop_table('nap_listings')
