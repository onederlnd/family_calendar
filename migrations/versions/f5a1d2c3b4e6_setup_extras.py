"""setup extras: which optional setup steps a family has finished

Revision ID: f5a1d2c3b4e6
Revises: e3b9c41d7f02
Create Date: 2026-12-12 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f5a1d2c3b4e6'
down_revision: Union[str, None] = 'e3b9c41d7f02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.add_column(sa.Column('setup_extras', sa.String(length=200), server_default='', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.drop_column('setup_extras')
