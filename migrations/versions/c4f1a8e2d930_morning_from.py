"""morning routine start time

Revision ID: c4f1a8e2d930
Revises: b3e9c41d7a52
Create Date: 2026-12-12 13:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4f1a8e2d930'
down_revision: Union[str, None] = 'b3e9c41d7a52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.add_column(sa.Column('morning_from', sa.String(length=5), server_default='00:00', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.drop_column('morning_from')
