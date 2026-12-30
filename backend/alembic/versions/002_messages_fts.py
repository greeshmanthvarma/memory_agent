"""Add persisted content_tsv + BM25/GIN full-text index on messages for raw episodic transcript search.

Revision ID: 002_messages_fts
Revises: 001_v2_initial
Create Date: 2026-12-30 00:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "002_messages_fts"
down_revision: Union[str, Sequence[str], None] = "001_v2_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "messages",
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=False,
        ),
    )

    has_lakebase_text = bool(
        bind.execute(
            sa.text("SELECT 1 FROM pg_extension WHERE extname = 'lakebase_text'")
        ).scalar()
    )
    if has_lakebase_text:
        op.execute(
            """
            CREATE INDEX ix_messages_content_bm25
            ON messages
            USING lakebase_bm25 (content_tsv)
            WITH (default_limit = 50)
            """
        )
    else:
        op.execute(
            """
            CREATE INDEX ix_messages_content_tsv_gin
            ON messages
            USING gin (content_tsv)
            """
        )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_messages_content_bm25")
    op.execute("DROP INDEX IF EXISTS ix_messages_content_tsv_gin")
    op.drop_column("messages", "content_tsv")
