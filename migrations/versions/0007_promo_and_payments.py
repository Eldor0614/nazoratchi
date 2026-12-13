"""promo video, subscription and Payme/Click orders

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

USER_COLUMNS = ('promo_sent_at', 'offer_shown_at', 'paid_until', 'reminded_for', 'ended_for', 'nudged_at')


def upgrade() -> None:
    for name in USER_COLUMNS:
        op.add_column('users', sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'orders',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('plan', sa.String(length=8), nullable=False),
        sa.Column('amount', sa.Integer(), nullable=False),
        sa.Column('days', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('provider', sa.String(length=8), nullable=True),
        sa.Column('ext_id', sa.String(length=64), nullable=True),
        sa.Column('ext_time', sa.BigInteger(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_reason', sa.Integer(), nullable=True),
        sa.UniqueConstraint('provider', 'ext_id', name='uq_order_ext'),
    )
    op.create_index('ix_orders_user_id', 'orders', ['user_id'])
    op.create_table(
        'media_cache',
        sa.Column('key', sa.String(length=64), primary_key=True),
        sa.Column('file_id', sa.String(length=256), nullable=False),
        sa.Column('cover_file_id', sa.String(length=256), nullable=True),
    )


def downgrade() -> None:
    op.drop_table('media_cache')
    op.drop_index('ix_orders_user_id', table_name='orders')
    op.drop_table('orders')
    for name in reversed(USER_COLUMNS):
        op.drop_column('users', name)
