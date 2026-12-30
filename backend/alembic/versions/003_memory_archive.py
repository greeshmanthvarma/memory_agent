"""Distinguish explicit archives from completed episodic memories."""

from alembic import op
import sqlalchemy as sa

revision = "003_memory_archive"
down_revision = "002_messages_fts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("memories", "archived_at")
