"""age question and one-time welcome

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('age_range', sa.String(length=8), nullable=True))
    op.add_column('users', sa.Column('onboarded_at', sa.DateTime(timezone=True), nullable=True))
    # File references of messages already copied to the users' channels are not needed any more.
    op.execute("UPDATE archive_items SET file_id = NULL WHERE status <> 'pending'")


def downgrade() -> None:
    op.drop_column('users', 'onboarded_at')
    op.drop_column('users', 'age_range')
