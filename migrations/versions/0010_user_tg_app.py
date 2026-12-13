"""users.tg_platform, users.tg_version: what the connect guide mini app saw

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('tg_platform', sa.String(length=16), nullable=True))
    op.add_column('users', sa.Column('tg_version', sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'tg_version')
    op.drop_column('users', 'tg_platform')
