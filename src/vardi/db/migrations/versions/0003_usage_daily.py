"""anonymous daily usage counters

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13 09:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'usage_daily' in sa.inspect(op.get_bind()).get_table_names():
        return  # made by create_all before Alembic (see 0002)
    op.create_table('usage_daily',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('name', sa.String(length=40), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('day', 'name')
    )


def downgrade() -> None:
    op.drop_table('usage_daily')
