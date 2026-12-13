"""Antivirus-only bot: the deleted-messages feature and archive channels are gone; free checks, verdict cache,
groups; everyone starts the bot afresh (subscriptions, free use and payments are kept)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index('ix_archive_items_status_id', table_name='archive_items')
    op.drop_index('ix_archive_items_created_at', table_name='archive_items')
    op.drop_table('archive_items')
    op.drop_index('ix_users_archive_chat_id', table_name='users')
    op.drop_column('users', 'archive_chat_id')
    op.drop_column('users', 'archive_title')

    op.add_column('users', sa.Column('checks_month', sa.String(length=7), nullable=True))
    for name in ('checks_used', 'checked_count', 'warned_count'):
        op.add_column('users', sa.Column(name, sa.Integer(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('pin_asked_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'file_checks',
        sa.Column('file_unique_id', sa.String(length=128), primary_key=True),
        sa.Column('kind', sa.String(length=16), nullable=True),
        sa.Column('note', sa.String(length=128), nullable=True),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_file_checks_checked_at', 'file_checks', ['checked_at'])

    op.create_table(
        'groups',
        sa.Column('chat_id', sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column('title', sa.String(length=256), nullable=True),
        sa.Column('added_by', sa.BigInteger(), nullable=True),
        sa.Column('lang', sa.String(length=8), nullable=True),
        sa.Column('is_admin', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('can_delete', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('added_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('checked', sa.Integer(), server_default='0', nullable=False),
        sa.Column('warned', sa.Integer(), server_default='0', nullable=False),
        sa.Column('nudged_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_groups_added_by', 'groups', ['added_by'])

    # A fresh start for everyone: language, video, offer, welcome and device are asked again. Subscriptions
    # (paid_until), free use, payments and connected accounts stay.
    op.execute(
        "UPDATE users SET lang = NULL, promo_sent_at = NULL, offer_shown_at = NULL, onboarded_at = NULL, "
        "platform = NULL, nudged_at = NULL"
    )
    # The old promo videos were about the deleted-messages feature.
    op.execute("DELETE FROM media_cache WHERE key LIKE 'promo%'")


def downgrade() -> None:
    op.drop_index('ix_groups_added_by', table_name='groups')
    op.drop_table('groups')
    op.drop_index('ix_file_checks_checked_at', table_name='file_checks')
    op.drop_table('file_checks')
    for name in ('pin_asked_at', 'warned_count', 'checked_count', 'checks_used', 'checks_month'):
        op.drop_column('users', name)

    op.add_column('users', sa.Column('archive_title', sa.String(length=256), nullable=True))
    op.add_column('users', sa.Column('archive_chat_id', sa.BigInteger(), nullable=True))
    op.create_index('ix_users_archive_chat_id', 'users', ['archive_chat_id'], unique=False)
    op.create_table(
        'archive_items',
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('connection_id', sa.String(length=128), nullable=False),
        sa.Column('chat_id', sa.BigInteger(), nullable=False),
        sa.Column('message_id', sa.BigInteger(), nullable=False),
        sa.Column('sender_id', sa.BigInteger(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('payload', sa.LargeBinary(), nullable=True),
        sa.Column('media_type', sa.String(length=32), nullable=True),
        sa.Column('file_id', sa.String(length=256), nullable=True),
        sa.Column('archive_chat_id', sa.BigInteger(), nullable=True),
        sa.Column('archive_message_ids', sa.String(length=256), nullable=True),
        sa.Column('reply_to_archive_id', sa.BigInteger(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('edited_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('threat', sa.String(length=16), nullable=True),
        sa.Column('scan', sa.String(length=8), nullable=True),
        sa.ForeignKeyConstraint(['connection_id'], ['business_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'chat_id', 'message_id', name='uq_archive_item'),
    )
    op.create_index('ix_archive_items_created_at', 'archive_items', ['created_at'], unique=False)
    op.create_index('ix_archive_items_status_id', 'archive_items', ['status', 'id'], unique=False)
