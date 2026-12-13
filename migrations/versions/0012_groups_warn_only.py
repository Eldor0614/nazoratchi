"""Groups: the bot only warns, it never deletes, so the delete right is no longer tracked.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column('groups', 'can_delete')


def downgrade() -> None:
    op.add_column('groups', sa.Column('can_delete', sa.Boolean(), server_default=sa.false(), nullable=False))
