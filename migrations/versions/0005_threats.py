"""warnings about harmful files and links

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('archive_items', sa.Column('threat', sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column('archive_items', 'threat')
