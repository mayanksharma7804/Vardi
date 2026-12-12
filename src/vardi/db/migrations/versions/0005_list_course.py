"""course label on lists

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-13 02:45:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("lists")}
    if "course" in cols:
        return  # made by create_all before Alembic (see 0002)
    with op.batch_alter_table('lists', schema=None) as batch_op:
        batch_op.add_column(sa.Column('course', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('lists', schema=None) as batch_op:
        batch_op.drop_column('course')
