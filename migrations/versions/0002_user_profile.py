"""user profile fields

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('last_name', sa.String(length=128), nullable=True))
    op.add_column('users', sa.Column('is_premium', sa.Boolean(), nullable=True))
    op.add_column('users', sa.Column('birth_day', sa.SmallInteger(), nullable=True))
    op.add_column('users', sa.Column('birth_month', sa.SmallInteger(), nullable=True))
    op.add_column('users', sa.Column('birth_year', sa.SmallInteger(), nullable=True))
    op.add_column('users', sa.Column('source', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for column in ('last_seen_at', 'source', 'birth_year', 'birth_month', 'birth_day', 'is_premium', 'last_name'):
        op.drop_column('users', column)
