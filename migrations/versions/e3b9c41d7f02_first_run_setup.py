"""first-run setup: remember whether the setup steps were finished

Revision ID: e3b9c41d7f02
Revises: d7a2e5c18b40
Create Date: 2026-12-12 19:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e3b9c41d7f02'
down_revision: Union[str, None] = 'd7a2e5c18b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Families that already exist are set up.
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.add_column(sa.Column('setup_done', sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.drop_column('setup_done')
