"""settings, users, checklist, alerts, ai fixes, ai visibility

Revision ID: a1f0c9d2e7b4
Revises: b7c4e2a91f05
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a1f0c9d2e7b4'
down_revision: Union[str, None] = 'b7c4e2a91f05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_now = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.JSON()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="team"),
        sa.Column("site_ids", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_table(
        "task_status",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_key", sa.String(255), nullable=False),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="done"),
        sa.Column("marked_crawl_id", sa.Integer()),
        sa.Column("marked_by", sa.String(255)),
        sa.Column("marked_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_index("ix_task_status_site_id", "task_status", ["site_id"])
    op.create_index("uq_task_status_site_issue", "task_status", ["site_id", "issue_key"], unique=True)
    op.create_table(
        "alert_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="CASCADE")),
        sa.Column("crawl_id", sa.Integer()),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_index("ix_alert_logs_site_id", "alert_logs", ["site_id"])
    op.create_table(
        "ai_fixes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("crawl_id", sa.Integer(), sa.ForeignKey("crawls.id", ondelete="CASCADE"), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("current", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(32), nullable=False, server_default="rules"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("result", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_index("ix_ai_fixes_crawl_id", "ai_fixes", ["crawl_id"])
    op.create_table(
        "visibility_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand", sa.String(255), nullable=False, server_default=""),
        sa.Column("queries", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("results", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now),
    )
    op.create_index("ix_visibility_runs_site_id", "visibility_runs", ["site_id"])


def downgrade() -> None:
    for t in ("visibility_runs", "ai_fixes", "alert_logs", "task_status", "users", "app_settings"):
        op.drop_table(t)
