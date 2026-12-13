"""users.platform: Android / iPhone / computer, for the connect instructions

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('platform', sa.String(length=8), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'platform')
