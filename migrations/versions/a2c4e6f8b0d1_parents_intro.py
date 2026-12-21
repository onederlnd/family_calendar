"""A first-time "how Parents works" for parents added later

Revision ID: a2c4e6f8b0d1
Revises: f1b3d5e7a9c2
Create Date: 2026-12-21 19:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a2c4e6f8b0d1'
down_revision: Union[str, None] = 'f1b3d5e7a9c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Parents who already use the calendar have no need for it: they count as having seen it.
    with op.batch_alter_table('member') as batch:
        batch.add_column(sa.Column('parents_intro_seen', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table('member') as batch:
        batch.drop_column('parents_intro_seen')
