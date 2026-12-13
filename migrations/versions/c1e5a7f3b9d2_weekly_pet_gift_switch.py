"""a per-kid switch for the weekly pet gift

Revision ID: c1e5a7f3b9d2
Revises: b8d4f0e2a6c7
Create Date: 2026-12-13 14:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c1e5a7f3b9d2'
down_revision: Union[str, None] = 'b8d4f0e2a6c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('member', schema=None) as batch_op:
        batch_op.add_column(sa.Column('pet_gifts', sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('member', schema=None) as batch_op:
        batch_op.drop_column('pet_gifts')
