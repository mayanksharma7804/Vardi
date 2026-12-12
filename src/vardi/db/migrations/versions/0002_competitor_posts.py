"""competitor posts (manual latency log)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13 09:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A database made by create_all before Alembic is stamped at 0001 but may already
    # have this table; do not fail on it.
    if 'competitor_posts' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table('competitor_posts',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('channel', sa.String(length=64), nullable=False),
    sa.Column('item_id', sa.Integer(), nullable=False),
    sa.Column('posted_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('channel', 'item_id', name='uq_competitor_channel_item')
    )
    with op.batch_alter_table('competitor_posts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_competitor_posts_item_id'), ['item_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('competitor_posts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_competitor_posts_item_id'))
    op.drop_table('competitor_posts')
